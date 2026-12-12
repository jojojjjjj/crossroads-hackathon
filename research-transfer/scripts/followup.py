"""Recheck a frozen R5 shortlist against source readings collected for that shortlist."""

from collections import Counter
from html.parser import HTMLParser
import json
import re
import unicodedata
from urllib.parse import quote, urlsplit

from records import fingerprint, strict_loads
from sources import atomic_write, digest, download, locate, match_excerpt, read_source


LEVELS = {"full_text": "paper", "author_artifact": "author_code", "abstract_only": "abstract",
          "metadata_only": "metadata"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def source_index(source, cache, online):
    url, sha, fmt = source["url"], source["sha256"], source["format"]
    require(urlsplit(url).scheme == "https" and re.fullmatch(r"[0-9a-f]{64}", sha)
            and source["version"].strip(), "Expected a pinned HTTPS source with a version and SHA-256")
    path = cache / sha
    if not path.exists() and not online:
        raise ValueError(f"Pinned source is unavailable offline: {url}")
    raw = path.read_bytes() if path.is_file() else download(url)
    require(digest(raw) == sha, "Original bytes differ from the review: " + url)
    if fmt == "pdf" or (fmt == "html" and url.startswith("https://arxiv.org/html/")):
        index = read_source(raw, fmt)
    elif fmt == "html":
        parser = PageText()
        parser.feed(raw.decode("utf-8"))
        index = {"format": fmt, "text": " ".join(parser.parts)}
    elif fmt in {"text", "json"}:
        text = raw.decode("utf-8")
        if fmt == "json":
            text = json.dumps(strict_loads(text), ensure_ascii=False)
        index = {"format": fmt, "text": text}
    else:
        raise ValueError("Unsupported reading format: " + fmt)
    if not path.is_file():
        atomic_write(path, raw)
    return index


def check_finding(finding, sources, indexes):
    position = finding["source"]
    require(type(position) is int and 0 <= position < len(sources), "Missing finding source")
    source, index = sources[position], indexes[position]
    require(all(isinstance(finding.get(k), str) and finding[k].strip()
                for k in ("axis", "observation", "needle", "locator")), "Incomplete finding")
    fragment = ""
    if index["format"] == "pdf" or finding.get("anchor"):
        passage = locate(index, finding)
        fragment = ("#page=" + str(finding["page"]) if index["format"] == "pdf"
                    else "#" + quote(finding["anchor"], safe=""))
    elif "lines" in finding:
        start, end = finding["lines"]
        lines = index["text"].splitlines()
        require(type(start) is type(end) is int and 1 <= start <= end <= len(lines), "Invalid line range")
        passage = "\n".join(lines[start-1:end])
        fragment = f"#L{start}-L{end}"
    else:
        passage = index["text"]
    require(match_excerpt(passage, finding["needle"]), "Missing excerpt at " + finding["locator"])
    target = source["url"] if index["format"] == "pdf" or finding.get("anchor") else source.get("landing_url", source["url"])
    if "lines" in finding and urlsplit(target).hostname != "github.com":
        fragment = ""  # Keep the printed line locator for formats without linkable line anchors.
    return {**finding, "source_url": target + fragment}


def check_verdict(review, axes):
    status = review["joint_status"]
    require(status in {"not_established", "confirmed", "unresolved"}, "Invalid joint status")
    if status == "confirmed":
        experiment = review.get("experiment_id")
        require(review["read_level"] == "full_text" and isinstance(experiment, str) and experiment.strip(),
                "A joint result needs a named experiment in a primary paper")
        for position, source in enumerate(review["sources"]):
            if source["kind"] == "paper":
                observed = {f["axis"] for f in review["findings"]
                            if f.get("experiment_id") == experiment and f["source"] == position}
                if set(axes) <= observed:
                    return
        raise ValueError("Joint result lacks same-experiment evidence in one source version for each condition")


def _title_key(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value).casefold() if c.isalnum())


def check_paper_identity(work, source, index):
    # The frozen title can differ slightly between a preprint and its proceedings record.
    part = urlsplit(source["url"])
    if part.hostname == "arxiv.org":
        preprint = re.fullmatch(r"/(?:html|pdf)/(\d{4}\.\d{4,5})v\d+(?:\.pdf)?", part.path)
        if preprint and "arxiv:" + preprint[1] in work["identifiers"]:
            return
    front = index["pages"][0] if index["format"] == "pdf" else index["text"][:4500]
    title = _title_key(work["title"])
    authors = [set(re.findall(r"[^\W\d_]+", a.casefold())) for a in work.get("authors", [])]
    words = set(re.findall(r"[^\W\d_]+", front.casefold()))
    title_match = title and title in _title_key(front)
    doi_match = any(i.startswith("https://doi.org/") and i.removeprefix("https://doi.org/").casefold()
                    in front.casefold() for i in work["identifiers"])
    require(title_match and (doi_match or any(a and a <= words for a in authors)),
            "The source title and author or DOI do not identify the frozen work: " + work["work_id"])


def check_review(review, work, cache, online, axes):
    sources = review["sources"]
    require(review["title"] == work["title"] and review["remaining"].strip(), "Candidate identity or scope is missing")
    require(review["read_level"] in LEVELS and sources and review["findings"], "Empty or invalid reading")
    kinds = {s["kind"] for s in sources}
    level = review["read_level"]
    require(LEVELS[level] in kinds or (level == "author_artifact" and "author_artifact" in kinds),
            "The stated reading depth requires a corresponding source")
    indexes = [source_index(source, cache, online) for source in sources]
    for source, index in zip(sources, indexes):
        if source["kind"] == "paper":
            check_paper_identity(work, source, index)
        elif source["kind"] in {"abstract", "metadata"}:
            text = index["pages"][0] if index["format"] == "pdf" else index["text"]
            require(_title_key(work["title"]) in _title_key(text), "Bibliographic source names a different work")
    for source in sources:
        part = urlsplit(source["url"])
        if source["kind"] == "author_code" and part.hostname == "raw.githubusercontent.com":
            repo = "github.com/" + "/".join(part.path.strip("/").split("/")[:2])
            require(any(repo.casefold() in idx.get("text", "").casefold() or
                        (src["kind"] == "author_code" and src["url"].startswith("https://raw.githubusercontent.com/" + repo.removeprefix("github.com/") + "/")
                         and _title_key(work["title"]) in _title_key(idx["text"]))
                        for src, idx in zip(sources, indexes)), "Source does not associate the repository with this paper")
    findings = [check_finding(item, sources, indexes) for item in review["findings"]]
    require(any(sources[f["source"]]["kind"] == LEVELS[level] or
                (level == "author_artifact" and sources[f["source"]]["kind"] == "author_artifact") for f in findings),
            "No checked finding at the stated reading depth")
    checked = {**review, "findings": findings}
    check_verdict(checked, axes)
    return checked


def apply_followup(prior, readings, plan_path, workspace, online):
    plan = strict_loads(plan_path.read_text(encoding="utf-8"))
    require(plan["prior_r5_sha256"] == fingerprint(prior), "The follow-up packet belongs to a different R5 report")
    candidates = {c["work_id"]: c for c in prior["search"]["candidates"]}
    pending = prior["candidates_without_question_reading"]
    require(len(pending) == len(set(pending)) and set(pending) <= candidates.keys(), "Invalid frozen shortlist")
    require(len(candidates) == len(prior["search"]["candidates"]), "Duplicate candidate identity")
    require(readings["review_files_sha256"] == prior["review_files_sha256"], "The original reading packets have changed")
    axes = plan["joint_requirements"]
    require(isinstance(axes, dict) and axes and all(isinstance(v, str) and v.strip() for v in axes.values()),
            "The follow-up must define the conditions of a joint result")
    checked, packet_hashes = {}, {}
    directory = plan_path.resolve().parent
    for name in plan["reading_files"]:
        path = (directory / name).resolve()
        require(path.parent == directory and path.suffix == ".json", "Reading files must be adjacent JSON files")
        raw = path.read_bytes()
        packet_hashes[name] = digest(raw)
        for review in strict_loads(raw.decode("utf-8"))["reviews"]:
            key = review["work_id"]
            require(key in pending and key not in checked, "Unknown or duplicate follow-up work ID: " + key)
            try:
                checked[key] = check_review(review, candidates[key], workspace / "r5-followup-cache", online, axes)
            except (OSError, ValueError) as error:
                checked[key] = {"work_id": key, "title": candidates[key]["title"], "read_level": "unverified",
                                "joint_status": "unresolved", "remaining": str(error), "findings": [], "sources": []}
    require(set(checked) == set(pending), "Follow-up packets do not cover the exact frozen pending set")
    ordered = [checked[key] for key in pending]
    pending_primary = [r["work_id"] for r in ordered if r["read_level"] != "full_text"]
    base = {w["paper_id"] for w in readings["reviewed_works"]}
    prior_base = {w["paper_id"] for w in prior["reviewed_works"]}
    require(base <= prior_base, "The frozen search and the base readings disagree")
    prior_verdicts = plan.get("prior_joint_status", {})
    require(set(prior_verdicts) <= prior_base, "Joint assessment refers to an unknown base reading")
    base_checks = []
    for work in readings["reviewed_works"]:
        status = prior_verdicts.get(work["paper_id"], work.get("joint_status", "unresolved"))
        evaluation = {**work, "joint_status": status, "read_level": "full_text", "sources": [{"kind": "paper"}],
                      "findings": [{**finding, "source": 0} for finding in work["findings"]]}
        check_verdict(evaluation, axes)
        base_checks.append({"work_id": work["paper_id"], "joint_status": status})
    confirmed = [r["work_id"] for r in [*base_checks, *ordered] if r["joint_status"] == "confirmed"]
    return {"prior_r5_sha256": plan["prior_r5_sha256"], "plan_sha256": fingerprint(plan),
            "packet_sha256": packet_hashes, "joint_requirements": axes, "frozen_pending_ids": pending,
            "results": ordered, "read_levels": dict(Counter(r["read_level"] for r in ordered)),
            "full_text_still_unverified": pending_primary,
            "base_verdicts": base_checks, "confirmed_work_ids": confirmed}
