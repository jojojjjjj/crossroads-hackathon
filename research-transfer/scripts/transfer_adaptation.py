"""Build a revision-bound research adaptation after the user selects a path."""

from copy import deepcopy
from datetime import datetime, timezone
from math import isfinite
from operator import eq, ge, gt, le, lt

from records import fingerprint
from related_work import reviewed_record_leads, search_related_work
from route_evidence import source_url
from transfer import selected_candidates


_STATES = ("supported", "conflict", "unknown")
_COMPARISONS = {"<": lt, "<=": le, "==": eq, ">=": ge, ">": gt}
_PIN_FIELDS = ("paper_id", "version", "sha256")
_VIEW_FIELDS = ("release_sha256", "local_catalog_sha256", "graph_sha256", "projection_snapshot_id")
_WITNESS_FIELDS = (
    "id", "view_id", "document_id", *_PIN_FIELDS, "source_url", "locator",
    "page", "anchor", "verification", "context_status", "full_text_status",
)
_VARIANT_FIELDS = ("mappings", "steps", "joint_checks", "scope_change")
_DRAFT_FIELDS = {
    "candidate_ref", "source_facts", "mappings", "steps", "condition_checks", "joint_checks",
    "hypotheses", "prior_work", "counterevidence", "next_options", "scope_change",
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _object(value, name):
    _require(isinstance(value, dict), f"{name} must be an object")
    return value


def _text(value, name):
    _require(isinstance(value, str) and value.strip(), f"{name} must be nonempty text")
    return value


def _items(value, name):
    _require(isinstance(value, list), f"{name} must be an array")
    return value


def _texts(value, name):
    return [_text(item, name) for item in _items(value, name)]


def _keyed(rows, field, name):
    indexed = {}
    for row in _items(rows, name):
        key = _text(_object(row, name).get(field), f"{name} {field}")
        _require(key not in indexed, f"Duplicate {name}: {key}")
        indexed[key] = row
    return indexed


def _refs(ids, available, name, *, required=False):
    ids = _texts(ids, name)
    _require((ids or not required) and len(ids) == len(set(ids)) and set(ids) <= set(available),
             f"{name} must reference distinct available entries")
    return ids


def _selected(stage1, selection, candidate_ref):
    for candidate in selected_candidates(stage1, selection):
        if candidate["candidate_ref"] == candidate_ref:
            return candidate
    raise ValueError("Adaptation requires a current, explicitly selected candidate")


def _binding(stage1, selection, candidate_ref, view_id):
    return {"task_ref": stage1["task_ref"], "candidate_ref": candidate_ref,
            "selection_ref": selection["selection_ref"], "view_id": view_id}


class _Material:
    """Resolve only nodes and published witnesses in the selected A snapshot."""

    def __init__(self, material, stage1, candidate, rechecked_view):
        material = _object(material, "MaterialBundle")
        self.view = _object(material.get("view"), "MaterialBundle view")
        expected = stage1["view"] if rechecked_view is None else rechecked_view
        _require(material.get("schema_version") == 1 and self.view.get("id") == expected["id"],
                 "The material view changed; recheck the candidate selection")
        _require(all(self.view.get(key) == expected.get(key) for key in _VIEW_FIELDS),
                 "The material publication differs from the selection snapshot")
        self.nodes = {row["ref"]["id"]: row for row in material["nodes"]}
        self.witnesses = {row["id"]: row for row in material["evidence"]}
        self.used = {}
        self.methods = {}
        # C4 supplies a new view only after A rechecks the saved path's bindings.
        source_ids = {ident for row in candidate["sources"] for ident in row["evidence_ids"]}
        self.selection_evidence = {
            row["id"]: {**row, "view_id": expected["id"]} for row in stage1["evidence_refs"]
            if expected["id"] == stage1["view"]["id"] or row["id"] in source_ids
        }
        self.selected_operations = [
            {**row, "method_ref": {**row["method_ref"], "view_id": expected["id"]}} for row in candidate["sources"]
        ]
        for source in self.selected_operations:
            node = self.node(source["method_ref"], "Method")
            self.methods[node["ref"]["id"]] = node
            self.evidence(source["evidence_ids"], node=node, required=True)
            _require(set(source["evidence_ids"]) <= self.selection_evidence.keys(),
                     "Selected method witnesses are missing from the C1 snapshot")
        self.papers = {paper for node in self.methods.values() for paper in node["paper_ids"]}

    def node(self, ref, kind):
        ref = _object(ref, kind + " reference")
        node = self.nodes.get(_text(ref.get("id"), kind + " ID"))
        _require(node and node["ref"] == ref and ref.get("view_id") == self.view["id"]
                 and ref.get("kind") == kind and node["review_status"] == "reviewed",
                 f"Missing current reviewed {kind}: {ref['id']}")
        return node

    def evidence(self, ids, *, node=None, papers=None, required=False, excerpt=False):
        ids = _refs(ids, self.witnesses, "Evidence IDs", required=required)
        for ident in ids:
            row = self.witnesses[ident]
            doc = self.nodes.get(row.get("document_id"), {})
            _require(row.get("view_id") == self.view["id"] and row.get("verification") == "verified"
                     and doc.get("ref", {}).get("kind") == "Document"
                     and doc["ref"]["view_id"] == self.view["id"] and doc["review_status"] == "reviewed"
                     and all(row.get(key) and row[key] == doc["fields"].get(key) for key in _PIN_FIELDS),
                     f"No verified document-bound witness for {ident}")
            _text(row.get("locator"), "Published evidence locator")
            _text(row.get("source_url"), "Published evidence URL")
            if node is not None:
                _require(ident in node["evidence_ids"] and row["paper_id"] in node["paper_ids"],
                         f"Evidence {ident} does not belong to {node['ref']['id']}")
            if papers is not None:
                _require(row["paper_id"] in papers, f"Evidence {ident} belongs to another paper")
            if excerpt:
                _require(row.get("context_status") == "published_excerpt" and row.get("context"),
                         f"No published excerpt is available for {ident}")
            saved = self.selection_evidence.get(ident)
            _require(saved is None or all(row.get(key) == saved.get(key) for key in _WITNESS_FIELDS[:-2]),
                     f"Witness {ident} changed since selection")
            self.used[ident] = {key: row.get(key) for key in _WITNESS_FIELDS}
        return ids

    def original(self, receipt, papers):
        """Bind the host's actual reading location to an A document or archive pin."""
        receipt = _object(receipt, "Original reading")
        paper = _text(receipt.get("paper_id"), "Original paper ID")
        _require(paper in papers, "Original reading belongs to a different paper")
        version = _text(receipt.get("version"), "Read document version")
        sha = _text(receipt.get("sha256"), "Read document SHA-256")
        locator = _text(receipt.get("locator"), "Actual original location")
        published = next((node["fields"] for node in self.nodes.values()
                          if node["ref"]["kind"] == "Document" and node["ref"]["view_id"] == self.view["id"]
                          and node["review_status"] == "reviewed" and node["paper_ids"] == [paper]), None)
        catalog = self.nodes.get(paper, {})
        if catalog.get("ref") != {"id": paper, "kind": "Paper", "view_id": self.view["id"]}:
            catalog = {}
        catalog = catalog.get("fields", {})
        archive = catalog.get("archive_source")
        document = published or ({**archive, "version": catalog.get("version")} if archive else {})
        _require((version, sha) == (document.get("version"), document.get("sha256")),
                 f"Original reading does not match the pinned version of {paper}")
        page, anchor = receipt.get("page"), receipt.get("anchor")
        url = source_url(document["url"], document["format"], page=page, anchor=anchor)
        return {"paper_id": paper, "version": version, "sha256": sha, "locator": locator,
                "page": page, "anchor": anchor, "source_url": url}


def _variant(draft):
    return fingerprint({key: draft.get(key) for key in _VARIANT_FIELDS})


def search_adaptation_prior_work(stage1, selection, material, library, draft, question, protocol, *, limit=16,
                                 rechecked_view=None):
    """Retrieve local leads about this variant, using no R4/R5 study verdicts."""
    candidate_ref = _object(draft, "Adaptation draft").get("candidate_ref")
    candidate = _selected(stage1, selection, candidate_ref)
    materials = _Material(material, stage1, candidate, rechecked_view)
    view = materials.view
    _text(question, "Targeted reading question")
    _require(type(limit) is int and 1 <= limit <= 100, "Local reading limit must be an integer from 1 to 100")
    _object(protocol, "Local related-work protocol")
    _require(protocol.keys() <= {"terms", "focus", "citation_target", "date_from", "date_to"},
             "Unexpected field in the local related-work protocol")
    _texts(protocol.get("terms"), "Targeted search terms")
    if "focus" in protocol:
        _texts(protocol["focus"], "Known-work search terms")
    for key in ("citation_target", "date_from", "date_to"):
        if protocol.get(key) is not None:
            _text(protocol[key], "Related-work " + key)
    publication = {key: library.publication[key] for key in _VIEW_FIELDS[:-1]}
    publication["projection_snapshot_id"] = (library.manifest.get("ledger_extensions") or {}).get("snapshot_id")
    _require(all(view.get(key) == value for key, value in publication.items()),
             "The R5 library differs from the selected A view")
    approved = library.records
    withdrawals_changed = bool(view.get("effective_withdrawals_sha256"))
    if withdrawals_changed:
        # The complete release rows predate the effective withdrawals. Use the current
        # A witnesses for available facts and search the catalog for other leads.
        approved = {}
    acquired = [row["retrieved_at"][:10] for row in library.catalog.values() if row.get("retrieved_at")]
    cutoff = max([library.cutoff, *acquired])
    search = search_related_work(protocol, library.catalog, approved, cutoff=cutoff, limit=limit,
                                 citations=library.citations, auxiliary=library.studies.get("bibliography", {}),
                                 documents=library.documents)
    if withdrawals_changed:
        search["status"] = "partial"
        search["gaps"].append({"reason": "Reviewed-record search is unavailable for the effective withdrawal view."})
    result = {**_binding(stage1, selection, candidate_ref, view["id"]), "variant_sha256": _variant(draft),
              "question": question, "protocol": protocol, "searched_at": datetime.now(timezone.utc).isoformat(),
              "package_cutoff": library.cutoff, "search": search,
              "reviewed_record_leads": reviewed_record_leads(search["candidates"], approved,
                                                            documents=library.documents)}
    return deepcopy({**result, "retrieval_sha256": fingerprint(result)})


def _prior_work(value, binding, draft, materials):
    value = _object(value, "Targeted prior-work record")
    retrieval = _object(value.get("retrieval"), "Targeted retrieval")
    _require(all(retrieval.get(key) == item for key, item in binding.items())
             and retrieval.get("variant_sha256") == _variant(draft),
             "Targeted retrieval belongs to a different selection, view, or proposed variant")
    _require(retrieval.get("retrieval_sha256") == fingerprint(
        {key: item for key, item in retrieval.items() if key != "retrieval_sha256"}
    ), "Targeted retrieval does not match its fingerprint")
    search = retrieval["search"]
    works = _keyed(search["candidates"], "work_id", "retrieved work")
    readings = _keyed(value.get("readings", []), "work_id", "prior-work reading")
    _require(readings.keys() <= works.keys(), "Prior-work reading is outside recorded retrieval")
    stored = []
    for work_id, work in works.items():
        if work_id not in readings:
            stored.append({"work_id": work_id, "status": "not_read", "reason": "Retrieved for possible reading."})
            continue
        row = readings[work_id]
        status = row.get("status")
        _require(status in ("original_read", "published_excerpt", "metadata_only", "unavailable", "not_read"),
                 "Unknown prior-work reading status")
        read = {"work_id": work_id, "status": status, "reason": _text(row.get("reason"), "Reading coverage")}
        excerpts = status == "published_excerpt"
        evidence = materials.evidence(row.get("evidence_ids", []), papers=work["paper_ids"],
                                      required=excerpts, excerpt=excerpts)
        _require(not evidence or status in ("original_read", "published_excerpt"),
                 "Unread or unavailable material cannot be used as a reading")
        if evidence:
            read["evidence_ids"] = evidence
        if status == "original_read":
            read["original"] = materials.original(row.get("original"), work["paper_ids"])
            comparison = _object(row.get("comparison"), "Original-work comparison")
            _require(comparison.get("relation") in ("same_application", "close_work", "distinct"),
                     "Unknown original-work comparison")
            read["comparison"] = {"relation": comparison["relation"], **{
                key: _text(comparison.get(key), "Compared " + key)
                for key in ("operation", "target", "conditions", "difference")
            }}
        else:
            _require("original" not in row and "comparison" not in row,
                     "A substantive comparison needs an actual pinned-original reading")
        stored.append(read)
    relations = {row["comparison"]["relation"] for row in stored if row["status"] == "original_read"}
    if "same_application" in relations:
        conclusion = "same_application"
    elif "close_work" in relations:
        conclusion = "close_work"
    elif search["status"] == "ok" and search["scope"]["matched_families_before_limit"] == 0:
        conclusion = "no_match"
    else:
        conclusion = "unresolved"
    return {"retrieval": retrieval, "readings": stored, "conclusion": conclusion,
            "scope_note": "This finding describes the recorded local retrieval and checked passages only.",
            "gaps": _texts(value.get("gaps", []), "Reading gap")}


def _source_facts(rows, materials):
    facts = _keyed(rows, "id", "source fact")
    stored = []
    for ident, row in facts.items():
        method = materials.node(row.get("method_ref"), "Method")
        _require(method["ref"]["id"] in materials.methods, "Source fact belongs to an unselected method")
        kind = row.get("kind")
        _require(kind in ("operation", "premise", "reported_result"), "Unknown source fact kind")
        fact = {"id": ident, "method_ref": method["ref"], "kind": kind,
                "statement": _text(row.get("statement"), "Source statement"),
                "scope": _text(row.get("scope"), "Original source scope")}
        owner = method
        if kind == "reported_result":
            owner = materials.node(row.get("finding_ref"), "Finding")
            _require(owner["paper_ids"] == method["paper_ids"], "Finding belongs to a different source paper")
            fact["finding_ref"] = owner["ref"]
        refs = materials.evidence(row.get("evidence_ids"), node=owner, required=True)
        fact["evidence_ids"] = refs
        if "original" in row:
            fact["original"] = materials.original(row["original"], method["paper_ids"])
            fact["read_status"] = "original_read"
        else:
            fact["read_status"] = ("published_excerpt" if all(
                materials.witnesses[key].get("context_status") == "published_excerpt"
                and materials.witnesses[key].get("context") for key in refs
            ) else "verified_locator")
        if "original_gap" in row:
            fact["original_gap"] = _text(row["original_gap"], "Original source gap")
        stored.append(fact)
    return stored


def _hypotheses(rows):
    stored = []
    for ident, row in _keyed(rows, "id", "hypothesis").items():
        priority = row.get("priority")
        _require(priority in ("critical", "secondary") and row.get("status", "untested") == "untested",
                 "An adaptation hypothesis needs a priority and remains untested")
        stored.append({"id": ident, "priority": priority, "status": "untested", **{
            key: _text(row.get(key), "Hypothesis " + key)
            for key in ("statement", "expected_effect", "failure_condition")
        }})
    return stored


def _mappings(rows, fact_ids, constraint_ids, hypothesis_ids, materials):
    stored = []
    for ident, row in _keyed(rows, "id", "mapping").items():
        _require(row.get("action") in ("retain", "adapt"), "Unknown source-to-target action")
        stored.append({"id": ident, "action": row["action"],
                       "source_fact_ids": _refs(row.get("source_fact_ids"), fact_ids, "Mapped source facts", required=True),
                       "constraint_ids": _refs(row.get("constraint_ids", []), constraint_ids, "Mapped constraints"),
                       "hypothesis_ids": _refs(row.get("hypothesis_ids"), hypothesis_ids, "Mapped hypotheses", required=True),
                       "target_evidence_ids": materials.evidence(row.get("target_evidence_ids", [])),
                       **{key: _text(row.get(key), "Mapping " + key)
                          for key in ("target_object", "implementation", "reason", "failure_condition")}})
    return stored


def _proposal_basis(check, status, evidence_ids):
    basis = check.get("basis")
    allowed = {"unknown": ("untested",), "supported": ("by_design",),
               "conflict": ("by_design", "counterevidence")}
    _require(basis in allowed[status], "A proposed condition needs a basis for its status")
    _require(basis != "counterevidence" or evidence_ids, "Condition counterevidence needs a verified witness")
    return basis


def _check_condition(draft, constraint, materials, *, adapted=False):
    check = _object(draft, "Condition assessment")
    status = check.get("status")
    _require(status in _STATES, "Unknown condition status")
    saved = {"status": status, "reason": _text(check.get("reason"), "Condition rationale"),
             "evidence_ids": materials.evidence(check.get("evidence_ids", []))}
    if adapted:
        saved["basis"] = _proposal_basis(check, status, saved["evidence_ids"])
        if "change" in check:
            saved["change"] = _text(check["change"], "Change addressing the original conflict")
    elif status in ("supported", "conflict"):
        _require(saved["evidence_ids"], "A definitive source condition requires a verified witness")

    bound = constraint.get("measurement")
    observation = check.get("observation")
    if observation is not None:
        observation = _object(observation, "Condition observation")
        for key in ("field", "unit", "scope"):
            _text(observation.get(key), "Observation " + key)
        actual = observation.get("value")
        _require(type(actual) is int or (type(actual) is float and isfinite(actual)), "Expected a finite observation")
        _require((adapted and saved["basis"] == "by_design") or (not adapted and saved["evidence_ids"]),
                 "Comparisons require source evidence or a bound established by design")
        if not adapted:
            materials.evidence(saved["evidence_ids"], papers=materials.papers)
        comparable = bound and all(observation[key] == bound[key] for key in ("field", "unit", "scope"))
        expected = "unknown"
        if comparable:
            expected = "supported" if _COMPARISONS[bound["op"]](actual, bound["value"]) else "conflict"
        _require(status == expected, f"Condition status for {constraint['id']} must be {expected} at the stated scope")
        saved["observation"] = {key: observation[key] for key in ("field", "unit", "scope", "value")}
    elif bound and status == "supported":
        raise ValueError(f"A supported quantitative condition needs a comparable value for {constraint['id']}")
    return saved


def _condition_checks(rows, task, candidate, materials):
    constraints = {row["id"]: row for row in task["hard_constraints"]}
    checks = _keyed(rows, "constraint_id", "hard constraint check")
    _require(checks.keys() == constraints.keys(), "Check each frozen hard constraint exactly once")
    screening = {row["constraint_id"]: row["original"] for row in candidate["condition_checks"]}
    stored = []
    for cid, constraint in constraints.items():
        initial = screening[cid]
        materials.evidence(initial.get("evidence_ids", []))
        original = _check_condition(checks[cid].get("original"), constraint, materials)
        adapted = _check_condition(checks[cid].get("adapted"), constraint, materials, adapted=True)
        if "conflict" in (initial["status"], original["status"]) and adapted["status"] != "conflict":
            _text(adapted.get("change"), f"Concrete change addressing original conflict for {cid}")
        stored.append({"constraint_id": cid, "screening": initial, "original": original, "adapted": adapted})
    return stored


def _joint_checks(rows, materials, hypothesis_ids):
    stored = []
    for ident, row in _keyed(rows, "id", "joint check").items():
        refs = _items(row.get("method_refs"), "Combined method references")
        ids = [materials.node(ref, "Method")["ref"]["id"] for ref in refs]
        _refs(ids, materials.methods, "Combined methods", required=True)
        _require(len(ids) > 1 and row.get("status") in _STATES, "Joint check needs multiple selected methods and a status")
        evidence_ids = materials.evidence(row.get("evidence_ids", []))
        saved = {"id": ident, "method_refs": refs, "status": row["status"],
                 "basis": _proposal_basis(row, row["status"], evidence_ids), "evidence_ids": evidence_ids,
                 "hypothesis_ids": _refs(row.get("hypothesis_ids", []), hypothesis_ids, "Joint hypotheses",
                                         required=row["status"] == "unknown"),
                 **{key: _text(row.get(key), "Joint check " + key)
                    for key in ("interface", "joint_premise", "interaction_cost", "reason", "failure_condition")}}
        stored.append(saved)
    return stored


def _counterevidence(rows, prior_work, materials):
    reread = {row["work_id"] for row in (prior_work or {}).get("readings", []) if row["status"] == "original_read"}
    stored = []
    for ident, row in _keyed(rows, "id", "fatal counterevidence").items():
        evidence_ids = materials.evidence(row.get("evidence_ids", []))
        work_ids = _refs(row.get("work_ids", []), reread, "Counterevidence original readings")
        _require(evidence_ids or work_ids, "Fatal counterevidence requires a verified source or an original reading")
        stored.append({"id": ident, "reason": _text(row.get("reason"), "Fatal counterevidence rationale"),
                       "evidence_ids": evidence_ids, "work_ids": work_ids})
    return stored


def _options(rows):
    stored = []
    for row in _items(rows, "Next options"):
        action = _object(row, "Next option").get("action")
        _require(action in ("revise_adaptation", "select_another", "stop", "consider_scope_change"),
                 "Unknown next option")
        stored.append({"action": action, "reason": _text(row.get("reason"), "Next option rationale")})
    return stored


def _identity(binding):
    return "adaptation:" + fingerprint([binding["selection_ref"], binding["candidate_ref"]])


def validate_adaptation(stage1, selection, adaptation, *, current_view_id=None):
    """Load a stored revision only for the current selection and optional live A view."""
    adaptation = _object(adaptation, "Adaptation")
    candidate_ref = adaptation.get("candidate_ref")
    _selected(stage1, selection, candidate_ref)
    view_id = stage1["task"]["view_id"] if current_view_id is None else current_view_id
    _require(adaptation.get("view_id") == view_id,
             "The active source view changed; recheck the selection and adaptation")
    binding = _binding(stage1, selection, candidate_ref, view_id)
    _require(adaptation.get("schema_version") == 1 and all(
        adaptation.get(key) == value for key, value in binding.items()
    ), "Adaptation does not belong to the current task, candidate, and selection")
    task = stage1["task"]
    _require(all(adaptation.get(key) == task[key] for key in ("target", "hard_constraints")),
             "Adaptation changes the frozen target or hard constraints")
    ref = _object(adaptation.get("adaptation_ref"), "Adaptation reference")
    revision = ref.get("revision")
    _require(type(revision) is int and revision >= 1, "Invalid adaptation revision")
    identity = {"id": _identity(binding), "revision": revision}
    _require(ref == {**identity, "fingerprint": fingerprint({**adaptation, "adaptation_ref": identity})},
             "Adaptation content does not match the stored revision")
    expected = _status(adaptation.get("scope_change"), adaptation.get("blockers"))
    _require(adaptation.get("status") == expected, "Adaptation status disagrees with its checks")
    return deepcopy(adaptation)


def _status(scope_change, blockers):
    if scope_change:
        return "alternate_scope"
    return "blocked" if blockers else "ready_for_design"


def build_adaptation(stage1, selection, material, draft, *, previous=None, rechecked_view=None):
    """Freeze one selected candidate's proposed implementation and bounded reading."""
    draft = _object(draft, "Adaptation draft")
    candidate_ref = draft.get("candidate_ref")
    candidate = _selected(stage1, selection, candidate_ref)
    _require(draft.keys() <= _DRAFT_FIELDS, "Unexpected adaptation field; use the frozen task for target and constraints")
    task = stage1["task"]
    materials = _Material(material, stage1, candidate, rechecked_view)
    binding = _binding(stage1, selection, candidate_ref, materials.view["id"])
    old = None
    if previous is not None:
        previous_view = previous["view_id"] if rechecked_view is not None else None
        old = validate_adaptation(stage1, selection, previous, current_view_id=previous_view)
    _require(old is None or old["candidate_ref"] == candidate_ref, "Previous adaptation belongs to a different candidate")
    scope_change = draft.get("scope_change")
    if scope_change is not None:
        _text(scope_change, "Proposed scope change")

    facts = _source_facts(draft.get("source_facts", []), materials)
    hypotheses = _hypotheses(draft.get("hypotheses", []))
    hids = {row["id"] for row in hypotheses}
    checks = _condition_checks(draft.get("condition_checks", []), task, candidate, materials)
    mappings = _mappings(draft.get("mappings", []), {fact["id"] for fact in facts},
                         {row["constraint_id"] for row in checks}, hids, materials)
    joint = _joint_checks(draft.get("joint_checks", []), materials, hids)
    steps = _texts(draft.get("steps", []), "Implementation step")
    prior = _prior_work(draft["prior_work"], binding, draft, materials) if "prior_work" in draft else None
    fatal = _counterevidence(draft.get("counterevidence", []), prior, materials)
    options = _options(draft.get("next_options", []))
    blockers = [
        {"kind": "hard_constraint", "id": row["constraint_id"], "reason": row["adapted"]["reason"]}
        for row in checks if row["adapted"]["status"] == "conflict"
    ] + [
        {"kind": "joint_premise", "id": row["id"], "reason": row["reason"]}
        for row in joint if row["status"] == "conflict"
    ] + [{"kind": "counterevidence", "id": row["id"], "reason": row["reason"]} for row in fatal]
    status = _status(scope_change, blockers)
    if status == "blocked":
        _require(options, "Explain the available next options for a blocked adaptation")
    if status == "ready_for_design":
        _require(steps and prior, "Supply implementation steps and a targeted local reading record")
        mapped = {ident for row in mappings for ident in row["source_fact_ids"]}
        mapped_operations = [fact for fact in facts if fact["kind"] == "operation" and fact["id"] in mapped]
        for source in materials.selected_operations:
            _require(any(fact["method_ref"] == source["method_ref"]
                         and set(fact["evidence_ids"]).intersection(source["evidence_ids"])
                         for fact in mapped_operations), "Map each selected source operation to the target")
        linked = {ident for row in [*mappings, *joint] for ident in row["hypothesis_ids"]}
        _require(any(row["id"] in linked and row["priority"] == "critical" for row in hypotheses),
                 "Link a critical, untested hypothesis to the adaptation")
        if len(materials.methods) > 1:
            _require(any({ref["id"] for ref in row["method_refs"]} == materials.methods.keys() for row in joint),
                     "Compare the interface and shared premise across all selected methods")
    conflicts = [{"paper_id": pid, "conflicts": materials.nodes[pid]["fields"]["source_conflicts"]}
                 for pid in sorted(materials.papers)
                 if materials.nodes.get(pid, {}).get("fields", {}).get("source_conflicts")]
    result = {**binding, "schema_version": 1, "target": task["target"], "hard_constraints": task["hard_constraints"],
              "status": status, "source_facts": facts, "source_conflicts": conflicts, "mappings": mappings,
              "steps": steps, "condition_checks": checks, "joint_checks": joint, "hypotheses": hypotheses,
              "prior_work": prior, "evidence_refs": [materials.used[key] for key in sorted(materials.used)],
              "blockers": blockers, "counterevidence": fatal, "next_options": options, "scope_change": scope_change}
    if old is not None and all(old[key] == value for key, value in result.items()):
        return old
    prior_ref = old["adaptation_ref"] if old is not None else None
    result["previous_adaptation_ref"] = prior_ref
    ref = {"id": _identity(binding), "revision": prior_ref["revision"] + 1 if prior_ref else 1}
    result["adaptation_ref"] = ref
    return deepcopy({**result, "adaptation_ref": {**ref, "fingerprint": fingerprint(result)}})
