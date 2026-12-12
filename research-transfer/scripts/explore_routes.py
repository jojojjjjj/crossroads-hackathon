"""Check that a research synthesis cites its selected material bundle."""

import argparse
import json
from pathlib import Path
import sys

from records import strict_loads


PAPER_FACTS = {"Paper", "Method", "Finding", "Document", "Evidence"}
CONTEXT_RELATIONS = {"CITES", "SAME_PAPER_CONTEXT"}
ASSERTION_COUNTS = {"MODIFIES": (1,), "BUILDS_ON": (1,), "USES_MECHANISM": (1,),
                    "SHARED_MECHANISM": (2,), "SAME_PAPER_CONTEXT": (0,), "CITES": (0, 1)}
SOURCE_FIELDS = ("paper_id", "document_id", "version", "sha256", "source_url", "locator")


def _object(value, path):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    return value


def _text(row, path, *fields):
    _object(row, path)
    for field in fields:
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError(f"{path}.{field} must be nonempty text")


def _array(row, field, path):
    value = row.get(field)
    if not isinstance(value, list):
        raise ValueError(f"{path}.{field} must be an array")
    return value


def _strings(row, field, path):
    values = _array(row, field, path)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError(f"{path}.{field} must contain nonempty text")
    return values


def _node_key(ref, path):
    _text(ref, path, "kind", "id", "view_id")
    return ref["kind"], ref["id"], ref["view_id"]


def _evidence_key(ref, path):
    _text(ref, path, "view_id", "id")
    return ref["view_id"], ref["id"]


def _index(rows, path, key):
    index = {}
    for i, row in enumerate(rows):
        entry_path = f"{path}[{i}]"
        identity = key(_object(row, entry_path), entry_path)
        if identity in index:
            raise ValueError(f"{entry_path} duplicates {identity!r}")
        index[identity] = row
    return index


def _row_id(row, path):
    _text(row, path, "id")
    return row["id"]


def _edge_key(edge, path):
    _text(edge, path, "kind")
    assertions = _strings(edge, "assertion_ids", path)
    if len(assertions) != len(set(assertions)):
        raise ValueError(f"{path}.assertion_ids contains duplicates")
    return (edge["kind"], _node_key(edge.get("subject"), f"{path}.subject"),
            _node_key(edge.get("object"), f"{path}.object"), frozenset(assertions))


def _material_node_key(node, path):
    _text(node, path, "review_status")
    _strings(node, "paper_ids", path)
    _strings(node, "evidence_ids", path)
    _object(node.get("fields"), f"{path}.fields")
    return _node_key(node.get("ref"), f"{path}.ref")


class _MaterialRefs:
    def __init__(self, material, view_id):
        self.view_id = view_id
        self.nodes = _index(_array(material, "nodes", "material"), "material.nodes", _material_node_key)
        self.evidence = _index(_array(material, "evidence", "material"), "material.evidence", _evidence_key)
        self.edges = _array(material, "edges", "material")

    def node(self, ref, path):
        key = _node_key(ref, path)
        if key[-1] != self.view_id or key not in self.nodes:
            raise ValueError(f"{path} does not bind to a material node in view {self.view_id}: {key!r}")
        return self.nodes[key]

    def witness(self, ref, path):
        key = _evidence_key(ref, path)
        if key[0] != self.view_id or key not in self.evidence:
            raise ValueError(f"{path} does not bind to material evidence in view {self.view_id}: {key!r}")
        witness = self.evidence[key]
        _text(witness, f"material evidence {key[1]}", *SOURCE_FIELDS)
        if witness.get("verification") != "verified":
            raise ValueError(f"{path} is not a verified source witness: {key[1]}")
        for field in (*SOURCE_FIELDS, "page", "anchor", "verification"):
            if field in ref and ref[field] != witness.get(field):
                raise ValueError(f"{path}.{field} differs from the material witness: {key[1]}")
        return witness


def _owned_by(node, witness):
    ref = node["ref"]
    if witness["paper_id"] not in node.get("paper_ids", ()):
        return False
    if ref["kind"] == "Paper":
        return ref["id"] == witness["paper_id"]
    if ref["kind"] == "Document":
        return ref["id"] == witness["document_id"] and all(
            witness[field] == node["fields"].get(field) for field in ("version", "sha256"))
    if ref["kind"] == "Evidence":
        return ref["id"] == witness["id"]
    return True


def _attached_witnesses(node, witnesses):
    kind = node["ref"]["kind"]
    ids = node.get("evidence_ids", ())
    return {witness["id"] for witness in witnesses if _owned_by(node, witness)
            and (kind in {"Paper", "Document", "Evidence"} or witness["id"] in ids)}


def _relation_endpoint_evidence(edge, endpoint, witnesses):
    endpoint_id = _node_key(endpoint["ref"], "relationship endpoint")
    attached = set()
    for row in _array(edge, "evidence_by_endpoint", "material edge"):
        _object(row, "material edge evidence endpoint")
        if _node_key(row.get("endpoint"), "material edge evidence endpoint") == endpoint_id:
            attached.update(_strings(row, "evidence_ids", "material edge evidence endpoint"))
    return {witness["id"] for witness in witnesses
            if witness["id"] in attached and _owned_by(endpoint, witness)}


def _assertion_sources(edge, nodes, path):
    subject, target = edge["subject"], edge["object"]
    if edge["kind"] == "SHARED_MECHANISM":
        _text(edge, "material shared mechanism", "mechanism_id")
        expected = [("USES_MECHANISM", endpoint["id"], edge["mechanism_id"]) for endpoint in (subject, target)]
    else:
        expected = [(edge["kind"], subject["id"], target["id"])]
    observed = {}
    for identifier in edge["assertion_ids"]:
        key = "Assertion", identifier, subject["view_id"]
        node = nodes.get(key)
        if node is None or node.get("review_status") not in ("reviewed", "verified"):
            raise ValueError(f"{path}.refs must include the material's reviewed assertion {identifier}")
        fields = node.get("fields")
        _text(fields, f"material assertion {identifier}", "kind", "subject_id", "object_id")
        if fields.get("review") != "verified":
            raise ValueError(f"{path}.refs includes an unverified assertion {identifier}")
        observed[fields["kind"], fields["subject_id"], fields["object_id"]] = set(
            _strings(node, "evidence_ids", f"material assertion {identifier}"))
    if set(expected) != observed.keys():
        raise ValueError(f"{path}.relation does not match the reviewed assertion endpoints")
    return observed[expected[0]], observed[expected[-1]]


def _check_relation(material, claim, nodes, witnesses, path):
    relation_path = f"{path}.relation"
    relation = _object(claim.get("relation"), relation_path)
    signature = _edge_key(relation, relation_path)
    kind, subject, target, assertions = signature
    expected_basis = "analysis" if kind in CONTEXT_RELATIONS else "reviewed_relation"
    if kind not in ASSERTION_COUNTS or claim["basis"] != expected_basis:
        raise ValueError(f"{relation_path}.kind and {path}.basis do not describe the same kind of relationship")
    if len(assertions) not in ASSERTION_COUNTS[kind]:
        raise ValueError(f"{relation_path}.assertion_ids has the wrong number of assertions for {kind}")
    bound_nodes = {_node_key(node["ref"], path): node for node in nodes}
    if subject == target or subject not in bound_nodes or target not in bound_nodes:
        raise ValueError(f"{path}.refs must bind both distinct relationship endpoints")

    matching = [edge for i, edge in enumerate(material.edges)
                if _edge_key(edge, f"material.edges[{i}]") == signature
                and ("id" not in relation or edge.get("id") == relation["id"])]
    if len(matching) != 1:
        raise ValueError(f"{relation_path} must match a material edge by kind, direction and assertion IDs")
    edge = matching[0]
    for field in ("direction", "mechanism_id", "mechanism_ref", "paper_id", "source"):
        if field in relation and relation[field] != edge.get(field):
            raise ValueError(f"{relation_path}.{field} differs from the material edge")
    if kind in {"SHARED_MECHANISM", "SAME_PAPER_CONTEXT"}:
        if edge.get("review_status") != "derived":
            raise ValueError(f"{relation_path} needs the material's derived context edge")
    elif assertions and edge.get("review_status") not in ("reviewed", "verified"):
        raise ValueError(f"{relation_path} is missing a reviewed material assertion")

    subject_ids = _relation_endpoint_evidence(edge, bound_nodes[subject], witnesses)
    target_ids = _relation_endpoint_evidence(edge, bound_nodes[target], witnesses)
    if assertions:
        by_subject, by_target = _assertion_sources(edge, bound_nodes, path)
        subject_ids &= by_subject
        target_ids &= by_target
    elif kind == "SAME_PAPER_CONTEXT":
        paper_id = edge.get("paper_id")
        if any(key[0] != "Method" or bound_nodes[key]["paper_ids"] != [paper_id] for key in (subject, target)):
            raise ValueError(f"{relation_path} needs two methods described by the same paper")
        subject_ids &= _attached_witnesses(bound_nodes[subject], witnesses)
        target_ids &= _attached_witnesses(bound_nodes[target], witnesses)
    if any(witness["id"] not in subject_ids | target_ids for witness in witnesses):
        raise ValueError(f"{path}.evidence_refs includes evidence outside the material edge's endpoints")
    if kind in {"MODIFIES", "BUILDS_ON", "SHARED_MECHANISM", "SAME_PAPER_CONTEXT"}:
        if not subject_ids or not target_ids:
            raise ValueError(f"{path}.evidence_refs must contain a verified witness for each relationship endpoint")
    elif kind == "USES_MECHANISM" and not subject_ids:
        raise ValueError(f"{path}.evidence_refs must show the method's use of the mechanism")


def _check_claim(material, claim, path):
    _text(claim, path, "text", "basis", "status")
    basis = claim["basis"]
    if basis not in {"paper_report", "reviewed_relation", "analysis"}:
        raise ValueError(f"{path}.basis is unknown")
    if claim["status"] not in {"supported", "limited", "unverified"}:
        raise ValueError(f"{path}.status is unknown")
    nodes = [material.node(ref, f"{path}.refs[{i}]") for i, ref in enumerate(_array(claim, "refs", path))]
    witnesses = [material.witness(ref, f"{path}.evidence_refs[{i}]")
                 for i, ref in enumerate(_array(claim, "evidence_refs", path))]
    if basis == "reviewed_relation" or "relation" in claim:
        _check_relation(material, claim, nodes, witnesses, path)
        return

    attachments = [_attached_witnesses(node, witnesses) for node in nodes]
    if basis == "paper_report" and (not nodes or any(
            node["ref"]["kind"] not in PAPER_FACTS or node.get("review_status") not in ("reviewed", "verified")
            or not bound for node, bound in zip(nodes, attachments))):
        raise ValueError(f"{path} needs a reviewed node and attached verified evidence for each reported fact")
    attached_ids = set().union(*attachments)
    if any(witness["id"] not in attached_ids for witness in witnesses):
        raise ValueError(f"{path}.evidence_refs includes a witness outside the cited nodes")
    if basis == "analysis" and claim["status"] == "supported" and not witnesses:
        raise ValueError(f"{path} needs evidence for supported analysis")


def _check_route(material, route, claim_ids, path):
    _text(route, path, "label", "operation")
    for field in ("conditions", "costs", "limitations"):
        _strings(route, field, path)
    supporting = _strings(route, "claim_ids", path)
    if not supporting or not set(supporting) <= claim_ids:
        raise ValueError(f"{path}.claim_ids must identify claims in this synthesis")
    for i, representative in enumerate(_array(route, "representatives", path)):
        rep_path = f"{path}.representatives[{i}]"
        _text(representative, rep_path, "reason")
        node = material.node(representative.get("paper_ref"), f"{rep_path}.paper_ref")
        ids = _strings(representative, "evidence_ids", rep_path)
        witnesses = [material.witness({"view_id": material.view_id, "id": eid}, f"{rep_path}.evidence_ids")
                     for eid in ids]
        if (node["ref"]["kind"] != "Paper" or node.get("review_status") not in ("reviewed", "verified")
                or not ids or not _attached_witnesses(node, witnesses).issuperset(ids)):
            raise ValueError(f"{rep_path} needs a reviewed paper and evidence attached to it")


def validate_synthesis(material, synthesis):
    """Return a binding report. Invalid input raises ValueError. Retrieval issues stay visible."""
    for name, value in (("material", material), ("synthesis", synthesis)):
        version = _object(value, name).get("schema_version")
        if type(version) is not int or version != 1:
            raise ValueError(f"{name}.schema_version must be 1")
    view = material.get("view")
    _text(view, "material.view", "id")
    _text(synthesis, "synthesis", "view_id", "question", "scope", "locale")
    if synthesis["view_id"] != view["id"]:
        raise ValueError("synthesis.view_id differs from material.view.id")
    if synthesis["locale"] not in ("zh", "en"):
        raise ValueError("synthesis.locale must be zh or en")

    refs = _MaterialRefs(material, view["id"])
    claims = _index(_array(synthesis, "claims", "synthesis"), "claims", _row_id)
    for claim_id, claim in claims.items():
        _check_claim(refs, claim, f"claims[{claim_id!r}]")
    for route_id, route in _index(_array(synthesis, "routes", "synthesis"), "routes", _row_id).items():
        _check_route(refs, route, claims.keys(), f"routes[{route_id!r}]")
    for branch_id, branch in _index(_array(synthesis, "branches", "synthesis"), "branches", _row_id).items():
        path = f"branches[{branch_id!r}]"
        _text(branch, path, "question", "reason")
        for i, ref in enumerate(_array(branch, "refs", path)):
            refs.node(ref, f"{path}.refs[{i}]")
    for gap_id, gap in _index(_array(synthesis, "gaps", "synthesis"), "gaps", _row_id).items():
        path = f"gaps[{gap_id!r}]"
        _text(gap, path, "issue", "effect")
        if "next_query" not in gap or gap["next_query"] is not None:
            _text(gap, path, "next_query")
    return {"valid": True, "view_id": view["id"], "issues": _array(material, "issues", "material")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--material", required=True, type=Path)
    parser.add_argument("--synthesis", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        material = strict_loads(args.material.read_text(encoding="utf-8"))
        synthesis = strict_loads(args.synthesis.read_text(encoding="utf-8"))
        report = validate_synthesis(material, synthesis)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
