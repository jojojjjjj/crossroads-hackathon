"""Append-only source and fact history in the authoring SQLite database.

Write operations share the caller's BEGIN IMMEDIATE transaction with legacy job updates.
A candidate at the authoring head and the currently approved revision are independent.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from records import canonical, fingerprint, strict_loads
from route_evidence import _source_path
from source_conflicts import SCHEMA as SOURCE_CONFLICT_SCHEMA, read_conflicts
from sources import atomic_write, digest, read_view, sources_for


VERSION = "0.2"
LEGACY = "legacy"
PILOT = "facts_only_pilot"
MODES = {LEGACY, PILOT}
WITHDRAWAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS withdrawals (
    withdrawal_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('revision', 'item')),
    entity_id TEXT NOT NULL,
    fact_revision_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL,
    committed_at TEXT NOT NULL,
    UNIQUE(paper_id, entity_type, entity_id, fact_revision_id)
);
"""
EXTENSION_SCHEMA = WITHDRAWAL_SCHEMA + SOURCE_CONFLICT_SCHEMA + """
CREATE TABLE IF NOT EXISTS ledger_extensions (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    schema_version TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('legacy', 'facts_only_pilot')),
    snapshot_id TEXT
);
CREATE TABLE IF NOT EXISTS projection_receipts (
    snapshot_id TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    fact_revision_id TEXT NOT NULL,
    projected_record_token TEXT,
    receipt_data TEXT NOT NULL,
    PRIMARY KEY(snapshot_id, paper_id)
);
"""
AUTHOR_SCHEMA = EXTENSION_SCHEMA + """
CREATE TABLE IF NOT EXISTS source_versions (
    source_version_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    index_sha256 TEXT NOT NULL,
    document_data TEXT NOT NULL,
    catalog_data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fact_revisions (
    fact_revision_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    source_version_id TEXT NOT NULL REFERENCES source_versions,
    status TEXT NOT NULL CHECK(status IN ('candidate','active_approved','superseded','withdrawn')),
    draft_sha256 TEXT NOT NULL,
    draft_data TEXT NOT NULL,
    validation_data TEXT NOT NULL,
    legacy_job TEXT,
    submitted_at TEXT NOT NULL,
    approved_at TEXT,
    parent_revision_id TEXT UNIQUE REFERENCES fact_revisions
);
CREATE UNIQUE INDEX IF NOT EXISTS one_approved_revision ON fact_revisions(paper_id)
    WHERE status = 'active_approved';
CREATE TABLE IF NOT EXISTS authoring_heads (
    paper_id TEXT PRIMARY KEY,
    source_version_id TEXT REFERENCES source_versions,
    fact_revision_id TEXT REFERENCES fact_revisions,
    source_issues TEXT NOT NULL DEFAULT '[]',
    issue TEXT
);
CREATE TABLE IF NOT EXISTS fact_items (
    fact_revision_id TEXT NOT NULL REFERENCES fact_revisions,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    method_uid TEXT,
    item_data TEXT NOT NULL,
    PRIMARY KEY(fact_revision_id, item_id),
    UNIQUE(fact_revision_id, method_uid)
);
CREATE TABLE IF NOT EXISTS fact_dependencies (
    fact_revision_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    target_paper_id TEXT NOT NULL,
    target_revision_id TEXT NOT NULL,
    target_item_id TEXT NOT NULL,
    role TEXT NOT NULL,
    backing_group TEXT NOT NULL DEFAULT '',
    affects_claim INTEGER NOT NULL DEFAULT 0 CHECK(affects_claim IN (0,1)),
    FOREIGN KEY(fact_revision_id, item_id) REFERENCES fact_items,
    PRIMARY KEY(fact_revision_id, item_id, target_paper_id, target_revision_id,
                target_item_id, role, backing_group)
);
CREATE TABLE IF NOT EXISTS attempt_ledger (
    attempt_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    fact_revision_id TEXT REFERENCES fact_revisions,
    result_revision_id TEXT REFERENCES fact_revisions,
    role TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('desktop','validation')),
    input_digest TEXT NOT NULL,
    input_tokens INTEGER,
    cached_input_tokens INTEGER,
    non_cached_tokens INTEGER,
    output_tokens INTEGER,
    reasoning_output_tokens INTEGER,
    total_tokens INTEGER,
    status TEXT NOT NULL CHECK(status IN ('pending','dispatched','verified','failed','rejected','late')),
    retry_of TEXT UNIQUE REFERENCES attempt_ledger,
    context_id TEXT UNIQUE,
    request_data TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    receipt_data TEXT,
    UNIQUE(paper_id, fact_revision_id, role, input_digest, retry_of)
);
CREATE TABLE IF NOT EXISTS item_reviews (
    review_sequence INTEGER PRIMARY KEY,
    review_token TEXT UNIQUE NOT NULL,
    fact_revision_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    role TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('verified','disputed','insufficient')),
    dependency_digest TEXT NOT NULL,
    evidence_digest TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reviewer_family TEXT NOT NULL,
    context_id TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    receipt_data TEXT NOT NULL,
    FOREIGN KEY(fact_revision_id, item_id) REFERENCES fact_items,
    UNIQUE(fact_revision_id, item_id, role, context_id)
);
CREATE TABLE IF NOT EXISTS item_double_checks (
    double_check_token TEXT PRIMARY KEY NOT NULL,
    fact_revision_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    context_id TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    action_data TEXT NOT NULL,
    FOREIGN KEY(fact_revision_id, item_id) REFERENCES fact_items,
    UNIQUE(fact_revision_id, item_id, context_id)
);
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone() is not None


@contextmanager
def lock_authoring_ledgers(workspaces, *, timeout=5):
    """Serialize publication and live response commits with writers in the configured ledgers."""
    paths = sorted({(Path(workspace) / "progress.sqlite3").resolve() for workspace in workspaces})
    with ExitStack() as stack:
        ledgers = {}
        for path in paths:
            if not path.is_file():
                continue
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=timeout)))
            stack.enter_context(db)
            db.execute("BEGIN IMMEDIATE")
            ledgers[path] = db
        yield ledgers


def initialize(db):
    db.execute("PRAGMA foreign_keys=ON")
    if table_exists(db, "ledger_extensions"):
        _, snapshot_id = declaring_mode(db)
        if snapshot_id is not None:
            raise ValueError("A released compatibility ledger is immutable")
    db.executescript(AUTHOR_SCHEMA)
    db.execute("INSERT OR IGNORE INTO ledger_extensions VALUES(1, ?, ?, NULL)", (VERSION, LEGACY))


def declaring_mode(db):
    if not table_exists(db, "ledger_extensions"):
        if table_exists(db, "projection_receipts") or table_exists(db, "withdrawals"):
            raise ValueError("Ledger tables are missing their extension declaration")
        return LEGACY, None
    row = db.execute("SELECT schema_version, mode, snapshot_id FROM ledger_extensions WHERE singleton=1").fetchone()
    if (not row or row[0] != VERSION or row[1] not in MODES
            or not all(table_exists(db, table) for table in ("projection_receipts", "withdrawals"))):
        raise ValueError("Unsupported or incomplete ledger extensions")
    return row[1], row[2]


def mark_pilot(db):
    db.execute("UPDATE ledger_extensions SET mode=? WHERE singleton=1", (PILOT,))


def locked_source(root, document, *, raw=None, index=None):
    """Keep raw and core index bytes available after any subsequent source preparation."""
    root = root.resolve()
    if raw is None:
        raw = _source_path(root, document["raw"]).read_bytes()
    if index is None:
        index = _source_path(root, document["index"]).read_bytes()
    if digest(raw) != document["sha256"] or digest(index) != document["index_sha256"]:
        raise ValueError("Cannot lock a changed source or text index")
    folder = root / "locked" / fingerprint([document["sha256"], document["index_sha256"]])
    if not folder.resolve().is_relative_to(root):
        raise ValueError("Locked source directory resolves outside the workspace")
    fmt = document["format"]
    suffix = {"html": "html", "pdf": "pdf", "jats": "xml"}.get(fmt)
    if suffix is None:
        raise ValueError("Unsupported authoring source format")
    indexed = strict_loads(index)
    if indexed.get("format") != fmt:
        raise ValueError("Text index format differs from the pinned document")
    contents = {"raw": (f"source.{suffix}", raw), "index": ("index.json", index),
                "read": ("read.txt", read_view(indexed).encode())}
    result = dict(document)
    for key, (name, data) in contents.items():
        path = folder / name
        if path.is_symlink() or (path.exists() and path.read_bytes() != data):
            raise ValueError("Locked source artifact differs: " + name)
        if not path.exists():
            atomic_write(path, data)
        result[key] = str(path.relative_to(root))
    return result


def store_source(db, paper_id, document, paper):
    source_id = fingerprint([paper_id, document, paper])
    db.execute("""INSERT OR IGNORE INTO source_versions VALUES(?,?,?,?,?,?)""",
               (source_id, paper_id, document["sha256"], document["index_sha256"],
                canonical(document), canonical(paper)))
    return source_id


def head(db, paper_id):
    return db.execute("""
        SELECT h.*, s.document_data FROM authoring_heads AS h
        LEFT JOIN source_versions AS s USING(source_version_id) WHERE h.paper_id=?
    """, (paper_id,)).fetchone()


def set_source_head(db, paper_id, source_id, issues):
    db.execute("""
        INSERT INTO authoring_heads(paper_id, source_version_id, source_issues) VALUES(?,?,?)
        ON CONFLICT(paper_id) DO UPDATE SET source_version_id=excluded.source_version_id,
            fact_revision_id=CASE WHEN authoring_heads.source_version_id IS excluded.source_version_id
                                  THEN authoring_heads.fact_revision_id ELSE NULL END,
            source_issues=excluded.source_issues,
            issue=CASE WHEN authoring_heads.source_version_id IS excluded.source_version_id
                       THEN authoring_heads.issue ELSE NULL END
    """, (paper_id, source_id, canonical(issues)))


def activate_revision(db, paper_id, revision_id):
    if db.execute("SELECT 1 FROM withdrawals WHERE paper_id=? AND entity_type='revision' AND fact_revision_id=?",
                  (paper_id, revision_id)).fetchone():
        raise ValueError("A withdrawn revision cannot be reactivated")
    db.execute("""UPDATE fact_revisions SET status='superseded'
                  WHERE paper_id=? AND status='active_approved' AND fact_revision_id!=?""", (paper_id, revision_id))
    db.execute("""UPDATE fact_revisions SET status='active_approved', approved_at=?
                  WHERE fact_revision_id=? AND status='candidate'""", (utc_now(), revision_id))


def remember_legacy(db, job, paper, *, document=None):
    """Keep original paper-wide tokens for 0.1; never mint fictitious item receipts."""
    if not job or not (job["record_token"] and job["record_data"] and job["source_data"]):
        return None
    revision_id = job["record_token"]
    revision = db.execute("SELECT status,legacy_job FROM fact_revisions WHERE fact_revision_id=?",
                          (revision_id,)).fetchone()
    saved = dict(job)
    if revision and revision["status"] != "candidate":
        return revision_id
    if revision:
        saved = strict_loads(revision["legacy_job"]) | {"review_data": saved["review_data"], "issue": saved["issue"]}
    elif document is not None:
        saved["source_data"] = canonical(document)
    source = strict_loads(saved["source_data"])
    source_id = store_source(db, job["paper_id"], source, paper)
    db.execute("""
        INSERT INTO fact_revisions(fact_revision_id,paper_id,source_version_id,status,
                                   draft_sha256,draft_data,validation_data,legacy_job,submitted_at)
        VALUES(?,?,?,'candidate',?,?,'{}',?,?)
        ON CONFLICT(fact_revision_id) DO UPDATE SET legacy_job=excluded.legacy_job
    """, (revision_id, job["paper_id"], source_id, fingerprint(strict_loads(job["record_data"])),
          job["record_data"], canonical(saved), utc_now()))
    review = strict_loads(saved["review_data"]) if saved["review_data"] else {}
    if not saved["issue"] and review.get("decision") == "verified":
        activate_revision(db, job["paper_id"], revision_id)
    return revision_id


def store_candidate(db, paper_id, source_id, draft, validation, *, parent=None):
    revision_id = fingerprint([source_id, draft, parent, validation.get("writer_attempt_id")])
    existing = db.execute("SELECT status FROM fact_revisions WHERE fact_revision_id=?", (revision_id,)).fetchone()
    if not existing:
        db.execute("""
            INSERT INTO fact_revisions(fact_revision_id,paper_id,source_version_id,status,
                                       draft_sha256,draft_data,validation_data,submitted_at,parent_revision_id)
            VALUES(?,?,?,'candidate',?,?,?,?,?)
        """, (revision_id, paper_id, source_id, fingerprint(draft), canonical(draft),
              canonical(validation), utc_now(), parent))
        db.executemany("INSERT INTO fact_items VALUES(?,?,?,?,?)", (
            (revision_id, item["id"], item["kind"], item.get("method_uid"), canonical(item))
            for item in draft["items"]
        ))
        db.executemany("INSERT INTO fact_dependencies VALUES(?,?,?,?,?,?,?,?)", (
            (revision_id, edge["item_id"], edge["target"].get("paper_id", paper_id),
             edge["target"].get("revision_id", revision_id), edge["target"]["item_id"],
             edge["role"], edge.get("backing_group", ""), bool(edge.get("affects_claim")))
            for edge in validation["dependencies"]
        ))
    elif existing["status"] in ("superseded", "withdrawn"):
        raise ValueError("Historical revision cannot become the current candidate")
    db.execute("UPDATE authoring_heads SET fact_revision_id=?,issue=NULL WHERE paper_id=?", (revision_id, paper_id))
    mark_pilot(db)
    return revision_id


def record_withdrawal(db, *, paper_id, entity_type, entity_id, fact_revision_id, reviewer, reason):
    fields = (paper_id, entity_type, entity_id, fact_revision_id, reviewer, reason)
    if any(not isinstance(value, str) or not value.strip() for value in fields):
        raise ValueError("Withdrawal requires entity identity and an authorized reviewer and reason")
    if entity_type not in ("revision", "item") or (entity_type == "revision" and entity_id != paper_id):
        raise ValueError("Invalid withdrawal target")
    key = fingerprint(fields[:4])
    db.execute("INSERT OR IGNORE INTO withdrawals VALUES(?,?,?,?,?,?,?,?)", (key, *fields, utc_now()))
    if entity_type == "revision":
        db.execute("""UPDATE fact_revisions SET status='withdrawn'
                      WHERE fact_revision_id=? AND paper_id=?""", (fact_revision_id, paper_id))
    mark_pilot(db)
    return key


@dataclass(frozen=True)
class FactRevision:
    revision_id: str
    paper_id: str
    source: dict
    paper: dict
    approved_at: str | None
    items: dict
    dependencies: dict
    reviews: dict
    validation: dict


def matches_workspace_pin(workspace, revision):
    pins = workspace / "pins"
    if not pins.is_dir():
        return True
    try:
        pin = strict_loads((pins / (fingerprint(revision.paper_id) + ".json")).read_bytes())
    except FileNotFoundError:
        return True
    return (pin["paper_id"] == revision.paper_id and pin["version"] == revision.source["version"]
            and revision.source["url"] in sources_for(revision.paper | pin))


def read_revision(db, revision_id):
    row = db.execute("""SELECT r.*, s.document_data, s.catalog_data FROM fact_revisions r
                        JOIN source_versions s USING(source_version_id) WHERE fact_revision_id=?""",
                     (revision_id,)).fetchone()
    if not row or row["legacy_job"] is not None:
        raise ValueError("Unknown item-level fact revision: " + revision_id)
    items = {v["item_id"]: strict_loads(v["item_data"]) for v in db.execute(
        "SELECT * FROM fact_items WHERE fact_revision_id=? ORDER BY item_id", (revision_id,))}
    deps = defaultdict(list)
    for dep in db.execute("""SELECT * FROM fact_dependencies WHERE fact_revision_id=?
                             ORDER BY item_id, role, backing_group, target_paper_id,target_revision_id,target_item_id""",
                          (revision_id,)):
        deps[dep["item_id"]].append(dict(dep))
    reviews = defaultdict(dict)
    for review in db.execute("""SELECT * FROM item_reviews WHERE fact_revision_id=?
                                ORDER BY review_sequence""", (revision_id,)):
        if strict_loads(review["receipt_data"])["status"] == "applied":
            reviews[review["item_id"]][review["role"]] = dict(review)
    return FactRevision(revision_id, row["paper_id"], strict_loads(row["document_data"]),
                        strict_loads(row["catalog_data"]), row["approved_at"], items,
                        dict(deps), dict(reviews), strict_loads(row["validation_data"]))


@dataclass(frozen=True)
class AuthoringSnapshot:
    jobs: dict = field(default_factory=dict)
    legacy_catalog: dict = field(default_factory=dict)
    legacy_approval: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)
    withdrawals: tuple = ()
    mode: str = LEGACY
    managed: bool = False
    source_conflicts: dict = field(default_factory=dict)
    source_heads: dict = field(default_factory=dict)


def read_authoring(workspace, *, catalog_sha256=None):
    """Read the complete authoring selection at a single committed SQLite read point."""
    path = workspace / "progress.sqlite3"
    if not path.is_file():
        if catalog_sha256 is not None:
            raise ValueError("Prepare the offline archive in this authoring workspace before publishing")
        return AuthoringSnapshot()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if catalog_sha256 is not None:
            locked = (db.execute("SELECT fingerprint FROM catalog_lock WHERE singleton=1").fetchone()
                      if table_exists(db, "catalog_lock") else None)
            if not locked or locked["fingerprint"] != catalog_sha256:
                raise ValueError("Authoring workspace was prepared from a different offline catalog")
        jobs = {row["paper_id"]: dict(row) for row in db.execute("SELECT * FROM job")}
        mode, snapshot_id = declaring_mode(db)
        if snapshot_id is not None:
            raise ValueError("Select an authoring workspace outside the released library")
        if not table_exists(db, "fact_revisions"):
            if mode != LEGACY:
                raise ValueError("Missing authoring fact revisions")
            return AuthoringSnapshot(jobs=jobs)
        legacy_catalog, legacy_approval, facts = {}, {}, {}
        for row in db.execute("""
            SELECT r.*,s.catalog_data FROM fact_revisions r JOIN source_versions s USING(source_version_id)
            WHERE r.status='active_approved' ORDER BY r.paper_id
        """):
            pid = row["paper_id"]
            if row["legacy_job"] is not None:
                jobs[pid] = strict_loads(row["legacy_job"])
                legacy_catalog[pid] = strict_loads(row["catalog_data"])
                legacy_approval[pid] = row["approved_at"]
            else:
                jobs.pop(pid, None)
                facts[pid] = read_revision(db, row["fact_revision_id"])
        withdrawals = tuple(dict(row) for row in db.execute("SELECT * FROM withdrawals ORDER BY withdrawal_id"))
        conflicts = read_conflicts(db)
        source_heads = {pid: strict_loads(data) for pid, data in db.execute("""
            SELECT h.paper_id, s.document_data
            FROM authoring_heads h JOIN source_versions s USING(source_version_id)
        """)}
        return AuthoringSnapshot(jobs, legacy_catalog, legacy_approval, facts, withdrawals, mode, managed=True,
                                 source_conflicts=conflicts, source_heads=source_heads)


def read_withdrawals(workspace, *, db=None):
    if db is None:
        path = workspace / "progress.sqlite3"
        if not path.is_file():
            return ()
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
            return read_withdrawals(workspace, db=reader)
    if not table_exists(db, "withdrawals"):
        return ()
    declaring_mode(db)
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return tuple(dict(row) for row in cursor.execute("SELECT * FROM withdrawals ORDER BY withdrawal_id"))
