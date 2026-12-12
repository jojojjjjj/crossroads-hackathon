"""Keep independent original-source conflicts separate from publishable facts."""

from collections import defaultdict
import re

from records import canonical, fingerprint, strict_loads
from route_evidence import resolve_evidence


SCHEMA = """
CREATE TABLE IF NOT EXISTS source_conflicts (
    conflict_id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    version TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    snapshot_id TEXT,
    data TEXT NOT NULL
);
"""
CATALOG_LOCK = "source_conflict_lock"
REVIEW_ROLES = {"full_audit", "patch_reverify", "judge"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _identity(record):
    return (record["paper_id"], record["version"], record["source_sha256"])


def _conflict_id(record):
    locations = sorted(
        ({key: side[key] for key in ("anchor", "page", "needle") if key in side} for side in record["statements"]),
        key=canonical,
    )
    return fingerprint([*_identity(record), record["scope"], locations])


def _source_review(db, token):
    review = db.execute("""
        SELECT i.*, s.paper_id, s.document_data
        FROM item_reviews i
        JOIN fact_revisions r USING(fact_revision_id)
        JOIN source_versions s USING(source_version_id)
        WHERE i.review_token=?
    """, (token,)).fetchone()
    if not review or review["role"] not in REVIEW_ROLES or review["decision"] == "insufficient":
        raise ValueError("A source conflict requires an independent source audit")
    receipt = strict_loads(review["receipt_data"])
    if receipt["status"] != "applied" or receipt.get("carried_from"):
        raise ValueError("Use the original applied source audit")
    action = receipt["action"]
    attempt_id = receipt.get("attempt_id")
    if attempt_id:
        from fact_attempts import verified_attempt
        attempt, proof = verified_attempt(db, attempt_id, review["role"])
        action_digest = fingerprint({key: value for key, value in action.items() if key != "attempt_id"})
        if (attempt["fact_revision_id"] != review["fact_revision_id"] or
                attempt["context_id"] != review["context_id"] or
                action_digest not in [proof["output_sha256"], *proof["output_entries"]]):
            raise ValueError("The source audit differs from its desktop attestation")
    elif review["reviewer_family"] != "human":
        raise ValueError("The source audit lacks trusted reviewer provenance")
    return review, action


def _confirmation(action, scope, statements, excerpt):
    declaration = {"status": "unresolved", "scope": scope, "statements": statements}
    if excerpt is None:
        if declaration not in action.get("source_conflicts", []):
            raise ValueError("The independent audit did not explicitly declare this unresolved source conflict")
        return "structured"
    # An explicit transcription of a sealed, pre-structured source review. Ordinary
    # review decisions never schedule this operation or supply its missing proof.
    note = action["note"]
    if (not _text(excerpt) or excerpt not in note or any(side["statement"] not in note for side in statements)
            or not re.search(r"\b(?:source|paper)(?:'s)?\b[^.!?\n]*\bremains internally (?:disputed|unresolved)\b",
                             excerpt, re.I)):
        raise ValueError("The transcribed source conflict needs both source statements and an explicit unresolved conclusion from the sealed audit")
    return "transcribed"


def record_conflict(db, request, source_dir):
    """Register an explicit source-conflict report using an already sealed review."""
    keys = {"paper_id", "version", "source_sha256", "review_token", "scope", "statements"}
    if (not isinstance(request, dict) or not keys <= request.keys() <= keys | {"confirmation"}
            or not all(_text(request[key]) for key in keys - {"statements"})
            or not _sha(request["source_sha256"]) or not _sha(request["review_token"])):
        raise ValueError("Invalid source conflict request")
    review, action = _source_review(db, request["review_token"])
    doc = strict_loads(review["document_data"])
    if (request["paper_id"], request["version"], request["source_sha256"]) != (review["paper_id"], doc["version"], doc["sha256"]):
        raise ValueError("Source conflict differs from the independently reviewed document")
    statements = request["statements"]
    if not isinstance(statements, list) or len(statements) != 2:
        raise ValueError("A source conflict needs two statements from the locked original")
    required = {"locator", "needle", "statement"}
    for side in statements:
        if (not isinstance(side, dict) or
                set(side) not in (required | {"page"}, required | {"anchor"}) or
                not all(_text(side[key]) for key in required)):
            raise ValueError("Each source conflict statement needs a location, excerpt and wording")
    same_anchor = all(statements[0].get(key) == statements[1].get(key) for key in ("page", "anchor", "needle"))
    if (same_anchor or statements[0]["locator"] == statements[1]["locator"]
            or statements[0]["statement"] == statements[1]["statement"]):
        raise ValueError("Provide two distinct original-source locations")

    excerpt = request.get("confirmation")
    proof_kind = _confirmation(action, request["scope"], statements, excerpt)
    pid = request["paper_id"]
    document = {**doc, "id": f"{pid}@{doc['version']}:{doc['format']}", "paper_id": pid}
    located = []
    cache = {}
    for index, side in enumerate(statements):
        witness = {**side, "id": f"{pid}#evidence:conflict-{index}", "document_id": document["id"]}
        result = resolve_evidence(witness, document, doc, source_dir, cache=cache)
        if result["verification"] != "verified":
            raise ValueError("Source conflict excerpt cannot be located: " + result["reason"])
        located.append({**side, "source_url": result["source_url"]})

    proof = {key: review[key] for key in ("review_token", "fact_revision_id", "item_id", "role", "reviewer",
                                          "reviewer_family", "context_id", "reviewed_at")}
    proof.update(kind=proof_kind, confirmation=excerpt, receipt_sha256=fingerprint(
        strict_loads(review["receipt_data"])))
    record = {key: request[key] for key in ("paper_id", "version", "source_sha256", "scope")}
    record.update(status="unresolved", statements=located, review=proof)
    conflict_id = _conflict_id(record)
    record["id"] = conflict_id
    db.execute("INSERT OR IGNORE INTO source_conflicts VALUES (?, ?, ?, ?, NULL, ?)",
               (conflict_id, *_identity(record), canonical(record)))
    return conflict_id


def _read_rows(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='source_conflicts'").fetchone():
        return []
    return db.execute("""
        SELECT conflict_id, paper_id, version, source_sha256, snapshot_id, data
        FROM source_conflicts ORDER BY conflict_id
    """).fetchall()


def read_conflicts(db, snapshot_id=None):
    """Read only records bound to the caller's authoring or published snapshot."""
    conflicts = defaultdict(list)
    for conflict_id, pid, version, sha, stored_snapshot, raw in _read_rows(db):
        record = strict_loads(raw)
        if (stored_snapshot != snapshot_id or _identity(record) != (pid, version, sha)
                or record.get("id") != conflict_id or _conflict_id(record) != conflict_id
                or record.get("status") != "unresolved" or not _sha(sha)):
            raise ValueError("Invalid source conflict identity")
        conflicts[pid].append(record)
    return dict(conflicts)


def _lock(document, records):
    return {"version": document["version"], "source_sha256": document["sha256"],
            "conflicts_sha256": fingerprint(records)}


def select_conflicts(catalog, documents, authors, baseline):
    """Select metadata for the edition the release actually exposes."""
    available = defaultdict(dict)
    for entries in (baseline.get("source_conflicts", {}), *(snapshot.source_conflicts for snapshot, _ in authors)):
        for pid, records in entries.items():
            available[pid].update((record["id"], record) for record in records)
    selected = {}
    baseline_catalog = baseline.get("catalog", {})
    for pid, paper in catalog.items():
        paper.pop(CATALOG_LOCK, None)
        if not available.get(pid):
            continue
        document = documents.get(pid)
        if not document:
            for snapshot, _ in reversed(authors):
                lock = snapshot.source_heads.get(pid, {})
                if lock.get("version") == paper.get("version") and lock.get("url"):
                    document = lock
                    break
        if not document:
            lock = baseline_catalog.get(pid, {}).get(CATALOG_LOCK)
            if lock:
                document = {"version": lock["version"], "sha256": lock["source_sha256"]}
        if not document or document["version"] != paper.get("version"):
            continue
        records = [record for _, record in sorted(available[pid].items())
                   if _identity(record) == (pid, document["version"], document["sha256"])]
        if records:
            paper[CATALOG_LOCK] = _lock(document, records)
            selected[pid] = records
    return selected


def read_published_conflicts(db, catalog, documents, snapshot_id):
    conflicts = read_conflicts(db, snapshot_id)
    expected = {pid: paper[CATALOG_LOCK] for pid, paper in catalog.items() if CATALOG_LOCK in paper}
    if expected.keys() != conflicts.keys() or (conflicts and not snapshot_id):
        raise ValueError("Published source conflicts do not match the catalog")
    for pid, records in conflicts.items():
        lock = expected[pid]
        document = documents.get(pid) or {"version": lock["version"], "sha256": lock["source_sha256"]}
        if (lock != _lock(document, records) or document["version"] != catalog[pid].get("version")
                or any(_identity(record) != (pid, document["version"], document["sha256"]) for record in records)):
            raise ValueError("Published source conflict differs from the selected document: " + pid)
    return conflicts


def write_published_conflicts(db, snapshot_id, conflicts):
    db.executemany("INSERT INTO source_conflicts VALUES (?, ?, ?, ?, ?, ?)",
                   ((record["id"], *_identity(record), snapshot_id, canonical(record))
                    for records in conflicts.values() for record in records))
