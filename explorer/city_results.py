"""Read local agent products from their saved receipts, R3 routes and Markdown."""
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

LINK = re.compile(r"\[([^\]]+)\]\(<?([^)>\s]+)>?\)")
ARCHIVES = {
    "codex-target": ("borrow", "固定显存下的动态页选择", "Dynamic page selection under a fixed memory cap"),
    "codex-domain": ("seek", "单词元解码的分页注意力", "Paged attention for single-token decode"),
}


def read_json(path):
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError(f"{path.name} must contain an object")
    return obj


def sections(markdown):
    result = []
    title = ""
    for line in markdown.splitlines():
        line = line.strip()
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        heading = re.match(r"^#{2,6}\s+(.+)", line)
        lead = re.match(r"^\*\*(.+?)\*\*\s+(.+)", line)
        if heading or lead:
            result.append({"heading": (heading or lead)[1].strip(), "lines": []})
            if lead:
                result[-1]["lines"].append(lead[2])
        elif line:
            if not result:
                result.append({"heading": "", "lines": []})
            result[-1]["lines"].append(line)
    return title, result


def web_url(url):
    return isinstance(url, str) and urlsplit(url).scheme in ("https", "http") and bool(urlsplit(url).netloc)


class CityResults:
    """Directory entries are enumerated first; URL ids never become file paths."""

    def __init__(self, root, data=None):
        self.root = Path(root).resolve()
        self.data = data

    def _runs(self):
        hosts = self.root / "project_spec/p1/hosts"
        runs = {name: hosts / name for name in ARCHIVES if (hosts / name).is_dir()}
        workspace = self.root / "workspace"
        if (workspace / "host-run").is_dir():
            runs["local.host-run"] = workspace / "host-run"
        directory = workspace / "research-results"
        if directory.is_dir():
            for folder in sorted(directory.iterdir()):
                if folder.is_dir() and not folder.is_symlink():
                    runs["run." + folder.name] = folder
        return runs

    def _refs(self):
        # A retained URL can identify several witnesses at the same original passage.
        result = defaultdict(list)
        for row in getattr(self.data, "witnesses", {}).values():
            if row.get("source_url"):
                result[row["source_url"]].append(row)
        return result

    def _citation(self, label, url, refs):
        records = refs.get(url, [])
        paper_id = next((r["paper_id"] for r in records if r.get("paper_id")), None)
        match = re.fullmatch(r"(?:https?://)?arxiv\.org/(?:html|abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?(?:[#?].*)?", url)
        if not paper_id and match:
            paper_id = "arxiv:" + match[1]
        return {"label": label, "url": url if web_url(url) else None, "ref": url,
                "paperId": paper_id, "evidenceIds": sorted({r["id"] for r in records})}

    def _load(self, run_id, folder, lang, refs, include_files=False):
        def exists(path):
            return path.is_file() and folder.resolve() in path.resolve().parents

        def relative(path):
            return str(path.relative_to(self.root))

        receipt_path = folder / "receipt.json"
        try:
            receipt = read_json(receipt_path) if exists(receipt_path) else {}
            receipt_issue = False
        except (OSError, ValueError):
            receipt, receipt_issue = {}, True
        # Both bundled host runs retain English source files. Local archives may use any language.
        source_language = "en" if run_id in ARCHIVES else None
        products = {}
        papers = set()
        route_notes = []
        report_paths = [folder / name for name in ("card.md", "topic-card.md", "r6.md")]
        report_path = next((path for path in report_paths if exists(path)), None)
        r6 = folder / "r6.md"
        if exists(r6):
            try:
                _, blocks = sections(r6.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                blocks = []
            for block in blocks:
                if block["heading"].lower() == "transfer route":
                    for line in block["lines"]:
                        node = re.fullmatch(r"- \*\*(.+? → .+?)\*\*", line)
                        if node:
                            route_notes.append({"heading": node[1], "lines": []})
                        elif route_notes:
                            route_notes[-1]["lines"].append(line.removeprefix("- "))

        def read_report(path):
            title, blocks = sections(path.read_text(encoding="utf-8"))
            citations = {}
            report_papers = set()
            for block in blocks:
                block["refs"] = []
                for line in block["lines"]:
                    for label, url in LINK.findall(line):
                        item = citations.setdefault(url, self._citation(label, url, refs))
                        if (include_files and re.fullmatch(r"(?:r[1-6]|question)[\w-]*\.json", url)
                                and exists(folder / url) and "localFile" not in item):
                            item["localFile"] = relative(folder / url)
                            try:
                                item["localText"] = json.dumps(read_json(folder / url), ensure_ascii=False, indent=2)
                            except (OSError, ValueError):
                                item["fileIssue"] = "unreadable"
                        if url not in block["refs"]:
                            block["refs"].append(url)
                        if item["paperId"]:
                            report_papers.add(item["paperId"])
            return {"originalTitle": title, "sections": blocks, "citations": list(citations.values()),
                    "sourceLanguage": source_language,
                    "path": relative(path), "status": "available" if blocks else "partial",
                    "paperIds": sorted(report_papers), "edition": "r6" if path.name == "r6.md" else "card"}

        if report_path:
            try:
                products["report"] = read_report(report_path)
            except (OSError, UnicodeError):
                products["report"] = {"path": relative(report_path), "sections": [], "citations": [], "status": "unreadable"}
            if exists(r6) and report_path != r6:
                try:
                    products["report"]["r6"] = read_report(r6)
                except (OSError, UnicodeError):
                    products["report"]["r6"] = {"path": relative(r6), "sections": [], "citations": [], "status": "unreadable"}
        if run_id in ARCHIVES and "report" not in products:
            products["report"] = {"path": relative(folder / "card.md"), "sections": [], "citations": [], "status": "missing"}

        r3 = folder / "r3.json"
        source = receipt.get("route", [])
        output = []
        invalid_route = False
        if source:
            for index, step in enumerate(source):
                sides = []
                for key in ("source_locations", "destination_locations"):
                    sides.append([self._citation(urlsplit(url).fragment or url, url, refs) for url in step.get(key, [])])
                notes = route_notes[index] if index < len(route_notes) else {"heading": "", "lines": []}
                output.append({"kind": step.get("kind"), "direction": step.get("direction"),
                               "source": sides[0], "destination": sides[1], **notes})
        elif exists(r3):
            try:
                recorded = read_json(r3)
            except (OSError, ValueError):
                recorded = {}
                invalid_route = True
            methods = recorded.get("methods", {})
            for index, route in enumerate(recorded.get("routes", [])):
                for step in route.get("steps", []):
                    record = {"kind": step.get("kind"), "direction": step.get("direction"),
                              "candidate": route.get("candidate_method_id"), "candidateNumber": index + 1,
                              "lines": [str(step[k]) for k in ("kept", "changed", "scope", "evidence_gap") if step.get(k)],
                              "reported": step.get("reported_conditions", []), "open": step.get("open_conditions", [])}
                    for side, field in (("source", "from_method_id"), ("destination", "to_method_id")):
                        method_id = step.get(field)
                        method = methods.get(method_id, {})
                        record[side + "MethodId"] = method_id
                        record[side + "PaperId"] = method.get("paper_id")
                        record[side] = []
                        for eid in step.get(side + "_evidence_ids", []):
                            ev = recorded.get("evidence", {}).get(eid, {})
                            doc = recorded.get("documents", {}).get(ev.get("document_id"), {})
                            url = ev.get("source_url") or doc.get("url", "")
                            if ev.get("anchor"):
                                url = url.split("#")[0] + "#" + str(ev["anchor"]).lstrip("#")
                            elif ev.get("page"):
                                url = url.split("#")[0] + "#page=" + str(ev["page"])
                            citation = self._citation(eid, url, refs)
                            record[side].append(citation)
                    output.append(record)
        if output or exists(r3) or source or run_id in ARCHIVES:
            route_path = receipt_path if source or not exists(r3) else r3
            for step in output:
                for side in ("source", "destination"):
                    ref_paper = next((r["paperId"] for r in step[side] if r["paperId"]), None)
                    step.setdefault(side + "PaperId", ref_paper)
                    if step.get(side + "PaperId"):
                        papers.add(step[side + "PaperId"])
                step["lines"] = [LINK.sub("", line).rstrip(" ·") for line in step.get("lines", [])]
            if output:
                if receipt.get("seed"):
                    output[0]["sourceMethodId"] = receipt["seed"]
                if receipt.get("candidate"):
                    output[-1]["destinationMethodId"] = receipt["candidate"]
            products["route"] = {"steps": output, "path": relative(route_path), "conditions": receipt.get("condition_status", {}),
                                 "status": "available" if output else ("partial" if exists(route_path) else "missing")}
            if invalid_route or (receipt_issue and not output):
                products["route"]["status"] = "unreadable"
        declared_mode = receipt.get("mode")
        local_mode = declared_mode if declared_mode in ("seek", "borrow", "open") else "unclassified"
        mode, zh, en = ARCHIVES.get(run_id, (local_mode, "", ""))
        fallback = products.get("report", {}).get("originalTitle") or folder.name
        for kind, item in products.items():
            path = self.root / item["path"]
            file_date = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if exists(path) else None
            item.update(id=run_id, kind=kind, mode=mode, sourceLanguage=source_language, title=(zh if lang == "zh" else en) or fallback,
                        date=receipt.get("finished") or file_date, dateSource="receipt" if receipt.get("finished") else "file",
                        related=next((k for k in products if k != kind), None), paperIds=item.get("paperIds", sorted(papers)),
                        host=receipt.get("host_version") or folder.name, scope=receipt.get("scope", {}),
                        assessment=receipt.get("assessment_status"), crossPrimary=receipt.get("cross_primary_status"))
        return products

    def _safe_load(self, run_id, folder, lang, refs, include_files=False):
        try:
            return self._load(run_id, folder, lang, refs, include_files)
        except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError):
            return {kind: {"id": run_id, "kind": kind, "mode": "unclassified", "title": folder.name,
                           "status": "unreadable", "path": str(folder.relative_to(self.root)), "paperIds": [],
                           "date": None} for kind in ("route", "report")
                    if any((folder / filename).is_file() for filename in (
                        ["r3.json", "receipt.json"] if kind == "route" else ["card.md", "topic-card.md", "r6.md"]))
                    or run_id in ARCHIVES}

    def listing(self, lang="zh"):
        items = []
        refs = self._refs()
        for run_id, folder in self._runs().items():
            for item in self._safe_load(run_id, folder, lang, refs).values():
                brief = {k: v for k, v in item.items() if k not in ("sections", "citations", "conditions", "steps", "r6")}
                brief.update(count=len(item.get("steps", item.get("sections", []))))
                items.append(brief)
        return {"items": sorted(items, key=lambda r: (r["date"] or "", r["kind"]), reverse=True)}

    def detail(self, kind, id, lang="zh"):
        folder = self._runs().get(id)
        return self._safe_load(id, folder, lang, self._refs(), include_files=True).get(kind) if folder else None
