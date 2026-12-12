"""Read the published paper catalog without opening the research graph."""

from collections import defaultdict
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from fact_ledger import declaring_mode
from presentation import EN, TITLES, browse_fields, chinese
from source_conflicts import read_published_conflicts
from sources import digest


CATALOG_FILE = "papers.jsonl"
LEDGER_FILE = "progress.sqlite3"


def read_release(path):
    """Verify the two published inputs used by the catalog."""
    def read(read_member):
        manifest = json.loads(read_member("manifest.json"))
        if manifest["format"] != "crossroads-library/1":
            raise ValueError("Unsupported library format")
        content = []
        for name in (CATALOG_FILE, LEDGER_FILE):
            data = read_member(name)
            entry = manifest["files"][name]
            if len(data) != entry["bytes"] or digest(data) != entry["sha256"]:
                raise ValueError("Library checksum mismatch: " + name)
            content.append(data)
        return manifest, *content

    try:
        if path.is_dir():
            return read(lambda name: (path / name).read_bytes())
        with ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError("Library contains duplicate archive members")
            return read(archive.read)
    except (BadZipFile, KeyError, TypeError) as error:
        raise ValueError("Invalid or incomplete library release") from error


@contextmanager
def open_ledger(data):
    if hasattr(sqlite3.Connection, "deserialize"):
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA query_only = ON")
            yield db
        return
    # Python versions without SQLite deserialization still use a read-only database.
    with TemporaryDirectory(prefix="crossroads-catalog-") as directory:
        path = Path(directory) / LEDGER_FILE
        path.write_bytes(data)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            yield db


def read_ledger(data, papers, manifest):
    reviewed = {}
    witnesses = defaultdict(list)
    with open_ledger(data) as db:
        for paper_id, extracted, source, receipt in db.execute(
            "SELECT paper_id, record_data, source_data, review_data FROM job ORDER BY paper_id"
        ):
            if paper_id not in papers or json.loads(receipt)["decision"] != "verified":
                raise ValueError("The release includes an unverified or unknown review: " + paper_id)
            reviewed[paper_id] = json.loads(extracted), json.loads(source)
        for (data,) in db.execute("SELECT data FROM witness ORDER BY id"):
            evidence = json.loads(data)
            paper_id = evidence["paper_id"]
            if paper_id not in reviewed or evidence["verification"] != "verified":
                raise ValueError("The release includes unverified evidence: " + evidence["id"])
            _, document = reviewed[paper_id]
            if evidence["version"] != document["version"] or evidence["sha256"] != document["sha256"]:
                raise ValueError("Published evidence differs from the reviewed document: " + evidence["id"])
            witnesses[paper_id].append(evidence)
        _, snapshot_id = declaring_mode(db)
        if snapshot_id != (manifest.get("ledger_extensions") or {}).get("snapshot_id"):
            raise ValueError("The published catalog and ledger identify different snapshots")
        conflicts = read_published_conflicts(db, papers, {pid: doc for pid, (_, doc) in reviewed.items()}, snapshot_id)
    return reviewed, witnesses, conflicts


def distinct_strings(items):
    return list(dict.fromkeys(item for item in items if isinstance(item, str) and item.strip()))


def text_for_edition(text, edition):
    return chinese(text) if edition == "zh" else EN.get(text, text)


def source_link(*urls):
    for url in urls:
        if not url:
            continue
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return url
    return ""


def paper_row(paper, review, known_names, edition, atlas_ids):
    paper_id = paper["paper_id"]
    original_title = paper["title"]
    chinese_title = TITLES.get(original_title, original_title)
    title = chinese_title if edition == "zh" else original_title
    short_name = known_names.get(paper_id)
    name = text_for_edition(short_name, edition) if short_name else title.replace("：", ":", 1).split(":", 1)[0]
    title_aliases = distinct_strings(paper.get("title_aliases", []))
    record, document = review if review else ({}, {})
    methods = [
        {**method, "id": paper_id + "#" + method["id"], "evidence": method.get("evidence_ids", [])}
        for method in record.get("methods", [])
    ]
    classification = {"id": paper_id, "branch": paper.get("branch") or "",
                      "subbranch": paper.get("subbranch") or "", "methods": methods,
                      "primary_topic_path": paper.get("primary_topic_path")}
    browse = browse_fields(classification, edition)
    other = browse_fields(classification, "en" if edition == "zh" else "zh")
    arxiv_id = paper.get("arxiv_id") or (paper_id[6:] if paper_id.startswith("arxiv:") else None)
    arxiv_url = "https://arxiv.org/abs/" + arxiv_id if arxiv_id else None
    doi = paper.get("doi")
    doi_url = "https://doi.org/" + doi if doi and not doi.startswith(("http://", "https://")) else doi
    openalex_id = paper.get("openalex_id")
    # Import identifiers are resolved by the release. A legacy alias can refer to an unconfirmed version.
    identifiers = distinct_strings([
        paper_id, arxiv_id, arxiv_url, doi, doi_url, openalex_id, *paper.get("openalex_ids", []),
        *paper.get("identifiers", []), paper.get("version_url"), document.get("url"),
    ])
    method_search = distinct_strings(
        term for method in methods for field in ("name", "operation")
        for term in (method[field], text_for_edition(method[field], "en"), text_for_edition(method[field], "zh"))
    )
    return {
        "id": paper_id, "title": title, "originalTitle": original_title, "name": name,
        "titleAliases": title_aliases, "authors": paper.get("authors", []),
        "date": paper.get("first_public_date") or paper.get("publication_date") or str(paper.get("year") or ""),
        "branchKey": browse["branchKey"], "branch": browse["branch"], "topicPath": browse["topicPath"],
        "searchAliases": distinct_strings([
            original_title, chinese_title, short_name, other["branch"],
            *(topic["label"] for topic in other["topicPath"]),
        ]),
        "methodSearch": method_search, "identifiers": identifiers,
        "sourceUrl": source_link(document.get("url"), paper.get("version_url") if review or paper.get("archive_source") else None,
                                 arxiv_url, doi_url, paper.get("source_url"), paper.get("source")),
        "reviewStatus": "reviewed" if review else "catalog_only", "inAtlas": paper_id in atlas_ids,
    }


class PaperCatalog:
    def __init__(self, path, known_names, atlas_ids):
        self.path = path
        self.known_names = known_names
        self.atlas_ids = atlas_ids
        self.lock = Lock()
        self.coverage = None
        self.editions = {}
        self.revision = None
        self.latest_reviews = None
        self.latest_only = False

    def prepare(self, edition):
        with self.lock:
            if self.coverage is None:
                self.load()
            if edition not in self.editions:
                rows = {}
                for key, paper in self.papers.items():
                    row = paper_row(paper, self.reviewed.get(key), self.known_names, edition, self.atlas_ids)
                    row["source_conflict"] = bool(self.source_conflicts.get(key))
                    if row["source_conflict"] and row["reviewStatus"] == "catalog_only":
                        row["sourceUrl"] = source_link(paper.get("version_url"), row["sourceUrl"])
                    if self.revision is not None and self.witnesses.get(key):
                        receipt = self.witnesses[key][0]["review"]
                        row["reviewTag"] = receipt.get("review_token") or receipt.get("content_sha256")
                    if key in self.draft_summaries:
                        row["draftTag"] = self.draft_summaries[key]["draft_tag"]
                    rows[key] = row
                self.editions[edition] = rows
            return self.editions[edition]

    def load(self):
        manifest, paper_data, ledger_data = read_release(self.path)
        papers = {}
        for line in paper_data.splitlines():
            if not line.strip():
                continue
            paper = json.loads(line)
            key = paper["paper_id"]
            if key in papers:
                raise ValueError("Duplicate catalog paper: " + key)
            papers[key] = paper
        reviewed, witnesses, conflicts = read_ledger(ledger_data, papers, manifest)
        counts = manifest["counts"]
        if (len(papers), len(reviewed), sum(map(len, witnesses.values()))) != (
            counts["papers"], counts["reviewed_papers"], counts["evidence"]
        ):
            raise ValueError("Published catalog and review counts differ from the manifest")
        self.set_records(manifest["version"], manifest["cutoff"], papers, reviewed, witnesses, conflicts)
        return manifest, ledger_data

    def set_records(self, version, cutoff, papers, reviewed, witnesses, conflicts=None, *, drafts=None):
        self.version = version
        self.papers, self.reviewed, self.witnesses = papers, reviewed, witnesses
        self.source_conflicts = conflicts or {}
        self.draft_summaries = drafts or {}
        self.coverage = {"total": len(papers), "reviewed": len(reviewed), "catalogOnly": len(papers) - len(reviewed),
                         "cutoff": cutoff}

    def listing(self, edition):
        rows = self.prepare(edition)
        data = {"version": self.version, "coverage": self.coverage, "papers": list(rows.values())}
        if self.revision is not None:
            data.update(revision=self.revision, latestReviews=self.latest_reviews, latestOnly=self.latest_only)
        return data

    def paper(self, paper_id, edition):
        row = self.prepare(edition).get(paper_id)
        if row is None:
            return None
        conflicts = self.source_conflicts.get(paper_id, [])
        record, document = self.reviewed.get(paper_id, ({}, {}))
        methods = []
        for method in record.get("methods", []):
            methods.append({
                "id": paper_id + "#" + method["id"],
                "name": text_for_edition(method["name"], edition),
                "operation": text_for_edition(method["operation"], edition),
            })
        evidence = []
        for witness in self.witnesses.get(paper_id, []):
            evidence.append({
                "id": witness["id"], "context": witness["context"], "sourceUrl": source_link(witness["source_url"]),
                **{key: text_for_edition(witness[key], edition) for key in ("paraphrase", "locator", "version")},
            })
        version = document.get("version") or (conflicts[0]["version"] if conflicts else "")
        return {**row, "version": text_for_edition(version, edition),
                "methods": methods, "evidence": evidence, "source_conflicts": conflicts}
