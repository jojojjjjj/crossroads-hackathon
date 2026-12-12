"""Find short, evidence-backed routes between branches of a published research graph."""

from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from graph import query_graph


# Apply each cap to the entire parameterized query, ordered by stable record IDs.
# The extra row lets the caller distinguish a complete frontier from a partial one.
ROW_CAP = 512
TARGET = """
UNWIND $request.ids AS id
MATCH (p:Record:Paper)-[:DESCRIBES]->(m:Record:Method {id:id})
RETURN properties(m) AS method, properties(p) AS paper;
"""
LINEAGE = """
UNWIND $request.ids AS id
MATCH (p:Paper)-[:DESCRIBES]->(s:Record:Method {id:id})<-[f:SUBJECT|OBJECT]-
      (a:Assertion {review:'verified'})-[r:SUBJECT|OBJECT]->(t:Method)<-[:DESCRIBES]-(q:Paper)
WHERE a.kind IN ['BUILDS_ON','MODIFIES'] AND type(f) <> type(r) AND s.id <> t.id
  AND EXISTS { MATCH (a)-[:SUPPORTED_BY]->(:Evidence)-[:LOCATED_IN]->(:Document)<-[:HAS_DOCUMENT]-(p) }
  AND EXISTS { MATCH (a)-[:SUPPORTED_BY]->(:Evidence)-[:LOCATED_IN]->(:Document)<-[:HAS_DOCUMENT]-(q) }
RETURN s.id AS source, t.id AS target, q.branch AS branch, a.kind AS kind, type(f) AS role,
       a.id AS assertion
ORDER BY source, target, assertion
"""
SHARED = """
UNWIND $request.ids AS id
MATCH (p:Paper)-[:DESCRIBES]->(s:Record:Method {id:id})<-[:SUBJECT]-
      (a:Assertion {kind:'USES_MECHANISM',review:'verified'})-[:OBJECT]->(g:Mechanism)
      <-[:OBJECT]-(b:Assertion {kind:'USES_MECHANISM',review:'verified'})-[:SUBJECT]->(t:Method)
      <-[:DESCRIBES]-(q:Paper)
WHERE p.id <> q.id AND s.id <> t.id
  AND EXISTS { MATCH (a)-[:SUPPORTED_BY]->(:Evidence)-[:LOCATED_IN]->(:Document)<-[:HAS_DOCUMENT]-(p) }
  AND EXISTS { MATCH (b)-[:SUPPORTED_BY]->(:Evidence)-[:LOCATED_IN]->(:Document)<-[:HAS_DOCUMENT]-(q) }
RETURN s.id AS source, t.id AS target, q.branch AS branch, g.id AS mechanism,
       a.id AS first_assertion, b.id AS second_assertion
ORDER BY source, target, mechanism, first_assertion, second_assertion
"""
SIBLINGS = """
UNWIND $request.ids AS id
MATCH (s:Record:Method {id:id})<-[:DESCRIBES]-(p:Paper)-[:DESCRIBES]->(t:Method)
WHERE s.id <> t.id
RETURN s.id AS source, t.id AS target, p.id AS paper ORDER BY source, target
"""
DETAILS = TARGET + """
UNWIND $request.assertions AS id
MATCH (s:Record)<-[:SUBJECT]-(a:Record:Assertion {id:id})-[:OBJECT]->(o:Record)
RETURN properties(a) AS assertion, s.id AS subject_id, o.id AS object_id;
UNWIND $request.mechanisms AS id
MATCH (m:Record:Mechanism {id:id}) RETURN properties(m) AS mechanism;
UNWIND $request.owners AS id
MATCH (n:Record {id:id})-[r:SUPPORTED_BY]->(e:Evidence)-[:LOCATED_IN]->(d:Document)
      <-[:HAS_DOCUMENT]-(p:Paper)
RETURN n.id AS owner, r.role AS role, properties(e) AS evidence, properties(d) AS document,
       p.id AS paper_id ORDER BY owner, e.id, role;
"""


def _attach_step_evidence(steps, methods, assertions, evidence, documents):
    for step in steps:
        source = methods[step["from_method_id"]]
        destination = methods[step["to_method_id"]]
        ids = step["assertion_ids"]
        if step["kind"] in {"MODIFIES", "BUILDS_ON"}:
            assertion = assertions[ids[0]]
            for key in ("subject_id", "object_id", "scope", "kept", "changed", "reported_conditions",
                        "open_conditions", "costs", "review_provenance"):
                if key in assertion:
                    step[key] = assertion[key]
        for side, method in (("source", source), ("destination", destination)):
            if not ids:
                references = method["evidence_ids"]
            else:
                aid = ids[0] if side == "source" else ids[-1]
                references = [ref["id"] for ref in assertions[aid]["evidence"]]
                if source["paper_id"] == destination["paper_id"]:
                    # Paper ownership alone cannot distinguish methods within one document.
                    references = [eid for eid in references if eid in method["evidence_ids"]]
            step[f"{side}_evidence_ids"] = sorted({
                eid for eid in references
                if documents[evidence[eid]["document_id"]]["paper_id"] == method["paper_id"]
            })
        if not ids:
            step["evidence_note"] = ("Both methods are described by the same paper. Each side lists its "
                                     "own method evidence; co-description supplies context only.")
        elif source["paper_id"] == destination["paper_id"]:
            step["evidence_note"] = ("Both methods belong to one paper. A passage is assigned to a side "
                                     "only when the assertion and that method both cite it.")
        if not step["source_evidence_ids"] or not step["destination_evidence_ids"]:
            step["evidence_gap"] = "At least one endpoint has no separately attributable passage."


def find_routes(relate, database: Path, method_id: str, limit: int = 3, *, destination=None, branch_scope=None) -> dict:
    """Search a stable published .rl snapshot; an unknown ID raises ValueError."""
    return _find_scoped_routes(relate, database, method_id, limit, destination, (branch_scope,))[branch_scope]


def find_routes_by_scope(relate, database: Path, method_id: str, limit: int = 3) -> dict:
    """Return cross-branch and within-branch results from the same route traversal."""
    return _find_scoped_routes(relate, database, method_id, limit, None, ("cross-branch", "within-branch"))


def _find_scoped_routes(relate, database, method_id, limit, destination, scopes):
    if not isinstance(method_id, str) or not method_id.strip():
        raise ValueError("Supply the full method ID.")
    if destination is not None and (not isinstance(destination, str) or not destination.strip()):
        raise ValueError("Supply the full destination method ID.")
    if any(scope not in (None, "cross-branch", "within-branch") for scope in scopes):
        raise ValueError("Unknown route branch scope")
    if type(limit) is not int or limit < 1:
        raise ValueError("The route limit must be a positive integer.")
    database = Path(database)
    if not database.is_file():
        raise ValueError(f"Missing published graph: {database}")

    with TemporaryDirectory(prefix="crossroads-routes-") as directory:
        params = Path(directory) / "request.json"
        truncated = []

        def query(script, **arguments):
            params.write_text(json.dumps(arguments, ensure_ascii=False), encoding="utf-8")
            return query_graph(relate, database, script, read_only=True, parameter_files={"request": params})

        def bounded(name, rows):
            if len(rows) > ROW_CAP:
                truncated.append(name)
            return rows[:ROW_CAP]

        def neighbors(lineage, shared, hop):
            edges = defaultdict(list)
            for row in bounded(f"hop_{hop}_lineage", lineage):
                edges[row["source"]].append((row["branch"], {
                    "kind": row["kind"], "from_method_id": row["source"], "to_method_id": row["target"],
                    "direction": "to_predecessor" if row["role"] == "SUBJECT" else "to_successor",
                    "assertion_ids": [row["assertion"]],
                }))
            for row in bounded(f"hop_{hop}_shared", shared):
                edges[row["source"]].append((row["branch"], {
                    "kind": "SHARED_MECHANISM", "from_method_id": row["source"], "to_method_id": row["target"],
                    "direction": "shared", "assertion_ids": [row["first_assertion"], row["second_assertion"]],
                    "mechanism_id": row["mechanism"],
                }))
            return edges

        limit_clause = f" LIMIT {ROW_CAP + 1};\n"
        neighbor_queries = LINEAGE + limit_clause + SHARED + limit_clause
        roots, lineage, shared = query(TARGET + neighbor_queries, ids=[method_id])
        if len(roots) != 1:
            raise ValueError(f"Expected one published method for {method_id!r}; found {len(roots)}.")
        branch = roots[0]["paper"].get("branch")
        if not branch:
            raise ValueError(f"Missing branch for the target paper: {method_id}")
        first = neighbors(lineage, shared, 1)[method_id]
        frontier = {step["to_method_id"] for _, step in first}
        contexts = defaultdict(list)
        continuations = {}
        if frontier:
            rows, = query(SIBLINGS + limit_clause, ids=sorted(frontier))
            for row in bounded("intermediate_siblings", rows):
                if row["target"] != method_id:
                    contexts[row["source"]].append({
                        "kind": "SAME_PAPER_CONTEXT", "direction": "context", "paper_id": row["paper"],
                        "from_method_id": row["source"], "to_method_id": row["target"], "assertion_ids": [],
                    })
                    frontier.add(row["target"])
            lineage, shared = query(neighbor_queries, ids=sorted(frontier))
            continuations = neighbors(lineage, shared, 2)

        def select(branch_scope):
            best = {}
            alternatives = defaultdict(int)

            def consider(candidate_branch, steps):
                if branch_scope == "cross-branch" or (branch_scope is None and destination is None):
                    if not candidate_branch or candidate_branch == branch:
                        return
                if branch_scope == "within-branch" and (
                        candidate_branch != branch or steps[-1]["to_method_id"].split("#")[0] == method_id.split("#")[0]):
                    return
                if destination is not None and steps[-1]["to_method_id"] != destination:
                    return
                method_ids = [method_id] + [step["to_method_id"] for step in steps]
                if len(set(method_ids)) != len(method_ids):
                    return
                assertion_ids = [aid for step in steps for aid in step["assertion_ids"]]
                if len(set(assertion_ids)) != len(assertion_ids):
                    return
                end_method = method_ids[-1]
                substantive = [step for step in steps if step["kind"] != "SAME_PAPER_CONTEXT"]
                rank = (len(substantive), len(steps), -sum(step["kind"] == "MODIFIES" for step in substantive),
                        tuple(method_ids), tuple(assertion_ids))
                alternatives[end_method] += 1
                if end_method not in best or rank < best[end_method][0]:
                    best[end_method] = (rank, steps)

            for next_branch, step in first:
                consider(next_branch, [step])
                mid = step["to_method_id"]
                for end_branch, last in continuations.get(mid, []):
                    consider(end_branch, [step, last])
                for context in contexts[mid]:
                    for end_branch, last in continuations.get(context["to_method_id"], []):
                        consider(end_branch, [step, context, last])

            ordered = sorted(best, key=lambda mid: best[mid][0])
            routes = [{"candidate_method_id": mid, "steps": best[mid][1],
                       "other_observed_routes": alternatives[mid] - 1} for mid in ordered[:limit]]
            return deepcopy(routes), len(ordered)

        selections = {scope: select(scope) for scope in scopes}
        steps = [step for routes, _ in selections.values() for route in routes for step in route["steps"]]
        method_ids = {method_id} | {step["to_method_id"] for step in steps}
        assertion_ids = {aid for step in steps for aid in step["assertion_ids"]}
        mechanism_ids = {step["mechanism_id"] for step in steps if "mechanism_id" in step}
        method_rows, assertion_rows, mechanism_rows, witnesses = query(
            DETAILS, ids=sorted(method_ids), assertions=sorted(assertion_ids),
            mechanisms=sorted(mechanism_ids), owners=sorted(method_ids | assertion_ids),
        )

    return {scope: _route_report(method_id, limit, destination, routes, count, truncated,
                                 method_rows, assertion_rows, mechanism_rows, witnesses)
            for scope, (routes, count) in selections.items()}


def _route_report(method_id, limit, destination, routes, candidate_count, truncated,
                  method_rows, assertion_rows, mechanism_rows, witnesses):
    steps = [step for route in routes for step in route["steps"]]
    method_ids = {method_id} | {step["to_method_id"] for step in steps}
    assertion_ids = {aid for step in steps for aid in step["assertion_ids"]}
    mechanism_ids = {step["mechanism_id"] for step in steps if "mechanism_id" in step}
    methods, papers, assertions, evidence, documents = {}, {}, {}, {}, {}
    for row in method_rows:
        if row["method"]["id"] not in method_ids:
            continue
        m, p = dict(row["method"]), dict(row["paper"])
        for record, keys in ((m, ("conditions", "costs")), (p, ("unknowns",))):
            for key in keys:
                if isinstance(record.get(key), str):
                    record[key] = json.loads(record[key])
        methods[m["id"]] = {**m, "paper_id": p["id"], "evidence_ids": []}
        papers[p["id"]] = p
    for row in assertion_rows:
        if row["assertion"]["id"] not in assertion_ids:
            continue
        a = dict(row["assertion"])
        for key in ("reported_conditions", "open_conditions", "costs", "review_provenance"):
            if isinstance(a.get(key), str):
                a[key] = json.loads(a[key])
        assertions[a["id"]] = {**a, "subject_id": row["subject_id"], "object_id": row["object_id"], "evidence": []}
    owners = method_ids | assertion_ids
    for row in witnesses:
        if row["owner"] not in owners:
            continue
        e, d, owner = row["evidence"], row["document"], row["owner"]
        documents[d["id"]] = {**d, "paper_id": row["paper_id"]}
        evidence[e["id"]] = {**e, "document_id": d["id"]}
        if owner in assertions:
            assertions[owner]["evidence"].append({"id": e["id"], "role": row["role"]})
        else:
            methods[owner]["evidence_ids"].append(e["id"])
    _attach_step_evidence(steps, methods, assertions, evidence, documents)
    return {
        "target_method_id": method_id, "routes": routes, "methods": methods, "papers": papers,
        "mechanisms": {r["mechanism"]["id"]: dict(r["mechanism"]) for r in mechanism_rows
                       if r["mechanism"]["id"] in mechanism_ids},
        "assertions": assertions, "evidence": evidence, "documents": documents,
        "search": {"limit": limit, "destination_method_id": destination, "observed_candidates": candidate_count, "candidate_limit_reached": candidate_count > limit,
                   "row_cap_per_frontier_query": ROW_CAP, "truncated_queries": list(truncated),
                   "selection": "One route per candidate method. Prefer fewer relationship steps, then fewer "
                                "same-paper context switches, then more explicit MODIFIES assertions. "
                                "Stable method and assertion IDs break ties."},
    }
