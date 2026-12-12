"""Run the two transfer stages inside an A exploration session."""

from pathlib import Path

import explore_session as explore
from transfer import (_array, _check_stage, _object, freeze_task, screen_candidates,
                      select_candidates, selected_candidates)
from transfer_adaptation import build_adaptation, search_adaptation_prior_work, validate_adaptation
from transfer_experiment import build_experiment_plan, validate_experiment_plan


EVENT_FIELDS = {
    "transfer_screen": {"task", "proposals", "limit", "suppress_ids", "restore_ids", "gaps",
                        "initial_decision", "online_scope", "external_sources"},
    "transfer_select": {"decision"},
    "transfer_adapt": {"draft", "online_scope", "external_sources"},
    "transfer_design": {"adaptation_ref", "resources", "draft"},
    "transfer_return": {"reason"},
    "transfer_pause": {"reason"},
    "transfer_resume": {"reason"},
}
TASK_FIELDS = ("target", "user_turn_id", "hard_constraints", "adjustable", "baseline",
               "entries", "unknowns", "target_options")


def _center(state):
    return state["centers"][state["active_center_id"]]


def _round(state):
    rounds = _center(state).get("transfer_rounds", [])
    if not rounds:
        raise ValueError("Start transfer screening in this exploration center")
    return rounds[-1]


def _sources(state, material):
    sources = explore.MaterialSources(material)
    if (sources.view_id != state["active_view_id"]
            or sources.withdrawals_sha256 != state["active_withdrawals_sha256"]):
        raise ValueError("Transfer needs the active A view and withdrawal snapshot. Record adopt_view first")
    # A checks immutable pins when a previously used view is read again.
    explore._remember_view(state, sources.view)
    return sources


def _evidence(view_id, ids):
    return [{"id": ident, "view_id": view_id} for ident in ids]


def _unique(refs, key):
    return list({key(ref): ref for ref in refs}.values())


def _bindings(state, sources, nodes, evidence, *, assertion_ids=()):
    relations = []
    for matches in sources.edges.values():
        for edge in matches:
            if edge["kind"] in ("BUILDS_ON", "MODIFIES") and set(assertion_ids).intersection(edge["assertion_ids"]):
                ref = explore._relation_ref(edge)
                binding = sources.relation(ref)
                if binding is None:
                    raise ValueError("A transfer assertion needs an unambiguous reviewed relation")
                relations.append(ref)
                if binding not in state["source_refs"]["relations"]:
                    state["source_refs"]["relations"].append(binding)
    nodes = _unique(nodes, explore._node_key)
    evidence = _unique(evidence, explore._evidence_key)
    explore._remember_sources(state, sources, nodes, evidence)
    return {"node_refs": nodes, "evidence_refs": evidence, "relation_refs": relations}


def _candidate_bindings(state, sources, candidate):
    nodes = [row["method_ref"] for row in candidate["sources"]]
    nodes.extend(row["ref"] for row in candidate["prior_work"]["checked"])
    assertion_ids = candidate["graph_assertion_ids"]
    nodes.extend({"kind": "Assertion", "id": ident, "view_id": sources.view_id} for ident in assertion_ids)
    cited = [*candidate["sources"], candidate["target_basis"], *candidate["prior_work"]["checked"]]
    for check in candidate["condition_checks"]:
        cited.extend(check[key] for key in ("original", "adapted") if key in check)
    ids = [ident for row in cited for ident in row["evidence_ids"]]
    ids.extend(ident for ref in nodes if ref["kind"] == "Assertion"
               for ident in sources.nodes[explore._node_key(ref)]["evidence_ids"])
    return _bindings(state, sources, nodes, _evidence(sources.view_id, ids), assertion_ids=assertion_ids)


def _adaptation_bindings(state, sources, adaptation):
    facts = adaptation["source_facts"]
    nodes = [row[key] for row in facts for key in ("method_ref", "finding_ref") if key in row]
    nodes.extend(ref for row in adaptation["joint_checks"] for ref in row["method_refs"])
    # Source discrepancies are published on the owning paper, independently of method evidence.
    papers = {paper_id for ref in nodes if ref["kind"] == "Method"
              for paper_id in sources.nodes[explore._node_key(ref)]["paper_ids"]}
    for paper_id in sorted(papers):
        key = ("Paper", paper_id, sources.view_id)
        if key in sources.nodes:
            nodes.append(sources.nodes[key]["ref"])
    readings = [*facts, *((adaptation["prior_work"] or {}).get("readings", []))]
    for reading in readings:
        original = reading.get("original")
        if original is None:
            continue
        paper, version, sha = (original[key] for key in ("paper_id", "version", "sha256"))
        pins = sources.documents.get(paper, [])
        doc = next((pin for pin in pins if (pin.get("version"), pin.get("sha256")) == (version, sha)), None)
        kind, ident = ("Document", doc["document_id"]) if doc else ("Paper", paper)
        nodes.append({"kind": kind, "id": ident, "view_id": sources.view_id})
    refs = _evidence(sources.view_id, [row["id"] for row in adaptation["evidence_refs"]])
    return _bindings(state, sources, nodes, refs)


def binding_changes(bindings, changes):
    """Filter A's rebindings to the sources a particular C output used."""
    nodes = set(map(explore._node_key, bindings["node_refs"]))
    evidence = set(map(explore._evidence_key, bindings["evidence_refs"]))
    relations = {(ref["subject"]["view_id"], explore._relation_key(ref), ref.get("id"))
                 for ref in bindings["relation_refs"]}

    def used(ref):
        if "subject" in ref:
            return (ref["subject"]["view_id"], explore._relation_key(ref), ref.get("id")) in relations
        if "kind" in ref:
            return explore._node_key(ref) in nodes
        return explore._evidence_key(ref) in evidence

    return [row for row in changes if row["status"] != "unchanged" and used(row["original"])]


def latest_adoption(state):
    return next((row for row in reversed(state["history"]) if row["kind"] == "adopt_view"), None)


def _review(bindings, revision, adoption):
    if adoption is None or adoption["revision"] <= revision:
        return []
    return binding_changes(bindings, adoption["result"]["bindings"])


def candidate_review(current, ident, adoption):
    return [
        *_review(current["target_bindings"], current["saved_revision"], adoption),
        *_review(current["candidate_bindings"][ident], current["saved_revision"], adoption),
    ]


def _new_task(state, payload, material, previous):
    context = {key: state[key] for key in ("session_id", "active_center_id", "active_view_id")}
    draft = payload.get("task")
    if draft is None:
        if previous is None:
            raise ValueError("Transfer screening requires a task draft")
        if previous["view_id"] == state["active_view_id"]:
            return previous
        draft = {"id": previous["id"], **{key: previous[key] for key in TASK_FIELDS}}
        draft["entries"] = [
            {**row, "ref": {**row["ref"], "view_id": state["active_view_id"]}} if "ref" in row else row
            for row in previous["entries"]
        ]
    if not isinstance(draft, dict) or draft.get("context", context) != context:
        raise ValueError("The task handoff must identify this A session, center and view")
    if previous is None or draft.get("user_turn_id") != previous["user_turn_id"]:
        if draft.get("user_turn_id") != payload.get("turn_id"):
            raise ValueError("A new task decision needs its user turn in both the event and the task")
    return freeze_task({**draft, "context": context}, material, previous=previous)


def _select(current, decision, adoption):
    stage = current["stage1"]
    selection = select_candidates(stage, decision)
    for ref in selection["candidate_refs"]:
        if candidate_review(current, ref["id"], adoption):
            raise ValueError(f"Recheck affected candidate {ref['id']} in the active view before selecting it")
        current["paths"].setdefault(ref["id"], {"selection": selection, "adaptations": [], "experiments": []})
    if selection not in current["selections"]:
        current["selections"].append(selection)
    current["selection"] = selection
    current["choosing"] = False


def _screen(state, payload, material):
    sources = _sources(state, material)
    center = _center(state)
    if center.get("transfer_paused", False):
        raise ValueError("Resume transfer in this center before screening")
    rounds = center.setdefault("transfer_rounds", [])
    previous = rounds[-1]["stage1"] if rounds else None
    task = _new_task(state, payload, material, previous["task"] if previous else None)
    proposals = []
    for proposal in _array(payload["proposals"], "proposals"):
        _object(proposal, "proposal")
        if proposal.get("task_ref", task["task_ref"]) != task["task_ref"]:
            raise ValueError("Proposal task reference differs from the frozen transfer task")
        proposals.append({**proposal, "task_ref": task["task_ref"]})
    stage = screen_candidates(task, material, proposals, previous=previous, limit=payload.get("limit", 3),
                              suppress_ids=payload.get("suppress_ids", []), restore_ids=payload.get("restore_ids", []),
                              gaps=payload.get("gaps", []))
    targets = [row["ref"] for row in task["entries"] if row["role"] == "target" and "ref" in row]
    entries = [row["ref"] for row in task["entries"] if "ref" in row]
    current = {"stage1": stage, "saved_revision": state["revision"] + 1,
               "entry_bindings": _bindings(state, sources, entries, []),
               "target_bindings": _bindings(state, sources, targets, []),
               "candidate_bindings": {row["id"]: _candidate_bindings(state, sources, row)
                                      for row in stage["candidates"]},
               "choosing": True, "selection": None, "selections": [], "paths": {},
               "external_sources": explore._external_sources(state, payload)}
    if "initial_decision" in payload:
        decision = _object(payload["initial_decision"], "initial decision")
        if (previous is not None or decision.get("kind") != "explicit_initial"
                or decision["turn_id"] != payload.get("turn_id")):
            raise ValueError("Only an explicit choice in the initial user turn may skip candidate selection")
        _select(current, {"candidate_set_ref": stage["candidate_set_ref"], **decision}, None)
    rounds.append(current)


def _latest_adaptation(current, path):
    if not path["adaptations"]:
        return None
    row = path["adaptations"][-1]
    adaptation = row["record"]
    validate_adaptation(current["stage1"], path["selection"], adaptation, current_view_id=adaptation["view_id"])
    return row


def _latest_experiment(current, path, adaptation):
    plan = next((row for row in reversed(path["experiments"])
                 if row["adaptation_ref"] == adaptation["adaptation_ref"]), None)
    if plan is not None:
        validate_experiment_plan(current["stage1"], path["selection"], adaptation, plan,
                                 current_view_id=adaptation["view_id"])
    return plan


def _path(state, current, candidate_ref):
    selection = current["selection"]
    if (current["choosing"] or selection is None or candidate_ref not in selection["candidate_refs"]):
        raise ValueError("Continue with an explicitly selected path from the current candidate set")
    ident = candidate_ref["id"]
    if candidate_review(current, ident, latest_adoption(state)):
        raise ValueError(f"Candidate {ident} needs source review in the active A view")
    path = current["paths"][ident]
    selected_candidates(current["stage1"], path["selection"])
    return path


def _checked_path_material(state, current, candidate_ref, material):
    path = _path(state, current, candidate_ref)
    sources = _sources(state, material)
    *_, changes = explore._rebindings(state, sources)
    for binding in (current["target_bindings"], current["candidate_bindings"][candidate_ref["id"]]):
        if binding_changes(binding, changes):
            raise ValueError("Refetch the selected candidate's pinned sources and adopt any changed view before proceeding")
    return path, sources


def _adapt(state, current, payload, material):
    draft = _object(payload["draft"], "adaptation draft")
    path, sources = _checked_path_material(state, current, draft["candidate_ref"], material)
    previous = _latest_adaptation(current, path)
    adaptation = build_adaptation(current["stage1"], path["selection"], material, draft,
                                  previous=previous["record"] if previous else None, rechecked_view=sources.view)
    bindings = _adaptation_bindings(state, sources, adaptation)
    external = explore._external_sources(state, payload)
    if previous and previous["record"] == adaptation:
        previous["external_sources"].extend(row for row in external if row not in previous["external_sources"])
    else:
        path["adaptations"].append({"record": adaptation, "bindings": bindings,
                                    "saved_revision": state["revision"] + 1, "external_sources": external})


def _design(state, current, payload):
    candidate_ref = next((ref for ref in (current["selection"] or {}).get("candidate_refs", [])
                          if current["paths"][ref["id"]]["adaptations"]
                          and current["paths"][ref["id"]]["adaptations"][-1]["record"]["adaptation_ref"]
                          == payload["adaptation_ref"]), None)
    path = _path(state, current, candidate_ref)
    row = _latest_adaptation(current, path)
    if _review(row["bindings"], row["saved_revision"], latest_adoption(state)):
        raise ValueError("Recheck the selected adaptation's evidence before designing an experiment")
    adaptation = row["record"]
    previous = _latest_experiment(current, path, adaptation)
    plan = build_experiment_plan(current["stage1"], path["selection"], adaptation, payload["resources"],
                                 payload["draft"], previous=previous, current_view_id=adaptation["view_id"])
    if plan != previous:
        path["experiments"].append(plan)


def progress(state):
    """Return the current phase and checked revisions for the active center."""
    center = _center(state)
    if not center.get("transfer_rounds"):
        return None
    current = _round(state)
    stage = current["stage1"]
    _check_stage(stage)
    if current["selection"] is not None:
        selected_candidates(stage, current["selection"])
    adoption = latest_adoption(state)
    paths = []
    for ident, path in current["paths"].items():
        row = _latest_adaptation(current, path)
        adaptation = row["record"] if row else None
        plan = _latest_experiment(current, path, adaptation) if row else None
        review = candidate_review(current, ident, adoption)
        if row:
            review.extend(_review(row["bindings"], row["saved_revision"], adoption))
        phase = "adapting"
        if review:
            phase = "needs_review"
        elif adaptation is not None:
            phase = {"ready_for_design": "designing", "alternate_scope": "alternate_scope",
                     "blocked": "blocked"}[adaptation["status"]]
            if plan is not None:
                phase = "awaiting_resources" if plan["status"] == "draft" else "design_ready"
        candidate_ref = next(ref for ref in path["selection"]["candidate_refs"] if ref["id"] == ident)
        paths.append({"candidate_ref": candidate_ref, "selection_ref": path["selection"]["selection_ref"],
                      "phase": phase, "adaptation_ref": adaptation["adaptation_ref"] if row else None,
                      "experiment_ref": plan["experiment_ref"] if plan else None, "review": review})
    current_refs = [] if current["choosing"] else current["selection"]["candidate_refs"]
    by_id = {row["candidate_ref"]["id"]: row for row in paths}
    phases = {by_id[ref["id"]]["phase"] for ref in current_refs}
    if not phases:
        phase = stage["stage"]
    elif len(phases) == 1:
        phase, = phases
    else:
        phase = "paths_in_progress"
    return {
        "mode": "explore" if center.get("transfer_paused", False) else "transfer",
        "phase": phase, "task_ref": stage["task_ref"], "candidate_set_ref": stage["candidate_set_ref"],
        "displayed_candidate_refs": stage["displayed_candidate_refs"], "selected_candidate_refs": current_refs,
        "candidate_review": {row["id"]: review for row in stage["candidates"]
                             if (review := candidate_review(current, row["id"], adoption))},
        "paths": paths,
    }


def apply_event(workspace, session_id, event, *, material=None):
    """Validate C payloads and commit through the exploration revision lock."""
    kind, payload = event["kind"], event["payload"]
    if (kind not in EVENT_FIELDS or not isinstance(payload, dict)
            or set(payload) - (EVENT_FIELDS[kind] | {"turn_id"})):
        raise ValueError("Unsupported transfer event or payload fields")
    explore._text(payload.get("turn_id"), "turn_id")
    if "reason" in payload:
        explore._text(payload["reason"], "reason")
    uses_material = kind in ("transfer_screen", "transfer_adapt")
    if material is not None and not uses_material:
        raise ValueError("Only transfer screening and adaptation use a material file")

    def transition(state, payload, now, directory):
        if uses_material and material is None:
            raise ValueError("Transfer screening and adaptation require current A materials")
        if kind == "transfer_screen":
            _screen(state, payload, material)
            return progress(state)
        current = _round(state)
        center = _center(state)
        if center.get("transfer_paused", False) and kind != "transfer_resume":
            raise ValueError("Resume transfer in this center before proceeding")
        if kind == "transfer_select":
            decision = _object(payload["decision"], "displayed decision")
            if decision.get("kind") != "displayed" or decision.get("turn_id") != payload["turn_id"]:
                raise ValueError("Selection needs a displayed choice bound to this user turn")
            _select(current, decision, latest_adoption(state))
        elif kind == "transfer_adapt":
            _adapt(state, current, payload, material)
        elif kind == "transfer_design":
            _design(state, current, payload)
        elif kind == "transfer_return":
            current["choosing"] = True
        else:
            center["transfer_paused"] = kind == "transfer_pause"
        return {**progress(state), **explore._fields(payload, ("reason",))}

    return explore._commit_event(workspace, session_id, event, material, transition)


def prior_work(workspace, session_id, expected_revision, material, library, draft, question, protocol, *, limit=16):
    state = explore.get_session(workspace, session_id)
    if state["revision"] != explore._revision(expected_revision):
        raise ValueError("Revision conflict. Read the exploration session before searching again")
    if _center(state).get("transfer_paused", False):
        raise ValueError("Resume transfer in this center before proceeding")
    current = _round(state)
    candidate_ref = _object(draft, "adaptation draft")["candidate_ref"]
    path, sources = _checked_path_material(state, current, candidate_ref, material)
    return search_adaptation_prior_work(current["stage1"], path["selection"], material, library, draft,
                                        question, protocol, limit=limit, rechecked_view=sources.view)


def add_commands(commands):
    command = commands.add_parser("transfer", help="Screen and develop cross-direction research paths (C)")
    actions = command.add_subparsers(dest="transfer_action", required=True)
    get = actions.add_parser("get", help="Resume C in an existing A exploration")
    get.add_argument("session_id")
    get.add_argument("--online-scope", type=Path)
    report = actions.add_parser("report", help="Write the current C report to the shared artifact index")
    report.add_argument("session_id")
    report.add_argument("--expected-revision", type=int, required=True)
    report.add_argument("--event-id")
    search = actions.add_parser("prior-work", help="Retrieve local R5 leads for one selected variant")
    search.add_argument("session_id")
    search.add_argument("--expected-revision", type=int, required=True)
    search.add_argument("--material", type=Path, required=True)
    search.add_argument("--draft", type=Path, required=True)
    search.add_argument("--question", required=True)
    search.add_argument("--protocol", type=Path, required=True)
    search.add_argument("--limit", type=int, default=16)
    for parser in (get, report):
        parser.set_defaults(transfer_handler=handle)


def handle(args):
    if args.transfer_action == "report":
        return explore.write_report(args.workspace, args.session_id, expected_revision=args.expected_revision,
                                    event_id=args.event_id, kind="transfer_report")
    state = explore.get_session(args.workspace, args.session_id)
    current = _center(state).get("transfer_rounds", [])
    adoption = latest_adoption(state)
    return {**explore._fields(state, ("session_id", "revision", "active_center_id", "active_view_id",
                                      "active_withdrawals_sha256")),
            "schema_version": 1, "context": explore.context(state, args.workspace),
            "progress": progress(state), "round": current[-1] if current else None,
            "last_adoption_revision": adoption["revision"] if adoption else None,
            "online_access": explore.online_access(state, explore._read(args.online_scope))
            if args.online_scope is not None else None}
