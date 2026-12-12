"""Fetch pinned documents and index HTML or JATS anchors and physical PDF pages."""

import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from jats import parse_jats, read_jats_view


MAX_BYTES = 80 * 1024 * 1024
MIN_PDF_TEXT_CHARS = 2000
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
SKIP = {"script", "style", "svg", "annotation", "annotation-xml", "nav"}
BLOCKS = {"p", "div", "br", "caption", "section", "li", "h1", "h2", "h3", "h4", "h5", "tr", "td", "th", "figcaption"}


def normalize(value):
    value = unicodedata.normalize("NFKC", value).replace("\u00ad", "")
    return " ".join(value.casefold().split())


def digest(value):
    return hashlib.sha256(value).hexdigest()


def atomic_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    import tempfile

    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(value)
            file.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def write_json(path, values):
    data = json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    atomic_write(path, data.encode())


class ArxivText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.output_offset = 0
        self.parts = []
        self.anchors = {}

    def add(self, value):
        self.parts.append(value)
        self.output_offset += len(value)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        in_article = tag in {"article", "main"} or bool(self.stack and self.stack[-1][3])
        ignored = tag in SKIP or bool(self.stack and self.stack[-1][4])
        if in_article and not ignored and tag in BLOCKS:
            self.add(" " if tag in {"td", "th"} else "\n")
        if tag in VOID:
            return
        self.stack.append((tag, attrs.get("id"), self.output_offset, in_article, ignored))

    def handle_endtag(self, tag):
        indices = range(len(self.stack) - 1, -1, -1)
        index = next((i for i in indices if self.stack[i][0] == tag), None)
        if index is None:
            return
        for name, anchor, start, in_article, ignored in self.stack[index:]:
            if in_article and not ignored and anchor:
                self.anchors.setdefault(anchor, [start, self.output_offset])
        del self.stack[index:]
        if tag in BLOCKS and not (self.stack and self.stack[-1][4]):
            self.add(" " if tag in {"td", "th"} else "\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1][3] and not self.stack[-1][4]:
            self.add(data)


def parse_html(raw):
    parsed = ArxivText()
    parsed.feed(raw.decode("utf-8", errors="replace"))
    text = "".join(parsed.parts)
    if len(normalize(text)) < 2000 or len(parsed.anchors) < 4:
        raise ValueError("Insufficient HTML body text or anchors")
    return {"format": "html", "text": text, "anchors": parsed.anchors}


def parse_pdf(raw):
    from pypdf import PdfReader

    pdf = PdfReader(BytesIO(raw))
    pages = [page.extract_text() or "" for page in pdf.pages]
    if len(normalize(" ".join(pages))) < MIN_PDF_TEXT_CHARS:
        raise ValueError("Insufficient extractable PDF text")
    return {"format": "pdf", "pages": pages}


def _layout_text(raw, pdftotext, *page_options):
    try:
        result = subprocess.run([pdftotext, "-layout", "-enc", "UTF-8", *page_options, "-", "-"],
                                input=raw, capture_output=True, timeout=90)
        return result.stdout.decode("utf-8") if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None


def _pdf_page_count(raw, pdf_tools, expected_pages):
    pdfinfo = pdf_tools["pdfinfo"]["path"]
    result = subprocess.run([pdfinfo, "-"], input=raw, capture_output=True, timeout=30)
    count = re.search(rb"^Pages:[ \t]+([1-9]\d*)[ \t]*\r?$", result.stdout, re.MULTILINE)
    if result.returncode or not count:
        diagnostic = result.stderr.decode("utf-8", errors="replace").partition("\n")[0]
        raise ValueError(f"Could not determine the PDF physical page count: {diagnostic or 'missing page count'}")
    pages = int(count[1])
    if expected_pages is not None and pages != expected_pages:
        raise ValueError(f"PDF physical page count {pages} differs from the archive receipt of {expected_pages}")
    return pages


def parse_archived_pdf(raw, pdf_tools, expected_pages=None):
    """Read the locked PDF in physical page order while retaining table layout."""
    if not raw.startswith(b"%PDF-"):
        raise ValueError("The archived file is not a PDF")
    pdftotext = pdf_tools["pdftotext"]["path"]
    layout = _layout_text(raw, pdftotext)
    pages = [] if layout is None else layout.removesuffix("\f").split("\f")
    checked_count = layout is None or expected_pages is None or len(pages) != expected_pages
    if checked_count:
        page_count = _pdf_page_count(raw, pdf_tools, expected_pages)
        if layout is None:
            pages = [""] * page_count
        elif len(pages) != page_count:
            # A form feed from an embedded font can look like a page boundary in the bulk output.
            pages = []
            for page in range(1, page_count + 1):
                text = _layout_text(raw, pdftotext, "-f", str(page), "-l", str(page), "-nopgbrk")
                pages.append((text or "").replace("\f", "\n"))
    visual_pages = [number for number, page in enumerate(pages, 1) if not page.strip()]
    if len(normalize(" ".join(pages))) < MIN_PDF_TEXT_CHARS:
        visual_pages = list(range(1, len(pages) + 1))
    if visual_pages and not checked_count:
        _pdf_page_count(raw, pdf_tools, expected_pages)
    return {"format": "pdf", "pages": pages, "layout": "poppler-layout/1", "visual_pages": visual_pages}


def sources_for(paper):
    if "archive_source" in paper:
        return [paper["archive_source"]["url"]]
    urls = []
    if paper["paper_id"].startswith("arxiv:"):
        urls.append(paper["version_url"].replace("/abs/", "/html/"))
    urls.append(paper["pdf_url"])
    return urls


def paper_key(paper_id):
    if re.fullmatch(r"arxiv:\d{4}\.\d{4,5}", paper_id):
        return paper_id.split(":")[1]
    return paper_id.replace(":", "-")


def download(url):
    request = Request(url, headers={"User-Agent": "research-transfer/0.1 (paper evidence local use)"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                expected = urlparse(url)
                actual = urlparse(response.geturl())
                if actual.scheme != "https" or actual.path != expected.path:
                    raise ValueError(f"Redirect did not preserve the pinned path: {actual.geturl()}")
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Document exceeds the download limit")
            return data
        except HTTPError as error:
            if error.code not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(1.5 * (attempt + 1))


def read_view(index):
    if index["format"] == "jats":
        return read_jats_view(index)
    if index["format"] == "pdf":
        visual = set(index.get("visual_pages", []))
        parts = []
        for number, page in enumerate(index["pages"], 1):
            if number in visual:
                if page.strip():
                    page = "[Sparse extractable text. Inspect this physical page.]\n" + page
                else:
                    page = "[No extractable text. Inspect this physical page.]\n"
            parts.append(f"\n===== PDF page {number} =====\n{page}")
        return "\n".join(parts)
    text = index["text"]
    markers = {}
    for anchor, (start, _) in index["anchors"].items():
        if re.fullmatch(r"S\d+(?:\.(?:SS\d+|SSS\d+|F\d+|T\d+))*", anchor):
            markers.setdefault(start, []).append(anchor)
    fragments = []
    position = 0
    for start, anchors in sorted(markers.items()):
        fragments.extend((text[position:start], "\n[" + ", ".join(anchors) + "] "))
        position = start
    fragments.append(text[position:])
    return "\n".join(line.strip() for line in "".join(fragments).splitlines() if line.strip())


def read_source(raw, fmt):
    if fmt == "html":
        return parse_html(raw)
    if fmt == "jats":
        return parse_jats(raw)
    if not raw.startswith(b"%PDF-"):
        raise ValueError("The source did not return a PDF")
    return parse_pdf(raw)


def prepare(paper, source_dir, only_url=None, *, versioned=False):
    """Cache each source format separately and return its metadata and any failed attempts."""
    if "archive_source" in paper:
        raise ValueError("Archived documents must be prepared from the local archive manifest")
    urls = sources_for(paper)
    if only_url is not None:
        if only_url not in urls:
            raise ValueError("Document URL does not match the pinned version")
        urls = [only_url]
    errors = []
    for url in urls:
        fmt = "html" if "/html/" in url else "pdf"
        base = source_dir / paper_key(paper["paper_id"])
        if versioned:
            base = base / digest(url.encode())[:20]
        raw_path = base / f"source.{fmt}"
        indexed_path = base / f"index.{fmt}.json"
        readable_path = base / f"read.{fmt}.txt"
        try:
            index = None
            if raw_path.exists():
                try:
                    raw = raw_path.read_bytes()
                    index = read_source(raw, fmt)
                except Exception as error:
                    errors.append({"url": url, "reason": f"Could not read cached source: {error}"})
            if index is None:
                raw = download(url)
                index = read_source(raw, fmt)
            sha256 = digest(raw)
            atomic_write(raw_path, raw)
            write_json(indexed_path, index)
            atomic_write(readable_path, read_view(index).encode())
            return {
                "version": paper["version"], "url": url, "format": fmt, "sha256": sha256,
                "index_sha256": digest(indexed_path.read_bytes()),
                "raw": str(raw_path.relative_to(source_dir)),
                "index": str(indexed_path.relative_to(source_dir)),
                "read": str(readable_path.relative_to(source_dir)),
            }, errors
        except (ImportError, OSError, ValueError) as error:
            errors.append({"url": url, "reason": str(error)})
        except Exception as error:
            errors.append({"url": url, "reason": f"{type(error).__name__}: {error}"})
    return None, errors


def locate(index, item):
    if index["format"] in {"html", "jats"}:
        extent = index["anchors"].get(item.get("anchor"))
        if extent is None:
            return None
        start, end = extent
        passage = index["text"][start:end]
        return passage.strip() if index["format"] == "jats" else passage
    page = item.get("page")
    if isinstance(page, int) and not isinstance(page, bool) and 1 <= page <= len(index["pages"]):
        return index["pages"][page - 1]
    return None


def match_excerpt(text, needle):
    if text is None:
        return False
    # Join words hyphenated across PDF line breaks.
    text = re.sub(r"(?<=\w)[-‐]\s*\n\s*(?=\w)", "", text)
    wanted = normalize(needle)
    return re.search(r"(?<!\w)" + re.escape(wanted) + r"(?!\w)", normalize(text)) is not None
