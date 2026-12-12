#!/usr/bin/env python3
"""Prepare, review, and publish evidence from pinned research papers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import zipfile

from explore_session import add_commands as add_exploration_commands
from transfer_session import add_commands as add_transfer_commands, prior_work as transfer_prior_work
from library import (DEFAULT_RELEASE, Library, build_package, install, load_json, open_release,
                     paper_details, pin_paper, read_jobs, search_papers, with_pins)
from fact_attempts import usage_report
from fact_desktop import reconcile, register_dispatch, register_plan
from fact_ledger import (PILOT, head, initialize, lock_authoring_ledgers, locked_source, matches_workspace_pin,
                         read_authoring, read_revision, read_withdrawals, record_withdrawal, remember_legacy,
                         set_source_head, store_source)
from fact_review import approve_facts, inspection, record_review, submit_facts
from fact_validation import FACT_SCHEMA_PATH
from graph import inspect_graph, rebuild_graph
from install_pdf_tools import require_pdf_tools
from offline_archive import OfflineArchive
from pdf_visual import verify_page_image
from records import SCHEMA_PATH, canonical, evidence_results, fingerprint, projection, strict_loads, validate_record
from route_evidence import _verified_index
from source_conflicts import record_conflict
from sources import digest, locate, paper_key, prepare, sources_for, write_json


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACK = ROOT / "data-packs" / "pilot"
DEFAULT_EXPLORE_RELEASE = ROOT / "data-packs/releases/crossroads-cross-disciplinary-0.3.1.zip"
DEFAULT_WORKSPACE = ROOT / "workspace" / "pilot"
STAGES = ("first", "second", "remaining")
STATUSES = ("published", "awaiting_review", "failed", "awaiting_extraction")
SCHEMA = """
CREATE TABLE IF NOT EXISTS job (
    paper_id TEXT PRIMARY KEY,
    source_data TEXT,
    source_issues TEXT NOT NULL DEFAULT '[]',
    record_data TEXT,
    record_token TEXT,
    evidence_checks TEXT NOT NULL DEFAULT '[]',
    review_data TEXT,
    issue TEXT
);
CREATE TABLE IF NOT EXISTS publication (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    manifest TEXT NOT NULL
);
"""


def parsed(value, default=None):
    return json.loads(value) if value is not None else default


def print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def check_exploration(args):
    from explore_routes import validate_synthesis

    return validate_synthesis(load_json(args.material), load_json(args.synthesis))


def load_catalog(path):
    rows = [strict_loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    catalog = {row["paper_id"]: row for row in rows}
    if len(catalog) != len(rows) or len({paper_key(key) for key in catalog}) != len(rows):
        raise ValueError("Duplicate catalog ID or filename")
    if not catalog:
        raise ValueError("The catalog is empty")
    return catalog


class Work:
    def __init__(self, args, base=None, *, archive=None):
        self.args = args
        self.pack = Path(args.pack).resolve()
        self.root = Path(args.workspace).resolve()
        self.base, self.archive = base, archive
        self.known_withdrawals = getattr(base, "withdrawals", ())
        self.root.mkdir(parents=True, exist_ok=True)
        record_path = getattr(args, "records_dir", None)
        isolated = base or getattr(args, "isolated_records", False) or record_path is not None
        self.records_dir = (Path(record_path) if record_path else (self.root if isolated else self.pack) / "records").resolve()
        if isolated:
            if self.records_dir.is_relative_to(self.pack) and record_path is None:
                raise ValueError("Keep isolated author records outside the input pack")
            self.records_dir.mkdir(parents=True, exist_ok=True)
        self.versioned_sources = bool(isolated)
        self.sources = self.root / "sources"
        self.graph = self.root / "pilot.rl"
        if archive:
            self.original_catalog = self.catalog = archive.catalog
        else:
            self.original_catalog = base.catalog if base else load_catalog(self.pack / "papers.jsonl")
            self.catalog = with_pins(self.original_catalog, self.root)
        # Older pilot catalogs use localized data values. Keep their bytes and fingerprints intact.
        labels = self.pack / "stage-labels.json"
        if not labels.exists():
            labels = DEFAULT_PACK / "stage-labels.json"
        self.stage_labels = strict_loads(labels.read_text(encoding="utf-8")) if labels.is_file() else {}
        progress = self.root / "progress.sqlite3"
        self.db = sqlite3.connect(str(progress), isolation_level=None, timeout=60)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        initialize(self.db)
        if not base:
            current = fingerprint(self.original_catalog)
            self.db.execute("CREATE TABLE IF NOT EXISTS catalog_lock (singleton INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL)")
            self.db.execute("INSERT OR IGNORE INTO catalog_lock VALUES (1, ?)", (current,))
            locked = self.db.execute("SELECT fingerprint FROM catalog_lock WHERE singleton = 1").fetchone()["fingerprint"]
            if locked != current:
                raise ValueError("Catalog fingerprint differs. Use a separate workspace for the new catalog.")
        self.relate = shutil.which(args.relate) if args.relate else shutil.which("relate")

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def rows(self):
        return {row["paper_id"]: row for row in self.db.execute("SELECT * FROM job")}

    def recorded_publication(self):
        row = self.db.execute("SELECT manifest FROM publication WHERE singleton = 1").fetchone()
        return parsed(row["manifest"]) if row is not None else {}

    def publication(self):
        manifest = self.recorded_publication()
        if not manifest or not self.graph.is_file():
            return {}
        return manifest if digest(self.graph.read_bytes()) == manifest["graph_sha256"] else {}

    def active(self, jobs=None):
        jobs = read_authoring(self.root).jobs if jobs is None else jobs
        return {
            paper_id for paper_id, row in jobs.items()
            if row["review_data"] and parsed(row["review_data"])["decision"] == "verified"
            and row["record_token"] and not row["issue"]
        }

    def stage_ids(self, stage, paper=None):
        if self.base:
            if paper:
                if paper not in self.catalog or not self.catalog[paper].get("version") or not self.catalog[paper].get("pdf_url"):
                    raise ValueError("Pin an imported paper revision with pin-paper before extraction")
                return [paper]
            return [pid for pid, row in self.catalog.items()
                    if pid not in self.base.records and row.get("version") and row.get("pdf_url")]
        labels = {stage, self.stage_labels.get(stage, stage)}
        if stage == "remaining":
            labels.add(None)
        ids = [id for id, row in self.catalog.items() if row.get("calibration_wave") in labels]
        if paper is not None:
            if paper not in ids:
                raise ValueError(f"{paper} is outside the requested stage")
            return [paper]
        return ids

    def require_previous(self, stage):
        if self.base or stage == "first":
            return
        earlier = self.stage_ids("first")
        if stage == "remaining":
            earlier += self.stage_ids("second")
        published = self.publication()
        recorded = self.recorded_publication()
        if not published and recorded:
            raise ValueError(f"Graph and manifest differ. Rebuild with ingest --stage {recorded['stage']}")
        if published and list(STAGES).index(published["stage"]) >= list(STAGES).index(stage):
            return
        tokens = published.get("tokens", {})
        jobs = read_authoring(self.root).jobs
        active = self.active(jobs)
        missing = [
            id for id in earlier
            if id not in tokens or id not in active or tokens[id] != jobs[id]["record_token"]
        ]
        if missing:
            raise ValueError("Earlier stages still require verified publication: " + ", ".join(missing))

    def require_relate(self):
        if self.relate is None:
            raise ValueError("Relate CLI not found. Set PATH or pass --relate with the executable path.")

    def authoring_source(self, paper_id, legacy=None):
        checkpoint = head(self.db, paper_id)
        if self.archive and checkpoint and parsed(checkpoint["source_issues"]):
            return None
        value = checkpoint["document_data"] if checkpoint else (legacy["source_data"] if legacy else None)
        document = parsed(value)
        if document and document["version"] == self.catalog[paper_id]["version"]:
            return document
        return None

    def remember_legacy(self, row):
        if not row or not row["record_data"] or not row["source_data"]:
            return None
        paper_id = row["paper_id"]
        source = parsed(row["source_data"])
        if self.db.execute("SELECT 1 FROM fact_revisions WHERE fact_revision_id=?", (row["record_token"],)).fetchone():
            return row["record_token"]
        paper = self.original_catalog[paper_id]
        if source["version"] == self.catalog[paper_id].get("version"):
            paper = self.catalog[paper_id]
        # Legacy jobs can predate the pin and may already refer to a separate source directory.
        frozen = locked_source(self.sources, source)
        return remember_legacy(self.db, row, paper, document=frozen)

    def save_source(self, paper_id, document, issues):
        paper = self.catalog[paper_id]
        if document and (document["version"] != paper["version"] or document["url"] not in sources_for(paper)):
            raise ValueError("Prepared source differs from the current pin")
        if document and self.archive and any(
                document[key] != paper["archive_source"][key] for key in ("format", "sha256")):
            raise ValueError("Prepared source differs from the archive source receipt")
        with self.transaction():
            existing = self.db.execute("SELECT * FROM job WHERE paper_id=?", (paper_id,)).fetchone()
            self.remember_legacy(existing)
            locked = locked_source(self.sources, document) if document else None
            source_id = store_source(self.db, paper_id, locked, paper) if locked else None
            if not locked and self.archive:
                checkpoint = head(self.db, paper_id)
                source_id = checkpoint["source_version_id"] if checkpoint else None
            set_source_head(self.db, paper_id, source_id, issues)
            self.db.execute("""
                INSERT INTO job(paper_id, source_data, source_issues) VALUES(?, ?, ?)
                ON CONFLICT(paper_id) DO UPDATE SET source_data=excluded.source_data,
                    source_issues=excluded.source_issues, issue=NULL
                WHERE job.record_data IS NULL AND job.review_data IS NULL
            """, (paper_id, canonical(locked) if locked else None, canonical(issues)))
        return locked

    def prepare_source(self, paper_id, only_url=None, *, pdf_tools=None):
        if self.archive:
            return self.archive.prepare(paper_id, self.sources, only_url=only_url, pdf_tools=pdf_tools)
        return prepare(self.catalog[paper_id], self.sources, only_url=only_url, versioned=self.versioned_sources)

    def build(self, stage, paper, workers):
        self.require_previous(stage)
        jobs = self.rows()
        ids = self.stage_ids(stage, paper)
        pdf_tools = None
        if self.archive and any(self.catalog[pid]["archive_source"]["format"] == "pdf" for pid in ids):
            pdf_tools = require_pdf_tools()["poppler"]
        with self.transaction():
            for paper_id in ids:
                self.remember_legacy(jobs.get(paper_id))
        urls = {}
        for paper_id in ids:
            row = jobs.get(paper_id)
            current = self.authoring_source(paper_id, row)
            urls[paper_id] = current["url"] if current and row and row["record_token"] else None

        def obtain(paper_id):
            return self.prepare_source(paper_id, only_url=urls[paper_id], pdf_tools=pdf_tools)

        complete = True
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for paper_id, (document, issues) in zip(ids, pool.map(obtain, ids)):
                self.save_source(paper_id, document, issues)
                if self.archive and not document:
                    complete = False
                    print(f"{paper_id}: {issues[0]['reason']}", file=sys.stderr)
        print_json(self.summary()["counts"])
        return complete

    def task(self, paper_id, document, schema_version):
        assignment = {
            "task_id": "D3:" + paper_id, "node_id": "D3", "paper_id": paper_id,
            "input_hash": document["sha256"], "schema_version": schema_version, "document": document,
            "read": str(self.sources / document["read"]),
            "schema": str(SCHEMA_PATH),
            "output": str(self.records_dir / f"{paper_key(paper_id)}.json"),
        }
        if schema_version == "0.2":
            checkpoint = head(self.db, paper_id)
            if not checkpoint:
                raise ValueError("Prepare the source again to create its 0.2 lock")
            assignment.update(source_version_id=checkpoint["source_version_id"], schema=str(FACT_SCHEMA_PATH),
                              v1_schema=str(SCHEMA_PATH), review_gate="awaiting_hetero_review",
                              original=str(self.sources / document["raw"]), index=str(self.sources / document["index"]))
            if document.get("page_images"):
                assignment.update(input_mode="pdf_with_page_images", page_images=self.page_images(document))
        return assignment

    def page_images(self, document, pages=None):
        _verified_index(self.sources, document, cache=None)
        selected = (int(page) for page in document.get("page_images", {})) if pages is None else pages
        return {str(page): verify_page_image(self.sources, document, page) for page in sorted(set(selected))}

    def submit(self, stage, paper, *, writer_attempt=None):
        self.require_previous(stage)
        results = {}
        for paper_id in self.stage_ids(stage, paper):
            file = self.records_dir / f"{paper_key(paper_id)}.json"
            if not file.is_file():
                if paper is not None:
                    raise FileNotFoundError(f"Missing extraction result for {paper_id}: {file}")
                continue
            try:
                results[paper_id] = self.submit_one(paper_id, file, writer_attempt=writer_attempt)
            except (ValueError, OSError) as error:
                with self.transaction():
                    self.db.execute("""
                        INSERT INTO authoring_heads(paper_id, issue) VALUES(?, ?)
                        ON CONFLICT(paper_id) DO UPDATE SET issue=excluded.issue
                    """, (paper_id, str(error)))
                results[paper_id] = {"issue": str(error)}
        print_json(results)
        return all("issue" not in result and ("fact_revision_id" in result or
                   all(check["matched"] for check in result["evidence_checks"])) for result in results.values())

    def submit_one(self, paper_id, file, *, writer_attempt=None):
        current = self.rows().get(paper_id)
        document = self.authoring_source(paper_id, current)
        if not document:
            raise ValueError("Prepare the source for the current pinned revision first")
        record = strict_loads(file.read_text(encoding="utf-8"))
        if record.get("schema_version") == "0.2":
            return self.submit_fact_draft(paper_id, record, writer_attempt=writer_attempt)
        if writer_attempt:
            raise ValueError("Desktop writer attempts bind item-level drafts")
        paper = self.catalog[paper_id]
        validate_record(record, paper, self.catalog)
        if document["url"] != record["document"]["url"]:
            document, issues = self.prepare_source(paper_id, only_url=record["document"]["url"])
            if not document:
                raise ValueError("Could not read pinned source: " + canonical(issues))
            document = self.save_source(paper_id, document, issues)
        checks = evidence_results(record, document, self.sources)
        token = fingerprint([record, document["sha256"], document["index_sha256"]])
        with self.transaction():
            existing = self.db.execute("SELECT * FROM job WHERE paper_id=?", (paper_id,)).fetchone()
            if self.authoring_source(paper_id, existing) != document:
                raise ValueError("The source changed during submission. Submit again.")
            self.remember_legacy(existing)
            source_id = store_source(self.db, paper_id, document, paper)
            set_source_head(self.db, paper_id, source_id, parsed(existing["source_issues"], []))
            self.db.execute("""
                UPDATE job SET source_data=?, record_data=?, record_token=?, evidence_checks=?, issue=NULL,
                    review_data=CASE WHEN record_token=? THEN review_data ELSE NULL END
                WHERE paper_id=?
            """, (canonical(document), canonical(record), token, canonical(checks), token, paper_id))
            row = self.db.execute("SELECT * FROM job WHERE paper_id=?", (paper_id,)).fetchone()
            remember_legacy(self.db, row, paper)
            self.db.execute("UPDATE authoring_heads SET fact_revision_id=?,issue=NULL WHERE paper_id=?", (token, paper_id))
        return {"review_token": token, "evidence_checks": checks}

    def submit_fact_draft(self, paper_id, record, *, parent=None, patch_items=(), writer_attempt=None):
        paper = self.catalog[paper_id]
        with self.transaction():
            checkpoint = head(self.db, paper_id)
            document = self.authoring_source(paper_id)
            if not checkpoint or not document:
                raise ValueError("Prepare the locked source for this fact revision first")
            source = {**dict(checkpoint), "directory": self.sources}
            result = submit_facts(self.db, source, paper, document, record, parent=parent,
                                  patch_items=patch_items, writer_attempt=writer_attempt,
                                  known_withdrawals=self.known_withdrawals)
            if "issue" in result:
                self.db.execute("UPDATE authoring_heads SET issue=? WHERE paper_id=?", (result["issue"], paper_id))
            return result

    def withdraw(self, action):
        paper_id, revision_id = action["paper_id"], action["fact_revision_id"]
        base_receipt = self.base.receipts.get(paper_id, {}) if self.base else {}
        base_projection = getattr(self.base, "projection_receipts", {}).get(paper_id, {})
        if (base_projection.get("kind") == "derived_projection" and base_receipt
                and revision_id == base_receipt.get("record_token")):
            revision_id = base_projection["fact_revision_id"]
            action = {**action, "fact_revision_id": revision_id}
        row = self.db.execute("SELECT * FROM fact_revisions WHERE fact_revision_id=? AND paper_id=?",
                              (revision_id, paper_id)).fetchone()
        inherited = bool(revision_id) and revision_id in (base_receipt.get("record_token"),
                                                          base_projection.get("fact_revision_id"))
        if not (row or inherited):
            raise ValueError("Withdrawal must identify a known locked revision")
        if row and not row["approved_at"] and not inherited:
            raise ValueError("A withdrawal must target a previously approved revision")
        if action["entity_type"] == "item":
            item_id = action["entity_id"]
            if row and row["legacy_job"] is None:
                known = self.db.execute("SELECT 1 FROM fact_items WHERE fact_revision_id=? AND item_id=?",
                                        (revision_id, item_id)).fetchone() is not None
            elif base_projection.get("kind") == "derived_projection":
                known = item_id in base_projection["items"]
            else:
                record = parsed(row["draft_data"]) if row else self.base.records.get(paper_id, {})
                known = any(item.get("id") == item_id for name in ("methods", "findings", "evidence")
                            for item in record.get(name, ()))
            if not known:
                raise ValueError("Withdrawal must identify a known fact item")
        return record_withdrawal(self.db, **action)

    def review(self, path):
        decisions = [strict_loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        ids = set()
        with self.transaction():
            jobs = self.rows()
            for action in decisions:
                required = {"paper_id", "review_token", "decision", "reviewer", "note"}
                if (not isinstance(action, dict) or set(action) != required
                        or any(not isinstance(value, str) or not value.strip() for value in action.values())):
                    raise ValueError("A review requires paper_id, review_token, decision, reviewer, and a note")
                paper_id = action["paper_id"]
                if paper_id in ids or paper_id not in jobs:
                    raise ValueError(f"Unknown or duplicate paper in review: {paper_id}")
                ids.add(paper_id)
                row = jobs[paper_id]
                checkpoint = head(self.db, paper_id)
                if (row["issue"] or row["record_token"] != action["review_token"]
                        or (checkpoint and checkpoint["fact_revision_id"] != row["record_token"])):
                    raise ValueError(f"Review does not match the current record: {paper_id}")
                decision = action["decision"]
                if decision not in {"verified", "disputed"}:
                    raise ValueError(f"Unknown review decision: {decision}")
                if decision == "verified":
                    if self.db.execute("""SELECT 1 FROM fact_revisions WHERE paper_id=?
                                          AND status='active_approved' AND legacy_job IS NULL""", (paper_id,)).fetchone():
                        raise ValueError("Use item-level review to replace an approved fact revision")
                    checks = evidence_results(parsed(row["record_data"]), parsed(row["source_data"]), self.sources)
                    if not checks or not all(item["matched"] for item in checks):
                        raise ValueError(f"Source verification incomplete for {paper_id}")
                self.db.execute("UPDATE job SET review_data=? WHERE paper_id=?", (canonical(action), paper_id))
                saved = self.db.execute("SELECT * FROM job WHERE paper_id=?", (paper_id,)).fetchone()
                remember_legacy(self.db, saved, self.catalog[paper_id])
        print_json({"decisions": len(ids)})

    def ingest(self, stage):
        self.require_relate()
        with self.transaction():
            stages = list(STAGES)
            stage_index = stages.index(stage)
            old = self.recorded_publication()
            if old and stages.index(old["stage"]) > stage_index:
                raise ValueError("The requested stage precedes the published stage")
            if not old or old["stage"] != stage:
                self.require_previous(stage)
            included = {id for phase in stages[:stage_index + 1] for id in self.stage_ids(phase)}
            snapshot = read_authoring(self.root)
            if snapshot.mode == PILOT:
                raise ValueError("Use publish-pack to compile an item-level authoring ledger")
            jobs = snapshot.jobs
            approved = {}
            for paper_id in sorted(self.active(jobs) & included):
                row = jobs[paper_id]
                record, document = parsed(row["record_data"]), parsed(row["source_data"])
                checks = evidence_results(record, document, self.sources)
                if not all(check["matched"] for check in checks):
                    raise ValueError(f"Evidence verification failed before publication: {paper_id}")
                approved[paper_id] = record, document
            calibration = set(self.stage_ids("first") + self.stage_ids("second"))
            required = included & calibration
            if not required.issubset(approved):
                missing = sorted(required - approved.keys())
                raise ValueError("Missing evidence review for calibration papers: " + ", ".join(missing))
            if not approved:
                raise ValueError("No approved records to publish for this stage")
            catalog = self.catalog | snapshot.legacy_catalog
            payload, deferred = projection(catalog, approved)
            graph_counts = rebuild_graph(self.relate, self.graph, payload)
            graph_sha = digest(self.graph.read_bytes())
            manifest = {
                "stage": stage, "graph_sha256": graph_sha, "counts": graph_counts,
                "tokens": {id: jobs[id]["record_token"] for id in approved}, "relationships_pending": deferred,
                "published_at": datetime.now(timezone.utc).isoformat(),
            }
            self.db.execute("INSERT OR REPLACE INTO publication VALUES(1, ?)", (canonical(manifest),))
        print_json({"stage": stage, "graph": str(self.graph), "counts": graph_counts, "relationships_pending": deferred})

    def summary(self):
        manifest = self.publication()
        recorded = self.recorded_publication()
        tokens = manifest.get("tokens", {})
        jobs = self.rows()
        rows = []
        counts = {status: 0 for status in STATUSES}
        for paper_id, paper in self.catalog.items():
            row = jobs.get(paper_id)
            document = self.authoring_source(paper_id, row)
            record_token = row["record_token"] if row else None
            checks = parsed(row["evidence_checks"]) if row else []
            checkpoint = head(self.db, paper_id)
            issue = checkpoint["issue"] if checkpoint and checkpoint["issue"] else row["issue"] if row else None
            review = parsed(row["review_data"]) if row else None
            record = parsed(row["record_data"]) if row else None
            if self.base and row is None and paper_id in self.base.records:
                status = "published"
            elif paper_id in tokens and tokens[paper_id] == record_token and not issue and review and review["decision"] == "verified":
                status = "published"
            elif issue or (row is not None and not document):
                status = "failed"
            elif record_token or (checkpoint and checkpoint["fact_revision_id"]):
                status = "awaiting_review"
            else:
                status = "awaiting_extraction"
            counts[status] += 1
            pin = paper.get("archive_source") or {}
            source_issues = checkpoint if self.archive and checkpoint else row
            rows.append({
                "paper_id": paper_id, "title": paper["title"], "branch": paper.get("branch"),
                "status": status, "version": paper.get("version"),
                "source_url": document["url"] if document else pin.get("url", paper.get("pdf_url")),
                "source_sha256": document["sha256"] if document else None,
                "source_format": document["format"] if document else pin.get("format"),
                "failed_attempts": parsed(source_issues["source_issues"]) if source_issues else [], "issue": issue,
                "review_token": record_token, "evidence_checks": checks, "review": review,
                "unknowns": record["unknowns"] if record else [],
                "candidate_revision_id": checkpoint["fact_revision_id"] if checkpoint else None,
            })
        return {"counts": counts, "graph_counts": manifest.get("counts", {}),
                "published_stage": manifest.get("stage"),
                "rebuild_stage": recorded.get("stage") if not manifest else None,
                "relationships_pending": manifest.get("relationships_pending", []), "papers": rows}


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    input_source = root.add_mutually_exclusive_group()
    input_source.add_argument("--pack", type=Path, help="Release ZIP, installed library directory, or authoring pack")
    input_source.add_argument("--offline-manifest", type=Path,
                              help="Verified offline-manifest.jsonl for an isolated authoring workspace")
    root.add_argument("--workspace", type=Path, help="Personal workspace for exploration, imports, sources and review progress")
    root.add_argument("--records-dir", type=Path, help="Explicit authoring record output and submission directory")
    root.add_argument("--relate", default=os.environ.get("RELATE_BIN"), help="Path to the Relate CLI")
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("build", "next", "submit", "ingest", "resume"):
        node = commands.add_parser(name)
        node.add_argument("--stage", required=True, choices=STAGES)
        if name != "ingest":
            node.add_argument("--paper", help="Paper ID")
        if name in {"build", "resume"}:
            node.add_argument("--workers", type=int, choices=range(1, 7), default=3)
        if name == "next":
            node.add_argument("--limit", type=int, default=1)
            node.add_argument("--schema-version", choices=("0.1", "0.2"),
                              help="Default to 0.2 for an offline archive and 0.1 for a pack")
        if name == "submit":
            node.add_argument("--writer-attempt", help="Attested S1 writer for an item-level submission")
    commands.add_parser("review").add_argument("--file", type=Path, required=True)
    commands.add_parser("fact-review", help="Register JSONL item review receipts").add_argument("--file", type=Path, required=True)
    commands.add_parser("fact-check", help="Record a second check on a current extraction item").add_argument(
        "--file", type=Path, required=True, help="JSONL checks bound to fact-inspect item scopes")
    commands.add_parser("fact-source-conflict", help="Register an independently confirmed unresolved source conflict").add_argument(
        "--file", type=Path, required=True)
    commands.add_parser("fact-approve", help="Freeze the current independently reviewed fact revision").add_argument("revision")
    commands.add_parser("fact-inspect", help="Read S2 item identities, scope and audit state").add_argument("revision")
    commands.add_parser("fact-withdraw", help="Commit an authorized withdrawal JSON object").add_argument("--file", type=Path, required=True)
    commands.add_parser("fact-usage", help="Report deduplicated desktop and S2 attempts").add_argument("--paper")
    patch = commands.add_parser("fact-patch", help="Submit one authorized S4 patch and return to S2")
    patch.add_argument("--file", type=Path, required=True)
    patch.add_argument("--parent", required=True)
    patch.add_argument("--item", action="append", required=True)
    patch.add_argument("--writer-attempt", required=True)
    desktop = commands.add_parser("desktop-plan", help="Prepare an idempotent fresh-context assignment")
    desktop.add_argument("--file", type=Path, required=True)
    desktop.add_argument("--retry-of")
    commands.add_parser("desktop-register", help="Bind the scheduler's fresh-context receipt").add_argument("--file", type=Path, required=True)
    reconciliation = commands.add_parser("desktop-reconcile", help="Verify a local Codex desktop session log")
    reconciliation.add_argument("attempt")
    reconciliation.add_argument("--sessions", type=Path)
    status = commands.add_parser("status")
    status.add_argument("--detail", action="store_true")
    status.add_argument("--output", type=Path)
    evidence = commands.add_parser("evidence")
    evidence.add_argument("paper")
    evidence.add_argument("location")
    research = commands.add_parser("research", help="Start with a research domain and find supported bottlenecks and seed methods (R1/R2)")
    research.add_argument("--domain", required=True, help="Inference subdomain or research problem in free text")
    research.add_argument("--constraint", action="append", default=[], help="Deployment requirement to assess later (repeatable)")
    research.add_argument("--limit", type=int, choices=range(1, 21), default=5, metavar="1..20",
                          help="Maximum reviewed seed methods to return")
    r3 = commands.add_parser("r3", help="Trace evidence-backed routes from a target method across paper branches")
    r3.add_argument("--method", help="Published seed method ID, or an explicit selection from --r2")
    r3.add_argument("--r2", type=Path, help="Domain report from research; default to the first ranked seed with a sourced route")
    r3.add_argument("--scope", choices=("cross-branch", "within-branch"),
                    help="Restrict endpoints by primary branch; domain discovery defaults to cross-branch")
    r3.add_argument("--limit", type=int, choices=range(1, 11), default=3, metavar="1..10",
                    help="Maximum number of distinct candidate methods to return (default 3)")
    r3.add_argument("--to", dest="destination", help="Restrict routes to a destination method")
    for name, parents in (("r4", ["r3"]), ("r5", ["r4"]), ("r6", ["r4","r5"])):
        node = commands.add_parser(name)
        node.add_argument("--question", required=True, help="Packaged question ID or question JSON file")
        for parent in parents:
            node.add_argument("--" + parent, type=Path, required=True, help="Saved " + parent.upper() + " report")
        if name == "r5":
            node.add_argument("--limit", type=int, choices=range(1,101), default=16, metavar="1..100")
        if name == "r6":
            node.add_argument("--brief", type=Path, help="Cited card sections for this screening")
            node.add_argument("--format", choices=("markdown", "json"), default="markdown")
    finder = commands.add_parser("search", help="Find local papers and seed methods by research topic or identifier")
    finder.add_argument("--query", required=True)
    finder.add_argument("--limit", type=int, choices=range(1,101), default=10, metavar="1..100")
    commands.add_parser("paper", help="Read local paper metadata, method sources and directed citations").add_argument("paper")
    explore = commands.add_parser("explore", help="Explore a research question and keep a local session")
    explore_commands = explore.add_subparsers(dest="explore_command", required=True)
    fetch = explore_commands.add_parser("fetch", help="Resolve entries and gather local research materials",
                                        description=f"Read a verified local library. Default --pack: {DEFAULT_EXPLORE_RELEASE.name}")
    fetch.add_argument("--request", type=Path, required=True, help="Exploration request JSON")
    fetch.add_argument("--draft-workspace", type=Path, help="Read validated draft leads from a selected authoring workspace")
    check = explore_commands.add_parser("check", help="Check a synthesis against its material bundle")
    check.add_argument("--material", type=Path, required=True, help="Fetched material JSON")
    check.add_argument("--synthesis", type=Path, required=True, help="Host-written synthesis JSON")
    check.set_defaults(explore_handler=check_exploration)
    add_exploration_commands(explore_commands)
    add_transfer_commands(commands)
    installer = commands.add_parser("install-pack", help="Verify and unpack a versioned library")
    installer.add_argument("archive", type=Path)
    installer.add_argument("--destination", type=Path, required=True)
    publisher = commands.add_parser("publish-pack", help="Publish a library from reviewed authoring or personal records")
    publisher.add_argument("--version", required=True)
    publisher.add_argument("--cutoff", required=True)
    publisher.add_argument("--output", type=Path, required=True)
    publisher.add_argument("--reviews-workspace", type=Path, help="Authoring SQLite and pinned source directory")
    pin = commands.add_parser("pin-paper", help="Lock an imported paper's revision in the personal workspace")
    pin.add_argument("paper")
    pin.add_argument("--version", required=True)
    pin.add_argument("--branch", required=True)
    pin.add_argument("--url", help="Versioned landing page for a non-arXiv paper")
    pin.add_argument("--pdf-url", help="Versioned PDF for a non-arXiv paper")
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--pdf", action="store_true", help="Check the PDF dependencies required by D3 build and resume")
    commands.add_parser("inspect")
    return root


def read_with_drafts(args, archive, base):
    from fact_drafts import DraftReader

    catalog = base.catalog if base else archive.catalog
    known_withdrawals = base.withdrawals if base else ()
    reader = DraftReader((args.workspace,), known_withdrawals=known_withdrawals,
                         catalog_sha256=fingerprint(catalog) if archive else None)
    if args.command == "paper":
        draft, withdrawals = reader.paper_snapshot(args.paper)
    else:
        snapshot = reader.summary()
        withdrawals = snapshot.withdrawals

    records, witnesses, citations, conflicts = {}, {}, (), {}
    if base:
        records, witnesses, citations, conflicts = base.records, base.witnesses, base.citations, base.source_conflicts
        if withdrawals != known_withdrawals:
            from release_graph import select_release

            selected = select_release(catalog, (), baseline=base.baseline(), known_withdrawals=withdrawals)
            records = {pid: record for pid, (record, _) in selected.approved.items()}
            witnesses, conflicts = selected.witnesses, selected.source_conflicts
    coverage = base.coverage() if base else {"catalog_papers": len(catalog)}
    coverage["reviewed_method_papers"] = len(records)
    if args.command == "paper":
        result = paper_details(args.paper, catalog, records, witnesses, citations, conflicts)
        if draft:
            result["draft"] = {key: value for key, value in draft.items() if key != "withdrawals"}
    else:
        result = search_papers(catalog, records, args.query, args.limit, drafts=snapshot.papers)

    result["coverage"] = coverage
    output = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    with lock_authoring_ledgers((args.workspace,)) as ledgers:
        rows = {row["withdrawal_id"]: row for row in known_withdrawals}
        ledger = (args.workspace / "progress.sqlite3").resolve()
        db = ledgers.get(ledger)
        if db is not None:
            rows.update((row["withdrawal_id"], row) for row in read_withdrawals(args.workspace, db=db))
        elif ledger.is_file():
            raise RuntimeError("The authoring workspace changed during this query. Run it again.")
        if tuple(rows[key] for key in sorted(rows)) != withdrawals:
            raise RuntimeError("Withdrawals changed during this query. Run it again.")
        print(output)


def run(args, resources):
    handler = getattr(args, "explore_handler", None) or getattr(args, "transfer_handler", None)
    if handler:
        print_json(handler(args))
        return 0

    transfer_search = args.command == "transfer" and args.transfer_action == "prior-work"
    if transfer_search and (args.workspace is None or args.offline_manifest):
        raise ValueError("Transfer prior-work needs a personal --workspace and a published library")

    explore_fetch = args.command == "explore" and args.explore_command == "fetch"
    if explore_fetch:
        if args.offline_manifest:
            raise ValueError("Explore fetch uses a published library. Use --draft-workspace for authoring leads.")
        request = load_json(args.request)
    if args.offline_manifest and args.workspace is None:
        raise ValueError("Supply an isolated --workspace with --offline-manifest")
    pdf_doctor = args.command == "doctor" and args.pdf
    if pdf_doctor:
        print_json(require_pdf_tools())
        return 0
    if not args.offline_manifest and args.command in {"build", "resume"}:
        require_pdf_tools()

    query = explore_fetch or transfer_search or args.command in {"research","search","paper","r3","r4","r5","r6"}
    if args.command == "install-pack":
        print_json(install(args.archive, args.destination))
        return 0
    release_default = query or args.command in {"pin-paper", "inspect", "status", "doctor", "evidence"}
    default_pack = DEFAULT_RELEASE if release_default else DEFAULT_PACK
    if explore_fetch or transfer_search:
        default_pack = DEFAULT_EXPLORE_RELEASE
    archive = OfflineArchive(args.offline_manifest) if args.offline_manifest else None
    pack = archive.root if archive else (args.pack or default_pack).resolve()
    packaged = not archive and (pack.is_file() or (pack / "manifest.json").is_file())
    args.isolated_records = args.workspace is not None
    workspace = (args.workspace or (ROOT / "workspace" / "user" if packaged else DEFAULT_WORKSPACE)).resolve()
    if archive:
        destinations = (workspace, args.records_dir, getattr(args, "output", None),
                        getattr(args, "reviews_workspace", None))
        if any(path and path.resolve().is_relative_to(archive.root) for path in destinations):
            raise ValueError("Keep the authoring workspaces and outputs outside the offline library")
        if args.command == "pin-paper":
            raise ValueError("The archived paper revision is pinned by the offline manifest")
    args.pack, args.workspace = pack, workspace
    relate = shutil.which(args.relate or "relate")
    if args.command in {"r3","r4","publish-pack"} and relate is None:
        raise ValueError("Set PATH or use --relate to identify the Relate 1.1.0 executable")
    base = None
    try:
        if packaged:
            directory, manifest = resources.enter_context(open_release(pack))
            if args.records_dir and args.records_dir.resolve().is_relative_to(directory):
                raise ValueError("Keep author records outside the immutable installed library")
            if workspace.is_relative_to(directory):
                raise ValueError("Keep the personal workspace outside the immutable installed library")
            output = getattr(args, "output", None)
            if output and (output.resolve() == pack or output.resolve().is_relative_to(directory)):
                raise ValueError("Choose an output outside the immutable library")
            base = Library(directory, manifest, workspace)
        elif explore_fetch:
            raise ValueError("Expected a published library ZIP or installed release directory")
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, zipfile.BadZipFile, sqlite3.Error) as error:
        if not explore_fetch:
            raise
        expected = request.get("expected_view_id") if isinstance(request, dict) else None
        reference = f" (expected view {expected})" if expected else ""
        raise ValueError(f"Cannot read exploration materials from {pack}{reference}: {error}") from error
    draft_query = args.isolated_records and args.command in {"search", "paper"}
    if query and not base and not (archive and draft_query):
        raise ValueError("Use a published Crossroads library ZIP or an installed version with --pack")
    if explore_fetch:
        from explore_query import fetch
        from fact_drafts import DraftReader

        reader = DraftReader((args.draft_workspace,)) if args.draft_workspace else None
        print_json(fetch(base, request, relate=relate, draft_reader=reader))
    elif transfer_search:
        print_json(transfer_prior_work(workspace, args.session_id, args.expected_revision, load_json(args.material),
                                       base, load_json(args.draft), args.question, load_json(args.protocol),
                                       limit=args.limit))
    elif args.command == "publish-pack":
        print_json(build_package(pack, workspace, (args.reviews_workspace or workspace).resolve(), args.version,
                                 args.cutoff, args.output.resolve(), relate, SCHEMA, base,
                                 archive_catalog=archive.catalog if archive else None))
    elif args.command == "pin-paper":
        catalog = base.catalog if base else load_catalog(pack / "papers.jsonl")
        print_json(pin_paper(catalog, workspace, args.paper, args.version, args.url, args.pdf_url, args.branch))
    elif draft_query:
        read_with_drafts(args, archive, base)
    elif args.command == "search":
        print_json(base.search(args.query, args.limit))
    elif args.command == "paper":
        print_json(base.paper(args.paper))
    elif args.command == "research":
        print_json(base.discover(args.domain, args.constraint, args.limit))
    elif args.command == "r3":
        if args.r2:
            report = load_json(args.r2)
            resolved = base.discover(report["request"]["domain"], report["request"]["constraints"], report["search"]["limit"])
            if report != resolved:
                raise ValueError("The R2 report differs from this local library or request. Repeat research")
            print_json(base.r3_from_domain(relate, resolved, args.limit, args.method, args.destination,
                                           args.scope or "cross-branch"))
        elif args.method:
            print_json(base.r3(relate, args.method, args.limit, args.destination, args.scope))
        else:
            raise ValueError("Choose a reviewed seed with --method or supply a domain report with --r2")
    elif args.command in {"r4","r5","r6"}:
        question = base.question(args.question)
        if args.command == "r4":
            print_json(base.r4(relate, question, load_json(args.r3)))
        else:
            assessment = load_json(args.r4)
            base.require_assessment(question, assessment)
            if args.command == "r5":
                from local_research import screen_local
                result = screen_local(question, assessment, base.catalog, base.records, base.studies, base.cutoff,
                                      args.limit, citations=base.citations, documents=base.documents)
                print_json(result)
            else:
                from topic_card import build_card, render_card
                result = build_card(assessment, load_json(args.r5), load_json(args.brief) if args.brief else None)
                if args.format == "markdown":
                    print(render_card(result))
                else:
                    print_json(result)
    elif base and args.command == "inspect":
        if relate is None:
            raise ValueError("Set PATH or pass --relate to inspect this library")
        print_json({"graph": inspect_graph(relate, directory / "pilot.rl"), "coverage": base.coverage()})
    elif base and args.command == "status":
        jobs = read_jobs(workspace)
        report = {"coverage": base.coverage(), "graph_counts": base.manifest["counts"],
                  "personal_jobs": len(jobs)}
        if args.detail or args.output:
            report["papers"] = [
                {"paper_id": pid, "title": row["title"],
                 "published": "reviewed" if pid in base.records else "catalog_only",
                 "personal_review": parsed(jobs[pid]["review_data"]) if pid in jobs else None,
                 "personal_issue": jobs[pid]["issue"] if pid in jobs else None}
                for pid, row in base.catalog.items()
            ]
        if args.output:
            write_json(args.output, report)
        print_json(report if args.detail else {k: v for k, v in report.items() if k != "papers"})
    elif base and args.command == "doctor":
        if not relate:
            raise ValueError("Set PATH or pass --relate to check the installed CLI")
        version = subprocess.run([relate, "--version"], capture_output=True, text=True, check=True, timeout=15)
        print_json({"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
                    "relate": version.stdout.splitlines()[0], "coverage": base.coverage()})
    elif base and args.command == "ingest":
        raise ValueError("Use publish-pack to publish reviewed personal records alongside an immutable base")
    elif base and args.command == "evidence":
        item = next((w for w in base.witnesses.values() if w["paper_id"] == args.paper
                     and (args.location in (w.get("anchor"), w["id"])
                          or (w.get("page") is not None and str(w["page"]) == args.location))), None)
        if not item:
            raise ValueError("No published evidence at this location")
        print_json(item)
    else:
        work = Work(args, base, archive=archive)
        resources.callback(work.db.close)
        if args.command in {"build", "resume"}:
            return 0 if work.build(args.stage, args.paper, args.workers) else 2
        elif args.command == "next":
            work.require_previous(args.stage)
            tasks = []
            limit = max(1, args.limit)
            schema_version = args.schema_version or ("0.2" if archive else "0.1")
            with work.db:
                # Read the source and its identity from the same snapshot during a concurrent resume.
                work.db.execute("BEGIN")
                rows = work.rows()
                for paper in work.stage_ids(args.stage, args.paper):
                    row = rows.get(paper)
                    document = work.authoring_source(paper, row)
                    checkpoint = head(work.db, paper)
                    revision = checkpoint["fact_revision_id"] if checkpoint else row["record_token"] if row else None
                    if document and not revision:
                        tasks.append(work.task(paper, document, schema_version))
                        if len(tasks) >= limit:
                            break
            print_json(tasks)
        elif args.command == "submit":
            if args.writer_attempt and not args.paper:
                raise ValueError("Select one paper for the attested writer")
            return 0 if work.submit(args.stage, args.paper, writer_attempt=args.writer_attempt) else 2
        elif args.command in {"desktop-plan", "desktop-register", "desktop-reconcile"}:
            with work.transaction():
                if args.command == "desktop-plan":
                    result = register_plan(work.db, load_json(args.file), retry_of=args.retry_of)
                elif args.command == "desktop-register":
                    result = register_dispatch(work.db, **load_json(args.file))
                else:
                    result = reconcile(work.db, args.attempt, args.sessions)
            print_json(result)
        elif args.command == "fact-inspect":
            from fact_double_check import double_check_states
            from fact_review import WithdrawalPolicy

            with work.db:
                work.db.execute("BEGIN")
                report = inspection(work.db, args.revision)
                revision = read_revision(work.db, args.revision)
                policy = WithdrawalPolicy((*work.known_withdrawals, *read_withdrawals(work.root, db=work.db)))
                report["double_checks"] = (double_check_states(work.db, revision, withdrawals=policy)
                                           if matches_workspace_pin(work.root, revision) else {})
                if report["validation"].get("visual_evidence_by_item"):
                    pages = {item["pdf_visual"]["page"] for item in revision.items.values() if "pdf_visual" in item}
                    report["page_images"] = work.page_images(revision.source, pages)
            print_json(report)
        elif args.command == "fact-approve":
            with work.transaction():
                approve_facts(work.db, args.revision, known_withdrawals=work.known_withdrawals)
            print_json({"fact_revision_id": args.revision, "status": "active_approved"})
        elif args.command == "fact-review":
            actions = [strict_loads(line) for line in args.file.read_text(encoding="utf-8").splitlines() if line.strip()]
            with work.transaction():
                applied = [record_review(work.db, action, known_withdrawals=work.known_withdrawals) for action in actions]
            print_json(applied)
        elif args.command == "fact-check":
            from fact_double_check import record_double_check

            actions = [strict_loads(line) for line in args.file.read_text(encoding="utf-8").splitlines() if line.strip()]
            with work.transaction():
                applied = [record_double_check(work.db, action, sources_dir=work.sources,
                                               known_withdrawals=work.known_withdrawals) for action in actions]
            print_json(applied)
        elif args.command == "fact-source-conflict":
            with work.transaction():
                conflict_id = record_conflict(work.db, load_json(args.file), work.sources)
            print_json({"source_conflict_id": conflict_id})
        elif args.command == "fact-withdraw":
            with work.transaction():
                receipt = work.withdraw(load_json(args.file))
            print_json({"withdrawal_id": receipt})
        elif args.command == "fact-usage":
            print_json(usage_report(work.db, args.paper))
        elif args.command == "fact-patch":
            draft = load_json(args.file)
            result = work.submit_fact_draft(draft["paper_id"], draft, parent=args.parent, patch_items=args.item,
                                            writer_attempt=args.writer_attempt)
            print_json(result)
            return 2 if "issue" in result else 0
        elif args.command == "review":
            work.review(args.file)
        elif args.command == "ingest":
            work.ingest(args.stage)
        elif args.command == "status":
            report = work.summary()
            if args.output:
                write_json(args.output, report)
            print_json(report if args.detail else {key: value for key, value in report.items() if key != "papers"})
        elif args.command == "evidence":
            row = work.rows().get(args.paper)
            doc = work.authoring_source(args.paper, row)
            if not doc:
                raise ValueError("No prepared source found for this paper")
            raw = (work.sources / doc["raw"]).read_bytes()
            indexed = (work.sources / doc["index"]).read_bytes()
            if digest(raw) != doc["sha256"] or digest(indexed) != doc["index_sha256"]:
                raise ValueError("Source or text index fingerprint changed")
            item = {"page": int(args.location)} if doc["format"] == "pdf" else {"anchor": args.location}
            text = locate(strict_loads(indexed.decode()), item)
            if text is None:
                raise ValueError("Location missing from the source")
            print(text.strip())
        elif args.command == "doctor":
            work.require_relate()
            result = subprocess.run([work.relate, "--version"], capture_output=True, text=True, check=True, timeout=15)
            print_json({"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
                        "relate": result.stdout.splitlines()[0], "papers": len(work.catalog)})
        elif args.command == "inspect":
            work.require_relate()
            if not work.publication():
                raise ValueError("No matching published graph. Check the rebuild stage in status.")
            print_json(inspect_graph(work.relate, work.graph))
    return 0


def main():
    args = parser().parse_args()
    try:
        with ExitStack() as resources:
            return run(args, resources)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, zipfile.BadZipFile, sqlite3.Error, subprocess.SubprocessError) as error:
        print(f"Command failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
