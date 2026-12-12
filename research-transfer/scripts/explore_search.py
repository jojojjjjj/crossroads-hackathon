"""Local identity matching and lexical recall for exploration."""

from collections import defaultdict
import re
from urllib.parse import unquote, urlsplit

from domain import _terms, _words
from openalex import _identifier, _title_key


URL = re.compile(r"^https?://", re.IGNORECASE)
STABLE_PREFIXES = ("archive:", "arxiv:", "openalex:", "doi:", "proceedings:", "mechanism:", "relation:")
ARXIV_VERSION = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})(v[1-9]\d*)(?:\.pdf)?$", re.IGNORECASE)
PMC = re.compile(r"(?:(?:https?://(?:pmc|www)\.ncbi\.nlm\.nih\.gov/(?:pmc/)?articles/)|pmcid:)?(PMC\d+)/?$",
                 re.IGNORECASE)

SEARCH_FIELDS = {
    "Paper": ("title", "branch", "subbranch", "topics", "reason", "abstract", "primary_topic_path"),
    "Method": ("name", "phase", "bottleneck", "operation", "conditions", "costs"),
    "Finding": ("claim", "kind", "conditions", "costs", "metrics"),
    "Evidence": ("locator", "needle", "paraphrase", "context"),
    "Mechanism": ("name",),
}


def url_key(value):
    if not isinstance(value, str) or not URL.match(value):
        return None
    parts = urlsplit(value)
    if not parts.hostname or parts.username is not None:
        return None
    port = parts.port
    default = {"http": 80, "https": 443}[parts.scheme]
    return parts.hostname.casefold(), port if port != default else None, unquote(parts.path).rstrip("/"), parts.query


def identity(value):
    if URL.match(value):
        parts = urlsplit(value)
        value = parts._replace(query="", fragment="").geturl()
    if pmc := PMC.fullmatch(value):
        return pmc[1].upper()
    return _identifier(value)


def requested_location(value):
    parts = urlsplit(value) if URL.match(value) else None
    fragment = unquote(parts.fragment) if parts and parts.fragment else None
    identifier = identity(value)
    arxiv = identifier and identifier.startswith("https://doi.org/10.48550/arxiv.")
    version = ARXIV_VERSION.search(unquote(parts.path) if parts else value) if arxiv else None
    page = re.fullmatch(r"page=([1-9][0-9]{0,8})", fragment or "", re.IGNORECASE)
    return {"version": version[1].lower() if version else None, "fragment": fragment,
            "page": int(page[1]) if page else None, "anchor": fragment if fragment and not page else None}


def topical(value):
    return not URL.match(value) and not value.casefold().startswith(STABLE_PREFIXES) and not identity(value)


def _values(row, *keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            yield from (item for item in value if isinstance(item, str))


def aliases(nodes):
    """Keep all owners of an alias so editions and ambiguous names stay visible."""
    index = defaultdict(set)
    for ident, node in nodes.items():
        kind, fields = node["ref"]["kind"], node["fields"]
        if kind == "Paper":
            labels = _values(fields, "title", "aliases", "alternate_titles")
            values = list(_values(fields, "paper_id", "doi", "arxiv_id", "openalex_id", "openalex_ids", "pmcid",
                                  "identifiers", "url", "version_url", "pdf_url", "source", "source_url"))
            values.extend(_values(fields.get("archive_source") or {}, "url", "catalog_entrypoint"))
            for location in fields.get("locations") or ():
                values.extend(_values(location, "landing_page_url", "pdf_url"))
        elif kind == "ReferencedPaper":
            labels, values = (), (ident,)
        elif kind == "Document":
            labels, values = (), _values(fields, "url")
        else:
            labels, values = _values(fields, "name", "aliases"), ()
        for label in labels:
            if key := _title_key(label):
                index["name", key].add(ident)
        for value in values:
            if key := identity(value):
                # A bibliographic identifier resolves at paper level.
                if kind != "Document":
                    index["identifier", key].add(ident)
            if key := url_key(value):
                index["url", key].add(ident)
    return index


def exact_alias(index, text):
    url_hits = index.get(("url", url_key(text)), set())
    identity_hits = index.get(("identifier", identity(text)), set())
    if url_hits or identity_hits:
        return "url" if url_hits else "identifier", url_hits | identity_hits
    return "name", index.get(("name", _title_key(text)), set()) if topical(text) else set()


def lexical_hits(rows, queries):
    """Rank by observed token coverage and phrase matches, retaining the matching queries."""
    prepared = {query: tuple(_words(query)) for query in queries}
    prepared = [(query, words, _terms(words)) for query, words in prepared.items() if words]
    if not prepared:
        return []
    hits = []
    for ident, preferred, values in rows:
        fields = [tuple(_words(str(value))) for value in values if value]
        terms = set().union(*(_terms(words) for words in fields))
        matches = {}
        for query, words, wanted in prepared:
            common = len(wanted & terms)
            if common < min(2, len(wanted)) or 2 * common < len(wanted):
                continue
            phrase = " ".join(words)
            literal = any(f" {phrase} " in f" {' '.join(field)} " for field in fields)
            matches[query] = (common / len(wanted), literal, common)
        if matches:
            best = max(matches.values())
            hits.append(((best, preferred), ident, tuple(matches)))
    hits.sort(key=lambda row: row[1])
    hits.sort(key=lambda row: row[0], reverse=True)
    return hits
