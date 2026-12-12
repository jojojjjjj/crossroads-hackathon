"""Validate extraction records, check source passages, and project approved facts."""

from functools import lru_cache
import json
from pathlib import Path
import re

from sources import digest, locate, match_excerpt, sources_for


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "references" / "record.schema.json"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return digest(canonical(value).encode())


def strict_loads(value):
    def pairs_object(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = item
        return result

    def invalid_constant(value):
        raise ValueError(f"Invalid JSON number: {value}")

    return json.loads(value, object_pairs_hook=pairs_object, parse_constant=invalid_constant)


def validate_schema(record):
    from jsonschema import Draft202012Validator

    schema = strict_loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(record))
    if errors:
        locations = [".".join(map(str, error.path)) or "root" for error in errors]
        raise ValueError("Record failed schema validation at: " + ", ".join(dict.fromkeys(locations)))


@lru_cache(maxsize=None)
def _v1_item_validator(kind):
    from jsonschema import Draft202012Validator

    schema = strict_loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + kind})


def validate_v1_item(kind, item):
    error = next(_v1_item_validator(kind).iter_errors(item), None)
    if error:
        raise ValueError(f"Invalid v1 {kind} at {'.'.join(map(str, error.path)) or 'root'}: {error.message}")


def endpoint_parts(value):
    paper, _, method = value.partition("#")
    return paper, method


def validate_record(record, paper, catalog):
    validate_schema(record)
    paper_id = paper["paper_id"]
    if record["paper_id"] != paper_id:
        raise ValueError("The paper ID differs from the current task")
    if record["document"]["version"] != paper["version"] or record["document"]["url"] not in sources_for(paper):
        raise ValueError("The document version or URL differs from the pinned catalog entry")
    for key in ("methods", "findings", "evidence"):
        identifiers = {item["id"] for item in record[key]}
        if len(identifiers) != len(record[key]):
            raise ValueError(f"Duplicate ID in {key}")
    evidence = {item["id"] for item in record["evidence"]}
    methods = {item["id"] for item in record["methods"]}
    for item in (*record["methods"], *record["findings"]):
        if not evidence.issuperset(item["evidence_ids"]):
            raise ValueError(f"{item['id']} references missing evidence")
    edges = set()
    for relation in record["relationships"]:
        kind = relation["kind"]
        subject, subject_method = endpoint_parts(relation["subject"])
        target, target_method = endpoint_parts(relation["object"])
        if subject != paper_id or relation["subject"] == relation["object"]:
            raise ValueError("A relationship must originate in this paper and connect distinct endpoints")
        if kind == "CITES":
            valid = relation["subject"] == subject and relation["object"] == target and target in catalog
        elif kind == "USES_MECHANISM":
            valid = subject_method in methods and re.fullmatch(r"mechanism:[a-z0-9]+(?:-[a-z0-9]+)*", relation["object"])
        else:
            valid = subject_method in methods and target in catalog and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", target_method)
        if not valid:
            raise ValueError(f"Invalid or unknown endpoint for {kind}")
        by_paper = {ref["paper_id"] for ref in relation["evidence"]}
        required = {paper_id, target} if kind in {"BUILDS_ON", "MODIFIES"} else {paper_id}
        if not required.issubset(by_paper) or not by_paper.issubset(catalog):
            raise ValueError(f"Invalid evidence sources for {kind}")
        if any(ref["paper_id"] == paper_id and ref["id"] not in evidence for ref in relation["evidence"]):
            raise ValueError(f"{kind} references an unknown evidence ID in this paper")
        edge = (kind, relation["subject"], relation["object"])
        if edge in edges:
            raise ValueError("Duplicate relationship of the same kind between these endpoints")
        edges.add(edge)


def evidence_results(record, document, source_dir):
    raw = (source_dir / document["raw"]).read_bytes()
    index_path = source_dir / document["index"]
    if digest(raw) != document["sha256"] or digest(index_path.read_bytes()) != document["index_sha256"]:
        raise ValueError("The source or text index changed. Prepare and review the record again.")
    index = strict_loads(index_path.read_text(encoding="utf-8"))
    results = []
    for evidence in record["evidence"]:
        text = locate(index, evidence)
        matched = match_excerpt(text, evidence["needle"])
        results.append({
            "id": evidence["id"], "locator": evidence["locator"], "matched": matched,
            "reason": None if matched else ("Location missing" if text is None else "Excerpt missing at this location"),
        })
    return results


def evidence_id(paper_id, local_id):
    return f"{paper_id}#evidence:{local_id}"


def projection(catalog, approved):
    payload = {key: [] for key in ("papers", "documents", "methods", "evidence", "findings", "mechanisms", "relations")}
    method_ids, evidence_ids = set(), set()
    relations, deferred = [], []
    for paper_id, (record, doc) in approved.items():
        paper = catalog[paper_id]
        document_id = f"{paper_id}@{doc['version']}:{doc['format']}"
        payload["papers"].append({
            "id": paper_id, "title": paper["title"], "branch": paper["branch"],
            "unknowns": record["unknowns"],
        })
        payload["documents"].append({
            "id": document_id, "paper_id": paper_id,
            **{key: doc[key] for key in ("version", "url", "sha256")},
        })
        for evidence in record["evidence"]:
            item_id = evidence_id(paper_id, evidence["id"])
            evidence_ids.add(item_id)
            payload["evidence"].append({
                **evidence, "id": item_id, "document_id": document_id,
                "anchor": evidence.get("anchor"), "page": evidence.get("page"),
            })
        for method in record["methods"]:
            item_id = f"{paper_id}#{method['id']}"
            method_ids.add(item_id)
            payload["methods"].append({
                **{key: method[key] for key in ("name", "phase", "bottleneck", "operation", "conditions", "costs")},
                "id": item_id, "paper_id": paper_id,
                "quality_kind": method["quality"]["kind"], "quality_reference": method["quality"]["reference"],
                "evidence_ids": [evidence_id(paper_id, item) for item in method["evidence_ids"]],
            })
        for finding in record["findings"]:
            payload["findings"].append({
                **{key: finding[key] for key in ("claim", "kind", "conditions", "costs")},
                "id": f"{paper_id}#finding:{finding['id']}", "paper_id": paper_id,
                "metrics_json": canonical(finding.get("metrics", [])),
                "origin": "paper_report", "review": "verified",
                "evidence_ids": [evidence_id(paper_id, item) for item in finding["evidence_ids"]],
            })
        relations.extend(record["relationships"])

    mechanisms = {}
    for relation in relations:
        kind, subject, target = (relation[key] for key in ("kind", "subject", "object"))
        refs = [{"id": evidence_id(ref["paper_id"], ref["id"]), "role": ref["role"]} for ref in relation["evidence"]]
        confirmed_target = target in approved if kind == "CITES" else target in method_ids
        if not all(ref["id"] in evidence_ids for ref in refs) or (kind != "USES_MECHANISM" and not confirmed_target):
            deferred.append({"kind": kind, "subject": subject, "object": target, "reason": "The other endpoint or its evidence is outside the approved batch"})
            continue
        if kind == "USES_MECHANISM":
            name = mechanisms.setdefault(target, relation["label"])
            if name != relation["label"]:
                deferred.append({"kind": kind, "subject": subject, "object": target, "reason": "Conflicting names for the shared mechanism require source review"})
                continue
        payload["relations"].append({
            "id": "relation:" + fingerprint([kind, subject, target]), "kind": kind, "subject": subject,
            "object": target, "scope": relation["scope"], "kept": relation.get("kept"), "changed": relation.get("changed"),
            "review": "verified",
            **{k: relation[k] for k in ("reported_conditions", "open_conditions", "costs") if k in relation},
            "evidence": refs,
        })
    payload["mechanisms"] = [{"id": item, "name": name} for item, name in mechanisms.items()]
    return payload, deferred
