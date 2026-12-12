"""Verify study sources during publication and serve R5 entirely from local package data."""

from collections import Counter
from datetime import date
from pathlib import Path

from records import fingerprint, strict_loads
from related_work import reviewed_record_leads, search_related_work


def _pack_file(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or path.suffix != ".json":
        raise ValueError("Study inputs must be JSON files inside the source data pack")
    return path


def _read(path):
    return strict_loads(path.read_text(encoding="utf-8"))


def build_study_index(pack, authoring_workspace, catalog, approved_records, cutoff):
    """Reopen original bytes and verify every reading that will be accessible to package users."""
    from followup import apply_followup
    from study_evidence import review_candidates

    date.fromisoformat(cutoff)
    index = {"cutoff": cutoff, "questions": {}, "bibliography": {}}
    if pack is None:
        return index
    root = Path(pack).resolve()
    manifest = root / "study-collections.json"
    if not manifest.exists():
        return index
    for spec in _read(manifest)["collections"]:
        path = _pack_file(root, spec["protocol"])
        protocol = _read(path)
        key = fingerprint(protocol)
        prior = _read(_pack_file(root, spec["bibliography"]))
        if prior.get("protocol_sha256") != key or prior.get("question_id") != protocol["question_id"]:
            raise ValueError("Study bibliography belongs to a different research question")
        if key in index["questions"]:
            raise ValueError("Duplicate study collection for the same protocol")
        acquired_at = prior["search"]["retrieved_at"]
        if date.fromisoformat(acquired_at[:10]) > date.fromisoformat(cutoff):
            raise ValueError("The release cutoff predates a study collection: " + protocol["question_id"])
        candidates = prior["search"]["candidates"]
        readings = review_candidates(path, protocol, candidates, Path(authoring_workspace), False)
        for work in readings["reviewed_works"]:
            work.pop("discovery_channels", None)
            work.pop("independently_retrieved", None)
        collection = {"protocol": protocol, "bibliography_acquired_at": acquired_at,
                      "bibliography_ids": [w["work_id"] for w in candidates],
                      "reviewed_works": readings["reviewed_works"], "review_gaps": readings["review_gaps"],
                      "review_files_sha256": readings["review_files_sha256"]}
        if "followup" in spec:
            collection["followup"] = apply_followup(prior, readings, _pack_file(root, spec["followup"]),
                                                    Path(authoring_workspace), False)
        index["questions"][key] = collection
        for work in candidates:
            wid = work["work_id"]
            # Retain provenance of imported metadata. Discovery ranks and query logs belong to the build.
            compact = {k: work[k] for k in ("work_id", "paper_ids", "identifiers", "title", "authors", "publication_date")}
            compact["versions"] = [{k: row[k] for k in ("provider", "url", "version", "doi", "date") if row.get(k)}
                                   for row in work["versions"]]
            compact["bibliography_acquired_at"] = acquired_at
            if wid in index["bibliography"] and index["bibliography"][wid]["title"] != work["title"]:
                raise ValueError("Conflicting bibliography identity: " + wid)
            index["bibliography"][wid] = compact
    return index


def screen_local(protocol, assessment, catalog, approved_records, study_index, cutoff, limit=16, *, citations=(),
                 documents=None):
    """Screen the supplied, already loaded release and user catalog. Performs no file or network I/O."""
    key = fingerprint(protocol)
    if assessment.get("protocol_sha256") != key or assessment.get("node_id") != "R4":
        raise ValueError("R5 needs an assessment for this exact question")
    collection = study_index.get("questions", {}).get(key, {})
    acquired = [row["retrieved_at"][:10] for row in catalog.values() if row.get("retrieved_at")]
    local_cutoff = max([cutoff, *acquired])
    search = search_related_work(protocol["search"], catalog, approved_records, cutoff=local_cutoff, limit=limit,
                                 citations=citations, auxiliary=study_index.get("bibliography", {}),
                                 curated=collection.get("bibliography_ids", []), documents=documents)
    search["scope"]["package_cutoff"] = cutoff
    search["scope"]["study_verification_cutoff"] = study_index.get("cutoff", cutoff)
    search["scope"]["question_reading_collection_available"] = bool(collection)
    selected = search["candidates"]
    selected_ids = {key for row in selected for key in [row["work_id"], *row["bibliography_ids"]]}
    studies = [w for w in collection.get("reviewed_works", []) if w["paper_id"] in selected_ids]
    covered = {w["paper_id"] for w in studies}
    followup = collection.get("followup")
    if followup:
        results = [r for r in followup["results"] if r["work_id"] in selected_ids]
        base = [v for v in followup["base_verdicts"] if v["work_id"] in covered]
        followup = {**followup, "results": results, "frozen_pending_ids": [r["work_id"] for r in results],
                    "base_verdicts": base, "read_levels": dict(Counter(r["read_level"] for r in results)),
                    "full_text_still_unverified": [r["work_id"] for r in results if r["read_level"] != "full_text"],
                    "confirmed_work_ids": [v["work_id"] for v in base + results if v["joint_status"] == "confirmed"]}
        covered.update(r["work_id"] for r in results if r["read_level"] not in {"metadata_only", "unverified"})
    uncovered = []
    for work in selected:
        if not covered.intersection([work["work_id"], *work["bibliography_ids"]]):
            uncovered.append(work["work_id"])
        else:
            work["review_status"] = "published_question_reading_available"
    result = {k: assessment[k] for k in ("question", "question_id", "publication", "protocol_sha256",
                                          "assessment_sha256", "target_method_id", "candidate_method_id")}
    result.update(node_id="R5", search=search, reviewed_works=studies, review_gaps=collection.get("review_gaps", []),
                  review_files_sha256=collection.get("review_files_sha256", {}),
                  candidates_without_question_reading=uncovered,
                  scope_note="This search covers the published local bibliography, verified records and local additions "
                             "through the stated cutoff. Claims about joint measurements apply only to the "
                             "question-specific readings on file. Other papers, later versions and unchecked conditions remain open.")
    if not collection:
        result["reviewed_record_leads"] = reviewed_record_leads(selected, approved_records, documents=documents)
    if "domain_selection" in assessment:
        result["domain_selection"] = assessment["domain_selection"]
    if followup:
        result["followup"] = followup
    return {**result, "screening_sha256": fingerprint(result)}
