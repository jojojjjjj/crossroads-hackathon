"""Read a verified offline library and prepare only its pinned local originals."""

from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

from fact_ledger import locked_source
from install_pdf_tools import require_pdf_tools
from openalex import _ids
from pdf_visual import prepare_page_images
from records import canonical, strict_loads
from sources import digest, parse_archived_pdf, read_source


def public_url(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return None
    parts = urlsplit(value)
    if parts.scheme in {"http", "https"} and parts.hostname and not parts.fragment and parts.username is None:
        return value
    return None


def bibliography(entry, source, pin):
    urls = [public_url(entry.get("official_url")), public_url(source.get("catalog_entrypoint")), pin["url"]]
    aliases = []
    for value in filter(None, urls):
        parts = urlsplit(value)
        if parts.hostname in {"ar5iv.labs.arxiv.org", "export.arxiv.org"}:
            value = urlunsplit(("https", "arxiv.org", parts.path, "", ""))
        aliases.append(value)
    identifiers = _ids(entry.get("doi"), source.get("actual_doi"), source.get("arxiv_requested_id"), *aliases)
    if pmcid := source.get("actual_pmcid"):
        if re.fullmatch(r"PMC[0-9]+", pmcid, re.IGNORECASE):
            identifiers.add(pmcid.upper())
    arxiv = next((item[6:] for item in sorted(identifiers) if item.startswith("arxiv:")), None)
    topics = entry.get("classification") or {}
    path = [value for value in (topics.get("一级学科") or entry.get("domain"), topics.get("二级主题"),
                                 topics.get("三级子方向") or entry.get("subfield")) if value]
    title = entry["title"]
    authors = entry.get("authors") or []
    if not isinstance(title, str) or not title.strip() or not isinstance(authors, list) or not all(
            isinstance(author, str) for author in authors):
        raise ValueError("The archive row requires a title and an author list")
    return {
        "paper_id": "archive:" + entry["id"], "title": title, "authors": authors,
        "year": entry.get("year"), "venue": entry.get("venue"),
        "branch": path[0] if path else "Unclassified", "subbranch": path[1] if len(path) > 1 else None,
        "primary_topic_path": path, "topics": path,
        "version": "sha256-" + pin["sha256"], "version_url": pin["url"], "source_url": pin["url"],
        "doi": entry.get("doi") or source.get("actual_doi"), "arxiv_id": arxiv,
        "pmcid": next((item for item in identifiers if item.startswith("PMC")), None),
        "identifiers": sorted(identifiers), "metadata_source": "Offline archive", "archive_source": pin,
    }


class OfflineArchive:
    def __init__(self, manifest):
        manifest = Path(manifest).resolve()
        self.root = manifest.parent
        self.catalog = {}
        self._paths = {}
        self._pdf_pages = {}
        seen = set()
        with manifest.open(encoding="utf-8") as file:
            for line_number, line in enumerate(file, 1):
                if not line.strip():
                    continue
                try:
                    entry = strict_loads(line)
                    paper, path = self._entry(entry)
                    paper_id = paper["paper_id"]
                    if paper_id.casefold() in seen:
                        raise ValueError(f"Duplicate archive paper ID {paper_id}")
                except (AttributeError, KeyError, TypeError, ValueError) as error:
                    raise ValueError(f"Invalid offline manifest row {line_number}: {error}") from error
                seen.add(paper_id.casefold())
                self.catalog[paper_id] = paper
                self._paths[paper_id] = path
                if paper["archive_source"]["format"] == "pdf":
                    pages = entry["offline_source"].get("pages")
                    self._pdf_pages[paper_id] = pages if type(pages) is int and pages > 0 else None
        if not self.catalog:
            raise ValueError("The offline manifest is empty")

    @staticmethod
    def _entry(entry):
        identifier, source = entry["id"], entry["offline_source"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", identifier) or identifier != source["id"]:
            raise ValueError("Invalid or conflicting archive ID")
        if entry.get("offline_status") != "已核验":
            raise ValueError(f"The archive entry is not verified: {identifier}")
        recorded_path = source["path"]
        path = Path(recorded_path)
        if (not path.parts or path.is_absolute() or ".." in path.parts or
                entry["offline_file"] != recorded_path):
            raise ValueError("The original path must agree with the source receipt and stay within the archive")
        fmt, checksum, size = source["format"], source["sha256"], source["bytes"]
        if fmt not in {"jats", "html", "pdf"} or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise ValueError("Unsupported source format or invalid SHA-256")
        if type(size) is not int or size <= 0:
            raise ValueError("Invalid original byte count")
        entrypoint = public_url(source.get("catalog_entrypoint"))
        locator = public_url(source.get("source_locator"))
        url = next((link for link in (locator, entrypoint) if link and link.startswith("https://")), None)
        if not url:
            raise ValueError("The original requires a public HTTPS source URL")
        pin = {
            "format": fmt, "url": url, "sha256": checksum, "bytes": size,
            "catalog_entrypoint": entrypoint,
            "catalog_source_version": source.get("catalog_source_version") or entry.get("version"),
        }
        for key in ("checked_utc", "batch_response_sha256", "actual_manuscript_marker", "arxiv_requested_id"):
            if key in source:
                pin[key] = source[key]
        return bibliography(entry, source, pin), path

    def prepare(self, paper_id, source_dir, only_url=None, *, pdf_tools=None):
        paper = self.catalog[paper_id]
        pin = paper["archive_source"]
        url = pin["url"]
        if only_url is not None and only_url != url:
            raise ValueError("Document URL differs from the offline archive pin")
        try:
            if source_dir.is_symlink() or source_dir.resolve().is_relative_to(self.root):
                raise ValueError("Keep the locked source cache in the isolated authoring workspace")
            path = (self.root / self._paths[paper_id]).resolve()
            if not path.is_relative_to(self.root) or not path.is_file():
                raise ValueError("The pinned original is missing or outside the archive")
            with path.open("rb") as file:
                raw = file.read(pin["bytes"] + 1)
            if len(raw) != pin["bytes"] or digest(raw) != pin["sha256"]:
                raise ValueError("The pinned original differs from the archived byte count or SHA-256")
            if pin["format"] == "pdf":
                tools = pdf_tools or require_pdf_tools()["poppler"]
                index = parse_archived_pdf(raw, tools, self._pdf_pages[paper_id])
            else:
                index = read_source(raw, pin["format"])
            core = canonical(index).encode()
            document = {"version": paper["version"], "url": url, "format": pin["format"],
                        "sha256": pin["sha256"], "index_sha256": digest(core)}
            if pin["format"] == "pdf":
                document["visual_pages"] = index["visual_pages"]
            locked = locked_source(source_dir, document, raw=raw, index=core)
            if pin["format"] == "pdf" and locked["visual_pages"]:
                locked["page_images"] = prepare_page_images(source_dir, locked, raw, tools)
            return locked, []
        except Exception as error:
            return None, [{"url": url, "reason": f"{type(error).__name__}: {error}"}]
