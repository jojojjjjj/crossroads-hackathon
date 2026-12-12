"""Generate a topic card from a frozen assessment and its source-checked screening."""

from collections import Counter
from urllib.parse import urlsplit

from followup import check_verdict
from records import fingerprint


LABELS = {
    "audit": "Screening outcome", "confirmed": "Joint experiment confirmed",
    "no_joint": "The reviewed evidence has not established a joint experiment meeting every requirement.",
    "not_assessed": "The screening contains no explicit same-experiment verdict.",
    "search": "Search window", "candidates": "Candidates retained", "primary": "Full papers checked",
    "followup": "Frozen follow-up", "gaps": "Full-text or source gaps", "unchecked": "Without a question-specific reading",
    "partial_search": "The index search had coverage gaps.",
    "scoped": "This conclusion applies to the screened sources and versions.",
    "full_text": "full text", "author_artifact": "author materials", "abstract_only": "abstract only",
    "metadata_only": "metadata only", "unverified": "unverified", "none": "none",
}

TRANSFER_DECISIONS = {
    "reject_under_stated_conditions": "Reject this transfer under the stated requirements. A source-backed observation conflicts with a required condition.",
    "insufficient_evidence": "The source evidence is insufficient to judge the required conditions. Keep the transfer undecided.",
    "conditional_test": "Keep this as a conditional research question. Some required conditions still need a matched test.",
    "supported_for_checked_conditions": "The individual required checks have source support. Joint performance in the proposed deployment still needs verification.",
}


def _transfer_decision(dimensions):
    states = {dim["status"] for dim in dimensions if dim["required"]}
    if "conflict" in states:
        return "reject_under_stated_conditions"
    if states == {"supported"}:
        return "supported_for_checked_conditions"
    if states.intersection({"supported", "partial"}):
        return "conditional_test"
    return "insufficient_evidence"


def _check_inputs(assessment, screening):
    for stage, report, field in (("R4", assessment, "assessment_sha256"), ("R5", screening, "screening_sha256")):
        if report.get("node_id") != stage or report.get(field) != fingerprint({k: v for k, v in report.items() if k != field}):
            raise ValueError(f"{stage} input is incomplete or changed. Regenerate the frozen report.")
    for field in ("question", "question_id", "target_method_id", "candidate_method_id", "publication",
                  "protocol_sha256", "assessment_sha256"):
        if not assessment.get(field) or assessment[field] != screening.get(field):
            raise ValueError("R4 and R5 disagree on " + field)
    if not all(assessment.get(k) for k in ("route_steps", "evidence", "dimensions")):
        raise ValueError("R6 requires the assessed route, its evidence and its conditions")
    if assessment.get("domain_selection") != screening.get("domain_selection"):
        raise ValueError("R4 and R5 refer to different domain selections")


def _citations(assessment, studies, followups, leads):
    citations = {}

    def add(key, source, label):
        url = source["source_url"]
        if key in citations or urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).netloc:
            raise ValueError(f"Duplicate reference or invalid source URL for {key}")
        citations[key] = {"url": url, "label": label, "locator": source["locator"]}

    for key, ref in assessment["evidence"].items():
        if key != ref["id"]:
            raise ValueError("R4 evidence identity mismatch")
        add(key, ref, f"{ref['paper_id']} {ref['version']}, {ref['locator']}")
    selection = assessment.get("domain_selection", {})
    for key, ref in selection.get("evidence", {}).items():
        if ref["id"] != key or (key in citations and citations[key]["url"] != ref["source_url"]):
            raise ValueError("The domain selection has inconsistent source evidence")
        if key not in citations:
            add(key, ref, f"{ref['paper_id']} {ref['version']}, {ref['locator']}")
    for work in leads:
        for ref in work["sources"]:
            key = ref["id"]
            if key in citations:
                if citations[key]["url"] != ref["source_url"]:
                    raise ValueError("Screening locator differs from its route witness: " + key)
            else:
                fragment = urlsplit(ref["source_url"]).fragment
                place = f"#{fragment}" if fragment else ref["locator"]
                add(key, ref, f"{work['title'].split(':')[0]} {ref['version']} {place}")
    for study in [*studies, *followups]:
        work_id = study.get("work_id") or study["paper_id"]
        for i, finding in enumerate(study["findings"]):
            add(f"{work_id}@{i}", finding, f"{study['title'].split(':')[0]}, {finding['locator']}")
    for step in assessment["route_steps"]:
        for side in ("source", "destination"):
            ids = step[side + "_evidence_ids"]
            if not ids or any(key not in citations for key in ids):
                raise ValueError("Route step lacks evidence for " + side)
    return citations


def _check_sections(sections, citations):
    if not isinstance(sections, list) or not sections:
        raise ValueError("A topic card needs sections")
    for section in sections:
        if not isinstance(section["heading"], str) or not section["heading"].strip() or not section["items"]:
            raise ValueError("Each card section needs a heading and content")
        for item in section["items"]:
            kind, refs = item["kind"], item["refs"]
            if kind not in {"evidence", "scope", "proposal"} or not isinstance(item["text"], str) or not item["text"].strip():
                raise ValueError("Invalid card statement")
            if not isinstance(refs, list) or (kind == "evidence" and not refs):
                raise ValueError("An evidence claim requires a source reference")
            for key in refs:
                if key not in citations:
                    raise ValueError("Unknown topic-card reference: " + str(key))


def _default_sections(assessment, studies, followups, confirmed, leads, decision):
    def item(kind, text, refs=()):
        return {"kind": kind, "text": text, "refs": list(refs)}

    sections = []
    domain = assessment.get("domain_selection")
    if domain:
        items = [item("scope", domain["domain"])]
        if domain["constraints"]:
            items.append(item("scope", "Requested conditions. " + " ".join(domain["constraints"])))
        items.append(item("evidence", f"The selected seed `{domain['method_id']}` ranked {domain['rank']}. {domain['bottleneck']}",
                          domain["evidence"]))
        if domain.get("branch_scope") in {"cross-branch", "within-branch"}:
            items.append(item("scope", f"R3 searched for {domain['branch_scope']} routes."))
        sections.append({"heading": "Domain and bottleneck", "items": items})
    route = []
    for step in assessment["route_steps"]:
        source = step.get("source_paper_title", step["from_method_id"]).split(": ", 1)[0]
        destination = step.get("destination_paper_title", step["to_method_id"]).split(": ", 1)[0]
        if source == destination:
            source, destination = step["from_method_id"], step["to_method_id"]
        if step["kind"] in {"BUILDS_ON", "MODIFIES"}:
            predecessor, successor = (source, destination) if step["direction"] == "to_successor" else (destination, source)
            verb = "builds on" if step["kind"] == "BUILDS_ON" else "modifies"
            claim = f"{successor} {verb} {predecessor}."
        elif step["kind"] == "SHARED_MECHANISM":
            claim = f"Both methods use {step.get('mechanism_name') or step.get('mechanism_id') or 'the same reviewed mechanism'}."
        else:
            claim = "The paper describes both methods."
        route.append(item("scope", f"**{source} → {destination}**"))
        detail = [step[key] for key in ("kept", "changed") if step.get(key)]
        if not detail and step.get("scope"):
            detail = [step["scope"]]
        refs = list(dict.fromkeys(step["source_evidence_ids"] + step["destination_evidence_ids"]))
        route.append(item("evidence", " ".join([claim, *detail]), refs))
        if step["kind"] == "SHARED_MECHANISM":
            for side, paper in (("source", source), ("destination", destination)):
                scope = step.get(side + "_mechanism_scope")
                if scope:
                    route.append(item("evidence", paper + ". " + scope, step[side + "_evidence_ids"]))
        for key, label in (("reported_conditions", "Reported conditions"), ("open_conditions", "Still to verify")):
            values = step.get(key)
            if values:
                route.append(item("scope", f"**{label}** — " + " ".join(values)))
    conditions, proposal = [], []
    for dim in assessment["dimensions"]:
        refs = list(dict.fromkeys(ref for check in dim["checks"] for obs in check["observations"]
                                  for ref in obs["evidence_ids"]))
        conditions.append(item("scope", f"{dim['id']} ({dim['status']}). {dim['requirement']}", refs))
        if domain:
            for check in dim["checks"]:
                for observation in check["observations"]:
                    conditions.append(item("evidence", f"{check['id']} ({observation['status']}). "
                                           f"{observation['rationale']} {observation['reason']}", observation["evidence_ids"]))
                if not check["observations"]:
                    conditions.append(item("scope", f"{check['id']} (unknown). No reviewed observation was supplied."))
        if dim["required"] and dim["status"] != "supported":
            proposal.append(item("proposal", dim["requirement"]))
    prior = []
    for study in [*studies, *followups]:
        wid = study.get("work_id") or study["paper_id"]
        findings = study["findings"]
        if not findings:
            prior.append(item("scope", f"{study['title']}. {study['remaining']}"))
            continue
        covered = {}
        for i, finding in enumerate(findings):
            if finding["axis"] in {"retrieval", "latency"}:
                covered.setdefault(finding["axis"], i)
        selected = list(covered.values()) or [0]
        observations = " ".join(findings[i]["observation"] for i in selected)
        prior.append(item("evidence", f"{study['title']}. {observations}", [f"{wid}@{i}" for i in selected]))
        prior.append(item("scope", study["remaining"]))
    if confirmed:
        proposal.insert(0, item("proposal", "Compare any extension against the confirmed experiment and identify the changed conditions."))
    if not proposal:
        proposal.append(item("proposal", "Test whether the supported conditions and endpoints hold together in the target deployment."))
    sections.extend([{"heading": "Transfer route", "items": route}, {"heading": "Deployment conditions", "items": conditions}])
    if leads:
        source_rows = [item("scope", f"Showing {min(len(leads), 5)} of {len(leads)} retrieved works with reviewed "
                            "passages. Each passage describes its own experiment or method. A question-specific comparison remains open.")]
        for work in leads[:5]:
            source_rows.append(item("evidence", f"{work['title']}. {work['statement']}",
                                    [ref["id"] for ref in work["sources"]]))
        sections.append({"heading": "Prior work from the local records", "items": source_rows})
    if prior:
        sections.append({"heading": "Prior measurements", "items": prior})
    if decision == "reject_under_stated_conditions":
        blocked = [dim["id"] for dim in assessment["dimensions"] if dim["required"] and dim["status"] == "conflict"]
        sections.append({"heading": "Blocking conditions", "items": [item("scope", ", ".join(blocked))]})
    else:
        sections.append({"heading": "Proposed comparison", "items": proposal})
    return sections


def build_card(assessment, screening, brief=None):
    _check_inputs(assessment, screening)
    followup = screening.get("followup") or {}
    studies, followups = screening["reviewed_works"], followup.get("results", [])
    if followup and not followup.get("joint_requirements"):
        raise ValueError("The joint screening requires explicit conditions")
    confirmed = []
    base_decisions = followup.get("base_verdicts", [])
    if base_decisions and [v["work_id"] for v in base_decisions] != [work["paper_id"] for work in studies]:
        raise ValueError("Base joint assessments do not match the rechecked papers")
    for work, verdict in zip(studies, base_decisions):
        expanded = {**work, "joint_status": verdict["joint_status"], "read_level": "full_text",
                    "sources": [{"kind": "paper"}], "findings": [{**f, "source": 0} for f in work["findings"]]}
        check_verdict(expanded, followup["joint_requirements"])
        if verdict["joint_status"] == "confirmed":
            confirmed.append(work["paper_id"])
    for work in followups:
        check_verdict(work, followup["joint_requirements"])
        if work["joint_status"] == "confirmed":
            confirmed.append(work["work_id"])
    if confirmed != followup.get("confirmed_work_ids", []):
        raise ValueError("R5 confirmed-work list disagrees with the individual readings")
    if followup and [w["work_id"] for w in followups] != followup["frozen_pending_ids"]:
        raise ValueError("R5 follow-up readings do not cover the frozen list in order")
    verdict = "confirmed" if confirmed else "no_joint" if followups else "not_assessed"
    decision = _transfer_decision(assessment["dimensions"])
    leads = screening.get("reviewed_record_leads", [])
    citations = _citations(assessment, studies, followups, leads)
    labels = dict(LABELS)
    if screening["search"]["scope"].get("mode") == "local_published_and_user_data":
        labels["search"] = "Local publication-date window"
        labels["followup"] = "Published follow-up readings"
        labels["partial_search"] = "Local screening has unresolved lookups."
        labels["scoped"] = "This conclusion covers only the installed package, local additions and reviewed versions."
        labels["primary"] = "Full papers checked for this question in R5"
    if brief is None:
        title = assessment["question"]
        sections = _default_sections(assessment, studies, followups, confirmed, leads, decision)
        for ref in assessment["evidence"].values():
            # Use the original's language-independent anchor in compact link labels. The citation
            # still carries the full curator-written locator, including legacy non-English locators.
            fragment = urlsplit(ref["source_url"]).fragment
            if fragment:
                citations[ref["id"]]["label"] = f"{ref['paper_id']} {ref['version']} #{fragment}"
    else:
        if brief["question_id"] != assessment["question_id"] or not isinstance(brief["title"], str) or not brief["title"].strip():
            raise ValueError("The topic-card brief must identify this question and provide a title")
        for key in ("assessment_sha256", "screening_sha256"):
            if key in brief and brief[key] != screening[key]:
                raise ValueError("The topic-card brief was written against different evidence: " + key)
        title, sections = brief["title"], brief["sections"]
        for key, label in brief.get("reference_labels", {}).items():
            if key not in citations or not isinstance(label, str) or not label.strip():
                raise ValueError("Invalid reference label: " + key)
            citations[key]["label"] = label
        for key, value in brief.get("labels", {}).items():
            if key not in LABELS or not isinstance(value, str) or not value.strip():
                raise ValueError("Invalid topic-card label: " + key)
            labels[key] = value
    _check_sections(sections, citations)
    search = screening["search"]
    levels = dict(Counter(r["read_level"] for r in followups))
    lacking = [r["work_id"] for r in followups if r["read_level"] != "full_text"]
    gaps = [g.get("paper_id") or g.get("note") or g.get("reason") for g in screening["review_gaps"]]
    unchecked = screening["candidates_without_question_reading"]
    if "reviewed_record_leads" in screening:
        missing_sources = [row["work_id"] for row in search["candidates"] if row["review_status"] == "metadata_only"]
    else:
        missing_sources = unchecked
    coverage = {"retained": len(search["candidates"]), "full_text": len(studies) + levels.get("full_text", 0),
                "followup_levels": levels, "unverified_fulltexts": list(dict.fromkeys(lacking + gaps + missing_sources)),
                "without_question_reading": unchecked, "review_gaps": screening["review_gaps"],
                "search_status": search["status"], "date_from": search["scope"].get("date_from"),
                "date_to": search["scope"].get("date_to")}
    return {"node_id": "R6", "question_id": assessment["question_id"], "question": assessment["question"],
            "title": title, "sections": sections, "labels": labels, "verdict": verdict, "confirmed_work_ids": confirmed,
            "coverage": coverage, "citations": citations, "target_method_id": assessment["target_method_id"],
            "candidate_method_id": assessment["candidate_method_id"], "route_steps": assessment["route_steps"],
            "transfer_decision": decision, "reviewed_record_leads": leads,
            **({"domain_selection": assessment["domain_selection"]} if "domain_selection" in assessment else {}),
            "route_evidence": assessment["evidence"], "conditions": assessment["dimensions"],
            "joint_applicability": assessment["joint_applicability"], "reviewed_works": studies, "followup": followup,
            "search": search, "publication": assessment["publication"], "protocol_sha256": assessment["protocol_sha256"],
            "assessment_sha256": assessment["assessment_sha256"], "screening_sha256": screening["screening_sha256"],
            "review_files_sha256": screening["review_files_sha256"], "brief_sha256": fingerprint(brief) if brief else None}


def render_card(card):
    labels, coverage = card["labels"], card["coverage"]
    lines = ["# " + card["title"]]
    if card.get("transfer_decision"):
        lines.extend(["", TRANSFER_DECISIONS[card["transfer_decision"]]])
    for section in card["sections"]:
        lines.extend(["", "## " + section["heading"], ""])
        for item in section["items"]:
            links = []
            for key in item["refs"]:
                citation = card["citations"][key]
                label = citation["label"].replace("[", r"\[").replace("]", r"\]")
                links.append(f"[{label}](<{citation['url']}>)")
            lines.append("- " + item["text"] + (" " + " · ".join(links) if links else ""))
    lines.extend(["", "## " + labels["audit"], "", labels[card["verdict"]]])
    if card["confirmed_work_ids"]:
        lines.append("")
        for r in [*card["reviewed_works"], *card["followup"]["results"]]:
            if (r.get("work_id") or r.get("paper_id")) in card["confirmed_work_ids"]:
                urls = dict.fromkeys(f["source_url"] for f in r["findings"] if f.get("experiment_id") == r["experiment_id"])
                lines.append("- " + r["title"] + " · " + " · ".join(f"[{r['experiment_id']}](<{u}>)" for u in urls))
    levels = ", ".join(f"{labels.get(k, k)} {n}" for k, n in coverage["followup_levels"].items()) or labels["none"]
    by_id = {r["work_id"]: r for r in card["search"]["candidates"]}
    gap_links = []
    for key in coverage["unverified_fulltexts"]:
        title = by_id.get(key, {}).get("title", key)
        source = card["citations"].get(f"{key}@0")
        gap_links.append(f"[{title.split(':')[0]}](<{source['url']}>)" if source else str(title))
    gaps = " · ".join(gap_links) or labels["none"]
    lines.extend(["", f"- {labels['search']} {coverage['date_from'] or '…'} – {coverage['date_to'] or '…'}",
                  f"- {labels['candidates']} {coverage['retained']} · {labels['primary']} {coverage['full_text']}",
                  f"- {labels['followup']} {levels}", f"- {labels['gaps']} {gaps}",
                  f"- {labels['unchecked']} {len(coverage['without_question_reading'])}", "", labels["scoped"]])
    scope = card["search"]["scope"]
    if scope.get("mode") == "local_published_and_user_data":
        lines.extend(["", f"Local coverage through {scope['cutoff']} includes {scope['catalog_papers']} catalog papers, "
                      f"{scope['reviewed_method_papers']} with reviewed method and evidence records, and "
                      f"{scope['auxiliary_outside_catalog']} additional bibliographic leads in the packaged study collections."])
    if coverage["search_status"] != "ok":
        lines.append(labels["partial_search"])
    return "\n".join(lines)
