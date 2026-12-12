"""Read a locked HTML or JATS section or a PDF page from a local source cache."""

import hashlib
import json
import os
from pathlib import Path

from sources import digest, locate, match_excerpt, paper_key


def pinned_passage(witness, source_roots=()):
    """A published excerpt remains usable when either local file is absent or stale."""
    required = ("paperId", "sha256", "indexSha256", "documentUrl", "needle")
    if not all(isinstance(witness.get(key), str) and witness[key] for key in required):
        return None
    fmt = witness.get("sourceFormat")
    if fmt not in ("html", "jats", "pdf"):
        return None
    default_root = Path(__file__).resolve().parents[1] / "workspace" / "city-sources"
    explicit = os.environ.get("CROSSROADS_SOURCES_DIR")
    roots = [Path(explicit)] if explicit else [*source_roots, default_root]
    for root in roots:
        passage = read_cached(witness, fmt, root.expanduser().resolve())
        if passage is not None:
            return passage
    return None


def read_cached(witness, fmt, root):
    directory = root / paper_key(witness["paperId"])
    revision = digest(witness["documentUrl"].encode())[:20]
    for folder in (directory / revision, directory):
        raw = (folder / f"source.{fmt}").resolve()
        index = (folder / f"index.{fmt}.json").resolve()
        if not (raw.is_relative_to(root) and index.is_relative_to(root)):
            continue
        try:
            with raw.open("rb") as source:
                checksum = hashlib.sha256()
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    checksum.update(block)
            if checksum.hexdigest() != witness["sha256"]:
                continue
            body = index.read_bytes()
            if digest(body) != witness["indexSha256"]:
                continue
            indexed = json.loads(body)
            if indexed.get("format") != fmt:
                continue
            passage = locate(indexed, witness)
            if match_excerpt(passage, witness["needle"]):
                return passage.strip()
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None
