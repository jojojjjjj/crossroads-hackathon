"""Attach version-pinned readings to R5 bibliographic candidates."""

from datetime import date
import re
from urllib.parse import quote

from records import strict_loads
from sources import atomic_write, digest, download, locate, match_excerpt, read_source


def _check_work(note, workspace, online):
    paper_id = note["paper_id"]
    key = paper_id.removeprefix("arxiv:")
    if paper_id == key or not re.fullmatch(r"\d{4}\.\d{4,5}", key) or not re.fullmatch(r"v[1-9]\d*", note["version"]):
        raise ValueError("A reading requires a version-pinned arXiv identity")
    fmt = note.get("format", "html")
    if fmt not in ("pdf", "html") or note["url"] != f"https://arxiv.org/{fmt}/{key}{note['version']}":
        raise ValueError("Source URL does not match the paper and version")
    if not re.fullmatch("[0-9a-f]{64}", note["sha256"]):
        raise ValueError("Invalid source fingerprint")
    filename = "source." + fmt
    dest = workspace / "study-sources" / key / note["version"] / filename
    choices = [dest, *(workspace / folder / key / filename for folder in ("sources", "supplement-sources", "study-sources"))]
    raw = None
    for path in choices:
        if path.is_file():
            data = path.read_bytes()
            if digest(data) == note["sha256"]:
                raw = data
                break
    fetched = raw is None
    if fetched:
        if not online:
            raise ValueError("Pinned source bytes are unavailable in the local workspace")
        raw = download(note["url"])
        if digest(raw) != note["sha256"]:
            raise ValueError("Pinned source fingerprint changed. Review this version again")
    index = read_source(raw, fmt)
    if not note["findings"] or not note["remaining"].strip():
        raise ValueError("A reading needs findings and the limits of their coverage")
    verified = []
    for finding in note["findings"]:
        if not all(isinstance(finding.get(k), str) and finding[k].strip()
                   for k in ("axis", "observation", "locator", "needle")):
            raise ValueError("Each finding needs an axis, observation, locator and excerpt")
        if not match_excerpt(locate(index, finding), finding["needle"]):
            raise ValueError("Original passage did not match at " + finding["locator"])
        fragment = quote(finding["anchor"], safe="") if fmt == "html" else f"page={finding['page']}"
        verified.append({**finding, "source_url": note["url"] + "#" + fragment})
    if fetched:
        atomic_write(dest, raw)
    return {**note, "findings": verified, "verification": "pinned_bytes_and_locators_checked"}


def review_candidates(question_path, protocol, candidates, workspace, online):
    directory = question_path.resolve().parent
    results, gaps, seen = [], [], set()
    review_files = {}
    by_paper = {}
    for work in candidates:
        for key in work["paper_ids"]:
            by_paper.setdefault(key, []).append(work)
    search = protocol["search"]
    focus = set(search.get("focus", []))
    cutoff = date.fromisoformat(search["date_to"]) if search.get("date_to") else None
    for name in protocol.get("review_files", []):
        path = (directory / name).resolve()
        if path.parent != directory or path.suffix != ".json":
            raise ValueError("Review files must be JSON files beside the question")
        packet = path.read_bytes()
        review_files[name] = digest(packet)
        for note in strict_loads(packet.decode("utf-8"))["works"]:
            pid = note["paper_id"]
            if pid in seen:
                raise ValueError("Duplicate reading for " + pid)
            seen.add(pid)
            matches = by_paper.get(pid, [])
            if not matches and pid not in focus:
                continue
            if len(matches) > 1:
                gaps.append({"paper_id": pid, "reason": "Ambiguous bibliographic match"})
                continue
            if cutoff and (not note.get("version_date") or date.fromisoformat(note["version_date"]) > cutoff):
                gaps.append({"paper_id": pid, "reason": "Pinned revision date is unknown or later than the cutoff"})
                continue
            try:
                checked = _check_work(note, workspace, online)
            except (OSError, ValueError, KeyError, TypeError) as error:
                gaps.append({"paper_id": pid, "reason": str(error)})
                continue
            channels = sorted({d["channel"] for m in matches for d in m["discovery"]})
            checked["discovery_channels"] = channels or ["named_pinned_reading"]
            checked["independently_retrieved"] = any(m["independently_retrieved"] for m in matches)
            results.append(checked)
    represented = {r["paper_id"] for r in results}
    unchecked = [work["work_id"] for work in candidates if not represented.intersection(work["paper_ids"])]
    return {"review_files_sha256": review_files, "reviewed_works": results, "review_gaps": gaps, "candidates_without_question_reading": unchecked}
