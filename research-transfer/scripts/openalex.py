"""OpenAlex client for collecting bibliographic records during library construction and expansion."""

import json
import os
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


API = "https://api.openalex.org/works"
FIELDS = ("id,doi,ids,display_name,authorships,publication_year,publication_date,updated_date,topics,type,open_access,"
          "locations,referenced_works,cited_by_count,has_fulltext,has_content,content_urls")


def _title_key(title):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", title).casefold()))


def _identifier(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.lower().startswith("openalex:"):
        value = value.split(":", 1)[1]
    work = re.fullmatch(r"(?:https?://openalex\.org/(?:works/)?)?(W\d+)", value, re.I)
    if work:
        return work[1].upper()
    preprint = re.fullmatch(r"(?:arxiv:|pmh:oai:arxiv\.org:|https?://(?:www\.)?arxiv\.org/(?:abs|html|pdf)/)?"
                            r"(\d{4}\.\d{4,5}|[a-z.-]+/\d{7})(?:v\d+)?(?:\.pdf)?", value, re.I)
    if preprint:
        return "https://doi.org/10.48550/arxiv." + preprint[1].lower()
    doi = re.fullmatch(r"(?:(?:https?://(?:dx\.)?doi\.org/)|doi:)?(10\.\d{4,9}/\S+)", value, re.I)
    return "https://doi.org/" + doi[1].lower() if doi else None


def _ids(*values):
    identifiers = set()
    for value in values:
        identifier = _identifier(value)
        if identifier:
            identifiers.add("https://openalex.org/" + identifier if identifier.startswith("W") else identifier)
            if "/10.48550/arxiv." in identifier:
                identifiers.add("arxiv:" + identifier.split("/10.48550/arxiv.", 1)[1])
        elif isinstance(value, str) and value.startswith("proceedings:"):
            identifiers.add(value)
    return identifiers


def _equivalence(work):
    keys = set(work["identifiers"])
    title = _title_key(work["title"])
    if title and work["authors"]:
        name = work["authors"][0]
        surname = name.split(",")[0] if "," in name else name.split()[-1] if name.split() else ""
        if surname:
            keys.add("title+first-author:" + title + "|" + _title_key(surname))
    return keys


def _work(row):
    locations = [{k: loc.get(k) for k in ("id", "landing_page_url", "pdf_url", "version", "license", "is_oa")}
                 for loc in row.get("locations") or []]
    return {
        "id": row["id"], "doi": row.get("doi"), "ids": row.get("ids") or {}, "title": row["display_name"],
        "authors": [{k: item["author"].get(k) for k in ("id", "display_name", "orcid")}
                    for item in row.get("authorships") or [] if item.get("author")],
        "type": row.get("type"), "publication_year": row.get("publication_year"),
        "topics": [{k: topic.get(k) for k in ("id", "display_name", "score")} for topic in row.get("topics") or []],
        "publication_date": row.get("publication_date"),
        "updated_date": row.get("updated_date"), "cited_by_count": row.get("cited_by_count"),
        "open_access": row.get("open_access") or {}, "locations": locations,
        "has_fulltext": row.get("has_fulltext"), "has_content": row.get("has_content"),
        "content_urls": row.get("content_urls") or {},
        "referenced_works": row.get("referenced_works") or [],
        "references_available": isinstance(row.get("referenced_works"), list),
    }


class OpenAlex:
    def __init__(self):
        self.queries = []
        self.key = os.environ.get("OPENALEX_API_KEY")

    def request(self, purpose, identifier=None, **params):
        endpoint = API + ("/" + quote(identifier, safe=":/") if identifier else "")
        params["select"] = FIELDS
        public_url = endpoint + "?" + urlencode(params)
        log = {"purpose": purpose, "url": public_url, "http_status": None}
        self.queries.append(log)
        url = public_url + ("&" + urlencode({"api_key": self.key}) if self.key else "")
        try:
            req = Request(url, headers={"Accept": "application/json", "User-Agent": "Crossroads/0.1"})
            with urlopen(req, timeout=15) as response:
                log["http_status"] = response.status
                payload = json.load(response)
            if identifier:
                if not isinstance(payload.get("id"), str) or not payload.get("display_name"):
                    raise ValueError("Incomplete work")
            else:
                if not isinstance(payload.get("results"), list) or not isinstance(payload.get("meta"), dict):
                    raise ValueError("Incomplete page")
                if any(not work.get("id") or not work.get("display_name") for work in payload["results"]):
                    raise ValueError("Incomplete work on page")
                log.update(total_reported=payload["meta"].get("count"), returned=len(payload["results"]))
            return payload
        except HTTPError as error:
            log.update(http_status=error.code, error=f"HTTP {error.code}")
            if error.headers.get("Retry-After"):
                log["retry_after"] = error.headers["Retry-After"]
        except (OSError, URLError, ValueError, TypeError, AttributeError) as error:
            # Request objects and some exception messages include the authenticated URL.
            log["error"] = type(error).__name__
        return None

    def resolve(self, spec, catalog, purpose):
        record = spec if isinstance(spec, dict) else {}
        label = record.get("title") or (spec if isinstance(spec, str) else record.get("paper_id", ""))
        label = label.strip()
        if not record and label:
            local = [paper for paper in catalog if label == paper.get("paper_id")
                     or _title_key(label) == _title_key(paper.get("title", ""))]
            if len(local) == 1:
                record = local[0]
        keys = (record.get("id"), record.get("doi"), record.get("paper_id"), label)
        identifier = next((key for item in keys if (key := _identifier(item))), None)
        if identifier:
            row = self.request(purpose + "_by_id", identifier)
            if row:
                return _work(row), {"input": label or identifier, "id": row["id"], "resolution": "identifier"}
            # A catalog can supply a verified title when its DOI is absent from OpenAlex.
            if self.queries[-1]["http_status"] != 404 or not record.get("title"):
                return None, {"input": label or identifier, "id": None, "resolution": "identifier_unavailable"}
            label = record["title"]
        resolution = {"input": label, "id": None}
        if not label:
            return None, {**resolution, "resolution": "missing_identifier_or_title"}
        if any(q["purpose"].endswith("_by_title") and q["http_status"] == 429 for q in self.queries):
            return None, {**resolution, "resolution": "title_rate_limited"}
        page = self.request(purpose + "_by_title", filter="title.search:" + label, per_page=10)
        if page is None:
            return None, {**resolution, "resolution": "title_lookup_unavailable"}
        query = _title_key(label)
        exact = [w for w in page["results"] if _title_key(w["display_name"]) == query]
        matches = exact or [w for w in page["results"] if _title_key(w["display_name"].split(":")[0]) == query]
        if len(matches) != 1:
            return None, {**resolution, "resolution": "ambiguous" if matches else "no_exact_title_in_page",
                          "matching_ids": [w["id"] for w in matches]}
        row = matches[0]
        return _work(row), {**resolution, "id": row["id"], "resolution": "title_in_returned_page"}
