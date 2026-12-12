"""Search the installed catalog, reviewed records and local paper citations."""

from collections import defaultdict
from datetime import date
import re

from openalex import _equivalence, _ids, _title_key
from records import evidence_id
from route_evidence import source_url


def _terms(text, terms):
    words = " " + _title_key(text) + " "
    return [term for term in terms if (" " + _title_key(term) + " ") in words]


def _date_status(value, start, end):
    if not value or not re.fullmatch(r"\d{4}(?:-\d{2})?(?:-\d{2})?", str(value)):
        return "unknown"
    value = str(value)
    return "outside" if value > end[:len(value)] or (start and value < start[:len(value)]) else "in_range"


def _local(paper):
    pid = paper["paper_id"]
    ids = {pid, *paper.get("identifiers", [])}
    ids.update(_ids(pid, paper.get("doi"), paper.get("openalex_id"), paper.get("arxiv_id"), *ids))
    topics = [topic["display_name"] if isinstance(topic, dict) else topic for topic in paper.get("topics", [])]
    fields = [paper.get(k) for k in ("branch", "subbranch")]
    return {"work_id": pid, "paper_ids": [pid], "identifiers": sorted(ids),
            "title": paper["title"], "authors": paper.get("authors", []),
            "publication_date": paper.get("first_public_date") or paper.get("publication_date") or paper.get("publication_year"),
            "topics": [t for t in topics + fields if t],
            "versions": [{"provider": "catalog", "version": paper.get("version"),
                          "date": paper.get("version_date"), "url": paper.get("version_url") or paper.get("source"),
                          "pdf_url": paper.get("pdf_url")}]}


def _local_works(catalog, auxiliary):
    works = {pid: {**_local(row), "bibliography_ids": []} for pid, row in catalog.items()}
    index = defaultdict(set)
    for pid, work in works.items():
        for key in _equivalence(work):
            index[key].add(pid)
    for aid, paper in auxiliary.items():
        keys = _equivalence(paper)
        exact = set().union(*(index[key] for key in paper["identifiers"]))
        matches = exact or set().union(*(index[key] for key in keys))
        if len(matches) > 1:
            raise ValueError("Ambiguous published bibliography identity: " + aid)
        wid = next(iter(matches), aid)
        if wid not in works:
            works[wid] = {**paper, "paper_ids": [], "bibliography_ids": [], "topics": []}
        work = works[wid]
        work["bibliography_ids"].append(aid)
        work["identifiers"] = sorted(set(work["identifiers"]) | set(paper["identifiers"]))
        for key in keys:
            index[key].add(wid)
    return works, index


def _by_id(value, index):
    return set().union(*(index.get(key, ()) for key in {value} | _ids(value)))


def _lookup(value, works, index):
    ids = _by_id(value, index)
    if ids:
        return ids
    return {wid for wid, row in works.items() if _title_key(value) == _title_key(row["title"])}


def _record_reference(pid, document, ref):
    anchor, page = ref.get("anchor"), ref.get("page")
    fmt = document.get("format") or ("html" if anchor else "pdf")
    return {"id": evidence_id(pid, ref["id"]), "locator": ref["locator"], "paraphrase": ref["paraphrase"],
            "source_url": source_url(document["url"], fmt, anchor=anchor, page=page), "version": document["version"]}


def _record_matches(pid, record, terms, document=None):
    matched, located = set(), set()
    for entry in record.get("methods", []) + record.get("findings", []) + record.get("evidence", []):
        searchable = " ".join(str(entry.get(k) or "") for k in
                              ("name", "operation", "bottleneck", "conditions", "costs", "claim", "needle", "paraphrase"))
        found = _terms(searchable, terms)
        if found:
            matched.update(found)
            located.update([entry["id"]] if "needle" in entry else entry.get("evidence_ids", []))
    refs = [_record_reference(pid, document or record["document"], ref)
            for ref in record.get("evidence", []) if ref["id"] in located]
    return matched, refs


def reviewed_record_leads(candidates, records, *, documents=None):
    """Recover a cited finding or operation per retained paper without interpreting it as a protocol reading."""
    leads = []
    documents = documents or {}
    for work in candidates:
        pid = work["work_id"]
        if work["review_status"] != "accepted_record_available":
            continue
        record = records[pid]
        entries = [("finding", row) for row in record["findings"]] + [("method", row) for row in record["methods"]]
        matched = set(work["matched_evidence_ids"])
        candidates_with_refs = [(kind, row) for kind, row in entries if row.get("evidence_ids")]
        if not candidates_with_refs:
            continue
        def relevant(item):
            return sum(evidence_id(pid, ref) in matched for ref in item[1]["evidence_ids"])
        kind, row = max(candidates_with_refs, key=relevant)
        ids = set(row["evidence_ids"])
        document = documents.get(pid, record["document"])
        refs = [_record_reference(pid, document, ref) for ref in record["evidence"] if ref["id"] in ids]
        if refs:
            leads.append({"work_id": pid, "title": work["title"], "kind": kind, "record_id": row["id"],
                          "statement": row["claim"] if kind == "finding" else row["operation"],
                          "conditions": row.get("conditions", []), "sources": refs,
                          "basis": "matched_record_evidence" if relevant((kind, row)) else "checked_record_for_retrieved_paper"})
    return leads


def search_related_work(protocol, catalog, accepted_records, *, cutoff, limit=16, citations=(), auxiliary=None,
                        curated=(), documents=None):
    """Return local bibliographic leads. Protocol-specific reading IDs are pinned alongside the ranked results."""
    terms = list(dict.fromkeys(protocol["terms"]))
    documents = documents or {}
    if not terms or any(not isinstance(t, str) or not _title_key(t) for t in terms):
        raise ValueError("Specify nonempty local search terms")
    if not 1 <= limit <= 100:
        raise ValueError("The independent candidate limit must be between 1 and 100")
    date.fromisoformat(cutoff)
    start, requested_end = protocol.get("date_from"), protocol.get("date_to") or cutoff
    if start and date.fromisoformat(start) > date.fromisoformat(requested_end):
        raise ValueError("date_from is after date_to")
    end = min(date.fromisoformat(requested_end), date.fromisoformat(cutoff)).isoformat()
    works, index = _local_works(catalog, auxiliary or {})
    focus = {spec: _lookup(spec, works, index) for spec in protocol.get("focus", [])}
    named = set().union(*(ids for ids in focus.values() if len(ids) == 1))
    curated = set(curated)
    targets = _lookup(protocol["citation_target"], works, index) if protocol.get("citation_target") else set()
    neighbor_edges = defaultdict(list)
    unresolved = set()
    for edge in citations:
        for subject, other, direction in (("citing_id", "cited_id", "target_cites_paper"),
                                            ("cited_id", "citing_id", "paper_cites_target")):
            if targets.intersection(_by_id(edge[subject], index)):
                neighbors = _by_id(edge[other], index)
                if not neighbors:
                    unresolved.add(edge[other])
                for neighbor in neighbors:
                    neighbor_edges[neighbor].append({"direction": direction, **edge})
    hits, later_revisions = [], []
    for wid, work in works.items():
        status = _date_status(work["publication_date"], start, end)
        if status == "outside" or (start and start > end):
            continue
        title_hits = _terms(work["title"], terms)
        topic_hits = _terms(" ".join(work["topics"]), terms)
        record = accepted_records.get(wid) or {}
        if record and _date_status(catalog[wid].get("version_date"), None, end) == "outside":
            later_revisions.append(wid)
            record = {}
        record_hits, refs = _record_matches(wid, record, terms, documents.get(wid))
        matched = set(title_hits) | set(topic_hits) | record_hits
        channels = []
        if title_hits or topic_hits:
            channels.append("local_bibliography_keywords")
        if record_hits:
            channels.append("accepted_record_keywords")
        if wid in neighbor_edges:
            channels.append("local_paper_citations")
        independent = bool(channels)
        if wid in named:
            channels.append("named_focus")
        planned = bool(curated.intersection(work["bibliography_ids"]))
        if planned:
            channels.append("published_question_reading")
        if not channels:
            continue
        hits.append({**work, "discovery": [{"channel": c, "date_status": status} for c in channels],
                     "named_focus": wid in named, "published_question_reading": planned,
                     "independently_retrieved": independent, "matched_terms": [t for t in terms if t in matched],
                     "matched_evidence_ids": [ref["id"] for ref in refs], "matched_evidence": refs,
                     "review_status": "accepted_record_available" if record else "metadata_only",
                     "citation_edges": neighbor_edges.get(wid, []),
                     "priority": {"title_term_matches": len(title_hits), "total_term_matches": len(matched)}})

    def rank(hit):
        parts = str(hit["publication_date"] or "").split("-")
        recent = tuple(-int(part) if part.isdigit() else 0 for part in parts)
        return (-hit["priority"]["title_term_matches"], -hit["priority"]["total_term_matches"], recent, hit["work_id"])

    ordered = sorted(hits, key=rank)
    selected = [row for row in ordered if row["independently_retrieved"]][:limit]
    kept = {row["work_id"] for row in selected}
    selected += [row for row in ordered if row["work_id"] not in kept and (row["named_focus"] or row["published_question_reading"])]
    gaps = [{"focus": term, "reason": "No unique local bibliographic identity"} for term, ids in focus.items() if len(ids) != 1]
    return {"status": "partial" if gaps else "ok", "candidates": selected, "gaps": gaps,
            "queries": [{"provider": "local", "terms": terms, "catalog_size": len(catalog)}],
            "scope": {"mode": "local_published_and_user_data", "terms": terms, "cutoff": cutoff,
                      "date_from": start, "date_to": end, "requested_date_to": requested_end,
                      "catalog_papers": len(catalog), "reviewed_method_papers": sum(
                          bool(record.get("methods") and record.get("evidence")) for key, record in accepted_records.items()
                          if key in catalog),
                      "auxiliary_bibliography_papers": len(auxiliary or {}),
                      "auxiliary_outside_catalog": len(works) - len(catalog), "unique_local_papers_scanned": len(works),
                      "named_focus": list(focus), "independent_limit": limit, "online_requested": False,
                      "citation_target": protocol.get("citation_target"), "citation_edges_available": len(citations),
                      "catalog_missing_citation_neighbors": len(unresolved),
                      "accepted_revisions_after_cutoff_excluded": sorted(later_revisions),
                      "matched_families_before_limit": len(hits), "returned": len(selected),
                      "candidate_list_truncated": len(selected) < len(hits),
                      "date_basis": "Local bibliographic publication dates intersect the requested window, bounded by the supplied data cutoff. Unknown dates remain flagged.",
                      "evidence_basis": "Local metadata and paper citations are leads. Each method or measurement claim needs a reviewed source locator."}}
