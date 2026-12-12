"""Record a declared source check for an item at the current authoring head."""

from collections import defaultdict

from fact_ledger import matches_workspace_pin, read_revision, table_exists, utc_now
from fact_review import WithdrawalPolicy, review_inputs
from fact_validation import label, normalized, require, required_review_edge, source_location
from pdf_visual import verify_page_image
from records import canonical, fingerprint, strict_loads
from route_evidence import _verified_index
from sources import locate


FIELDS = {"revision_id", "item_id", "draft_sha256", "dependency_digest", "evidence_digest",
          "reviewer", "context_id", "decision", "note"}
DECISIONS = {"supported", "disputed", "insufficient"}


def _current_row(db, revision_id):
    row = db.execute("""
        SELECT r.draft_sha256, r.validation_data, h.paper_id, h.source_issues, s.catalog_data
        FROM fact_revisions r JOIN authoring_heads h USING(paper_id)
        JOIN source_versions s ON s.source_version_id=r.source_version_id AND s.paper_id=r.paper_id
        WHERE r.fact_revision_id=? AND h.fact_revision_id=r.fact_revision_id
          AND h.source_version_id=r.source_version_id AND h.issue IS NULL AND r.legacy_job IS NULL
          AND r.status IN ('candidate', 'active_approved')
    """, (revision_id,)).fetchone()
    if row is None:
        return None
    if strict_loads(row["source_issues"]) and "archive_source" in strict_loads(row["catalog_data"]):
        return None
    validation = strict_loads(row["validation_data"])
    if validation.get("requires_semantic_patch") or not db.execute("""
        SELECT 1 FROM attempt_ledger WHERE attempt_id=? AND result_revision_id=? AND paper_id=?
          AND kind='validation' AND role='s2' AND status='verified'
    """, (validation.get("validation_attempt_id"), revision_id, row["paper_id"])).fetchone():
        return None
    return row


def _required_scope(db, revision, item_id):
    """Resolve transitive required premises by their exact ledger identities."""
    revisions = {(revision.paper_id, revision.revision_id): revision}
    pending = [(revision.paper_id, revision.revision_id, item_id)]
    scope = {}
    while pending:
        key = pending.pop()
        if key in scope:
            continue
        paper_id, revision_id, current = key
        owner = paper_id, revision_id
        if owner not in revisions:
            available = db.execute("""
                SELECT 1 FROM fact_revisions WHERE paper_id=? AND fact_revision_id=? AND legacy_job IS NULL
            """, owner).fetchone()
            revisions[owner] = read_revision(db, revision_id) if available else None
        bound = revisions[owner]
        scope[key] = bound if bound and current in bound.items else None
        if scope[key] is not None:
            pending.extend((dep["target_paper_id"], dep["target_revision_id"], dep["target_item_id"])
                           for dep in bound.dependencies.get(current, ()) if required_review_edge(dep))
    return scope


def _withdrawal_policy(db, known=()):
    return WithdrawalPolicy((*db.execute("SELECT * FROM withdrawals"), *known))


def _withdrawn(scope, withdrawals, checked_at):
    return any(withdrawals.item_withdrawn(paper, item)
               or withdrawals.revision_withdrawn(paper, revision)
               or withdrawals.review_blocked(paper, checked_at, revision)
               for paper, revision, item in scope)


def _verify_sources(scope, sources_dir, *, supported):
    index_cache, image_cache = {}, {}
    has_evidence = False
    for (_, revision_id, item_id), revision in scope.items():
        if revision is None:
            require(not supported, "A required fact or its locked original is unavailable")
            continue
        try:
            document = revision.source
            index = _verified_index(sources_dir, document, index_cache)
            item = revision.items[item_id]
            if item["kind"] == "evidence":
                has_evidence = True
                location = source_location(item)
                if "pdf_visual" in item:
                    page = location["page"]
                    cache_key = revision_id, page
                    if cache_key not in image_cache:
                        image_cache[cache_key] = verify_page_image(sources_dir, document, page)
                    image = image_cache[cache_key]
                    left, top, right, bottom = location["bbox"]
                    require(image["sha256"] == location["image_sha256"] and page <= len(index["pages"])
                            and 0 <= left < right <= image["width"] and 0 <= top < bottom <= image["height"],
                            "Locked PDF page image differs from the bound evidence")
                else:
                    passage = locate(index, location)
                    require(isinstance(passage, str) and normalized(item["original_excerpt"]) in normalized(passage),
                            "Evidence is missing at its locked original location")
        except OSError as error:
            raise ValueError("Could not open the locked double-check source") from error
    require(not supported or has_evidence, "A supported double-check requires evidence in a locked original")


def _same_writer(scope, context_id):
    for (_, _, item_id), revision in scope.items():
        if revision is None:
            continue
        validation = revision.validation
        writers = [validation.get("draft_writer")]
        if item_id in validation.get("patch_changed_items", ()):
            writers.append(validation.get("patch_writer"))
        if any(writer and writer.get("context_id") == context_id for writer in writers):
            return True
    return False


def _binding(revision, item_id, current):
    # Use the same digests as fact-inspect, including the scope rules for older revisions.
    return {"draft_sha256": current["draft_sha256"], **review_inputs(revision, item_id)}


def record_double_check(db, action, *, sources_dir, known_withdrawals=()):
    """Validate and seal a receipt inside the caller's authoring transaction."""
    require(isinstance(action, dict) and action.keys() == FIELDS and all(label(value) for value in action.values()),
            "Invalid item double-check receipt")
    revision_id, item_id, context_id = (action[key] for key in ("revision_id", "item_id", "context_id"))
    require(action["decision"] in DECISIONS and context_id == context_id.strip(), "Invalid double-check decision or context")
    current = _current_row(db, revision_id)
    require(current, "Double-check requires the current validated fact revision")
    revision = read_revision(db, revision_id)
    require(matches_workspace_pin(sources_dir.parent, revision), "Double-check requires the current pinned original")
    require(item_id in revision.items, "Unknown item in double-check")
    require(all(action[key] == value for key, value in _binding(revision, item_id, current).items()),
            "Double-check does not match the current draft, evidence or dependencies")

    scope = _required_scope(db, revision, item_id)
    checked_at = utc_now()
    withdrawals = _withdrawal_policy(db, known_withdrawals)
    require(not _withdrawn(scope, withdrawals, checked_at), "Double-check includes withdrawn facts")
    require(not _same_writer(scope, context_id), "Double-check requires a separate reviewer context from the writer")
    supported = action["decision"] == "supported"
    if supported:
        comparisons = (comparison for (_, _, item), bound in scope.items() if bound is not None
                       for comparison in bound.validation.get("comparisons", {}).get(item, ()))
        require(all(comparison["status"] != "disputed" for comparison in comparisons),
                "A disputed original comparison cannot receive a supported double-check")
    _verify_sources(scope, sources_dir, supported=supported)

    previous = db.execute("""
        SELECT double_check_token, checked_at, action_data FROM item_double_checks
        WHERE fact_revision_id=? AND item_id=? AND context_id=?
    """, (revision_id, item_id, context_id)).fetchone()
    if previous:
        require(strict_loads(previous["action_data"]) == action, "Context already recorded a different item double-check")
        require(not _withdrawn(scope, withdrawals, previous["checked_at"]), "Double-check predates a withdrawal")
        return {"double_check_token": previous["double_check_token"], "status": "recorded"}

    token = fingerprint(["item_double_check", action])
    db.execute("""
        INSERT INTO item_double_checks(double_check_token, fact_revision_id, item_id, context_id, checked_at, action_data)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (token, revision_id, item_id, context_id, checked_at, canonical(action)))
    return {"double_check_token": token, "status": "recorded"}


def double_check_states(db, revision, *, withdrawals=None):
    """Return receipt states for the current head; the caller checks source availability for display."""
    if not table_exists(db, "item_double_checks"):
        return {}
    receipts = db.execute("""
        SELECT item_id, double_check_token, checked_at, action_data FROM item_double_checks
        WHERE fact_revision_id=? ORDER BY checked_at, double_check_token
    """, (revision.revision_id,)).fetchall()
    if not receipts:
        return {}
    current = _current_row(db, revision.revision_id)
    if current is None:
        return {}
    if withdrawals is None:
        withdrawals = _withdrawal_policy(db)
    receipts_by_item = defaultdict(list)
    for receipt in receipts:
        receipts_by_item[receipt["item_id"]].append(receipt)

    states = {}
    for item_id, receipts in receipts_by_item.items():
        binding = _binding(revision, item_id, current)
        scope = _required_scope(db, revision, item_id)
        active = []
        for receipt in receipts:
            checked_at = receipt["checked_at"]
            action = strict_loads(receipt["action_data"])
            if (all(action[key] == value for key, value in binding.items())
                    and not _withdrawn(scope, withdrawals, checked_at)):
                active.append({**action, "double_check_token": receipt["double_check_token"], "checked_at": checked_at})
        if active:
            status = "pending_review" if any(receipt["decision"] != "supported" for receipt in active) else "double_checked"
            states[item_id] = {"status": status, "receipts": active}
    return states
