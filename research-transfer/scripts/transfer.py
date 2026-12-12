"""Validate evidence, screening, and user selections for research transfer."""

from copy import deepcopy
from datetime import datetime
from math import isfinite
from operator import eq, ge, gt, le, lt
from unicodedata import normalize

from records import fingerprint


TARGET_FIELDS = ("question", "bottleneck", "outcome", "input", "output", "success")
PROPOSAL_TEXT = (
    "id", "label", "mechanism_key", "target_location", "rationale", "adaptation",
    "expected_effect", "primary_risk", "reason",
)
COMPARISONS = {"<": lt, "<=": le, "==": eq, ">=": ge, ">": gt}
MEASUREMENT_KEYS = ("field", "unit", "scope")
CONDITION_STATES = ("supported", "conflict", "unknown")
ELIGIBLE = ("selectable", "conditional")
PIN_KEYS = ("paper_id", "version", "sha256")
EVIDENCE_KEYS = (
    "id", "view_id", "document_id", *PIN_KEYS, "source_url", "locator", "page",
    "anchor", "verification", "context_status", "full_text_status",
)


def _object(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _fields(value, required, optional, name):
    value = _object(value, name)
    missing = set(required).difference(value)
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"{name}: missing fields {sorted(missing)}, unexpected fields {sorted(extra)}")
    return value


def _array(value, name):
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be an array")
    return value


def _has_text(value):
    return isinstance(value, str) and bool(value.strip())


def _text(value, name):
    if not _has_text(value):
        raise ValueError(f"{name} must be nonempty text")
    return value


def _texts(value, name):
    return [_text(item, name) for item in _array(value, name)]


def _unique(values, name):
    if len(set(values)) != len(values):
        raise ValueError(f"{name} must be unique")
    return values


def _seal(data, key, ident, revision):
    ref = {"id": ident, "revision": revision}
    value = deepcopy({**data, key: ref})
    ref = value[key]
    ref["fingerprint"] = fingerprint(value)
    return value


def _checked_ref(record, key):
    record = _object(record, key)
    ref = _fields(record.get(key), ("id", "revision", "fingerprint"), (), key)
    revision = ref["revision"]
    if not _has_text(ref["id"]) or type(revision) is not int or revision < 1:
        raise ValueError(f"Invalid identity in {key}")
    identity = {"id": ref["id"], "revision": revision}
    if ref["fingerprint"] != fingerprint({**record, key: identity}):
        raise ValueError(f"{key} does not match the supplied record")
    return ref


def _view(material):
    bundle = _object(material, "MaterialBundle")
    if type(bundle.get("schema_version")) is not int or bundle["schema_version"] != 1:
        raise ValueError("C1 requires MaterialBundle schema_version 1")
    view = _object(bundle.get("view"), "MaterialBundle view")
    _text(view.get("id"), "MaterialBundle view ID")
    for key in ("nodes", "evidence", "edges", "retrieval", "issues"):
        _array(bundle.get(key), f"MaterialBundle {key}")
    return view


class _Materials:
    """Bind source references to nodes and verified witnesses in one A view."""

    def __init__(self, material):
        self.view = _view(material)
        self.retrieval = material["retrieval"]
        self.nodes = {node["ref"]["id"]: node for node in material["nodes"]}
        self.witnesses = {row["id"]: row for row in material["evidence"]}
        self.used = {}
        self.assertions = set()
        for edge in material["edges"]:
            if edge["review_status"] not in ("reviewed", "derived"):
                continue
            if edge["kind"] in ("BUILDS_ON", "MODIFIES"):
                endpoints = edge["evidence_by_endpoint"]
                if len(endpoints) != 2 or not all(row["evidence_ids"] for row in endpoints):
                    continue
            self.assertions.update(edge["assertion_ids"])

    def node(self, ref):
        ref = _fields(ref, ("kind", "id", "view_id"), (), "NodeRef")
        node = self.nodes.get(_text(ref["id"], "NodeRef ID"))
        if node is None or ref["view_id"] != self.view["id"] or ref != node["ref"]:
            raise ValueError(f"NodeRef is outside the selected material: {ref['id']}")
        return node

    def evidence_ids(self, ids, *, node=None, excerpt=False):
        ids = _unique(_texts(ids, "evidence ID"), "Evidence IDs")
        for ident in ids:
            witness = self.witnesses.get(ident, {})
            document = self.nodes.get(witness.get("document_id"), {})
            if (witness.get("verification") != "verified" or witness.get("view_id") != self.view["id"]
                    or not _has_text(witness.get("locator")) or not _has_text(witness.get("source_url"))
                    or document.get("ref", {}).get("kind") != "Document"
                    or document["ref"]["view_id"] != self.view["id"]
                    or document["review_status"] != "reviewed"
                    or any(not _has_text(witness.get(key)) or witness[key] != document["fields"].get(key)
                           for key in PIN_KEYS)):
                raise ValueError(f"No verified, document-bound witness in this material for {ident}")
            if node and (ident not in node["evidence_ids"] or witness["paper_id"] not in node["paper_ids"]):
                raise ValueError(f"Evidence {ident} is not attributed to {node['ref']['id']}")
            if excerpt and (witness.get("context_status") != "published_excerpt"
                            or not _has_text(witness.get("context"))):
                raise ValueError(f"No published excerpt to screen at {ident}")
            self.used[ident] = {key: witness.get(key) for key in EVIDENCE_KEYS}
        return ids

    def graph_ids(self, ids):
        ids = _unique(_texts(ids, "assertion ID"), "Graph assertion IDs")
        for ident in ids:
            node = self.nodes.get(ident)
            if (ident not in self.assertions or node is None or node["ref"]["kind"] != "Assertion"
                    or node["ref"]["view_id"] != self.view["id"] or node["review_status"] != "reviewed"
                    or not node["evidence_ids"]):
                raise ValueError(f"No reviewed graph assertion in this material for {ident}")
            self.evidence_ids(node["evidence_ids"], node=node)
        return ids


def _measurement(value, *, constraint):
    required = (*MEASUREMENT_KEYS, "value", "op") if constraint else (*MEASUREMENT_KEYS, "value")
    value = _fields(value, required, (), "measurement")
    for key in MEASUREMENT_KEYS:
        _text(value[key], f"measurement {key}")
    number = value["value"]
    if type(number) not in (int, float) or (isinstance(number, float) and not isfinite(number)):
        raise ValueError("measurement value must be a finite number")
    if constraint and value["op"] not in tuple(COMPARISONS):
        raise ValueError("Unsupported hard constraint comparison")
    return value


def freeze_task(draft, material, *, previous=None):
    """Bind a user-confirmed target and the material view to a task revision."""
    required = ("id", "user_turn_id", "target")
    optional = ("hard_constraints", "adjustable", "baseline", "entries", "unknowns", "target_options", "context")
    draft = _fields(draft, required, optional, "C task")
    ident = _text(draft["id"], "C task ID")
    turn = _text(draft["user_turn_id"], "user turn ID")
    parent = _checked_ref(previous, "task_ref") if previous is not None else None
    if parent and parent["id"] != ident:
        raise ValueError("A task revision must keep the same task ID")

    view_id = _view(material)["id"]
    nodes = {node["ref"]["id"]: node["ref"] for node in material["nodes"]}
    target = draft["target"]
    if target is not None:
        target = _fields(target, TARGET_FIELDS, (), "target")
        for key in TARGET_FIELDS:
            _text(target[key], f"target {key}")

    constraints = _array(draft.get("hard_constraints", []), "hard constraints")
    for constraint in constraints:
        _fields(constraint, ("id", "text"), ("measurement",), "hard constraint")
        _text(constraint["id"], "hard constraint ID")
        _text(constraint["text"], "hard constraint text")
        if "measurement" in constraint:
            _measurement(constraint["measurement"], constraint=True)
    _unique([row["id"] for row in constraints], "Hard constraint IDs")
    if parent and turn == previous["user_turn_id"]:
        old_target = previous["target"] or {}
        new_target = target or {}
        identity_changed = any(old_target.get(key) != new_target.get(key) for key in TARGET_FIELDS if key != "bottleneck")
        old_limits = {row["id"]: row for row in previous["hard_constraints"]}
        new_limits = {row["id"]: row for row in constraints}
        if identity_changed or old_limits != new_limits:
            raise ValueError("A changed target or hard constraint needs a new user decision reference")

    entries = _array(draft.get("entries", []), "entries")
    for entry in entries:
        _fields(entry, ("role", "text"), ("ref",), "task entry")
        _text(entry["text"], "task entry text")
        if entry["role"] not in ("target", "source", "background"):
            raise ValueError("Task entries require a target, source, or background role")
        if "ref" in entry:
            ref = _fields(entry["ref"], ("kind", "id", "view_id"), (), "entry NodeRef")
            if ref["view_id"] != view_id or nodes.get(_text(ref["id"], "entry NodeRef ID")) != ref:
                raise ValueError(f"Task entry reference is outside the selected material: {ref['id']}")

    context = draft.get("context")
    if context is not None:
        _fields(context, ("session_id", "active_center_id", "active_view_id"), (), "A handoff")
        for key, value in context.items():
            _text(value, f"A handoff {key}")
        if context["active_view_id"] != view_id:
            raise ValueError("The A handoff view differs from the selected material")
    baseline = draft.get("baseline", "")
    if not isinstance(baseline, str):
        raise ValueError("baseline must be text")

    task = {
        "schema_version": 1, "id": ident, "user_turn_id": turn, "target": target,
        "view_id": view_id, "previous_task_ref": parent, "hard_constraints": list(constraints),
        "entries": list(entries), "context": context, "baseline": baseline,
        **{key: _texts(draft.get(key, []), key) for key in ("adjustable", "unknowns", "target_options")},
    }
    return _seal(task, "task_ref", ident, parent["revision"] + 1 if parent else 1)


def _condition(check, constraint, materials, *, adapted=False):
    optional = ("evidence_ids", "observation")
    check = _fields(check, ("status", "reason", "change") if adapted else ("status", "reason"),
                    optional, "condition assessment")
    status = check["status"]
    if status not in CONDITION_STATES:
        raise ValueError("Condition status must be supported, conflict, or unknown")
    if adapted and status == "supported":
        raise ValueError("An adapted C1 condition must remain unknown or in conflict")
    _text(check["reason"], "condition reason")
    if adapted:
        _text(check["change"], "specific condition adaptation")
    check = {**check, "evidence_ids": materials.evidence_ids(check.get("evidence_ids", []))}
    bound = constraint.get("measurement")
    if "observation" in check:
        observed = _measurement(check["observation"], constraint=False)
        if bound and all(observed[key] == bound[key] for key in MEASUREMENT_KEYS):
            meets = COMPARISONS[bound["op"]](observed["value"], bound["value"])
            required = "supported" if meets else "conflict"
        else:
            required = "unknown"
        if status != required:
            raise ValueError(f"Measurement conflicts with the stated status for {constraint['id']}: expected {required}")
    elif bound and status == "supported":
        raise ValueError(f"A supported measurement constraint needs an observation: {constraint['id']}")
    return check


def _conditions(checks, task, materials):
    checks = _array(checks, "condition checks")
    by_id = {}
    for row in checks:
        _fields(row, ("constraint_id", "original"), ("adapted",), "condition check")
        ident = _text(row["constraint_id"], "checked hard constraint ID")
        if ident in by_id:
            raise ValueError(f"Duplicate hard constraint check for {ident}")
        by_id[ident] = row
    constraints = task["hard_constraints"]
    if by_id.keys() != {constraint["id"] for constraint in constraints}:
        raise ValueError("Check each frozen hard constraint exactly once")

    result = []
    for constraint in constraints:
        row = by_id[constraint["id"]]
        original = _condition(row["original"], constraint, materials)
        checked = {**row, "original": original}
        if "adapted" in row:
            checked["adapted"] = _condition(row["adapted"], constraint, materials, adapted=True)
        result.append(checked)
    return result


def _prior_work(screen, materials):
    screen = _fields(screen, ("retrieval_indices", "conclusion", "checked", "gaps"), (), "prior work screening")
    indices = list(_array(screen["retrieval_indices"], "prior work retrieval indices"))
    if any(type(i) is not int or not 0 <= i < len(materials.retrieval) for i in indices):
        raise ValueError("Prior work retrieval indices must refer to the current MaterialBundle")
    _unique(indices, "Prior work retrieval indices")
    ran = [materials.retrieval[i] for i in indices
           if materials.retrieval[i]["channel"] in ("content", "citations")
           and materials.retrieval[i]["status"] in ("ok", "empty")]

    checked = []
    for entry in _array(screen["checked"], "checked materials"):
        _fields(entry, ("ref", "status"), ("evidence_ids",), "checked material")
        node = materials.node(entry["ref"])
        status = entry["status"]
        if status not in ("published_excerpt", "metadata_only", "unavailable", "not_read"):
            raise ValueError("Unknown prior work reading status")
        evidence = materials.evidence_ids(entry.get("evidence_ids", []), node=node,
                                          excerpt=status == "published_excerpt")
        if status == "published_excerpt" and not evidence:
            raise ValueError("An excerpt check requires a verified passage")
        checked.append({**entry, "evidence_ids": evidence})

    read = any(row["status"] == "published_excerpt" for row in checked)
    conclusion = screen["conclusion"]
    if conclusion in ("same_application", "close_work"):
        if not (ran and read):
            raise ValueError("A positive prior work finding needs a completed search and a checked passage")
    elif conclusion == "no_match":
        if not ran or (not read and any(trace["returned"] != 0 for trace in ran)):
            raise ValueError("A bounded no-match finding needs a completed empty search or checked passages")
    elif conclusion != "unresolved":
        raise ValueError("Unknown prior work conclusion")
    return {**screen, "retrieval_indices": indices, "checked": checked, "gaps": _texts(screen["gaps"], "prior work gap")}


def _source(row, materials):
    _fields(row, ("method_ref", "operation", "evidence_ids"), (), "source operation")
    node = materials.node(row["method_ref"])
    _text(row["operation"], "borrowed operation")
    ids = materials.evidence_ids(row["evidence_ids"], node=node)
    supported = (node["ref"]["kind"] == "Method" and node["review_status"] == "reviewed"
                 and _has_text(node["fields"].get("operation")) and bool(ids)
                 and all(_has_text(materials.witnesses[ident].get("paraphrase"))
                         or _has_text(materials.witnesses[ident].get("context")) for ident in ids))
    return {**row, "evidence_ids": ids}, supported


def _candidate(proposal, task, materials, suppressed):
    required = (*PROPOSAL_TEXT, "task_ref", "sources", "target_basis", "condition_checks", "prior_work")
    optional = ("graph_assertion_ids", "scope_change", "validation_hint")
    proposal = _fields(proposal, required, optional, "transfer proposal")
    if proposal["task_ref"] != task["task_ref"]:
        raise ValueError("Proposal must bind the current frozen task revision")
    for key in (*PROPOSAL_TEXT, "scope_change", "validation_hint"):
        if key in proposal:
            _text(proposal[key], f"proposal {key}")
    mechanism_key = " ".join(normalize("NFKC", proposal["mechanism_key"]).casefold().split())
    _text(mechanism_key, "normalized mechanism key")

    sources = [_source(row, materials) for row in _array(proposal["sources"], "source operations")]
    basis = _fields(proposal["target_basis"], ("reason",), ("evidence_ids",), "target basis")
    _text(basis["reason"], "target basis reason")
    target_basis = {**basis, "evidence_ids": materials.evidence_ids(basis.get("evidence_ids", []))}
    checks = _conditions(proposal["condition_checks"], task, materials)
    prior_work = _prior_work(proposal["prior_work"], materials)
    assertions = materials.graph_ids(proposal.get("graph_assertion_ids", []))

    effective = {row["constraint_id"]: row.get("adapted", row["original"])["status"] for row in checks}
    blocked = [ident for ident, status in effective.items() if status == "conflict"]
    pending = [ident for ident, status in effective.items() if status == "unknown"]
    if not sources or not all(supported for _, supported in sources):
        status, reason = "excluded", "No verified method evidence for every proposed source operation."
    elif proposal.get("scope_change"):
        status, reason = "alternate_scope", proposal["scope_change"]
    elif blocked:
        status, reason = "excluded", f"Unresolved hard constraint conflicts: {', '.join(blocked)}."
    elif proposal["id"] in suppressed:
        status, reason = "suppressed", "The user suppressed this path."
    elif pending:
        status, reason = "conditional", f"Hard conditions to verify: {', '.join(pending)}."
    else:
        status, reason = "selectable", proposal["reason"]

    return {
        **proposal, "mechanism_key": mechanism_key, "sources": [row for row, _ in sources],
        "target_basis": target_basis, "condition_checks": checks, "prior_work": prior_work,
        "graph_assertion_ids": assertions, "status": status, "screening_reason": reason, "duplicate_of": None,
    }


def _check_stage(stage1):
    ref = _checked_ref(stage1, "candidate_set_ref")
    task_ref = _checked_ref(stage1["task"], "task_ref")
    if stage1["task_ref"] != task_ref or ref["id"] != task_ref["id"]:
        raise ValueError("Candidate set and frozen task identities differ")
    return ref


def screen_candidates(task, material, proposals, *, previous=None, limit=3, suppress_ids=(), restore_ids=(), gaps=()):
    """Recheck the task, source evidence, and hard conditions before choosing a display order."""
    task_ref = _checked_ref(task, "task_ref")
    materials = _Materials(material)
    if task["view_id"] != materials.view["id"]:
        raise ValueError("Rebind the task before using materials from another view")
    previous_ref = _check_stage(previous) if previous is not None else None
    if previous_ref and previous["task_ref"] not in (task_ref, task["previous_task_ref"]):
        raise ValueError("The previous candidate set must belong to this task or its preceding revision")
    revision = previous_ref["revision"] + 1 if previous_ref else 1

    proposals = _array(proposals, "transfer proposals")
    if task["target"] is None and proposals:
        raise ValueError("Freeze a user-confirmed target before proposing transfer candidates")
    if type(limit) is not int or limit < 1:
        raise ValueError("Candidate display limit must be a positive integer")
    ids = _unique([_text(_object(row, "proposal").get("id"), "proposal ID") for row in proposals], "Proposal IDs")
    suppress = set(_texts(suppress_ids, "suppressed candidate ID"))
    restore = set(_texts(restore_ids, "restored candidate ID"))
    if not (suppress | restore).issubset(ids) or suppress & restore:
        raise ValueError("Supply a current proposal for each suppression or restoration, and choose one action per ID")
    suppressed = (set(previous["suppressed_ids"] if previous else []) | suppress) - restore

    candidates = [_candidate(row, task, materials, suppressed) for row in proposals]
    pending = sorted(
        (row for row in candidates if row["status"] in ELIGIBLE),
        key=lambda row: (row["id"] not in restore, row["status"] == "conditional"),
    )
    representatives = {}
    for row in pending:
        match = representatives.setdefault(row["mechanism_key"], row["id"])
        if match != row["id"]:
            row["status"] = "duplicate"
            row["duplicate_of"] = match
            row["screening_reason"] = f"Same transfer mechanism as {match}."
    sealed = {row["id"]: _seal(row, "candidate_ref", row["id"], revision) for row in candidates}
    displayed = [sealed[row["id"]]["candidate_ref"] for row in pending if row["status"] in ELIGIBLE][:limit]
    gaps = _texts(gaps, "candidate discovery gap")
    if task["target"] is None:
        stage = "needs_target"
        gaps.append("A target and success criterion still need a user decision.")
    elif not displayed:
        stage = "no_candidates"
        gaps.append("No distinct, evidence-bound path cleared the current screening.")
    else:
        stage = "awaiting_selection"

    stage1 = {
        "schema_version": 1, "stage": stage, "task": task, "task_ref": task_ref,
        "previous_candidate_set_ref": previous_ref, "view": materials.view,
        "candidates": list(sealed.values()), "displayed_candidate_refs": displayed, "suppressed_ids": sorted(suppressed),
        "evidence_refs": [materials.used[key] for key in sorted(materials.used)],
        "retrieval": materials.retrieval, "issues": material["issues"], "gaps": gaps,
    }
    return _seal(stage1, "candidate_set_ref", task_ref["id"], revision)


def select_candidates(stage1, decision):
    """Record the user's ordered selection against the actual displayed revision."""
    stage_ref = _check_stage(stage1)
    required = ("candidate_set_ref", "kind", "turn_id", "decided_at", "user_text")
    decision = _fields(decision, required, ("candidate_ids", "positions"), "user decision")
    if decision["candidate_set_ref"] != stage_ref:
        raise ValueError("The choice refers to a different candidate set revision")
    turn = _text(decision["turn_id"], "selection turn ID")
    _text(decision["user_text"], "selection text")
    when = datetime.fromisoformat(_text(decision["decided_at"], "selection time"))
    if when.utcoffset() is None:
        raise ValueError("Selection time must be an ISO 8601 timestamp with a time zone")
    if ("candidate_ids" in decision) == ("positions" in decision):
        raise ValueError("Choose candidates by IDs or by displayed positions")

    visible = [ref["id"] for ref in stage1["displayed_candidate_refs"]]
    explicit = decision["kind"] == "explicit_initial"
    if explicit:
        if "positions" in decision or turn != stage1["task"]["user_turn_id"]:
            raise ValueError("An explicit initial selection needs IDs and the target-setting user turn")
    elif decision["kind"] != "displayed":
        raise ValueError("Unknown selection kind")

    if "positions" in decision:
        positions = _array(decision["positions"], "selection positions")
        if any(type(i) is not int or not 1 <= i <= len(visible) for i in positions):
            raise ValueError("Selection position is outside the displayed candidate list")
        ids = [visible[i - 1] for i in positions]
    else:
        ids = _texts(decision["candidate_ids"], "selected candidate ID")
    _unique(ids, "Selected candidate IDs")
    if not ids:
        raise ValueError("Select at least one candidate")

    eligible = {row["id"]: row["candidate_ref"] for row in stage1["candidates"] if row["status"] in ELIGIBLE}
    if any(ident not in eligible or (not explicit and ident not in visible) for ident in ids):
        raise ValueError("The selected paths must be eligible and either explicitly requested or displayed")

    selection = {
        "schema_version": 1, "task_ref": stage1["task_ref"], "candidate_set_ref": stage_ref,
        "candidate_refs": [eligible[ident] for ident in ids], "decision": decision,
    }
    return _seal(selection, "selection_ref", f"{stage_ref['id']}:{turn}", stage_ref["revision"])


def selected_candidates(stage1, selection):
    """Load candidates for adaptation only after verifying the stage-one handoff."""
    _checked_ref(selection, "selection_ref")
    if selection != select_candidates(stage1, selection["decision"]):
        raise ValueError("Selection does not match the supplied candidate set and user decision")
    by_id = {row["id"]: row for row in stage1["candidates"]}
    return deepcopy([by_id[ref["id"]] for ref in selection["candidate_refs"]])
