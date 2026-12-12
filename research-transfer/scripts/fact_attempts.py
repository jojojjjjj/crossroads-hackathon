"""Persist requested work, actual attempts and non-overlapping usage reports."""

from fact_ledger import utc_now
from records import canonical, fingerprint, strict_loads


TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "non_cached_tokens", "output_tokens",
                "reasoning_output_tokens", "total_tokens")
FAILURES = {"failed", "rejected", "late"}
FINISHED = FAILURES | {"verified"}
ROLES = {"s2", "s1", "s1_base", "s1_evidence", "s1_table", "full_audit", "blind_numeric",
         "judge", "patch", "patch_reverify", "independent_score"}


def get_attempt(db, attempt_id):
    row = db.execute("SELECT * FROM attempt_ledger WHERE attempt_id=?", (attempt_id,)).fetchone()
    if not row:
        raise ValueError("Unknown attempt: " + attempt_id)
    return row


def request_attempt(db, *, paper_id, revision_id, role, kind, inputs, retry_of=None):
    if role not in ROLES or (role == "s2") != (kind == "validation"):
        raise ValueError("Unknown role or attempt kind")
    input_digest = fingerprint(inputs)
    identity = (paper_id, revision_id, role, kind, input_digest)
    attempt_id = fingerprint([*identity, retry_of])
    if retry_of:
        previous = get_attempt(db, retry_of)
        same_input = tuple(previous[k] for k in ("paper_id", "fact_revision_id", "role", "kind", "input_digest"))
        retryable = FINISHED if kind == "validation" else FAILURES
        if previous["status"] not in retryable or same_input != identity:
            raise ValueError("Retry requires a reconciled failure and the same input")
    db.execute("""
        INSERT INTO attempt_ledger(attempt_id,paper_id,fact_revision_id,role,kind,input_digest,status,retry_of,request_data,requested_at)
        VALUES(?,?,?,?,?,?,'pending',?,?,?) ON CONFLICT(attempt_id) DO NOTHING
    """, (attempt_id, *identity, retry_of, canonical(inputs), utc_now()))
    return attempt_id


def token_counts(usage):
    if usage is None:
        return dict.fromkeys(TOKEN_FIELDS)
    fields = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in fields):
        raise ValueError("Incomplete token accounting")
    counts = {key: usage[key] for key in fields}
    counts["non_cached_tokens"] = counts["input_tokens"] - counts["cached_input_tokens"]
    if (counts["non_cached_tokens"] < 0 or counts["reasoning_output_tokens"] > counts["output_tokens"]
            or counts["input_tokens"] + counts["output_tokens"] != counts["total_tokens"]):
        raise ValueError("Inconsistent token arithmetic")
    return counts


def finish_attempt(db, attempt_id, status, receipt, usage=None):
    row = get_attempt(db, attempt_id)
    required = "pending" if row["kind"] == "validation" else "dispatched"
    if status not in FINISHED:
        raise ValueError("Invalid terminal attempt status")
    counts = token_counts(usage)
    encoded = canonical(receipt)
    if row["status"] in FINISHED:
        if (row["status"] != status or row["receipt_data"] != encoded
                or any(row[key] != counts[key] for key in TOKEN_FIELDS)):
            raise ValueError("Attempt receipt already sealed")
        return
    if row["status"] != required:
        raise ValueError("Attempt has not been dispatched")
    db.execute("""
        UPDATE attempt_ledger SET status=?,receipt_data=?,input_tokens=?,cached_input_tokens=?,
        non_cached_tokens=?,output_tokens=?,reasoning_output_tokens=?,total_tokens=? WHERE attempt_id=?
    """, (status, encoded, *(counts[key] for key in TOKEN_FIELDS), attempt_id))


def record_validation(db, paper_id, inputs, outcome, *, error=None):
    attempt_id = request_attempt(db, paper_id=paper_id, revision_id=None, role="s2",
                                 kind="validation", inputs=inputs)
    while get_attempt(db, attempt_id)["status"] in FINISHED:
        attempt_id = request_attempt(db, paper_id=paper_id, revision_id=None, role="s2",
                                     kind="validation", inputs=inputs, retry_of=attempt_id)
    finish_attempt(db, attempt_id, "failed" if error else "verified",
                   {"error": error} if error else {"validation_sha256": fingerprint(outcome)},
                   dict.fromkeys(TOKEN_FIELDS, 0))
    return attempt_id


def usage_report(db, paper_id=None):
    query = "SELECT * FROM attempt_ledger ORDER BY attempt_id"
    rows = [row for row in db.execute(query) if paper_id is None or row["paper_id"] == paper_id]
    categories = ("production", "independent_scoring", "failure_retry")
    groups = {key: {"attempts": 0, "desktop_chats": 0, "unmetered": 0, **dict.fromkeys(TOKEN_FIELDS, 0)}
              for key in categories}
    production = {}
    for row in rows:
        scoring = row["role"] == "independent_score"
        bucket = ("failure_retry" if row["status"] in FAILURES or row["retry_of"] else
                  "independent_scoring" if scoring else "production")
        report = groups[bucket]
        report["attempts"] += 1
        chat = row["kind"] == "desktop" and row["context_id"] is not None
        report["desktop_chats"] += chat
        report["unmetered"] += row["total_tokens"] is None
        for key in TOKEN_FIELDS:
            report[key] += row[key] or 0
        if not scoring:
            tally = production.setdefault(row["paper_id"], {"desktop_chats": 0, "total_tokens": 0})
            tally["desktop_chats"] += chat
            tally["total_tokens"] += row["total_tokens"] or 0
    warnings = {pid: tally for pid, tally in production.items()
                if tally["desktop_chats"] > 5 or tally["total_tokens"] > 1_500_000}
    return {"groups": groups, "soft_budget_exceeded": warnings}


def verified_attempt(db, attempt_id, role, *, allow_late=False):
    attempt = get_attempt(db, attempt_id)
    statuses = {"verified", "late"} if allow_late else {"verified"}
    if attempt["role"] != role or attempt["kind"] != "desktop" or attempt["status"] not in statuses:
        raise ValueError("The action requires an attested desktop attempt for " + role)
    return attempt, strict_loads(attempt["receipt_data"])
