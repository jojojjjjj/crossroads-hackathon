"""Publish, open and query a versioned Crossroads research library."""

from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import zipfile

from fact_ledger import (EXTENSION_SCHEMA, LEGACY, VERSION as FACT_VERSION, declaring_mode,
                         lock_authoring_ledgers, read_authoring, read_withdrawals, table_exists, utc_now)
from records import canonical, fingerprint, strict_loads
from source_conflicts import read_published_conflicts, write_published_conflicts
from sources import atomic_write, digest


FORMAT = "crossroads-library/1"
MEMBERS = ("papers.jsonl", "pilot.rl", "progress.sqlite3", "studies.json")
DEFAULT_RELEASE = Path(__file__).resolve().parents[2] / "data-packs/releases/crossroads-inference-0.1.0.zip"


def load_json(path):
    return strict_loads(path.read_text(encoding="utf-8"))


def file_hash(path):
    checksum = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def load_papers(path):
    rows = [strict_loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    catalog = {row["paper_id"]: row for row in rows}
    if not catalog or len(catalog) != len(rows):
        raise ValueError("The bibliography must contain distinct paper IDs")
    return catalog


def extract(archive, directory):
    with zipfile.ZipFile(archive) as zipped:
        entries = zipped.infolist()
        names = {i.filename for i in entries}
        if len(names) != len(entries) or names != {"manifest.json", *MEMBERS}:
            raise ValueError("Unexpected or missing library archive members")
        for info in entries:
            with zipped.open(info) as src, (directory / info.filename).open("xb") as dest:
                shutil.copyfileobj(src, dest)


def verify(directory):
    manifest = load_json(directory / "manifest.json")
    if manifest.get("format") != FORMAT or set(manifest.get("files", {})) != set(MEMBERS):
        raise ValueError("Unsupported or incomplete library manifest")
    for name, counts in manifest["files"].items():
        path = directory / name
        if path.is_symlink() or path.stat().st_size != counts["bytes"] or file_hash(path) != counts["sha256"]:
            raise ValueError("Library checksum mismatch: " + name)
    with closing(read_db(directory / "progress.sqlite3")) as db:
        mode, snapshot_id = declaring_mode(db)
        has_extension = table_exists(db, "ledger_extensions")
        if has_extension:
            declaration = {"schema_version": FACT_VERSION, "mode": mode, "snapshot_id": snapshot_id}
            if manifest.get("ledger_extensions") != declaration or not snapshot_id:
                raise ValueError("Manifest and SQLite ledger extension declarations differ")
            _verify_projection_receipts(db, directory, manifest, snapshot_id)
        elif manifest.get("ledger_extensions") is not None:
            raise ValueError("Missing declared ledger extension")
        else:
            read_published_conflicts(db, load_papers(directory / "papers.jsonl"), {}, None)
    return manifest


def _approved_item_proof(items, item_id, kind):
    proof = items.get(item_id)
    if (not proof or proof["kind"] != kind or not proof["reviews"]
            or any(review["decision"] != "verified" for review in proof["reviews"])):
        raise ValueError(f"Missing approved {kind} receipt: {item_id}")
    return proof


def _verify_projection_receipts(db, directory, manifest, snapshot_id):
    catalog = load_papers(directory / "papers.jsonl")
    digest = fingerprint(catalog)
    membership = db.execute("SELECT fingerprint FROM catalog_lock WHERE singleton=1").fetchone()
    expected = fingerprint([manifest["version"], manifest["files"]["pilot.rl"]["sha256"], digest])
    if not membership or membership[0] != digest or expected != snapshot_id:
        raise ValueError("Projection ledger does not identify this catalog and graph")
    jobs = {pid: (record, source, token, review) for pid, record, source, token, review in db.execute(
        "SELECT paper_id,record_data,source_data,record_token,review_data FROM job")}
    read_published_conflicts(db, catalog, {pid: strict_loads(row[1]) for pid, row in jobs.items()}, snapshot_id)
    mapped = set()
    evidence = {eid: strict_loads(row) for eid, row in db.execute("SELECT id,data FROM witness")}
    for snap, pid, revision, token, data in db.execute("SELECT * FROM projection_receipts"):
        receipt = strict_loads(data)
        if (snap != snapshot_id or pid not in catalog or receipt["fact_revision_id"] != revision
                or receipt["projected_record_token"] != token):
            raise ValueError("Projection receipt does not belong to this snapshot: " + pid)
        if receipt["status"] == "catalog_only":
            if token is not None or pid in jobs:
                raise ValueError("Catalog-only projection contains an approved job: " + pid)
            continue
        if pid not in jobs or pid in mapped or receipt["status"] != "reviewed":
            raise ValueError("Projection receipt has no matching approved job: " + pid)
        record, source, saved_token, review = jobs[pid]
        record, source, review = map(strict_loads, (record, source, review))
        if token != saved_token or source["sha256"] != receipt["source_sha256"] or source["version"] != catalog[pid]["version"]:
            raise ValueError("Projection receipt does not match the approved source: " + pid)
        archive_pin = catalog[pid].get("archive_source")
        if archive_pin and any(source[key] != archive_pin[key] for key in ("format", "url", "sha256")):
            raise ValueError("Projection source differs from the offline archive pin: " + pid)
        if receipt["kind"] == "derived_projection":
            if (source["index_sha256"] != receipt["index_sha256"] or review != _projection_review(pid, receipt)
                    or token != fingerprint([record, source["sha256"], source["index_sha256"]])):
                raise ValueError("Invalid derived projection token or review: " + pid)
            items = receipt["items"]
            for collection, kind in (("methods", "method"), ("findings", "finding")):
                for item in record[collection]:
                    _approved_item_proof(items, item["id"], kind)
            unknowns = [key for key, proof in items.items() if proof["kind"] == "unknown"]
            if len(unknowns) != len(record["unknowns"]):
                raise ValueError("Projection unknowns differ from their approved receipts: " + pid)
            for key in unknowns:
                _approved_item_proof(items, key, "unknown")
            for relation in record["relationships"]:
                key = "relation:" + fingerprint([relation[field] for field in ("kind", "subject", "object")])
                attestation = receipt["relations"].get(key, {})
                proof = _approved_item_proof(items, attestation.get("item_id"), "relation")
                if attestation["fact_revision_id"] != revision or attestation["reviews"] != proof["reviews"]:
                    raise ValueError("Projection relationship differs from its approved receipt: " + key)
            for item in record["evidence"]:
                proof = _approved_item_proof(items, item["id"], "evidence")
                witness = evidence[pid + "#evidence:" + item["id"]]
                if (proof["needle"] != item["needle"] or witness["needle"] != item["needle"]
                        or witness["sha256"] != source["sha256"]
                        or witness["review"]["reviews"] != proof["reviews"]):
                    raise ValueError("Projection evidence differs from its approved receipt: " + item["id"])
        elif receipt["kind"] != LEGACY:
            raise ValueError("Unsupported projection review kind")
        mapped.add(pid)
    if mapped != jobs.keys():
        raise ValueError("Missing projection receipts for approved jobs")


@contextmanager
def open_release(path):
    path = Path(path).resolve()
    if path.is_dir():
        yield path, verify(path)
    else:
        with TemporaryDirectory(prefix="crossroads-open-") as temp:
            directory = Path(temp)
            extract(path, directory)
            yield directory, verify(directory)


def install(archive, destination):
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".crossroads-install-") as temp:
        staging = Path(temp) / "library"
        staging.mkdir()
        extract(archive, staging)
        manifest = verify(staging)
        if destination.exists():
            if verify(destination) != manifest:
                raise ValueError("Install each library version in a separate directory")
        else:
            staging.rename(destination)
    return {"installed": str(destination), "version": manifest["version"], "counts": manifest["counts"]}


def read_db(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)


def read_jobs(workspace):
    path = workspace / "progress.sqlite3"
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return {r["paper_id"]: dict(r) for r in db.execute("SELECT * FROM job")}


def merge_catalog(base, additions):
    from catalog_import import catalog_keys, match_identity

    merged = dict(base)
    if not additions:
        return merged
    known = defaultdict(set)
    for pid, row in base.items():
        for key in catalog_keys(row):
            known[key].add(pid)
    for row in additions:
        keys = catalog_keys(row)
        match, _ = match_identity(keys, base, known)
        pid = match or row["paper_id"]
        existing = merged.get(pid, {})
        recent = row if (row.get("retrieved_at") or "") >= (existing.get("retrieved_at") or "") else existing
        older = existing if recent is row else row
        combined = {**older, **{k: v for k, v in recent.items() if v is not None}, "paper_id": pid}
        for field in ("identifiers", "openalex_ids"):
            combined[field] = sorted(set(existing.get(field, [])) | set(row.get(field, [])))
        if existing.get("provenance") or row.get("provenance"):
            observations = {canonical(item): item for item in existing.get("provenance", []) + row.get("provenance", [])}
            combined["provenance"] = sorted(observations.values(), key=lambda item: (item.get("retrieved_at", ""), canonical(item)))
        snapshots = dict(existing.get("reference_snapshots", {}))
        for wid, stamp in row.get("reference_snapshots", {}).items():
            snapshots[wid] = max(stamp, snapshots.get(wid, ""))
        combined["reference_snapshots"] = snapshots
        combined["references_retrieved_at"] = max(snapshots.values(), default=None)
        # Locally reviewed source pins take precedence over bibliographic metadata.
        if existing.get("version"):
            for field in ("version", "version_date", "version_url", "pdf_url", "branch", "calibration_wave"):
                if existing.get(field) is not None:
                    combined[field] = existing[field]
        merged[pid] = combined
        for key in keys:
            known[key].add(pid)
    return merged


def merge_citations(base, additions, catalog):
    aliases, snapshots = {}, {}
    for key, row in catalog.items():
        for value in [row.get("openalex_id"), *row.get("openalex_ids", [])]:
            if value and (match := re.fullmatch(r"(?:https://openalex.org/|openalex:)?(W\d+)", str(value))):
                aliases[match[1]] = key
        snapshots.update(row.get("reference_snapshots", {}))
    joined = defaultdict(dict)
    for edge in [*base, *additions]:
        # Two editions of one paper can independently report the same citation.
        # Refreshing one edition's complete list replaces only that edition's observations.
        for observation in edge.get("observations", [edge]):
            row = dict(observation)
            src, dst = row["citing_openalex_id"], row["cited_openalex_id"]
            if row["retrieved_at"] < snapshots.get(src, ""):
                continue
            row["citing_id"] = aliases.get(src, row["citing_id"])
            row["cited_id"] = aliases.get(dst, row["cited_id"])
            if row["citing_id"] == row["cited_id"]:
                continue
            editions = joined[row["citing_id"], row["cited_id"], row["source"]]
            previous = editions.get((src, dst))
            if previous is None or previous["retrieved_at"] <= row["retrieved_at"]:
                editions[src, dst] = row
    result = []
    for key in sorted(joined):
        observations = sorted(joined[key].values(), key=lambda r: (r["retrieved_at"], r["citing_openalex_id"],
                                                                    r["cited_openalex_id"]))
        primary = dict(observations[-1])
        if len(observations) > 1:
            primary["observations"] = observations
        result.append(primary)
    return result


def with_pins(catalog, workspace):
    path = workspace / "pins"
    if not path.is_dir():
        return catalog
    merged = dict(catalog)
    for entry in path.glob("*.json"):
        pin = load_json(entry)
        pid = pin["paper_id"]
        if pid in merged:
            merged[pid] = {**merged[pid], **pin}
    return merged


def pin_paper(catalog, workspace, paper_id, version, url, pdf_url, branch):
    if paper_id not in catalog or not version.strip():
        raise ValueError("Import this paper before pinning a source revision")
    if re.fullmatch(r"arxiv:\d{4}\.\d{4,5}", paper_id):
        if not re.fullmatch(r"v[1-9]\d*", version):
            raise ValueError("Use an explicit arXiv revision such as v2")
        arxiv = paper_id.split(":", 1)[1] + version
        url, pdf_url = "https://arxiv.org/abs/" + arxiv, "https://arxiv.org/pdf/" + arxiv
    if not all(isinstance(v, str) and v.startswith("https://") for v in (url, pdf_url)):
        raise ValueError("Supply a versioned HTTPS landing page and PDF for this paper")
    item = {"paper_id": paper_id, "version": version, "version_url": url, "pdf_url": pdf_url, "branch": branch}
    atomic_write(workspace / "pins" / (fingerprint(paper_id) + ".json"), canonical(item).encode())
    return item


def paper_details(pid, catalog, records, witnesses, citations, source_conflicts):
    if pid not in catalog:
        raise ValueError("Paper is outside the local catalog: " + pid)
    rec = records.get(pid)
    conflicts = source_conflicts.get(pid, [])
    return {"paper": catalog[pid], "review_status": "reviewed" if rec else "catalog_only",
            "source_conflict": bool(conflicts), "source_conflicts": conflicts,
            "methods": [{**m, "id": pid + "#" + m["id"]} for m in rec["methods"]] if rec else [],
            "evidence": [v for k, v in witnesses.items() if k.startswith(pid + "#evidence:")],
            "cites": [c for c in citations if c["citing_id"] == pid],
            "cited_by": [c for c in citations if c["cited_id"] == pid]}


def search_papers(catalog, records, query, limit, *, drafts=None):
    words = re.findall(r"\w+", query.casefold())
    if not words:
        raise ValueError("Supply a research topic, method, title, or identifier")
    drafts = drafts or {}
    hits = []
    for pid, row in catalog.items():
        methods = records.get(pid, {}).get("methods", [])
        draft = drafts.get(pid)
        title = row["title"].casefold()
        fields = " ".join(str(row.get(key, "")) for key in (
            "branch", "subbranch", "topics", "reason", "doi", "openalex_id", "arxiv_id", "pmcid", "identifiers"))
        haystack = " ".join((title, pid, fields, canonical(methods),
                             draft["search_text"] if draft else "")).casefold()
        if all(word in haystack for word in words):
            hit = {"paper_id": pid, "title": row["title"], "branch": row.get("branch"),
                   "review_status": "reviewed" if methods else "catalog_only",
                   "methods": [{"id": pid + "#" + m["id"], "name": m["name"]} for m in methods],
                   "title_matches": sum(word in title for word in words)}
            if draft:
                hit["draft_revision_id"] = draft["fact_revision_id"]
            hits.append(hit)
    hits.sort(key=lambda hit: (-hit["title_matches"], hit["review_status"] != "reviewed", hit["paper_id"]))
    return {"query": query, "matched": len(hits), "papers": hits[:limit]}


class Library:
    def __init__(self, directory, manifest, workspace):
        from catalog_import import read_imports
        self.directory, self.manifest = directory, manifest
        self.base_catalog = load_papers(directory / "papers.jsonl")
        with closing(read_db(directory / "progress.sqlite3")) as db:
            self.mode, snapshot_id = declaring_mode(db)
            self.projection_receipts = ({pid: strict_loads(value) for pid, value in db.execute(
                "SELECT paper_id,receipt_data FROM projection_receipts")} if table_exists(db, "projection_receipts") else {})
            if table_exists(db, "withdrawals"):
                db.row_factory = sqlite3.Row
                self.withdrawals = tuple(dict(row) for row in db.execute("SELECT * FROM withdrawals ORDER BY withdrawal_id"))
                db.row_factory = None
            else:
                self.withdrawals = ()
            self.records, self.documents, self.receipts, self.original_jobs = {}, {}, {}, {}
            for pid, record, doc, review, token, checks in db.execute(
                    "SELECT paper_id,record_data,source_data,review_data,record_token,evidence_checks FROM job"):
                self.original_jobs[pid] = (doc, record, token, checks, review)
                self.records[pid] = strict_loads(record)
                self.documents[pid] = strict_loads(doc)
                self.receipts[pid] = {"review": strict_loads(review), "record_token": token}
            self.witnesses = {k: strict_loads(v) for k, v in db.execute("SELECT id,data FROM witness")}
            self.base_citations = [strict_loads(v) for (v,) in db.execute("SELECT data FROM citation ORDER BY citing,cited")]
            self.source_conflicts = read_published_conflicts(db, self.base_catalog, self.documents, snapshot_id)
        additions, citations = read_imports(workspace) if workspace else ([], [])
        self.catalog = merge_catalog(self.base_catalog, additions)
        self.citations = merge_citations(self.base_citations, citations, self.catalog)
        self.studies = load_json(directory / "studies.json")
        self.cutoff = manifest["cutoff"]
        self.publication = {"stage": "release", "version": manifest["version"], "published_at": manifest["published_at"],
                            "graph_sha256": manifest["files"]["pilot.rl"]["sha256"], "counts": manifest["counts"],
                            "release_sha256": fingerprint(manifest),
                            "local_catalog_sha256": fingerprint([self.catalog, self.citations])}

    def baseline(self):
        return {"catalog": self.base_catalog, "records": self.records, "documents": self.documents,
                "witnesses": self.witnesses, "receipts": self.receipts, "projection_receipts": self.projection_receipts,
                "withdrawals": self.withdrawals, "mode": self.mode, "source_conflicts": self.source_conflicts}

    def coverage(self):
        return {"package_version": self.manifest["version"], "package_cutoff": self.cutoff,
                "catalog_papers": len(self.catalog), "reviewed_method_papers": len(self.records),
                "package_catalog_papers": len(self.base_catalog), "package_citations": len(self.base_citations),
                "local_citations": len(self.citations), "user_additional_papers": len(self.catalog.keys() - self.base_catalog.keys())}

    def paper(self, pid):
        report = paper_details(pid, self.catalog, self.records, self.witnesses, self.citations, self.source_conflicts)
        return {**report, "coverage": self.coverage()}

    def search(self, query, limit):
        return {**search_papers(self.catalog, self.records, query, limit), "coverage": self.coverage()}

    def discover(self, domain, constraints, limit):
        from domain import discover_domain
        return discover_domain(self, domain, constraints, limit)

    def r3_from_domain(self, relate, discovery, limit, method=None, destination=None, scope="cross-branch"):
        request = discovery["request"]
        candidates = discovery["candidates"]
        if method and method not in {c["method_id"] for c in candidates}:
            raise ValueError("Select a method returned by this R2 report")
        minimum_coverage = discovery["search"]["minimum_weighted_term_coverage"]
        keep_coverage = (not method and not destination and bool(candidates)
                         and candidates[0]["match"]["query_coverage"] >= minimum_coverage)
        attempts = []
        selection = {"domain": request["domain"], "constraints": request["constraints"],
                     "discovery_sha256": discovery["discovery_sha256"], "seed_limit": discovery["search"]["limit"],
                     "requested_seed": method, "branch_scope": scope, "attempts": attempts}
        for rank, seed in enumerate(candidates, 1):
            mid = seed["method_id"]
            if method and mid != method:
                continue
            if keep_coverage and rank > 1 and seed["match"]["query_coverage"] < minimum_coverage:
                attempts.append({"rank": rank, "method_id": mid,
                                 "reason": "Lower-ranked phrase match needs explicit seed selection for this domain."})
                continue
            if not seed.get("branch"):
                attempts.append({"rank": rank, "method_id": mid, "reason": "No reviewed primary branch"})
                continue
            result = self.r3(relate, mid, limit, destination, scope)
            routes = [route for route in result["routes"] if all(step["source_locations"] and step["destination_locations"]
                                                                 for step in route["steps"])]
            attempts.append({"rank": rank, "method_id": mid, "observed_candidates": result["search"]["observed_candidates"],
                             "routes_with_both_sources": len(routes), "search": result["search"]})
            if routes:
                return {**result, "routes": routes, "domain_selection": {
                    **selection, "method_id": mid, "rank": rank, "bottleneck": seed["bottleneck"],
                    "operation": seed["operation"], "branch": seed["branch"],
                    "evidence": {eid: discovery["evidence"][eid] for eid in seed["evidence_ids"]}}}
        return {"node_id": "X1", "stage": "R3", "status": "coverage_gap", "routes": [],
                "domain_selection": selection, "publication": self.publication, "coverage": discovery["coverage"],
                "gaps": discovery["gaps"] + ["No route with evidence from both endpoints was returned for the selected "
                                             "seeds, branch scope, destination and search limits."]}

    def r3(self, relate, method, limit, destination=None, scope=None):
        from routes import find_routes
        result = find_routes(relate, self.directory / "pilot.rl", method, limit, destination=destination, branch_scope=scope)
        if scope:
            result["search"]["branch_scope"] = scope
        for key, ref in result["evidence"].items():
            witness = self.witnesses.get(key)
            doc = result["documents"][ref["document_id"]]
            if (not witness or witness["verification"] != "verified" or witness["document_id"] != doc["id"]
                    or witness["sha256"] != doc["sha256"] or witness["version"] != doc["version"]):
                raise ValueError("Graph evidence disagrees with the published receipt: " + key)
            ref.update(witness)
        for route in result["routes"]:
            for step in route["steps"]:
                for side in ("source", "destination"):
                    step[side + "_locations"] = [result["evidence"][k]["source_url"] for k in step[side + "_evidence_ids"]]
            mids = [method, *(s["to_method_id"] for s in route["steps"])]
            ms = [result["methods"][m] for m in dict.fromkeys(mids)]
            route["applicability"] = {"status": "unverified_for_target_deployment",
                "conditions_to_check": [{"source_method_id": m["id"], "reported_condition": c} for m in ms for c in m["conditions"]],
                "reported_gaps": [{"paper_id": p, **g} for p in dict.fromkeys(m["paper_id"] for m in ms)
                                  for g in result["papers"][p]["unknowns"]]}
        return {**result, "node_id": "R3", "publication": self.publication, "target_method_id": method,
                "requested_destination": destination, "coverage": self.coverage()}

    def question(self, spec):
        path = Path(spec)
        if path.is_file():
            return load_json(path)
        for entry in self.studies.get("questions", {}).values():
            question = entry["protocol"]
            if question["question_id"] == spec:
                return question
        raise ValueError("No question file or packaged question ID matches " + str(spec))

    def r4(self, relate, question, prior):
        from applicability import compare_applicability
        if prior.get("node_id") == "X1":
            raise ValueError("R3 stopped at a documented coverage gap. There is no sourced route to assess")
        if prior["node_id"] != "R3" or prior["publication"] != self.publication or prior["target_method_id"] != question["target_method_id"]:
            raise ValueError("R3 and this release or question differ. Repeat R3")
        selection = prior.get("domain_selection")
        if selection:
            discovery = self.discover(selection["domain"], selection["constraints"], selection["seed_limit"])
            fresh = self.r3_from_domain(relate, discovery, prior["search"]["limit"], selection["requested_seed"],
                                        prior.get("requested_destination"), selection["branch_scope"])
            if selection != fresh.get("domain_selection"):
                raise ValueError("The R3 domain selection changed. Repeat the domain query")
            requirements = {d["id"] for d in question["dimensions"] if d["required"]}
            mapping = question.get("domain_constraints", {})
            if (not isinstance(mapping, dict) or set(mapping) != set(selection["constraints"])
                    or any(not isinstance(ids, list) or not ids or not set(ids) <= requirements for ids in mapping.values())):
                raise ValueError("Map each original domain constraint to its required dimension IDs in domain_constraints")
        else:
            fresh = self.r3(relate, prior["target_method_id"], prior["search"]["limit"],
                            prior.get("requested_destination"), prior["search"].get("branch_scope"))
        result = compare_applicability(fresh, question, question["candidate_method_id"], paper_evidence=self.witnesses)
        if selection:
            result["domain_selection"] = selection
        result.update(publication=self.publication, protocol_sha256=fingerprint(question))
        return {**result, "assessment_sha256": fingerprint(result)}

    def require_assessment(self, question, assessment):
        if (assessment.get("node_id") != "R4" or assessment.get("publication") != self.publication
                or any(assessment.get(k) != question[k] for k in ("question_id", "target_method_id", "candidate_method_id"))
                or assessment.get("protocol_sha256") != fingerprint(question)
                or assessment.get("assessment_sha256") != fingerprint({k:v for k,v in assessment.items() if k != "assessment_sha256"})):
            raise ValueError("The R4 assessment does not match this question or local library")


def _projection_review(pid, receipt):
    return {"paper_id": pid, "decision": "verified", "reviewer": "item_review_projection",
            "review_token": receipt["projected_record_token"], "kind": "derived_projection",
            "fact_revision_id": receipt["fact_revision_id"]}


def _write_projection_receipts(db, snapshot_id, receipts):
    db.executemany("INSERT OR IGNORE INTO projection_receipts VALUES (?,?,?,?,?)",
                   ((snapshot_id, pid, row["fact_revision_id"], row["projected_record_token"], canonical(row))
                    for pid, row in sorted(receipts.items())))


def write_ledger(path, selection, inherited, citations, publication, schema):
    """Use the same selected revisions for the job compatibility view and the Relate graph."""
    catalog, witnesses = selection.catalog, selection.witnesses
    by_paper = {}
    for eid, ref in witnesses.items():
        by_paper.setdefault(eid.split("#evidence:", 1)[0], ref)
    receipts = dict(selection.receipts)
    snapshot_id = fingerprint([publication["version"], publication["graph_sha256"], fingerprint(catalog)])
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(schema + EXTENSION_SCHEMA)
        db.execute("CREATE TABLE catalog_lock(singleton INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL)")
        db.execute("INSERT INTO catalog_lock VALUES (1,?)", (fingerprint(catalog),))
        db.execute("CREATE TABLE witness(id TEXT PRIMARY KEY,data TEXT NOT NULL)")
        db.executemany("INSERT INTO witness VALUES (?,?)", ((k, canonical(v)) for k,v in sorted(witnesses.items())))
        db.execute("CREATE TABLE citation(citing TEXT, cited TEXT, source TEXT, data TEXT NOT NULL, PRIMARY KEY(citing,cited,source))")
        db.executemany("INSERT INTO citation VALUES (?,?,?,?)",
                       ((e["citing_id"], e["cited_id"], e["source"], canonical(e)) for e in citations))
        for pid, (record, doc) in sorted(selection.approved.items()):
            receipt = receipts.get(pid, {})
            checks = [{"id": e["id"], "locator": e["locator"], "matched": True} for e in record["evidence"]]
            if pid in selection.inherited:
                source_data, record_data, token, evidence_checks, review_data = inherited.original_jobs[pid]
            elif receipt.get("kind") == "derived_projection":
                token = fingerprint([record, doc["sha256"], doc["index_sha256"]])
                if token != receipt["projected_record_token"]:
                    raise ValueError("Projected record token changed during publication: " + pid)
                review = _projection_review(pid, receipt)
                source_data, record_data, evidence_checks, review_data = map(canonical, (doc, record, checks, review))
            elif pid in selection.jobs:
                job = selection.jobs[pid]
                token, review_data = job["record_token"], job["review_data"]
                source_data, record_data = job["source_data"], job["record_data"]
                evidence_checks = canonical(checks)
            else:
                review = by_paper[pid]["review"]
                if review["decision"] != "verified":
                    raise ValueError("Missing supplement review receipt for " + pid)
                token = fingerprint([record, doc["sha256"], review])
                source_data, record_data, evidence_checks, review_data = map(canonical, (doc, record, checks, review))
            db.execute("INSERT INTO job(paper_id,source_data,record_data,record_token,evidence_checks,review_data) VALUES(?,?,?,?,?,?)",
                       (pid, source_data, record_data, token, evidence_checks, review_data))
            if pid not in receipts:
                receipts[pid] = {"kind": LEGACY, "fact_revision_id": token, "status": "reviewed",
                                 "projected_record_token": token, "source_sha256": doc["sha256"],
                                 "index_sha256": doc.get("index_sha256")}
        db.execute("INSERT INTO publication VALUES(1,?)", (canonical(publication),))
        db.execute("INSERT INTO ledger_extensions VALUES(1,?,?,?)", (FACT_VERSION, selection.mode, snapshot_id))
        _write_projection_receipts(db, snapshot_id, receipts)
        write_published_conflicts(db, snapshot_id, selection.source_conflicts)
        db.executemany("INSERT INTO withdrawals VALUES(?,?,?,?,?,?,?,?)",
                       (tuple(row[k] for k in ("withdrawal_id", "paper_id", "entity_type", "entity_id",
                                              "fact_revision_id", "reviewer", "reason", "committed_at"))
                        for row in selection.withdrawals))
    return snapshot_id, receipts


def _record_authoring_projection(db, snapshot_id, receipts, snapshot):
    """Save outcomes and queue human/semantic work without changing the active author revision."""
    author_receipts = {pid: row for pid, row in receipts.items() if pid in snapshot.facts
                       and row["fact_revision_id"] == snapshot.facts[pid].revision_id}
    _write_projection_receipts(db, snapshot_id, author_receipts)
    for pid, receipt in author_receipts.items():
        items = receipt["pending_semantic_revision_items"]
        if not items:
            continue
        revision = snapshot.facts[pid].revision_id
        pending = fingerprint([revision, "claim_narrowing_requires_review", items])
        validation = {"requires_semantic_patch": True, "based_on": revision, "item_ids": items,
                      "reason": "Required change to the wording after an optional benefit lost support"}
        db.execute("""
            INSERT OR IGNORE INTO fact_revisions(fact_revision_id,paper_id,source_version_id,status,
                                                 draft_sha256,draft_data,validation_data,submitted_at)
            SELECT ?,paper_id,source_version_id,'candidate',draft_sha256,draft_data,?,?
            FROM fact_revisions WHERE fact_revision_id=?
        """, (pending, canonical(validation), utc_now(), revision))


def build_package(pack, workspace, reviews_workspace, version, cutoff, output, relate, schema, base=None,
                  *, archive_catalog=None):
    from catalog_import import read_imports
    from local_research import build_study_index
    from release_graph import build_release_graph, select_release

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", version):
        raise ValueError("Invalid package version")
    date.fromisoformat(cutoff)
    if base and cutoff < base.cutoff:
        raise ValueError("A derived library cannot predate its base")
    if output.exists():
        raise ValueError("Output already exists. Choose a new version or an unused output path.")
    if archive_catalog is None:
        added, incoming_citations = read_imports(workspace)
        if any((row.get("retrieved_at") or "")[:10] > cutoff for row in added):
            raise ValueError("An imported observation is newer than the release cutoff")
        original = base.base_catalog if base else load_papers(pack / "papers.jsonl")
        catalog = with_pins(merge_catalog(original, added), workspace)
        notes = workspace / "supplement-notes" if base else pack / "r3-supplement"
        study_pack = pack
    else:
        if base:
            raise ValueError("Use the offline archive as a standalone authoring catalog")
        catalog, incoming_citations = archive_catalog, []
        notes = study_pack = None
    catalog_sha256 = fingerprint(archive_catalog) if archive_catalog is not None else None
    snapshot = read_authoring(reviews_workspace, catalog_sha256=catalog_sha256)
    extra_workspace = workspace if workspace.resolve() != reviews_workspace.resolve() else None
    extra_withdrawals = read_withdrawals(extra_workspace) if extra_workspace else ()
    if not (snapshot.jobs or snapshot.facts or base):
        raise ValueError("The initial release requires a reviewed authoring workspace")
    selection = select_release(
        catalog, [(snapshot, reviews_workspace)], baseline=base.baseline() if base else None,
        notes_dir=notes, supplement_sources=reviews_workspace / "supplement-sources",
        known_withdrawals=extra_withdrawals)
    catalog = selection.catalog
    citations = merge_citations(base.base_citations if base else [], incoming_citations, catalog)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".crossroads-publish-") as temp:
        staging = Path(temp)
        path = staging / "pilot.rl"
        counts = build_release_graph(relate=relate, graph_path=path, selection=selection, citations=citations)
        records = {pid: pair[0] for pid, pair in selection.approved.items()}
        studies = base.studies if base else build_study_index(study_pack, reviews_workspace, catalog, records, cutoff)
        (staging / "studies.json").write_text(canonical(studies), encoding="utf-8")
        with (staging / "papers.jsonl").open("w", encoding="utf-8") as f:
            for pid in sorted(catalog):
                f.write(canonical(catalog[pid]) + "\n")
        now = datetime.now(timezone.utc).isoformat()
        publication = {"stage": "release", "version": version, "cutoff": cutoff, "published_at": now,
                       "graph_sha256": file_hash(path), "counts": counts}
        snapshot_id, receipts = write_ledger(staging / "progress.sqlite3", selection, base, citations, publication, schema)
        manifest = {"format": FORMAT, "version": version, "cutoff": cutoff, "published_at": now,
                    "relate_cli": "1.1.0", "base_version": base.manifest["version"] if base else None, "counts": counts,
                    "files": {name: {"sha256": file_hash(staging / name), "bytes": (staging / name).stat().st_size} for name in MEMBERS}}
        manifest["ledger_extensions"] = {"schema_version": FACT_VERSION, "mode": selection.mode, "snapshot_id": snapshot_id}
        (staging / "manifest.json").write_text(canonical(manifest) + "\n", encoding="utf-8")
        verify(staging)
        archive = staging / "release.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zipped:
            for name in ("manifest.json", *MEMBERS):
                zipped.write(staging / name, name)
        with lock_authoring_ledgers((workspace, reviews_workspace)) as ledgers:
            if snapshot != read_authoring(reviews_workspace, catalog_sha256=catalog_sha256) or (
                    extra_workspace and read_withdrawals(extra_workspace) != extra_withdrawals):
                raise ValueError("Review or withdrawal state changed during publication. Repeat the build.")
            if snapshot.managed:
                author = ledgers[(reviews_workspace / "progress.sqlite3").resolve()]
                _record_authoring_projection(author, snapshot_id, receipts, snapshot)
            # Hard linking refuses to replace an existing version.
            os.link(archive, output)
    return {"output": str(output), "bytes": output.stat().st_size, "sha256": file_hash(output),
            "version": version, "cutoff": cutoff, "counts": counts,
            "ledger_extensions": manifest["ledger_extensions"]}
