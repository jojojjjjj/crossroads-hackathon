"""Compare a reviewed R3 route with explicit deployment requirements and source annotations."""

from collections import defaultdict
import json
import math
import operator
from route_evidence import source_url


OPERATORS = {"eq": operator.eq, "lt": operator.lt, "le": operator.le,
             "gt": operator.gt, "ge": operator.ge}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _known_scope(value):
    if isinstance(value, dict):
        return bool(value) and all(_text(k) and _known_scope(v) for k, v in value.items())
    if isinstance(value, list):
        return bool(value) and all(_known_scope(v) for v in value)
    return _text(value) or _number(value) or type(value) is bool


def _source(r3, method_id, identifier, paper_evidence=None):
    """Resolve a published or supplement ID to its versioned R3 witness."""
    paper = method_id.split("#", 1)[0]
    prefix = paper + "#evidence:"
    eid = identifier if "#evidence:" in identifier else prefix + identifier
    _require(eid.startswith(prefix), "Evidence belongs to another endpoint: " + eid)
    ref = r3["evidence"].get(eid) or (paper_evidence or {}).get(eid)
    if ref:
        doc = r3["documents"].get(ref["document_id"], {})
        _require(ref["id"] == eid and doc.get("paper_id") == paper
                 and ref.get("sha256", doc["sha256"]) == doc["sha256"]
                 and ref.get("version", doc["version"]) == doc["version"], "Mismatched graph evidence: " + eid)
    else:
        doc = r3.get("supplement", {}).get("source_checked_notes", {}).get(paper, {})
        _require(doc.get("method_id") == method_id and doc.get("review", {}).get("decision") == "verified",
                 "Missing reviewed supplement method: " + method_id)
        short = eid[len(prefix):]
        ref = doc["evidence"].get(short, {})
        _require(ref.get("id") == short and ref.get("paper_id") == paper and ref.get("version") == doc["version"],
                 "Missing or mismatched supplement evidence: " + eid)
    anchor, page = ref.get("anchor"), ref.get("page")
    fmt = ref.get("document_id", "").rsplit(":", 1)[-1]
    if fmt != "jats":
        fmt = "html" if _text(anchor) else "pdf"
    url = source_url(doc["url"], fmt, anchor=anchor, page=page)
    _require(ref.get("verification") == "verified" and url == ref.get("source_url"),
             "Unverified or mismatched source location: " + eid)
    return {"id": eid, "paper_id": paper, "version": doc["version"], "sha256": doc["sha256"],
            "locator": ref["locator"], "source_url": url, "paraphrase": ref["paraphrase"]}


def _reviewed_route(r3, candidate):
    seed = r3["target_method_id"]
    options = [("published_graph", r3.get("routes", [])),
               ("openalex_supplement", r3.get("supplement", {}).get("routes", []))]
    selected = [(kind, r) for kind, routes in options for r in routes if r["candidate_method_id"] == candidate]
    _require(len(selected) == 1, f"Expected one R3 route to {candidate}; found {len(selected)}.")
    origin, route = selected[0]
    current, visited, sources, normalized = seed, {seed}, {}, []
    for step in route["steps"]:
        a, b, kind = step["from_method_id"], step["to_method_id"], step["kind"]
        _require(a == current and b not in visited, "Disconnected or cyclic R3 route.")
        if origin == "openalex_supplement":
            _require(kind in {"BUILDS_ON", "MODIFIES"} and step.get("prior_method_id") == a
                     and step["direction"] == "to_successor", "Invalid reviewed successor step.")
            side_ids = (step["prior_evidence_ids"], step["evidence_ids"])
        else:
            side_ids = (step["source_evidence_ids"], step["destination_evidence_ids"])
            _check_graph_step(r3, step, side_ids)
        item = {"kind": kind, "from_method_id": a, "to_method_id": b, "direction": step["direction"]}
        for key in ("assertion_ids", "subject_id", "object_id", "mechanism_id", "scope", "kept", "changed",
                    "reported_conditions", "open_conditions", "costs", "review_provenance"):
            if key in step:
                item[key] = step[key]
        if kind == "SHARED_MECHANISM" and origin == "published_graph":
            item["mechanism_name"] = r3["mechanisms"][step["mechanism_id"]]["name"]
            for side, assertion_id in zip(("source", "destination"), step["assertion_ids"]):
                assertion = r3["assertions"][assertion_id]
                item[side + "_mechanism_scope"] = assertion.get("scope")
        for side, endpoint, refs in zip(("source", "destination"), (a, b), side_ids):
            _require(isinstance(refs, list) and refs, f"Missing {side} evidence for {a} to {b}.")
            witnesses = [_source(r3, endpoint, ref) for ref in refs]
            urls = [w["source_url"] for w in witnesses]
            _require(urls == step.get(side + "_locations"), f"R3 {side} locations differ from their evidence.")
            sources.update((w["id"], w) for w in witnesses)
            item[side + "_evidence_ids"] = [w["id"] for w in witnesses]
            item[side + "_locations"] = urls
            paper = r3.get("papers", {}).get(endpoint.split("#", 1)[0], {})
            if paper.get("title"):
                item[side + "_paper_title"] = paper["title"]
        normalized.append(item)
        current = b
        visited.add(b)
    kinds = [s["kind"] for s in normalized]
    _require(current == candidate and 1 <= len([k for k in kinds if k != "SAME_PAPER_CONTEXT"]) <= 2
             and ("SAME_PAPER_CONTEXT" not in kinds or (len(kinds) == 3 and kinds[1] == "SAME_PAPER_CONTEXT"
                  and kinds.count("SAME_PAPER_CONTEXT") == 1)), "Invalid R3 route length or destination.")
    return origin, normalized, sources


def _check_graph_step(r3, step, side_ids):
    a, b, kind = step["from_method_id"], step["to_method_id"], step["kind"]
    if kind == "SAME_PAPER_CONTEXT":
        left, right = r3["methods"][a], r3["methods"][b]
        _require(step["direction"] == "context" and left["paper_id"] == right["paper_id"] == step["paper_id"]
                 and not step["assertion_ids"], "Invalid same-paper context switch.")
        allowed = (left["evidence_ids"], right["evidence_ids"])
    else:
        edges = [r3["assertions"][key] for key in step["assertion_ids"]]
        _require(all(x["review"] == "verified" for x in edges), "Route contains an unreviewed assertion.")
        if kind == "SHARED_MECHANISM":
            _require(step["direction"] == "shared" and len(edges) == 2 and all(
                (x["kind"], x["subject_id"], x["object_id"]) == ("USES_MECHANISM", mid, step["mechanism_id"])
                for x, mid in zip(edges, (a, b))), "Invalid shared-mechanism assertions.")
        else:
            _require(kind in {"MODIFIES", "BUILDS_ON"} and len(edges) == 1
                     and step["direction"] in {"to_predecessor", "to_successor"}, "Invalid lineage step.")
            endpoints = (a, b) if step["direction"] == "to_predecessor" else (b, a)
            _require((edges[0]["kind"], edges[0]["subject_id"], edges[0]["object_id"]) == (kind, *endpoints),
                     "Lineage step disagrees with its reviewed assertion.")
        allowed = ([ref["id"] for ref in edges[0]["evidence"]], [ref["id"] for ref in edges[-1]["evidence"]])
    _require(all(set(ids) <= set(pool) for ids, pool in zip(side_ids, allowed)),
             "Step evidence was not attached to its method or assertion.")
    if kind in {"MODIFIES", "BUILDS_ON"} and r3["methods"][a]["paper_id"] == r3["methods"][b]["paper_id"]:
        _require(all(set(ids) <= set(r3["methods"][mid]["evidence_ids"])
                     for mid, ids in zip((a, b), side_ids)), "Cannot attribute same-paper lineage evidence to each method.")


def _aggregate(statuses):
    if "conflict" in statuses:
        return "conflict"
    if statuses and all(s == "supported" for s in statuses):
        return "supported"
    if any(s in {"supported", "partial"} for s in statuses):
        return "partial"
    return "unknown"


def _observation(check, note, sources, subject_evidence):
    refs = note["evidence_ids"]
    _require(isinstance(refs, list) and refs and all(e in sources for e in refs),
             "An annotation contains missing or unrelated evidence.")
    _require(_text(note.get("rationale")), "A reviewed observation needs a source-reading rationale.")
    _require(_text(note.get("field")) and _text(note.get("unit")) and isinstance(note.get("scope"), dict)
             and note["scope"], "An observation needs its actual field, unit and scope.")
    _require(note.get("experiment_id") is None or _text(note["experiment_id"]), "Invalid experiment ID.")
    actual, expected = note["value"], check["expected"]
    _require(actual is None or _text(actual) or _number(actual) or type(actual) is bool,
             "An observed value must be a finite number, boolean, string, or null.")
    scope_differences = sorted(k for k in set(check["scope"]) | set(note["scope"])
                               if k not in note["scope"] or k not in check["scope"] or
                               json.dumps(check["scope"][k], sort_keys=True) != json.dumps(note["scope"][k], sort_keys=True))
    status = "unknown"
    if not set(refs).issubset(subject_evidence):
        reason = "The cited observations cannot all be attributed to the method named by this check."
    elif actual is None:
        reason = "The reviewed source gives no value for the requested comparison."
    elif note["field"] != check["field"] or note["unit"] != check["unit"] or scope_differences:
        reason = "The reported field, unit or evaluation conditions differ from the requirement."
    elif not ((_number(expected) and _number(actual)) or type(expected) is type(actual)):
        reason = "The observed and required values have different types."
    else:
        meets = OPERATORS[check["op"]](actual, expected)
        status = "supported" if meets else "conflict"
        reason = "The source value satisfies the stated criterion." if meets else "The source value contradicts the criterion under the stated conditions."
    return {**note, "status": status, "reason": reason, "differing_scope_keys": scope_differences,
            "paper_ids": sorted({sources[e]["paper_id"] for e in refs}),
            "source_urls": list(dict.fromkeys(sources[e]["source_url"] for e in refs))}


def _check_reading(r3, question, check, note, sources, method_id, method_refs, paper_evidence):
    eligible = set(method_refs)
    level = note.get("evidence_scope")
    _require(level in (None, "candidate_paper_experiment", "method_paper_experiment"), "Unknown evidence scope")
    _require(level != "candidate_paper_experiment" or method_id == question["candidate_method_id"],
             "A candidate-paper observation must assess the route candidate")
    pins = question.get("reviewed_documents", {})
    for eid in note["evidence_ids"]:
        if level is not None:
            _require(_text(pins.get(method_id.split("#", 1)[0])),
                     "Paper-level experiment evidence requires the method's reviewed document fingerprint.")
            sources[eid] = _source(r3, method_id, eid, paper_evidence)
            eligible.add(eid)
        elif eid not in sources and eid in eligible:
            sources[eid] = _source(r3, method_id, eid)
        if "reviewed_documents" in question and eid in sources:
            witness = sources[eid]
            _require(pins.get(witness["paper_id"]) == witness["sha256"],
                     "Annotation lacks a matching reviewed document fingerprint: " + eid)
    return _observation(check, note, sources, eligible)


def _compare(r3, question, candidate_method_id, paper_evidence):
    _require(r3.get("node_id") == "R3" and r3["target_method_id"] == question["target_method_id"],
             "The question and R3 seed must match.")
    _require(_text(question.get("question_id")) and _text(question.get("question")), "Missing question identity or text.")
    origin, steps, sources = _reviewed_route(r3, candidate_method_id)
    method_refs = defaultdict(set)
    for step in steps:
        method_refs[step["from_method_id"]].update(step["source_evidence_ids"])
        method_refs[step["to_method_id"]].update(step["destination_evidence_ids"])
    for mid, refs in method_refs.items():
        refs.update(r3.get("methods", {}).get(mid, {}).get("evidence_ids", []))
        if origin == "openalex_supplement":
            paper = mid.split("#", 1)[0]
            previous = r3["supplement"]["source_checked_notes"].get(paper, {})
            if previous.get("method_id") == mid:
                refs.update(paper + "#evidence:" + key for key in previous["evidence"])
    annotations = defaultdict(list)
    for note in question.get("annotations", []):
        if note["candidate_method_id"] == candidate_method_id:
            annotations[note["check_id"]].append(note)
    dimensions, seen_dimensions, seen_checks = [], set(), set()
    for dim in question["dimensions"]:
        _require(_text(dim["id"]) and dim["id"] not in seen_dimensions and _text(dim["requirement"])
                 and type(dim["required"]) is bool and isinstance(dim["checks"], list) and dim["checks"],
                 "Invalid or duplicate question dimension.")
        seen_dimensions.add(dim["id"])
        checks = []
        for check in dim["checks"]:
            cid, op, expected = check["id"], check["op"], check["expected"]
            _require(_text(cid) and cid not in seen_checks and _text(check["field"]) and _text(check["unit"])
                     and isinstance(check["scope"], dict) and _known_scope(check["scope"]) and op in OPERATORS,
                     f"Invalid or duplicate question check: {cid}")
            _require(_number(expected) or (op == "eq" and (_text(expected) or type(expected) is bool)),
                     f"Invalid expected value for {op} in {cid}.")
            seen_checks.add(cid)
            method_id = check.get("method_id", candidate_method_id)
            _require(method_id in method_refs, "Check subject is outside the reviewed route: " + str(method_id))
            observations = [_check_reading(r3, question, check, note, sources, method_id, method_refs[method_id],
                                           paper_evidence) for note in annotations[cid]]
            outcomes = {o["status"] for o in observations}
            status = "conflict" if "conflict" in outcomes else "supported" if "supported" in outcomes else "unknown"
            checks.append({**check, "status": status, "observations": observations,
                           "reason": "No reviewed observation was supplied." if not observations else None})
        dimensions.append({**dim, "checks": checks, "status": _aggregate([c["status"] for c in checks])})
    _require(dimensions and not (annotations.keys() - seen_checks), "No dimensions or unknown annotation check IDs.")
    required_status = _aggregate([d["status"] for d in dimensions if d["required"]])
    return {"node_id": "R4", "question_id": question["question_id"], "question": question["question"],
            "target_method_id": r3["target_method_id"], "candidate_method_id": candidate_method_id,
            "route_source": origin, "route_steps": steps, "evidence": sources, "dimensions": dimensions,
            "status": required_status,
            "joint_applicability": "conflict" if required_status == "conflict" else "unverified",
            "scope_note": "The status summarizes required checks individually. Separate papers, experiments "
                          "and settings do not establish a joint deployment result."}


def compare_applicability(r3: dict, question: dict, candidate_method_id: str, *, paper_evidence=None) -> dict:
    """Compare source-read observations with one question. The caller verifies the R3 source materials."""
    try:
        return _compare(r3, question, candidate_method_id, paper_evidence)
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError(f"Malformed R3 report or applicability question: {error}") from error
