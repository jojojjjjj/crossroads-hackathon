"""Compile the catalog, bibliographic citations and reviewed method records into a release graph."""

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from fact_ledger import LEGACY, PILOT
from fact_projection import FactProjection, inherited_withdrawal_reasons
from fact_review import WithdrawalPolicy
from graph import rebuild_graph
from records import evidence_id, fingerprint, projection, strict_loads, validate_record
from route_evidence import _source_context, resolve_evidence
from source_conflicts import select_conflicts
from sources import digest, locate, parse_html


def _document_id(pid, doc):
    return f"{pid}@{doc['version']}:{doc['format']}"


def check_reviewed_job(pid, job, paper, catalog, sources_dir):
    record = strict_loads(job["record_data"])
    doc = strict_loads(job["source_data"])
    review = strict_loads(job["review_data"])
    token = fingerprint([record, doc["sha256"], doc["index_sha256"]])
    if (job["record_token"] != token or review.get("review_token") != token or review.get("paper_id") != pid
            or review.get("decision") != "verified" or not review.get("reviewer")):
        raise ValueError("Stale evidence review: " + pid)
    if any(record["document"][k] != doc[k] for k in ("url", "version")):
        raise ValueError("Record and reviewed document differ: " + pid)
    validate_record(record, paper, catalog)
    document = {"paper_id": pid, "id": _document_id(pid, doc), **doc}
    checked, cache = {}, {}
    for item in record["evidence"]:
        eid = evidence_id(pid, item["id"])
        ref = {**item, "id": eid, "document_id": document["id"]}
        result = resolve_evidence(ref, document, doc, sources_dir, cache=cache)
        if result["verification"] != "verified":
            raise ValueError(f"Cannot publish {eid}: {result['reason']}")
        checked[eid] = {**ref, **result, "paper_id": pid, "version": doc["version"], "sha256": doc["sha256"],
                        "review": review}
    return record, doc, checked


def _checked_note(note, catalog, source_root):
    pid, version = note["paper_id"], note["version"]
    key = pid.split(":", 1)[1]
    paper = dict(catalog[pid])
    ids = set(paper.get("openalex_ids", [])) | {paper.get("work_id"), paper.get("openalex_id")}
    if note["work_id"] not in {str(v).rsplit("/", 1)[-1] for v in ids}:
        raise ValueError("The imported OpenAlex identity differs from the reviewed paper: " + pid)
    if note["url"] != f"https://arxiv.org/html/{key}{version}" or not note["method_id"].startswith(pid + "#"):
        raise ValueError("Supplement paper, document or method identity differs: " + pid)
    content = {k: v for k, v in note.items() if k not in ("review", "publication")}
    if note["review"].get("content_sha256") != fingerprint(content):
        raise ValueError("Supplement review differs from the frozen source reading: " + pid)
    raw = (source_root / key / "source.html").read_bytes()
    if digest(raw) != note["sha256"]:
        raise ValueError("Supplement source has changed: " + pid)
    index = parse_html(raw)
    fields = note.get("publication", {})
    if not all(isinstance(fields.get(k), str) and fields[k].strip() for k in
               ("branch", "name", "phase", "bottleneck", "version_date", "finding_evidence_id", "quality_reference")):
        raise ValueError("Missing release metadata for reviewed supplement: " + pid)
    if paper.get("version") and paper["version"] != version:
        raise ValueError("Resolve the catalog and supplement versions before publishing: " + pid)
    paper.update(version=version, version_url=f"https://arxiv.org/abs/{key}{version}",
                 pdf_url=f"https://arxiv.org/pdf/{key}{version}", branch=fields["branch"],
                 version_date=fields["version_date"])
    index_sha256 = digest((json.dumps(index, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    doc = {"url": note["url"], "version": version, "sha256": note["sha256"], "format": "html",
           "index_sha256": index_sha256}
    checked = {}
    for item in note["evidence"]:
        eid = evidence_id(pid, item["id"])
        checked[eid] = {**item, "id": eid, "document_id": _document_id(pid, doc), "paper_id": pid,
                        "version": version, "sha256": note["sha256"], "review": note["review"],
                        "verification": "verified", "reason": None, "source_url": doc["url"] + "#" + item["anchor"],
                        "context": _source_context(locate(index, item), item["needle"])}
    links = note["links"]
    conditions = list(dict.fromkeys(c for link in links for c in link["reported_conditions"]))
    costs = list(dict.fromkeys(c for link in links for c in link["costs"]))
    open_conditions = list(dict.fromkeys(c for link in links for c in link["open_conditions"]))
    selected = next((e for e in note["evidence"] if e["id"] == fields["finding_evidence_id"]), None)
    if selected is None:
        raise ValueError("Missing reviewed finding evidence for " + pid)
    relations = []
    for link in links:
        prior = link["prior_method_id"].split("#")[0]
        refs = [{"paper_id": prior, "id": e, "role": "prior_method"} for e in link["prior_evidence_ids"]]
        refs.extend({"paper_id": pid, "id": e, "role": "successor_method"} for e in link["evidence_ids"])
        relations.append({**{k: link[k] for k in ("kind", "scope", "kept", "changed", "reported_conditions",
                                                    "open_conditions", "costs")},
                          "subject": note["method_id"], "object": link["prior_method_id"], "evidence": refs})
    method = {"id": note["method_id"].split("#")[1], "name": fields["name"], "phase": fields["phase"],
              "operation": note["method"], "bottleneck": fields["bottleneck"], "conditions": conditions,
              "costs": costs, "quality": {"kind": "task_metric", "reference": fields["quality_reference"]},
              "evidence_ids": [e["id"] for e in note["evidence"]]}
    record = {"schema_version": "0.1", "paper_id": pid, "document": {"url": doc["url"], "version": version},
              "methods": [method], "relationships": relations, "evidence": note["evidence"],
              "findings": [{"id": selected["id"], "kind": "measurement", "claim": selected["paraphrase"],
                            "conditions": [], "costs": [], "evidence_ids": [selected["id"]]}],
              "unknowns": [{"field": "deployment", "reason": c} for c in open_conditions]}
    validate_record(record, paper, catalog)
    return paper, record, doc, checked


VERSION_FIELDS = ("version", "version_url", "pdf_url", "version_date", "branch", "calibration_wave",
                  "subbranch", "primary_topic_path", "archive_source")


def selected_paper(paper, locked):
    return {**{key: value for key, value in paper.items() if key not in VERSION_FIELDS},
            **{key: locked[key] for key in VERSION_FIELDS if key in locked}}


def review_version(paper, document):
    if paper.get("version") == document["version"]:
        return paper
    pid = paper["paper_id"]
    if not pid.startswith("arxiv:"):
        raise ValueError("An old non-arXiv job needs its original versioned catalog entry")
    ref = pid.split(":", 1)[1] + document["version"]
    return {**{k: v for k, v in paper.items() if k not in ("version_date", "archive_source")}, "version": document["version"],
            "version_url": "https://arxiv.org/abs/" + ref, "pdf_url": "https://arxiv.org/pdf/" + ref}


@dataclass(frozen=True)
class ReleaseSelection:
    catalog: dict
    approved: dict
    witnesses: dict
    jobs: dict
    receipts: dict
    provenance: dict
    blocked_relations: dict
    withdrawals: tuple
    mode: str
    latest_reviews: int
    inherited: frozenset
    source_conflicts: dict


def _inherited_catalog_only(receipt, reason, *, item_reasons=None):
    return {**receipt, "items": {}, "relations": {}, "status": "catalog_only", "external_dependencies": [],
            "projected_record_token": None, "catalog_only_reason": reason,
            "reasons": {**receipt.get("reasons", {}), **(item_reasons or {})}}


def _legacy_fact_dependencies(record):
    endpoints = {relation["object"].split("#", 1)[0] for relation in record["relationships"] if "#" in relation["object"]}
    witnesses = {ref["paper_id"] for relation in record["relationships"] for ref in relation["evidence"]}
    return (endpoints | witnesses) - {record["paper_id"]}


def select_release(catalog, authors, *, baseline=None, notes_dir=None, supplement_sources=None,
                   known_withdrawals=(), on_invalid=None):
    """Choose locked sources before compiling any evidence, graph, or package row."""
    from library import with_pins

    baseline = baseline or {}
    old_records = baseline.get("records", {})
    old_receipts = baseline.get("projection_receipts", {})
    withdrawals_by_id = {row["withdrawal_id"]: row for row in
                         (*baseline.get("withdrawals", ()), *known_withdrawals,
                          *(row for snapshot, _ in authors for row in snapshot.withdrawals))}
    withdrawals = tuple(withdrawals_by_id[key] for key in sorted(withdrawals_by_id))
    withdrawal_policy = WithdrawalPolicy(withdrawals)
    mode = (PILOT if withdrawals or baseline.get("mode") == PILOT
            or any(snapshot.mode == PILOT for snapshot, _ in authors) else LEGACY)
    catalog = {pid: dict(row) for pid, row in catalog.items()}
    approved, witnesses, jobs, receipts, facts = {}, {}, {}, {}, {}
    inherited, provenance = set(), {}
    latest_reviewed = set()

    def remove(pid):
        old = approved.pop(pid, None)
        if old:
            for item in old[0]["evidence"]:
                witnesses.pop(evidence_id(pid, item["id"]), None)
        facts.pop(pid, None)
        jobs.pop(pid, None)
        receipts.pop(pid, None)
        inherited.discard(pid)
        latest_reviewed.discard(pid)

    for pid, record in sorted(old_records.items()):
        initial = baseline["catalog"][pid]
        catalog[pid] = selected_paper(catalog[pid], initial)
        lock = old_receipts.get(pid, {})
        token = lock.get("fact_revision_id") or baseline.get("receipts", {}).get(pid, {}).get("record_token")
        if lock.get("kind") == "derived_projection":
            if withdrawal_policy.revision_withdrawn(pid, token):
                receipts[pid] = _inherited_catalog_only(lock, "withdrawn_revision")
                continue
            item_reasons = inherited_withdrawal_reasons(pid, record, lock, withdrawal_policy)
            if item_reasons:
                receipts[pid] = _inherited_catalog_only(lock, "inherited_withdrawal_requires_authoring",
                                                        item_reasons=item_reasons)
                continue
        elif withdrawal_policy.legacy_blocked(pid, token, lock.get("approved_at")):
            if lock:
                receipts[pid] = _inherited_catalog_only(lock, "legacy_withdrawal_requires_authoring")
            continue
        doc = baseline["documents"][pid]
        for item in record["evidence"]:
            eid = evidence_id(pid, item["id"])
            ref = baseline["witnesses"][eid]
            if (ref["verification"] != "verified" or ref["document_id"] != _document_id(pid, doc)
                    or ref["sha256"] != doc["sha256"] or ref["version"] != doc["version"]
                    or ref["id"] != eid or ref["paper_id"] != pid
                    or any(ref.get(k) != item.get(k) for k in ("anchor", "page", "locator", "needle", "paraphrase"))):
                raise ValueError("Base witness no longer identifies its approved document: " + eid)
            witnesses[eid] = ref
        approved[pid] = record, doc
        if lock:
            receipts[pid] = lock
        inherited.add(pid)

    for pid, receipt in old_receipts.items():
        if pid not in old_records and pid in catalog:
            receipts[pid] = receipt

    for snapshot, workspace in authors:
        pins = with_pins(catalog, workspace)
        latest_reviewed = set()
        for pid, job in sorted(snapshot.jobs.items()):
            review = strict_loads(job["review_data"]) if job["review_data"] else {}
            if job["issue"] or review.get("decision") != "verified":
                continue
            if withdrawal_policy.legacy_blocked(pid, job["record_token"], snapshot.legacy_approval.get(pid)):
                continue
            try:
                source = strict_loads(job["source_data"])
                lock = snapshot.legacy_catalog.get(pid) or review_version(pins[pid], source)
                paper = selected_paper(catalog[pid], lock)
                record, doc, checked = check_reviewed_job(pid, job, paper, catalog, workspace / "sources")
            except (KeyError, TypeError, ValueError, OSError) as problem:
                if on_invalid is None:
                    raise
                on_invalid(workspace, pid, problem)
                continue
            remove(pid)
            approved[pid] = record, doc
            catalog[pid] = paper
            witnesses.update(checked)
            jobs[pid] = job
            latest_reviewed.add(pid)
        for pid, revision in sorted(snapshot.facts.items()):
            if withdrawal_policy.revision_withdrawn(pid, revision.revision_id):
                continue
            remove(pid)
            catalog[pid] = selected_paper(catalog[pid], revision.paper)
            facts[pid] = revision, workspace / "sources"
            latest_reviewed.add(pid)

    if notes_dir:
        schema = Path(__file__).resolve().parents[1] / "references" / "supplement.schema.json"
        validator = Draft202012Validator(strict_loads(schema.read_text(encoding="utf-8")))
        for path in sorted(Path(notes_dir).glob("*.json")):
            note = strict_loads(path.read_text(encoding="utf-8"))
            err = next(validator.iter_errors(note), None)
            if err:
                raise ValueError(f"Invalid supplement {path.name} at {err.json_path}: {err.message}")
            pid = note["paper_id"]
            if pid not in catalog or pid in approved or pid in facts:
                continue
            if any(row["paper_id"] == pid for row in withdrawals):
                continue
            paper, record, doc, checked = _checked_note(note, catalog, Path(supplement_sources))
            catalog[pid] = paper
            approved[pid] = record, doc
            witnesses.update(checked)

    inherited_facts = {pid: receipts[pid] for pid in inherited
                       if receipts.get(pid, {}).get("kind") == "derived_projection"}
    if mode == PILOT:
        projected = FactProjection(facts, catalog, inherited_facts, withdrawal_policy).compile()
        for pid in projected.invalid_inherited:
            previous = receipts[pid]
            remove(pid)
            receipts[pid] = _inherited_catalog_only(previous, "inherited_support_changed")
        approved.update(projected.approved)
        witnesses.update(projected.witnesses)
        receipts.update(projected.receipts)
        provenance.update(projected.provenance)
        for pid in inherited:
            provenance.update(receipts.get(pid, {}).get("relations", {}))

    affected = {row["paper_id"] for row in withdrawals}
    while affected:
        # A legacy signature attests the whole record, including cross-paper assertions.
        # Hold affected records until an authoring ledger can project independent items.
        held = {pid for pid, (record, _) in approved.items()
                if receipts.get(pid, {}).get("kind") != "derived_projection"
                and _legacy_fact_dependencies(record) & affected}
        for pid in held:
            receipt = receipts.get(pid)
            if not receipt and pid in jobs:
                receipt = {"kind": LEGACY, "fact_revision_id": jobs[pid]["record_token"]}
            remove(pid)
            if receipt:
                receipts[pid] = _inherited_catalog_only(receipt, "legacy_dependency_withdrawn")
        affected = held

    blocked_relations = {}
    for pid, (record, _) in approved.items():
        for relation in record["relationships"]:
            key = tuple(relation[k] for k in ("kind", "subject", "object"))
            if mode == PILOT and key[0] == "USES_MECHANISM":
                blocked_relations[key] = "Shared mechanism assertions are outside the facts-only projection"
            elif pid in inherited and not receipts.get(pid, {}).get("relations"):
                other_papers = {ref["paper_id"] for ref in relation["evidence"]} | {key[2].split("#", 1)[0]}
                if any(other in old_records and other not in inherited for other in other_papers):
                    blocked_relations[key] = "Historical assertion endpoints no longer use their approved revisions"
    documents = {pid: doc for pid, (_, doc) in approved.items()}
    documents.update((pid, revision.source) for pid, (revision, _) in facts.items())
    conflicts = select_conflicts(catalog, documents, authors, baseline)
    return ReleaseSelection(catalog, approved, witnesses, jobs, receipts, provenance, blocked_relations,
                            withdrawals, mode, len(latest_reviewed), frozenset(inherited), conflicts)


def build_release_graph(*, relate, graph_path, selection, citations):
    return build_approved_graph(relate, graph_path, selection.catalog, selection.approved, selection.witnesses,
                                citations, provenance=selection.provenance, blocked=selection.blocked_relations)


def build_approved_graph(relate, graph_path, catalog, approved, witnesses, citations, *, provenance=None, blocked=None):
    """Build and verify a Relate graph from one snapshot of already checked records."""
    payload, deferred = projection(catalog, approved)
    provenance, blocked = provenance or {}, blocked or {}
    relations = []
    for relation in payload["relations"]:
        key = tuple(relation[k] for k in ("kind", "subject", "object"))
        if key in blocked:
            deferred.append(dict(zip(("kind", "subject", "object"), key)) | {"reason": blocked[key]})
            continue
        if relation["id"] in provenance:
            relation["review_provenance"] = provenance[relation["id"]]
            relations.append(relation)
            continue
        owner = relation["subject"].split("#")[0]
        record = approved[owner][0]
        relation["review_provenance"] = witnesses[evidence_id(owner, record["evidence"][0]["id"])]["review"]
        relations.append(relation)
    payload["relations"] = relations
    used = {relation["object"] for relation in relations if relation["kind"] == "USES_MECHANISM"}
    payload["mechanisms"] = [row for row in payload["mechanisms"] if row["id"] in used]
    indexed = {row["id"]: row for row in payload["papers"]}
    for pid, paper in sorted(catalog.items()):
        if pid not in indexed:
            row = {"id": pid, "title": paper["title"], "branch": paper.get("branch"), "unknowns": []}
            payload["papers"].append(row)
            indexed[pid] = row
        indexed[pid].update(review_status="reviewed" if pid in approved else "catalog_only",
                            openalex_id=paper.get("openalex_id"))
    stubs = {}
    for citation in citations:
        if citation["citing_id"] not in catalog:
            raise ValueError("Citation source has no catalog record: " + citation["citing_id"])
        target = citation["cited_id"]
        if target not in catalog:
            if target != "openalex:" + citation["cited_openalex_id"]:
                raise ValueError("Unresolved citation has no matching OpenAlex identity: " + target)
            stubs[target] = {"id": target, "openalex_id": citation["cited_openalex_id"]}
    payload.update(citation_stubs=list(stubs.values()), citations=citations)
    counts = rebuild_graph(relate, Path(graph_path), payload)
    kinds = Counter(row["kind"] for row in payload["relations"])
    counts.update(reviewed_papers=len(approved), by_assertion_kind=dict(sorted(kinds.items())),
                  reviewed_method_relations=sum(kinds[k] for k in ("MODIFIES", "BUILDS_ON", "USES_MECHANISM")),
                  lineage_assertions=kinds["MODIFIES"] + kinds["BUILDS_ON"], openalex_citations=len(citations),
                  deferred_assertions=deferred)
    return counts
