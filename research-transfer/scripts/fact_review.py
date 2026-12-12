"""Bind S3 and S4 receipts to one S2 revision and enforce item-level approval."""

from collections import defaultdict
from datetime import datetime

from fact_attempts import record_validation, verified_attempt
from fact_ledger import activate_revision, head, read_revision, store_candidate, utc_now
from fact_validation import COVERAGE_SECTIONS, label, require, required_review_edge, validate_facts
from records import canonical, fingerprint, strict_loads


REVIEW_ROLES = {"full_audit", "blind_numeric", "patch_reverify", "judge"}
DECISIONS = {"verified", "disputed", "insufficient"}
S2_CONTRACT = 2


def _review_time(value):
    if not isinstance(value, str):
        return None
    try:
        time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return time if time.tzinfo is not None else None


class WithdrawalPolicy:
    """Apply durable item tombstones and require fresh receipts after a whole-revision withdrawal."""

    def __init__(self, rows):
        self.items = defaultdict(set)
        self.revisions = defaultdict(set)
        self.revision_cutoffs = {}
        for row in rows:
            paper_id = row["paper_id"]
            if row["entity_type"] == "item":
                self.items[paper_id].add(row["entity_id"])
            else:
                self.revisions[paper_id].add(row["fact_revision_id"])
                committed = _review_time(row["committed_at"])
                require(committed is not None, "Invalid withdrawal commit time")
                self.revision_cutoffs[paper_id] = max(committed, self.revision_cutoffs.get(paper_id, committed))

    def item_withdrawn(self, paper_id, item_id):
        return item_id in self.items.get(paper_id, ())

    def revision_withdrawn(self, paper_id, revision_id):
        return revision_id in self.revisions.get(paper_id, ())

    def review_blocked(self, paper_id, reviewed_at, origin_revision):
        cutoff = self.revision_cutoffs.get(paper_id)
        if cutoff is None:
            return False
        reviewed = _review_time(reviewed_at)
        return (reviewed is None or reviewed <= cutoff or not origin_revision
                or self.revision_withdrawn(paper_id, origin_revision))

    def legacy_blocked(self, paper_id, revision_id, approved_at):
        # Paper-wide receipts have no verified item scope to apply an item withdrawal.
        return bool(self.items.get(paper_id)) or self.review_blocked(paper_id, approved_at, revision_id)


def _authoring_withdrawals(db, paper_id, known):
    rows = db.execute("SELECT * FROM withdrawals WHERE paper_id=?", (paper_id,)).fetchall()
    return WithdrawalPolicy((*rows, *(row for row in known if row["paper_id"] == paper_id)))


def review_origin(receipt, bound_revision):
    if "carried_from" in receipt:
        return receipt.get("action", {}).get("revision_id")
    return bound_revision


def review_inputs(revision, item_id, *, required_only=None):
    """Hash the item and its required support, preserving older sealed scope digests."""
    if required_only is None:
        required_only = revision.validation.get("required_review_scope", False)
    pending = [item_id]
    seen, items, edges, evidence = set(), {}, [], {}
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        item = revision.items[current]
        items[current] = item
        if item["kind"] == "evidence":
            evidence[current] = item
        for dep in revision.dependencies.get(current, ()):
            if required_only and not required_review_edge(dep):
                continue
            binding = {key: dep[key] for key in ("target_paper_id", "target_item_id", "role", "backing_group",
                                                 "affects_claim")}
            if dep["target_revision_id"] == revision.revision_id:
                pending.append(dep["target_item_id"])
            else:
                binding["target_revision_id"] = dep["target_revision_id"]
            edges.append([current, binding])
    lock = {key: revision.source[key] for key in ("url", "version", "sha256", "index_sha256")}
    return {"dependency_digest": fingerprint([items, sorted(edges, key=canonical)]),
            "evidence_digest": fingerprint([lock, evidence, [row for row in edges if "target_revision_id" in row[1]]])}


def slot_premises(validation, item_id):
    return {slot: row["premise_sha256"] for slot, row in validation["slots"].items() if row["item_id"] == item_id}


def effective_reviews(revision, item_id):
    expected = review_inputs(revision, item_id)
    return {role: review for role, review in revision.reviews.get(item_id, {}).items()
            if all(review[key] == value for key, value in expected.items())}


def visual_review_pending(revision, item_id):
    return "pdf_visual" in revision.items[item_id] or item_id in revision.validation.get("visual_evidence_by_item", {})


def approved_item(revision, item_id, withdrawals=None):
    """Return the effective approvals, or an empty map when an item is pending or disputed."""
    if visual_review_pending(revision, item_id):
        return {}
    if withdrawals and (withdrawals.item_withdrawn(revision.paper_id, item_id)
                        or withdrawals.revision_withdrawn(revision.paper_id, revision.revision_id)):
        return {}
    reviews = effective_reviews(revision, item_id)
    if withdrawals and revision.paper_id in withdrawals.revision_cutoffs:
        reviews = {role: review for role, review in reviews.items() if not withdrawals.review_blocked(
            revision.paper_id, review["reviewed_at"], review_origin(strict_loads(review["receipt_data"]),
                                                                    revision.revision_id))}
    if any(row["decision"] != "verified" for row in reviews.values()):
        return {}
    changed = item_id in revision.validation.get("patch_changed_items", [])
    base_role = "patch_reverify" if changed else "full_audit"
    required = [base_role]
    item = revision.items[item_id]
    if item.get("blind_required") or item_id in revision.validation.get("stale_slot_invalidated_items", []):
        required.append("blind_numeric")
    if not all(role in reviews for role in required):
        return {}
    return {role: reviews[role] for role in required}


def record_review(db, action, *, known_withdrawals=()):
    fields = ("revision_id", "item_id", "role", "decision", "note")
    require(all(label(action.get(key)) for key in fields), "Incomplete item review receipt")
    revision_id, item_id, role, decision, note = (action[key] for key in fields)
    require(role in REVIEW_ROLES and decision in DECISIONS, "Invalid item review role or decision")
    revision = read_revision(db, revision_id)
    require(item_id in revision.items, "Unknown item in review")
    expected = review_inputs(revision, item_id)
    row = db.execute("SELECT * FROM fact_revisions WHERE fact_revision_id=?", (revision_id,)).fetchone()
    require(action.get("draft_sha256") == row["draft_sha256"] and
            all(action.get(key) == value for key, value in expected.items()), "Review does not match the S2 revision")
    require(decision != "verified" or not visual_review_pending(revision, item_id),
            "Approval requires independent review of the locked PDF page image")
    coverage = action.get("coverage", {})
    require(isinstance(coverage, dict) and set(coverage) <= set(COVERAGE_SECTIONS),
            "Invalid S3 source reconciliation sections")
    if role == "blind_numeric":
        premises = slot_premises(revision.validation, item_id)
        require(premises and action.get("slot_premises") == premises, "Blind receipt does not match the current premises")

    attempt_id = action.get("attempt_id")
    if attempt_id:
        attempt, attestation = verified_attempt(db, attempt_id, role, allow_late=True)
        request = strict_loads(attempt["request_data"])
        require(attempt["fact_revision_id"] == revision_id and attempt["paper_id"] == revision.paper_id and
                request["scope"].get(item_id) == expected, "Desktop review is outside its assigned scope")
        reviewed_output = fingerprint({k: v for k, v in action.items() if k != "attempt_id"})
        require(reviewed_output == attestation["output_sha256"] or reviewed_output in attestation["output_entries"],
                "Review differs from the attested result")
        reviewer, family, context = attestation["model"], attestation["model_family"], attempt["context_id"]
        writer = revision.validation.get("patch_writer" if item_id in revision.validation.get("patch_changed_items", [])
                                         else "draft_writer")
        require(writer and family != writer["model_family"] and context != writer["context_id"],
                "Desktop review requires a verified, heterogeneous writer and separate context")
        reviewed_at = attestation["ended_at"]
    else:
        require(action.get("reviewer_family") == "human" and label(action.get("reviewer"))
                and label(action.get("context_id")), "Review requires trusted desktop or explicit human verification")
        reviewer, family, context = (action[k] for k in ("reviewer", "reviewer_family", "context_id"))
        reviewed_at = utc_now()
    if role == "judge" and attempt_id:
        families = {review["reviewer_family"] for review in revision.reviews.get(item_id, {}).values()}
        require(family not in families, "Judge must be independent of the reviewed judgments")

    previous = db.execute("""
        SELECT review_token,receipt_data FROM item_reviews
        WHERE fact_revision_id=? AND item_id=? AND role=? AND context_id=?
    """, (revision_id, item_id, role, context)).fetchone()
    if previous:
        receipt = strict_loads(previous["receipt_data"])
        require(receipt["action"] == action, "Context already sealed a different review for this item")
        return {"review_token": previous["review_token"], "status": receipt["status"]}
    if not attempt_id:
        reused = db.execute("SELECT 1 FROM item_reviews WHERE context_id=? AND (fact_revision_id!=? OR role!=?)",
                            (context, revision_id, role)).fetchone()
        require(not reused, "An independent review context cannot be reused across roles or revisions")

    checkpoint = head(db, revision.paper_id)
    withdrawals = _authoring_withdrawals(db, revision.paper_id, known_withdrawals)
    current = (checkpoint and checkpoint["fact_revision_id"] == revision_id
               and row["status"] in ("candidate", "active_approved")
               and (not attempt_id or attempt["status"] != "late")
               and not withdrawals.item_withdrawn(revision.paper_id, item_id)
               and not withdrawals.review_blocked(revision.paper_id, reviewed_at, revision_id))
    # The same turn can seal several items in its own scope. A late turn stays in history.
    status = "applied" if current else "late"
    receipt = {"action": action, "status": status, "attempt_id": attempt_id}
    token = fingerprint([revision_id, item_id, role, decision, expected, reviewer, family, context,
                         reviewed_at, note, receipt])
    db.execute("""
        INSERT INTO item_reviews(review_token,fact_revision_id,item_id,role,decision,dependency_digest,
                                 evidence_digest,reviewer,reviewer_family,context_id,reviewed_at,receipt_data)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
    """, (token, revision_id, item_id, role, decision, expected["dependency_digest"], expected["evidence_digest"],
          reviewer, family, context, reviewed_at, canonical(receipt)))
    return {"review_token": token, "status": status}


def prepare_patch(db, parent_id, paper_id, draft, validation, requested_items, writer_attempt):
    parent = read_revision(db, parent_id)
    head_row = head(db, paper_id)
    parent_row = db.execute("SELECT * FROM fact_revisions WHERE fact_revision_id=?", (parent_id,)).fetchone()
    require(parent.paper_id == paper_id and head_row["source_version_id"] == parent_row["source_version_id"]
            and parent_row["parent_revision_id"] is None, "S4 patch must start from the original locked S2 draft")
    proposed = {item["id"]: item for item in draft["items"]}
    prior_deps = parent.validation["dependencies"]
    all_items = parent.items.keys() | proposed.keys()
    changed = {key for key in all_items if parent.items.get(key) != proposed.get(key)
               or [d for d in prior_deps if d["item_id"] == key]
               != [d for d in validation["dependencies"] if d["item_id"] == key]}
    require(changed and changed <= set(requested_items), "S4 patch exceeds its authorized item scope")
    for key in changed & parent.items.keys():
        prior = parent.reviews.get(key, {})
        require("full_audit" in prior and (not parent.items[key].get("blind_required") or "blind_numeric" in prior),
                "S4 must reconcile the original S3 lanes first: " + key)
    prior_slots, new_slots = parent.validation["slots"], validation["slots"]
    invalidated = {slot: {"status": "stale_slot_invalidated", "old": prior_slots.get(slot), "new": new_slots.get(slot)}
                   for slot in sorted(prior_slots.keys() | new_slots.keys())
                   if prior_slots.get(slot) != new_slots.get(slot)}
    next_deps = validation["dependencies"]
    prior_required, next_required = (
        {key: [dep for dep in edges if dep["item_id"] == key and required_review_edge(dep)] for key in changed}
        for edges in (prior_deps, next_deps)
    )
    impacted = {key for key in changed if parent.items.get(key) != proposed.get(key)
                or prior_required[key] != next_required[key]}
    impacted.update(entry["new"]["item_id"] for entry in invalidated.values() if entry["new"])
    while True:
        before = set(impacted)
        impacted.update(dep["item_id"] for dep in next_deps
                        if required_review_edge(dep) and set(dep["target"]) == {"item_id"}
                        and dep["target"]["item_id"] in impacted)
        if impacted == before:
            break
    writer, receipt = verified_attempt(db, writer_attempt, "patch")
    require(writer["fact_revision_id"] == parent_id and writer["paper_id"] == paper_id
            and receipt["output_sha256"] == fingerprint(draft), "S4 writer did not attest this patch")
    scope = strict_loads(writer["request_data"])["scope"]
    require(changed <= scope.keys(), "S4 writer attempted a change outside its dispatch scope")
    existing = db.execute("SELECT fact_revision_id,draft_sha256 FROM fact_revisions WHERE parent_revision_id=?",
                          (parent_id,)).fetchone()
    require(not existing or existing["draft_sha256"] == fingerprint(draft), "S4 permits one semantic patch")
    require(head_row["fact_revision_id"] == (existing["fact_revision_id"] if existing else parent_id),
            "S4 patch is stale")
    return {
        "writer_attempt_id": writer_attempt,
        "patch_changed_items": sorted(impacted),
        "invalidated_slots": invalidated,
        "stale_slot_invalidated_items": sorted({entry["new"]["item_id"] for entry in invalidated.values()
                                                if entry["new"]}),
        "draft_writer": parent.validation.get("draft_writer"),
        "patch_writer": {key: receipt[key] for key in ("model_family", "context_id")},
    }


def carry_reviews(db, parent_id, child, *, known_withdrawals=()):
    """Rebind precisely unchanged reviews and retain their original receipt tokens."""
    parent = read_revision(db, parent_id)
    withdrawals = _authoring_withdrawals(db, parent.paper_id, known_withdrawals)
    if withdrawals.revision_withdrawn(parent.paper_id, parent_id):
        return
    for row in db.execute("SELECT * FROM item_reviews WHERE fact_revision_id=? ORDER BY review_sequence",
                          (parent_id,)).fetchall():
        item_id = row["item_id"]
        receipt = strict_loads(row["receipt_data"])
        if (item_id not in child.items or item_id in child.validation["patch_changed_items"]
                or receipt["status"] != "applied" or withdrawals.item_withdrawn(parent.paper_id, item_id)
                or withdrawals.review_blocked(parent.paper_id, row["reviewed_at"], review_origin(receipt, parent_id))):
            continue
        original = review_inputs(parent, item_id)
        expected = review_inputs(child, item_id)
        if (any(row[key] != value for key, value in original.items())
                or review_inputs(parent, item_id, required_only=child.validation.get("required_review_scope", False)) != expected):
            continue
        token = fingerprint([child.revision_id, row["review_token"]])
        db.execute("""
            INSERT OR IGNORE INTO item_reviews(review_token,fact_revision_id,item_id,role,decision,
                dependency_digest,evidence_digest,reviewer,reviewer_family,context_id,reviewed_at,receipt_data)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """, (token, child.revision_id, item_id, row["role"], row["decision"], expected["dependency_digest"],
              expected["evidence_digest"], row["reviewer"], row["reviewer_family"], row["context_id"], row["reviewed_at"],
              canonical({**receipt, "carried_from": row["review_token"]})))


def submit_facts(db, source, paper, document, draft, *, parent=None, patch_items=(), writer_attempt=None,
                 known_withdrawals=()):
    """Return an error result so the caller can commit a failed S2 attempt."""
    inputs = {"s2_contract": S2_CONTRACT, "source_version_id": source["source_version_id"],
              "draft_sha256": fingerprint(draft), "parent_revision_id": parent, "writer_attempt": writer_attempt}
    try:
        validation = validate_facts(draft, paper, document, source["directory"])
        validation["required_review_scope"] = True
        if parent:
            validation.update(prepare_patch(db, parent, paper["paper_id"], draft, validation,
                                            patch_items, writer_attempt))
        elif writer_attempt:
            validation["writer_attempt_id"] = writer_attempt
            from fact_attempts import get_attempt
            row = get_attempt(db, writer_attempt)
            require(row["role"] in ("s1", "s1_base") and row["fact_revision_id"] is None,
                    "Invalid initial writer attempt")
            writer, receipt = verified_attempt(db, writer_attempt, row["role"])
            request = strict_loads(writer["request_data"])
            require(writer["paper_id"] == paper["paper_id"] and receipt["output_sha256"] == fingerprint(draft)
                    and request["source_version_id"] == source["source_version_id"], "Writer receipt is not for this draft")
            validation["draft_writer"] = {key: receipt[key] for key in ("model_family", "context_id")}
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError) as error:
        attempt = record_validation(db, paper["paper_id"], inputs, None, error=str(error))
        return {"issue": str(error), "validation_attempt_id": attempt}

    attempt = record_validation(db, paper["paper_id"], inputs, validation)
    validation["validation_attempt_id"] = attempt
    revision_id = store_candidate(db, paper["paper_id"], source["source_version_id"], draft, validation, parent=parent)
    db.execute("UPDATE attempt_ledger SET result_revision_id=? WHERE attempt_id=?", (revision_id, attempt))
    frozen = read_revision(db, revision_id)
    if parent:
        carry_reviews(db, parent, frozen, known_withdrawals=known_withdrawals)
    result = {"fact_revision_id": revision_id, **frozen.validation,
              "evidence_checks": list(frozen.validation["evidence_checks"].values())}
    if attempt != result["validation_attempt_id"]:
        result["revalidation_attempt_id"] = attempt
    return result


def approve_facts(db, revision_id, *, known_withdrawals=()):
    revision = read_revision(db, revision_id)
    checkpoint = head(db, revision.paper_id)
    require(checkpoint and checkpoint["fact_revision_id"] == revision_id and
            not revision.validation.get("requires_semantic_patch"), "Only the current S2 revision can be approved")
    withdrawals = _authoring_withdrawals(db, revision.paper_id, known_withdrawals)
    require(not withdrawals.revision_withdrawn(revision.paper_id, revision_id), "A withdrawn revision cannot be reactivated")
    passing = {item for item in revision.items if approved_item(revision, item, withdrawals)}
    require(bool(passing), "No item has passed the independent review gates")
    # Projection checks each candidate against the relevant review lanes and
    # closes its dependencies before adding it to the published snapshot.
    activate_revision(db, revision.paper_id, revision_id)


def inspection(db, revision_id):
    revision = read_revision(db, revision_id)
    row = db.execute("SELECT status,draft_sha256 FROM fact_revisions WHERE fact_revision_id=?", (revision_id,)).fetchone()
    archived = [dict(receipt) for receipt in db.execute("""
        SELECT item_id, role, decision, review_token, reviewed_at, receipt_data FROM item_reviews
        WHERE fact_revision_id=? ORDER BY review_sequence
    """, (revision_id,)) if strict_loads(receipt["receipt_data"])["status"] == "late"]
    return {"fact_revision_id": revision_id, "paper_id": revision.paper_id, **dict(row),
            "validation": revision.validation, "late_receipts": archived,
            "items": {key: {**review_inputs(revision, key), "kind": value["kind"],
                            "reviews": revision.reviews.get(key, {})} for key, value in revision.items.items()}}
