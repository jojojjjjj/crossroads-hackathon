"""Persist the visible state of a local research exploration."""

import argparse
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import UUID, uuid4, uuid5

from records import fingerprint, strict_loads
from sources import atomic_write, digest, write_json


SCHEMA_VERSION = 1
VIEW_FIELDS = ("id", "version", "cutoff", "release_sha256", "local_catalog_sha256", "graph_sha256",
               "projection_snapshot_id", "base_view_id", "effective_withdrawals_sha256",
               "effective_withdrawal_count", "coverage", "draft_snapshot")
SOURCE_FIELDS = ("paper_id", "document_id", "version", "sha256", "source_url", "locator", "page", "anchor")
SYNTHESIS_FIELDS = ("schema_version", "view_id", "question", "scope", "locale", "routes", "claims",
                    "branches", "gaps")
EVENT_FIELDS = {
    "record_progress": {"synthesis", "displayed_route_ids", "selected_route_id", "next", "summary",
                        "resolved_gap_ids", "online_scope", "external_sources"},
    "enter_branch": {"branch_id", "reason"},
    "return": {"reason"},
    "set_online_access": {"decision", "scope"},
    "adopt_view": {"reason"},
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    return value


def _fields(row, names):
    return {name: row[name] for name in names if name in row}


def _uuid(value, field):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError(f"Expected a canonical UUID for {field}")
    return value


def _revision(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected_revision must be a nonnegative integer")
    return value


def _child(parent, name):
    path = parent / name
    if path.is_symlink():
        raise ValueError(f"Exploration paths cannot be symlinks ({name})")
    return path


def _root(workspace):
    if workspace is None:
        raise ValueError("Choose a personal research directory with --workspace")
    return _child(Path(workspace).resolve(), "explorations")


def _directory(workspace, session_id):
    return _child(_root(workspace), _uuid(session_id, "session_id"))


def _read(path):
    return strict_loads(path.read_text(encoding="utf-8"))


def _load(directory):
    path = _child(directory, "session.json")
    if path.exists() and not path.is_file():
        raise ValueError("Session record must be a regular file")
    state = _read(path)
    if (not isinstance(state, dict) or state.get("schema_version") != SCHEMA_VERSION
            or state.get("session_id") != directory.name):
        raise ValueError("Session file has an unsupported schema or a different identity")
    return state


@contextmanager
def _locked(directory):
    import fcntl

    if not directory.is_dir():
        raise FileNotFoundError(f"Exploration session {directory.name} does not exist")
    with _child(directory, ".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _pin_key(source):
    return ("evidence", source["id"]) if "id" in source else ("document", source["document_id"])


def _node_ref(ref):
    return {name: ref[name] for name in ("kind", "id", "view_id")}


def _node_key(ref):
    return ref["kind"], ref["id"], ref["view_id"]


def _evidence_key(ref):
    return ref["id"], ref["view_id"]


def _evidence_ref(ref):
    return _fields(ref, ("id", "view_id"))


def _relation_key(ref):
    return (ref["kind"], _node_key(ref["subject"])[:2], _node_key(ref["object"])[:2],
            tuple(sorted(ref["assertion_ids"])))


def _relation_ref(edge):
    return _fields(edge, ("kind", "subject", "object", "assertion_ids", "id"))


class MaterialSources:
    """Keep original bindings for cited material without storing the retrieval bundle."""

    def __init__(self, material):
        if not isinstance(material, dict) or material.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("A version 1 MaterialBundle is required")
        self.view = _fields(material["view"], VIEW_FIELDS)
        self.view_id = _text(self.view.get("id"), "material view ID")
        draft = self.view.get("draft_snapshot") or {}
        if "draft_snapshot" in self.view:
            self.view["draft_snapshot"] = _fields(draft, ("id", "status", "withdrawals_sha256", "withdrawal_count"))
        filtered = any(issue["code"] == "withdrawals_changed" for issue in material.get("issues", []))
        self.withdrawals_sha256 = self.view.get("effective_withdrawals_sha256")
        if filtered and self.withdrawals_sha256 is None:
            self.withdrawals_sha256 = draft.get("withdrawals_sha256")
        if filtered and not self.withdrawals_sha256:
            raise ValueError("Material filtered by newer withdrawals needs a bound withdrawal snapshot")
        self.evidence = {
            _evidence_key(row): _fields(row, ("id", "view_id", *SOURCE_FIELDS, "verification"))
            for row in material["evidence"]
        }
        self.nodes = {_node_key(row["ref"]): row for row in material["nodes"]}
        self.edges = {}
        for edge in material.get("edges", []):
            self.edges.setdefault(_relation_key(edge), []).append(edge)
        self.documents = {}
        for row in material["nodes"]:
            if row["ref"]["kind"] == "Document" and row["ref"]["view_id"] == self.view_id:
                pin = {**_fields(row["fields"], SOURCE_FIELDS), "document_id": row["ref"]["id"]}
                for paper_id in row["paper_ids"]:
                    self.documents.setdefault(paper_id, []).append(pin)
        self.withdrawn_nodes = set()
        self.withdrawn_evidence = set()
        for issue in material.get("issues", []):
            if issue["code"] == "withdrawn" or issue["code"].endswith("_withdrawn"):
                for ref in issue.get("refs", []):
                    self.withdrawn_nodes.add((ref["kind"], ref["id"]))
                    if ref["kind"] == "Evidence":
                        self.withdrawn_evidence.add(ref["id"])

    def relation(self, ref):
        candidates = [edge for edge in self.edges.get(_relation_key(ref), ())
                      if "id" not in ref or ref["id"] == edge.get("id")]
        if len(candidates) != 1:
            return None
        edge, = candidates
        # Compare the selected relation's provenance after the endpoints' view IDs change.
        fields = _fields(edge, ("id", "review_status", "direction", "source", "paper_id", "mechanism_id"))
        endpoints = [(_node_key(item["endpoint"])[:2], sorted(item["evidence_ids"]),
                      sorted(fingerprint(row) for row in item.get("evidence", [])))
                     for item in edge.get("evidence_by_endpoint", [])]
        return {"ref": _relation_ref(edge),
                "binding_sha256": fingerprint([fields, sorted(endpoints)])}

    def node(self, key):
        row = self.nodes.get(key)
        if row is None:
            return None
        fields = row["fields"]
        refs = [_fields(item, ("id", *SOURCE_FIELDS)) for evidence_id in row["evidence_ids"]
                if (item := self.evidence.get((evidence_id, key[2]))) is not None]
        if key[2] == self.view_id:
            docs = {pin["document_id"]: pin for paper_id in row["paper_ids"]
                    for pin in self.documents.get(paper_id, ())}
            refs.extend(docs[key] for key in sorted(docs))
        original = _fields(fields, SOURCE_FIELDS)
        source_url = fields.get("source_url") or fields.get("version_url") or fields.get("url")
        if source_url:
            original["source_url"] = source_url
        return {"ref": _node_ref(row["ref"]), "paper_ids": sorted(set(row["paper_ids"])),
                "review_status": row["review_status"], "record_sha256": fingerprint(fields),
                "label": fields.get("title") or fields.get("name") or row["ref"]["id"],
                **original, "sources": refs, "evidence_ids": sorted(set(row["evidence_ids"]))}


def _remember_view(state, view):
    old = state["views"].get(view["id"])
    if old is not None:
        # Coverage and draft query details can vary within one release view.
        pin_fields = set(VIEW_FIELDS) - {"coverage", "draft_snapshot"}
        if _fields(old, pin_fields) != _fields(view, pin_fields):
            raise ValueError("Material view ID has conflicting snapshot fingerprints")
    else:
        state["views"][view["id"]] = view


def _remember_sources(state, material, node_refs, evidence_refs):
    nodes = {_node_key(row["ref"]): row for row in state["source_refs"]["nodes"]}
    evidence = {_evidence_key(row): row for row in state["source_refs"]["evidence"]}
    pins = {(row["ref"]["view_id"], _pin_key(source)): source for row in nodes.values() for source in row["sources"]}
    pins.update(((row["view_id"], _pin_key(row)), _fields(row, ("id", *SOURCE_FIELDS))) for row in evidence.values())

    def remember_pin(view_id, source):
        key = view_id, _pin_key(source)
        if pins.setdefault(key, source) != source:
            raise ValueError(f"Source fingerprint or location changed within the same view ({key[1][1]})")

    for ref in node_refs:
        key = _node_key(ref)
        row = material.node(key)
        if row is None:
            raise ValueError(f"Node reference is missing from material ({ref['id']})")
        for source in row["sources"]:
            remember_pin(ref["view_id"], source)
        previous = nodes.get(key)
        if previous is None:
            nodes[key] = row
        else:
            # Query limits change which users and witnesses are returned for a shared mechanism.
            visible = ["paper_ids", "evidence_ids"] if ref["kind"] == "Mechanism" else ["evidence_ids"]
            variable = {"sources", *visible}
            if _fields(row, set(row) - variable) != _fields(previous, set(previous) - variable):
                raise ValueError(f"Node changed within the same view ({ref['id']})")
            for field in visible:
                previous[field] = sorted(set(previous[field]) | set(row[field]))
            for source in row["sources"]:
                if source not in previous["sources"]:
                    previous["sources"].append(source)
    for ref in evidence_refs:
        key = _evidence_key(ref)
        row = material.evidence.get(key)
        if row is None:
            raise ValueError(f"Evidence reference is missing from material ({ref['id']})")
        if key in evidence and evidence[key] != row:
            raise ValueError(f"Evidence changed within the same view ({ref['id']})")
        remember_pin(ref["view_id"], _fields(row, ("id", *SOURCE_FIELDS)))
        evidence[key] = row
    state["source_refs"].update(nodes=list(nodes.values()), evidence=list(evidence.values()))


def _center(question, scope, constraints, view_id, refs):
    return {"id": str(uuid4()), "question": question, "scope": scope, "constraints": constraints,
            "view_id": view_id, "entry_refs": refs, "synthesis": None, "previous_syntheses": [],
            "displayed_route_ids": [], "gaps": [], "next": [], "external_sources": [],
            "review": {"view_id": view_id, "claim_ids": [], "route_ids": []}}


def init_session(workspace, material, question, *, scope=None, locale=None):
    sources = MaterialSources(material)
    question = _text(question, "question")
    request = material["request"]
    if locale is None:
        locale = request.get("locale", "zh")
    if locale not in ("zh", "en"):
        raise ValueError("locale must be zh or en")
    entries = [({"kind": "ref", "ref": _fields(entry["ref"], ("kind", "id", "view_id"))}
                if entry["kind"] == "ref" else _fields(entry, ("kind", "text"))) for entry in request.get("entries", [])]
    refs = [_node_ref(ref) for resolution in material["resolved"] if resolution["status"] == "exact"
            for ref in resolution["refs"] if _node_key(ref) in sources.nodes]
    center = _center(question, question if scope is None else scope, request.get("constraints", []),
                     sources.view_id, refs)
    now = _now()
    state = {"schema_version": SCHEMA_VERSION, "session_id": str(uuid4()), "revision": 0,
             "created_at": now, "updated_at": now, "locale": locale, "initial_question": question,
             "initial_entries": entries, "active_view_id": sources.view_id, "views": {},
             "active_withdrawals_sha256": sources.withdrawals_sha256,
             "active_center_id": center["id"], "centers": {center["id"]: center},
             "return_stack": [], "branches": {}, "history": [],
             "source_refs": {"nodes": [], "evidence": [], "relations": []},
             "online_decisions": [], "artifacts": []}
    _remember_view(state, sources.view)
    _remember_sources(state, sources, refs, [])
    directory = _directory(workspace, state["session_id"])
    directory.mkdir(parents=True)
    write_json(_child(directory, "session.json"), state)
    return state


def get_session(workspace, session_id):
    """Resume from a committed revision without touching any workspace file."""
    return _load(_directory(workspace, session_id))


def _scope(scope):
    if isinstance(scope, str):
        return {"purpose": _text(scope, "online scope")}
    if not isinstance(scope, dict) or set(scope) - {"purpose", "urls"}:
        raise ValueError("Online scope needs a purpose and optionally a list of URLs")
    result = {"purpose": _text(scope.get("purpose"), "online scope purpose")}
    if "urls" in scope:
        if not isinstance(scope["urls"], list) or not scope["urls"]:
            raise ValueError("A URL-bound scope needs at least one URL")
        result["urls"] = sorted({_source_url(url) for url in scope["urls"]})
    return result


def online_access(state, scope):
    """Return the latest exact decision for the active center, or None for local-only."""
    scope = _scope(scope)
    return next((row for row in reversed(state["online_decisions"])
                 if row["center_id"] == state["active_center_id"] and row["scope"] == scope), None)


def _set_online_access(state, payload, now):
    decision = payload.get("decision")
    if decision not in ("granted", "declined"):
        raise ValueError("Online decision must be granted or declined")
    row = {"decision": decision, "scope": _scope(payload.get("scope")),
           "turn_id": _text(payload.get("turn_id"), "turn_id"), "decided_at": now,
           "center_id": state["active_center_id"]}
    state["online_decisions"].append(row)
    return row


def _source_url(value):
    value = _text(value, "source URL")
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or any(char.isspace() for char in value):
        raise ValueError("External sources need an HTTP(S) URL")
    return value


def _external_sources(state, payload):
    sources = payload.get("external_sources", [])
    if not isinstance(sources, list):
        raise ValueError("external_sources must be a list of source records")
    if not sources:
        return []
    decision = online_access(state, payload.get("online_scope"))
    if decision is None or decision["decision"] != "granted":
        raise ValueError("External source records need an online grant for this center and scope")
    urls = decision["scope"].get("urls")
    records = []
    for source in sources:
        url = _source_url(source.get("url"))
        if urls is not None and url not in urls:
            raise ValueError("External source URL is outside the granted scope")
        retrieved_at = _text(source.get("retrieved_at"), "retrieved_at")
        if datetime.fromisoformat(retrieved_at).tzinfo is None:
            raise ValueError("retrieved_at needs a time zone")
        records.append({"url": url, "retrieved_at": retrieved_at,
                        "version": _text(source.get("version"), "source version"),
                        "status": _text(source.get("status"), "reading status"),
                        "scope": decision["scope"], "decision_turn_id": decision["turn_id"]})
    return records


def center_items(center, field):
    """Return the latest visible item for each stable ID with its original synthesis."""
    syntheses = center["previous_syntheses"] + ([center["synthesis"]] if center["synthesis"] else [])
    return {item["id"]: (synthesis, item) for synthesis in syntheses for item in synthesis[field]}


def _selected_sources(synthesis):
    nodes = [ref for claim in synthesis["claims"] for ref in claim["refs"]]
    nodes.extend(ref for branch in synthesis["branches"] for ref in branch["refs"])
    evidence = [ref for claim in synthesis["claims"] for ref in claim["evidence_refs"]]
    for route in synthesis["routes"]:
        for rep in route["representatives"]:
            nodes.append(rep["paper_ref"])
            evidence.extend({"view_id": rep["paper_ref"]["view_id"], "id": item}
                            for item in rep["evidence_ids"])
    return nodes, evidence


def _check_synthesis(material, synthesis):
    try:
        from explore_routes import validate_synthesis
    except ModuleNotFoundError as error:
        if error.name != "explore_routes":
            raise
        raise RuntimeError("Recording progress needs the A2 explore_routes validator") from error
    result = validate_synthesis(material, synthesis)
    if result.get("valid") is not True:
        raise ValueError(f"Synthesis did not pass the A2 validator ({result.get('issues', result.get('errors', []))})")


def _record_progress(state, payload, material):
    sources = MaterialSources(material)
    synthesis = payload["synthesis"]
    if (sources.view_id != state["active_view_id"] or synthesis["view_id"] != sources.view_id
            or sources.withdrawals_sha256 != state["active_withdrawals_sha256"]):
        raise ValueError("Progress needs material from the active view and withdrawal snapshot. Record adopt_view first")
    if synthesis["locale"] != state["locale"]:
        raise ValueError("Synthesis locale differs from the session locale")
    _check_synthesis(material, synthesis)
    synthesis = _fields(synthesis, SYNTHESIS_FIELDS)
    center = state["centers"][state["active_center_id"]]
    old_routes = center_items(center, "routes")
    new_routes = [route["id"] for route in synthesis["routes"]]
    for other in state["centers"].values():
        if other["id"] != center["id"] and set(new_routes).intersection(center_items(other, "routes")):
            raise ValueError("Route IDs are unique within a session")
    displayed = payload.get("displayed_route_ids", new_routes or center["displayed_route_ids"])
    if (not isinstance(displayed, list) or len(displayed) != len(set(displayed))
            or set(displayed) - (set(old_routes) | set(new_routes))):
        raise ValueError("Display order must use distinct route IDs from the active center")
    selected = payload.get("selected_route_id")
    if selected is not None and selected not in center["displayed_route_ids"]:
        raise ValueError("The selected route was not in the previous display order")
    _remember_view(state, sources.view)
    node_refs, evidence_refs = _selected_sources(synthesis)
    relations = state["source_refs"]["relations"]
    for claim in synthesis["claims"]:
        if relation := claim.get("relation"):
            binding = sources.relation(relation)
            if binding is None:
                raise ValueError("The validated claim's relation is missing from material")
            if binding not in relations:
                relations.append(binding)
            for assertion_id in relation["assertion_ids"]:
                key = ("Assertion", assertion_id, sources.view_id)
                if key in sources.nodes:
                    node_refs.append(sources.nodes[key]["ref"])
    _remember_sources(state, sources, node_refs, evidence_refs)
    for branch in synthesis["branches"]:
        previous = state["branches"].get(branch["id"])
        if previous is None:
            state["branches"][branch["id"]] = {**_fields(branch, ("id", "question", "reason", "refs")),
                                               "view_id": sources.view_id, "source_center_id": center["id"],
                                               "target_center_id": None}
        elif previous["source_center_id"] != center["id"] or previous["question"] != branch["question"]:
            raise ValueError("Branch ID already identifies another choice")
    if center["synthesis"] is not None:
        center["previous_syntheses"].append(center["synthesis"])
    gaps = {gap["id"]: gap for gap in center["gaps"]}
    resolved_gaps = payload.get("resolved_gap_ids", [])
    if not isinstance(resolved_gaps, list) or any(not isinstance(item, str) for item in resolved_gaps):
        raise ValueError("resolved_gap_ids must be a list of gap IDs")
    for gap_id in resolved_gaps:
        if gap_id not in gaps:
            raise ValueError(f"Unknown gap ({gap_id})")
        del gaps[gap_id]
    gaps.update((gap["id"], gap) for gap in synthesis["gaps"])
    center.update(synthesis=synthesis, question=synthesis["question"], scope=synthesis["scope"],
                  view_id=synthesis["view_id"], displayed_route_ids=displayed, gaps=list(gaps.values()),
                  external_sources=center["external_sources"] + _external_sources(state, payload))
    if "next" in payload:
        if not isinstance(payload["next"], list):
            raise ValueError("next must be a list of visible follow-up strings")
        center["next"] = [_text(item, "follow-up") for item in payload["next"]]
    review = center["review"]
    new_claims = {claim["id"] for claim in synthesis["claims"]}
    review["claim_ids"] = [claim for claim in review["claim_ids"] if claim not in new_claims]
    review["route_ids"] = [route for route in review["route_ids"] if route not in new_routes]
    return {"question": center["question"], "displayed_route_ids": displayed, "gap_ids": list(gaps),
            **_fields(payload, ("selected_route_id", "summary"))}


def _enter_branch(state, payload):
    branch = state["branches"].get(payload.get("branch_id"))
    source = state["active_center_id"]
    if branch is None or branch["source_center_id"] != source:
        raise ValueError("Choose a branch offered by the active center")
    if branch["target_center_id"] is None:
        center = _center(branch["question"], branch["question"], state["centers"][source]["constraints"],
                         state["active_view_id"], branch["refs"])
        state["centers"][center["id"]] = center
        branch["target_center_id"] = center["id"]
    state["return_stack"].append(source)
    state["active_center_id"] = branch["target_center_id"]
    return {"branch_id": branch["id"], "from_center_id": source,
            "question": branch["question"], "reason": payload.get("reason", branch["reason"])}


def _return(state, payload):
    if not state["return_stack"]:
        raise ValueError("There is no earlier center to return to")
    source = state["active_center_id"]
    target = state["return_stack"].pop()
    state["active_center_id"] = target
    return {"from_center_id": source, "question": state["centers"][target]["question"],
            **_fields(payload, ("reason",))}


def _binding_status(old, new, *, withdrawn, exclude):
    if withdrawn:
        return "withdrawn"
    if new is None:
        return "unresolved"
    if _fields(old, set(old) - exclude) != _fields(new, set(new) - exclude):
        return "changed"
    new_pins = {_pin_key(pin): pin for pin in new.get("sources", ())}
    missing = False
    for pin in old.get("sources", ()):
        current = new_pins.get(_pin_key(pin))
        if current is None:
            missing = True
        elif current != pin:
            return "changed"
    return "unresolved" if missing else "unchanged"


def _rebindings(state, sources):
    node_status, evidence_status, relation_status, changes = {}, {}, {}, []
    for row in state["source_refs"]["nodes"]:
        ref = row["ref"]
        kind, node_id, view_id = _node_key(ref)
        new = sources.node((kind, node_id, sources.view_id))
        withdrawn = ((kind, node_id) in sources.withdrawn_nodes
                     or new is not None and new["review_status"] == "withdrawn")
        status = _binding_status(row, new, withdrawn=withdrawn,
                                 exclude={"ref", "sources", "paper_ids", "evidence_ids"})
        if status == "unchanged" and any(set(row[field]) - set(new[field]) for field in ("paper_ids", "evidence_ids")):
            status = "unresolved"
        node_status[(kind, node_id, view_id)] = status
        changes.append({"original": ref, "current": new["ref"] if new and not withdrawn else None,
                        "status": status})
    for row in state["source_refs"]["evidence"]:
        evidence_id, view_id = _evidence_key(row)
        new = sources.evidence.get((evidence_id, sources.view_id))
        verification = new.get("verification") if new else None
        withdrawn = (evidence_id in sources.withdrawn_evidence or verification == "withdrawn"
                     or isinstance(verification, dict) and verification.get("status") == "withdrawn")
        status = _binding_status(row, new, withdrawn=withdrawn, exclude={"view_id"})
        evidence_status[(evidence_id, view_id)] = status
        changes.append({"original": _evidence_ref(row), "current": _evidence_ref(new) if new and not withdrawn else None,
                        "status": status})
    for row in state["source_refs"]["relations"]:
        ref = row["ref"]
        new = sources.relation(ref)
        withdrawn = any(("Assertion", item) in sources.withdrawn_nodes for item in ref["assertion_ids"])
        status = _binding_status(row, new, withdrawn=withdrawn, exclude={"ref"})
        key = ref["subject"]["view_id"], _relation_key(ref)
        relation_status.setdefault(key, {})[ref.get("id")] = status
        changes.append({"original": ref, "current": new["ref"] if new and not withdrawn else None,
                        "status": status})
    return node_status, evidence_status, relation_status, changes


def _adopt_view(state, payload, material):
    sources = MaterialSources(material)
    _remember_view(state, sources.view)
    before = state["active_view_id"]
    previous_withdrawals = state["active_withdrawals_sha256"]
    node_status, evidence_status, relation_status, changes = _rebindings(state, sources)

    def needs_review(view_id, nodes, evidence):
        if not nodes and not evidence:
            return view_id != sources.view_id
        return (any(node_status.get(_node_key(ref)) != "unchanged" for ref in nodes)
                or any(evidence_status.get(_evidence_key(ref)) != "unchanged" for ref in evidence))

    def claim_needs_review(synthesis, claim):
        if relation := claim.get("relation"):
            key = synthesis["view_id"], _relation_key(relation)
            statuses = relation_status.get(key, {})
            if "id" in relation:
                if statuses.get(relation["id"]) != "unchanged":
                    return True
            elif list(statuses.values()) != ["unchanged"]:
                return True
        return needs_review(synthesis["view_id"], claim["refs"], claim["evidence_refs"])

    for center in state["centers"].values():
        claims = [claim["id"] for synthesis, claim in center_items(center, "claims").values()
                  if claim_needs_review(synthesis, claim)]
        routes = []
        for synthesis, route in center_items(center, "routes").values():
            reps = route["representatives"]
            supported_by = set(route["claim_ids"])
            if (any(claim_needs_review(synthesis, claim)
                    for claim in synthesis["claims"] if claim["id"] in supported_by)
                    or any(needs_review(synthesis["view_id"], [rep["paper_ref"]],
                                        [{"view_id": rep["paper_ref"]["view_id"], "id": evidence_id}
                                         for evidence_id in rep["evidence_ids"]]) for rep in reps)
                    or not (reps or supported_by) and synthesis["view_id"] != sources.view_id):
                routes.append(route["id"])
        center["review"] = {"view_id": sources.view_id, "claim_ids": claims, "route_ids": routes}
    state.update(active_view_id=sources.view_id, active_withdrawals_sha256=sources.withdrawals_sha256)
    return {"from_view_id": before, "to_view_id": sources.view_id, "bindings": changes,
            "from_withdrawals_sha256": previous_withdrawals, "to_withdrawals_sha256": sources.withdrawals_sha256,
            **_fields(payload, ("reason",))}


def _receipt(state, row):
    result = {"schema_version": SCHEMA_VERSION, "session_id": state["session_id"],
              **_fields(row, ("event_id", "revision", "kind", "active_center_id", "active_view_id", "result"))}
    if row["kind"] == "report":
        result["artifact"] = next(item for item in state["artifacts"] if item["id"] == row["result"]["artifact_id"])
    return result


def _commit_event(workspace, session_id, event, material, transition):
    """Serialize a visible transition and keep the original receipt for retries."""
    expected = _revision(event["expected_revision"])
    event_id = _text(event["event_id"], "event_id")
    request_hash = fingerprint(event)
    material_hash = fingerprint(material) if material is not None else None
    directory = _directory(workspace, session_id)
    with _locked(directory):
        state = _load(directory)
        for previous in state["history"]:
            if previous["event_id"] == event_id:
                if (previous["request_sha256"] != request_hash or material_hash is not None
                        and previous["material_sha256"] != material_hash):
                    raise ValueError("Event ID is already bound to different input")
                return _receipt(state, previous)
        if state["revision"] != expected:
            raise ValueError(f"Revision conflict (expected {expected}, found {state['revision']}). Read the session before retrying")
        now = _now()
        result = transition(state, event["payload"], now, directory)
        row = {"event_id": event_id, "kind": event["kind"], "at": now, "revision": expected + 1,
               "request_sha256": request_hash, "material_sha256": material_hash,
               "active_center_id": state["active_center_id"], "active_view_id": state["active_view_id"],
               "result": result, **_fields(event["payload"], ("turn_id",))}
        state["history"].append(row)
        state.update(revision=expected + 1, updated_at=now)
        try:
            write_json(_child(directory, "session.json"), state)
        except OSError:
            if row["kind"] == "report":
                # Publish the file first so every committed index entry has a complete report.
                with suppress(OSError):
                    _artifact_path(directory, result["artifact_id"]).unlink(missing_ok=True)
            raise
        return _receipt(state, row)


def apply_event(workspace, session_id, event, *, material=None):
    if not isinstance(event, dict) or set(event) != {"event_id", "expected_revision", "kind", "payload"}:
        raise ValueError("Use an event with event_id, expected_revision, kind and payload")
    kind = event["kind"]
    if isinstance(kind, str) and kind.startswith("transfer_"):
        from transfer_session import apply_event as apply_transfer

        return apply_transfer(workspace, session_id, event, material=material)
    payload = event["payload"]
    if kind not in EVENT_FIELDS or not isinstance(payload, dict) or set(payload) - (EVENT_FIELDS[kind] | {"turn_id"}):
        raise ValueError("Unsupported exploration event or payload fields")
    if material is not None and kind not in {"record_progress", "adopt_view"}:
        raise ValueError("Only progress and view adoption use a material file")
    for key in ("turn_id", "summary", "reason"):
        if key in payload:
            _text(payload[key], key)

    def transition(state, payload, now, directory):
        if kind == "record_progress":
            return _record_progress(state, payload, material)
        if kind == "enter_branch":
            return _enter_branch(state, payload)
        if kind == "return":
            return _return(state, payload)
        if kind == "set_online_access":
            return _set_online_access(state, payload, now)
        return _adopt_view(state, payload, material)

    return _commit_event(workspace, session_id, event, material, transition)


def _artifact_path(directory, report_id):
    return _child(_child(directory, "reports"), f"{_uuid(report_id, 'report_id')}.md")


def write_report(workspace, session_id, *, expected_revision, event_id=None, kind="direction_report"):
    """Render the saved exploration on an explicit report request."""
    if kind == "direction_report":
        from explore_report import render

        label = "report"
        payload = {}
    elif kind == "transfer_report":
        from transfer_report import render

        label = "transfer report"
        payload = {"artifact_kind": kind}
    else:
        raise ValueError("Unknown exploration report kind")

    session_id = _uuid(session_id, "session_id")
    expected = _revision(expected_revision)
    if event_id is None:
        event_id = str(uuid5(UUID(session_id), f"{label} revision {expected}"))
    event_id = _text(event_id, "event_id")
    report_id = str(uuid5(UUID(session_id), f"report event {event_id}"))
    event = {"event_id": event_id, "expected_revision": expected, "kind": "report", "payload": payload}

    def transition(state, payload, now, directory):
        markdown, index = render(state)
        body = markdown.encode("utf-8")
        path = _artifact_path(directory, report_id)
        atomic_write(path, body)
        state["artifacts"].append({"id": report_id, "kind": kind, "session_id": session_id,
                                   "created_at": now, "updated_at": now, "locale": state["locale"],
                                   "path": f"explorations/{session_id}/reports/{path.name}",
                                   "sha256": digest(body), **index})
        return {"artifact_id": report_id}

    return _commit_event(workspace, session_id, event, None, transition)


def list_artifacts(workspace, session_id=None):
    """Export only committed artifacts and diagnose missing or unreadable files."""
    index = {"schema_version": SCHEMA_VERSION, "artifacts": [], "issues": []}
    try:
        root = _root(workspace)
    except ValueError as error:
        if workspace is None:
            raise
        index["issues"].append({"code": "index_unreadable", "message": str(error)})
        return index
    if session_id is not None:
        names = [_uuid(session_id, "session_id")]
    else:
        try:
            names = []
            for path in sorted(root.iterdir()):
                try:
                    names.append(_uuid(path.name, "session_id"))
                except ValueError:
                    continue
        except FileNotFoundError:
            return index
        except OSError as error:
            index["issues"].append({"code": "index_unreadable", "message": str(error)})
            return index
    for name in names:
        try:
            directory = _child(root, name)
            state = _load(directory)
            entries = state["artifacts"]
            if not isinstance(entries, list):
                raise ValueError("Invalid session artifact list")
        except (OSError, ValueError, KeyError) as error:
            code = "session_missing" if isinstance(error, FileNotFoundError) else "session_unreadable"
            index["issues"].append({"code": code, "session_id": name, "message": str(error)})
            continue
        for artifact in entries:
            try:
                report_id = _uuid(artifact["id"], "report_id")
                expected = f"explorations/{name}/reports/{report_id}.md"
                if artifact["session_id"] != name or artifact["path"] != expected:
                    raise ValueError("Artifact identity disagrees with the session or workspace path")
            except (KeyError, TypeError, ValueError) as error:
                index["issues"].append({"code": "invalid_artifact", "session_id": name, "message": str(error)})
                continue
            try:
                path = _artifact_path(directory, report_id)
                if not path.is_file() and path.exists():
                    raise ValueError("Artifact is not a file")
                if digest(path.read_bytes()) != artifact["sha256"]:
                    raise ValueError("Artifact bytes differ from the committed report")
                if artifact.get("kind") == "transfer_report":
                    from transfer_session import binding_changes, latest_adoption

                    adoption = latest_adoption(state)
                    source_revision = _revision(artifact["source_revision"])
                    if adoption and adoption["revision"] > source_revision:
                        changes = binding_changes(artifact, adoption["result"]["bindings"])
                        if changes:
                            artifact = {**artifact, "status": "partial", "source_review": changes}
            except (OSError, ValueError, KeyError, TypeError) as error:
                status = "missing" if isinstance(error, FileNotFoundError) else "unreadable"
                index["issues"].append({"code": f"artifact_{status}", "session_id": name,
                                        "artifact_id": report_id, "message": str(error)})
                artifact = {**artifact, "status": status}
            index["artifacts"].append(artifact)
    return index


def handoff(workspace, session_id):
    """Supply the common A/C context after a user chooses to switch workflows."""
    return context(get_session(workspace, session_id), workspace)


def context(state, workspace):
    center = state["centers"][state["active_center_id"]]
    refs = list(center["entry_refs"])
    for synthesis, item in center_items(center, "claims").values():
        refs.extend(item["refs"])
    for synthesis, item in center_items(center, "routes").values():
        refs.extend(rep["paper_ref"] for rep in item["representatives"])
    return {"workspace": str(Path(workspace).resolve()), "refs": list({_node_key(ref): ref for ref in refs}.values()),
            "question": center["question"], "constraints": center["constraints"],
            **_fields(state, ("session_id", "revision", "active_center_id", "active_view_id"))}


def add_commands(commands):
    """Register the pack-free explore subcommands on an argparse subparser group."""
    session = commands.add_parser("session", help="Start, resume or update a local exploration")
    actions = session.add_subparsers(dest="session_action", required=True)
    init = actions.add_parser("init")
    init.add_argument("--material", type=Path, required=True)
    init.add_argument("--question", required=True)
    init.add_argument("--scope")
    init.add_argument("--locale", choices=("zh", "en"))
    get = actions.add_parser("get")
    get.add_argument("session_id")
    get.add_argument("--online-scope", type=Path, help="JSON scope to check against existing online decisions")
    apply = actions.add_parser("apply")
    apply.add_argument("session_id")
    apply.add_argument("--event", type=Path, required=True)
    apply.add_argument("--material", type=Path)
    report = commands.add_parser("report", help="Write a Markdown report of the saved exploration")
    report.add_argument("session_id")
    report.add_argument("--expected-revision", type=int, required=True)
    report.add_argument("--event-id")
    artifacts = commands.add_parser("artifacts", help="Read the workspace report index")
    artifacts.add_argument("--session", dest="session_id")
    for name, command in (("init", init), ("get", get), ("apply", apply),
                          ("report", report), ("artifacts", artifacts)):
        command.set_defaults(explore_handler=handle, session_action=name)


def handle(args):
    """Return JSON-ready results for run.py or the standalone CLI."""
    workspace = args.workspace
    if workspace is None:
        raise ValueError("Choose a personal research directory with --workspace")
    action = args.session_action
    if action == "init":
        return init_session(workspace, _read(args.material), args.question, scope=args.scope, locale=args.locale)
    if action == "get":
        state = get_session(workspace, args.session_id)
        if args.online_scope is not None:
            state["online_access"] = online_access(state, _read(args.online_scope))
        return state
    if action == "apply":
        return apply_event(workspace, args.session_id, _read(args.event),
                           material=_read(args.material) if args.material else None)
    if action == "report":
        return write_report(workspace, args.session_id, expected_revision=args.expected_revision, event_id=args.event_id)
    return list_artifacts(workspace, args.session_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    add_commands(parser.add_subparsers(required=True))
    args = parser.parse_args()
    try:
        print(json.dumps(args.explore_handler(args), ensure_ascii=False, indent=2, allow_nan=False))
    except (KeyError, OSError, TypeError, ValueError, RuntimeError) as error:
        print(f"Exploration failed ({error})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
