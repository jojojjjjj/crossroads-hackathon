"""Resolve published evidence references against the pinned local source and text index."""

from bisect import bisect_left
from pathlib import Path
import re
from urllib.parse import quote, urlsplit

from records import strict_loads
from sources import digest, locate, match_excerpt, normalize


def _source_path(root, name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Source metadata contains an invalid relative path")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Cached artifact is missing or outside the source directory")
    return path


def _verified_index(source_dir, document, cache):
    source_dir = Path(source_dir)
    if source_dir.is_symlink():
        raise ValueError("Source directory is a symbolic link")
    root = source_dir.resolve()
    key = (root, document["format"], document["raw"], document["sha256"],
           document["index"], document["index_sha256"])
    if cache is not None and key in cache:
        return cache[key]
    if digest(_source_path(root, document["raw"]).read_bytes()) != document["sha256"]:
        raise ValueError("Pinned source fingerprint mismatch")
    indexed = _source_path(root, document["index"]).read_bytes()
    if digest(indexed) != document["index_sha256"]:
        raise ValueError("Text index fingerprint mismatch")
    index = strict_loads(indexed.decode("utf-8"))
    if not isinstance(index, dict) or index.get("format") != document["format"]:
        raise ValueError("Text index format differs from the pinned document")
    if cache is not None:
        cache[key] = index
    return index


def _source_offset(token, folded_offset):
    word = token.group()
    if word.isascii():
        return token.start() + folded_offset
    original = bisect_left(range(len(word) + 1), folded_offset, key=lambda n: len(normalize(word[:n])))
    return token.start() + original


def _source_context(passage, needle):
    if not isinstance(needle, str) or not 4 <= len(needle) <= 150 or not normalize(needle):
        raise ValueError("Invalid evidence needle")
    if not isinstance(passage, str) or not match_excerpt(passage, needle):
        raise ValueError("Evidence needle missing at its recorded location")
    # Preserve the source wording and case. Fold page layout in the same way as match_excerpt.
    text = " ".join(re.sub(r"(?<=\w)[-‐]\s*\n\s*(?=\w)", "", passage).split())
    folded = normalize(text)
    match = re.search(r"(?<!\w)" + re.escape(normalize(needle)) + r"(?!\w)", folded)
    # Normalization may expand a ligature or case-fold a word. Map the matching offsets
    # back to the source before taking the excerpt so its mathematical symbols survive.
    offset, left = 0, None
    for token in re.finditer(r"\S+", text):
        word = normalize(token.group())
        if not word:
            continue
        stop = offset + len(word)
        if left is None and match.start() < stop:
            left = _source_offset(token, match.start() - offset)
        if match.end() <= stop:
            right = _source_offset(token, match.end() - offset)
            snippet = text[max(0, left - 80):right + 80]
            if len(snippet) <= 480 and match_excerpt(snippet, needle):
                return snippet.strip()
            break
        offset = stop + 1
    raise ValueError("Could not locate a bounded source excerpt for this needle")


def source_url(base, fmt, *, anchor=None, page=None):
    """Return a public link for a local evidence locator on its pinned document."""
    parts = urlsplit(base)
    if parts.scheme != "https" or not parts.hostname or parts.fragment or parts.username is not None:
        raise ValueError("Invalid pinned source URL")
    if fmt in {"html", "jats"} and isinstance(anchor, str) and re.fullmatch(r"[^#\s]+", anchor) and page is None:
        if fmt == "jats":
            return base
        return base + "#" + quote(anchor, safe="")
    if fmt == "pdf" and type(page) is int and page > 0 and anchor is None:
        return f"{base}#page={page}"
    raise ValueError("Evidence has no valid locator for the pinned source format")


def resolve_evidence(reference, graph_document, local_document, source_dir, *, cache=None):
    """Return verification, reason, source_url and context. Scope the optional cache to one query."""
    url = None
    try:
        if not all(isinstance(item, dict) for item in (reference, graph_document, local_document)):
            raise ValueError("Missing graph evidence or pinned source metadata")
        if any(graph_document[key] != local_document[key] for key in ("url", "version", "sha256")):
            raise ValueError("Published document and local source metadata differ")
        paper = graph_document["paper_id"]
        fmt = local_document["format"]
        expected_id = f"{paper}@{graph_document['version']}:{fmt}"
        if graph_document["id"] != expected_id or reference["document_id"] != expected_id:
            raise ValueError("Evidence refers to a different document version")
        if not reference["id"].startswith(f"{paper}#evidence:"):
            raise ValueError("Evidence ID belongs to a different paper")
        url = source_url(graph_document["url"], fmt, anchor=reference.get("anchor"), page=reference.get("page"))
        index = _verified_index(source_dir, local_document, cache)
        passage = locate(index, reference)
        if passage is None:
            raise ValueError("Recorded anchor or page is missing from the text index")
        context = _source_context(passage, reference["needle"])
    except (AttributeError, IndexError, KeyError, TypeError) as error:
        reason = "Invalid source or evidence metadata: " + str(error)
    except (OSError, RuntimeError, ValueError) as error:
        reason = str(error)
    else:
        return {"verification": "verified", "reason": None, "source_url": url, "context": context}
    return {"verification": "unavailable", "reason": reason, "source_url": url, "context": None}
