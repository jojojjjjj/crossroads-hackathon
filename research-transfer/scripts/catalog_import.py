#!/usr/bin/env python3
"""Acquire a bounded OpenAlex bibliography or import a saved response into a private workspace."""

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import re
import sqlite3
import sys

from openalex import OpenAlex, _equivalence, _identifier, _ids, _work
from sources import atomic_write, write_json


FORMAT = "crossroads.openalex.v1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS works (
    wid TEXT PRIMARY KEY, paper_id TEXT NOT NULL, data TEXT NOT NULL, retrieved_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS works_by_paper ON works(paper_id);
CREATE TABLE IF NOT EXISTS aliases (
    alias TEXT NOT NULL, paper_id TEXT NOT NULL, PRIMARY KEY(alias, paper_id));
CREATE TABLE IF NOT EXISTS pins (paper_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reference_lists (wid TEXT PRIMARY KEY, retrieved_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS citations (
    citing_wid TEXT NOT NULL, cited_wid TEXT NOT NULL, retrieved_at TEXT NOT NULL,
    PRIMARY KEY(citing_wid, cited_wid));
"""


def load_catalog(path):
    if path is None:
        return []
    with Path(path).open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def check_destinations(workspace, catalog, snapshot_output):
    database = workspace / "catalog.sqlite3"
    if snapshot_output and snapshot_output.resolve() == database.resolve():
        raise ValueError("Choose a snapshot path separate from the workspace database")
    if not catalog:
        return
    catalog = catalog.resolve()
    if snapshot_output and snapshot_output.resolve() == catalog:
        raise ValueError("Choose a snapshot path separate from the input catalog")
    installed = catalog.parent
    if (installed / "manifest.json").is_file():
        for destination in (workspace, database, snapshot_output):
            if destination and (destination.resolve().is_relative_to(installed)
                                or (destination.parent.resolve() / destination.name).is_relative_to(installed)):
                raise ValueError("Keep the import workspace and saved snapshot outside the installed library")


def collect(identifiers, topic, limit, catalog):
    api = OpenAlex()
    selected = {}
    if identifiers:
        for spec in dict.fromkeys(identifiers):
            work, match = api.resolve(spec, catalog, "build_id")
            if not work:
                raise ValueError(f"OpenAlex could not resolve {spec}: {match['resolution']} ({api.queries[-1]})")
            selected[work["id"]] = work
        selection = {"identifiers": identifiers}
    else:
        if not topic or not topic.strip() or limit < 1:
            raise ValueError("A topic selection needs a topic and a positive limit")
        topic_id = re.fullmatch(r"(?:https?://openalex\.org/)?(T\d+)", topic, re.I)
        params = {"filter": "topics.id:" + topic_id[1].upper()} if topic_id else {"search": topic}
        cursor = "*"
        seen = set()
        while cursor and len(selected) < limit:
            if cursor in seen:
                raise ValueError("OpenAlex repeated a pagination cursor")
            seen.add(cursor)
            page = api.request("build_topic", per_page=min(limit-len(selected), 100), cursor=cursor, **params)
            if page is None:
                raise ValueError("OpenAlex topic collection failed: " + str(api.queries[-1]))
            for row in page["results"]:
                selected[row["id"]] = _work(row)
            cursor = page["meta"].get("next_cursor") if page["results"] else None
        selection = {"topic": topic, "limit": limit}
    return {"format": FORMAT, "source": "OpenAlex", "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "selection": selection, "queries": api.queries, "works": list(selected.values())}


def work_number(value):
    number = _identifier(value)
    if not number or not re.fullmatch(r"W\d+", number):
        raise ValueError("Invalid OpenAlex Work ID: " + str(value))
    return number


def normalized(work):
    wid = work_number(work["id"])
    if not isinstance(work.get("title"), str) or not work["title"].strip():
        raise ValueError("Missing title for " + wid)
    values = [work["id"], work.get("doi"), *work.get("ids", {}).values()]
    for location in work.get("locations", []):
        values.extend(location.get(k) for k in ("id", "pdf_url", "landing_page_url"))
    ids = sorted(_ids(*values))
    selection = work.get("p2_selection")
    if selection is not None and (not isinstance(selection, dict) or not all(
            isinstance(selection.get(key), str) and selection[key].strip() for key in ("branch", "reason", "query_id"))):
        raise ValueError("Incomplete branch selection for " + wid)
    return {**({"branch": selection["branch"], "catalog_selection": selection,
                "locations": work.get("locations", [])} if selection else {}),
            "work_id": wid, "openalex_id": wid, "identifiers": ids, "title": work["title"],
            "authors": [a["display_name"] for a in work.get("authors", []) if a.get("display_name")],
            "doi": work.get("doi"), "arxiv_id": next((i[6:] for i in ids if i.startswith("arxiv:")), None),
            "year": work.get("publication_year"), "publication_date": work.get("publication_date"),
            "first_public_date": work.get("publication_date"), "topics": work.get("topics", []),
            "source": work["id"], "metadata_source": "OpenAlex", "source_url": work["id"]}


def catalog_keys(row):
    ids = _ids(row["paper_id"], row.get("doi"), row.get("arxiv_id"), row.get("openalex_id"), row.get("version_url"),
               row.get("source"), *row.get("openalex_ids", []), *row.get("identifiers", []))
    ids.add(row["paper_id"])
    return _equivalence({"identifiers": ids, "title": row["title"], "authors": row.get("authors") or []})


def match_identity(keys, base, known):
    strong, fallback = set(), set()
    for key in keys:
        matches = known.get(key, set())
        if key.startswith("title+first-author:"):
            fallback.update(matches)
        else:
            strong.update(matches)
    # A weak title-author match is usable only when it identifies exactly one catalog work.
    preprints = {key for key in keys if key.startswith("arxiv:")}
    if len(preprints) > 1 or (preprints and any(pid.startswith("arxiv:") and pid not in preprints for pid in strong)):
        raise ValueError("Conflicting arXiv identities for one OpenAlex work")
    if preprints:
        fallback = {pid for pid in fallback if not pid.startswith("arxiv:") or pid in preprints}
    matches = strong or (fallback if len(fallback) == 1 else set())
    # A privately imported work can arrive in a newer base under a different identifier.
    # Its one additional title-author match must be an unambiguous installed identity.
    extra = fallback - strong
    if strong and not any(pid in base for pid in strong) and len(extra) == 1 and next(iter(extra)) in base:
        merged_preprints = preprints | {pid for pid in strong | extra if pid.startswith("arxiv:")}
        if len(merged_preprints) <= 1:
            matches = strong | extra
    locked = {pid for pid in matches if pid in base}
    if len(locked) > 1 or (not locked and len(matches) > 1):
        raise ValueError("Conflicting catalog identities: " + ", ".join(sorted(matches)))
    return next(iter(locked or matches), None), matches - locked if locked else set()


def import_snapshot(workspace, snapshot, catalog=(), *, batch=None):
    if snapshot.get("format") != FORMAT or snapshot.get("source") != "OpenAlex":
        raise ValueError("Expected an OpenAlex acquisition snapshot")
    when = datetime.fromisoformat(snapshot["retrieved_at"].replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError("Acquisition time needs a timezone")
    stamp = when.astimezone(timezone.utc).isoformat()
    root = Path(workspace)
    root.mkdir(parents=True, exist_ok=True)
    base = {row["paper_id"]: row for row in catalog}
    known = defaultdict(set)
    for pid, row in base.items():
        for key in catalog_keys(row):
            known[key].add(pid)
    queries = {(q.get("query_id"), q.get("page")): q for q in snapshot.get("queries", [])}
    with closing(sqlite3.connect(root / "catalog.sqlite3", timeout=30)) as db:
        db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if batch:
                db.execute("""CREATE TABLE IF NOT EXISTS import_batches (
                    number INTEGER PRIMARY KEY, snapshot_sha256 TEXT NOT NULL, catalog_sha256 TEXT NOT NULL,
                    result TEXT NOT NULL)""")
                number, snapshot_hash, catalog_hash = batch
                receipt = db.execute("SELECT snapshot_sha256,catalog_sha256,result FROM import_batches WHERE number=?",
                                     (number,)).fetchone()
                if receipt:
                    if (snapshot_hash, catalog_hash) != receipt[:2]:
                        raise ValueError(f"Batch {number} already exists with a different snapshot or base")
                    return {**json.loads(receipt[2]), "status": "already_imported"}
                last = db.execute("SELECT number,catalog_sha256 FROM import_batches ORDER BY number DESC LIMIT 1").fetchone()
                if (last and (last[0] != number - 1 or last[1] != catalog_hash)) or (not last and number != 1):
                    raise ValueError("Batches must extend the same base in contiguous order")
                before = {pid for (pid,) in db.execute("SELECT DISTINCT paper_id FROM works")} | base.keys()
                if not last and db.execute("SELECT 1 FROM works LIMIT 1").fetchone():
                    raise ValueError("Start numbered batches in a separate import workspace")
            for key, pid in db.execute("SELECT alias,paper_id FROM aliases"):
                known[key].add(pid)
            for work in snapshot["works"]:
                record = normalized(work)
                observed = stamp
                if selection := record.get("catalog_selection"):
                    query = queries.get((selection["query_id"], selection.get("page")))
                    if not query or not query.get("url"):
                        raise ValueError("Missing acquisition query for " + record["work_id"])
                    time = datetime.fromisoformat(query["retrieved_at"].replace("Z", "+00:00"))
                    if time.tzinfo is None or time > when:
                        raise ValueError("Invalid page retrieval time for " + record["work_id"])
                    observed = time.astimezone(timezone.utc).isoformat()
                    record["catalog_selection"] = {**selection, "query_url": query["url"], "retrieved_at": observed}
                wid = record["work_id"]
                keys = _equivalence(record)
                pid, merge = match_identity(keys, base, known)
                expected = work.get("base_paper_id")
                if expected is not None and (expected not in base or expected != pid):
                    raise ValueError(f"Seed {wid} does not reconcile to the reviewed base ID {expected}")
                if pid is None:
                    pid = "arxiv:" + record["arxiv_id"] if record["arxiv_id"] else "openalex:" + wid
                for old in merge:
                    db.execute("UPDATE works SET paper_id=? WHERE paper_id=?", (pid, old))
                    for (key,) in db.execute("SELECT alias FROM aliases WHERE paper_id=?", (old,)).fetchall():
                        known[key].discard(old)
                        known[key].add(pid)
                        db.execute("INSERT OR IGNORE INTO aliases VALUES (?,?)", (key, pid))
                    db.execute("DELETE FROM aliases WHERE paper_id=?", (old,))
                    db.execute("DELETE FROM pins WHERE paper_id=?", (old,))
                if pid in base:
                    db.execute("INSERT OR REPLACE INTO pins VALUES (?,?)", (pid, json.dumps(base[pid])))
                for key in keys:
                    db.execute("INSERT OR IGNORE INTO aliases VALUES (?,?)", (key, pid))
                    known[key].add(pid)
                previous = db.execute("SELECT retrieved_at FROM works WHERE wid=?", (wid,)).fetchone()
                if not previous or previous[0] <= observed:
                    db.execute("INSERT OR REPLACE INTO works VALUES (?,?,?,?)", (wid, pid, json.dumps(record), observed))
                old_list = db.execute("SELECT retrieved_at FROM reference_lists WHERE wid=?", (wid,)).fetchone()
                if work["references_available"] and (not old_list or old_list[0] <= observed):
                    if not isinstance(work["referenced_works"], list):
                        raise ValueError("A complete reference list must contain a list of Work IDs")
                    refs = {work_number(i) for i in work["referenced_works"]}
                    db.execute("INSERT OR REPLACE INTO reference_lists VALUES (?,?)", (wid, observed))
                    db.execute("DELETE FROM citations WHERE citing_wid=?", (wid,))
                    db.executemany("INSERT INTO citations VALUES (?,?,?)", ((wid, target, observed) for target in refs))
            # Resolve a reference through an OpenAlex identifier already known by the installed base.
            base_works = [(key, next(iter(ids))) for key, ids in known.items() if len(ids) == 1
                          and key.startswith("https://openalex.org/W") and next(iter(ids)) in base]
            db.executemany("INSERT OR IGNORE INTO aliases VALUES (?,?)", base_works)
            if batch:
                after = {pid for (pid,) in db.execute("SELECT DISTINCT paper_id FROM works")} | base.keys()
                net_new = len(after) - len(before)
                result = {"batch": number, "status": "imported", "retrieved_at": stamp,
                          "snapshot_sha256": snapshot_hash, "catalog_sha256": catalog_hash,
                          "selected_rows": len(snapshot["works"]), "net_new": net_new,
                          "rows_consolidated": len(snapshot["works"]) - net_new, "catalog_total": len(after)}
                db.execute("INSERT INTO import_batches VALUES (?,?,?,?)",
                           (number, snapshot_hash, catalog_hash, json.dumps(result)))
                return result
    rows, citations = read_imports(root)
    return {"selected_works": len({w["id"] for w in snapshot["works"]}), "overlay_papers": len(rows),
            "catalog_additions": len({r["paper_id"] for r in rows} - base.keys()),
            "catalog_total": len(base.keys() | {r["paper_id"] for r in rows}),
            "overlay_citations": len(citations), "retrieved_at": stamp}


def read_imports(workspace):
    path = Path(workspace) / "catalog.sqlite3"
    if not path.is_file():
        return [], []
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        aliases = defaultdict(set)
        canonical_wid = {}
        for alias, pid in db.execute("SELECT alias,paper_id FROM aliases ORDER BY alias,paper_id"):
            if not alias.startswith("title+first-author:"):
                aliases[pid].add(alias)
            if alias.startswith("https://openalex.org/W"):
                wid = work_number(alias)
                if wid in canonical_wid and canonical_wid[wid] != pid:
                    raise ValueError("Ambiguous OpenAlex catalog mapping: " + wid)
                canonical_wid[wid] = pid
        pinned = {pid: json.loads(raw) for pid,raw in db.execute("SELECT paper_id,data FROM pins")}
        lists_exist = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reference_lists'").fetchone()
        lists = dict(db.execute("SELECT wid,retrieved_at FROM reference_lists" if lists_exist else
                                "SELECT citing_wid,MAX(retrieved_at) FROM citations GROUP BY citing_wid"))
        papers = {}
        for wid,pid,raw,stamp in db.execute("SELECT * FROM works ORDER BY retrieved_at,wid"):
            data = json.loads(raw)
            previous = papers.get(pid, {})
            provenance = [*previous.get("provenance", []),
                          {"source":"OpenAlex", "source_url":data["source_url"], "retrieved_at":stamp}]
            ids = sorted(aliases[pid])
            paper = {**data, **pinned.get(pid, {}), "paper_id": pid, "identifiers": ids,
                     "openalex_id": wid, "work_id": wid, "openalex_ids": sorted(work_number(i) for i in ids
                                                                            if i.startswith("https://openalex.org/W")),
                     "provenance": provenance, "retrieved_at": stamp,
                     "metadata_source": "OpenAlex", "year": data["year"], "topics": data["topics"],
                     "openalex_metadata": data}
            snapshots = {key: lists[key] for key in paper["openalex_ids"] if key in lists}
            paper["reference_snapshots"] = snapshots
            paper["references_retrieved_at"] = max(snapshots.values(), default=None)
            papers[pid] = paper
        pairs = {}
        for src,dst,stamp in db.execute("SELECT * FROM citations ORDER BY retrieved_at,citing_wid,cited_wid"):
            citing = canonical_wid[src]
            cited = canonical_wid.get(dst, "openalex:" + dst)
            edge = {"citing_id": citing, "cited_id": cited, "citing_openalex_id": src, "cited_openalex_id": dst,
                    "source": "OpenAlex", "source_url":"https://openalex.org/"+src, "retrieved_at": stamp}
            if citing != cited:
                old = pairs.get((citing, cited))
                if old:
                    edge["observations"] = [*old.get("observations", [dict(old)]), dict(edge)]
                pairs[citing, cited] = edge
    return [papers[pid] for pid in sorted(papers)], [pairs[k] for k in sorted(pairs)]


def load_snapshot(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def save_snapshot(path, snapshot):
    if path.suffix == ".gz":
        data = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        atomic_write(path, gzip.compress(data, mtime=0))
    else:
        write_json(path, snapshot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, help="Existing papers.jsonl for identifier reconciliation and source pins")
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--id", dest="identifiers", action="append", help="OpenAlex ID, DOI or arXiv ID (repeatable)")
    choices.add_argument("--topic", help="OpenAlex topic ID (T…) or a bibliographic search phrase")
    choices.add_argument("--snapshot", type=Path, help="Import a saved acquisition offline")
    parser.add_argument("--limit", type=int, default=25, help="Maximum works to collect for a topic")
    parser.add_argument("--save-snapshot", type=Path, help="Save the reusable acquisition with its queries and retrieval time")
    args = parser.parse_args()
    try:
        check_destinations(args.workspace, args.catalog, args.save_snapshot)
        catalog = load_catalog(args.catalog)
        snapshot = (load_snapshot(args.snapshot) if args.snapshot
                    else collect(args.identifiers, args.topic, args.limit, catalog))
        result = import_snapshot(args.workspace, snapshot, catalog)
        if args.save_snapshot:
            save_snapshot(args.save_snapshot, snapshot)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
        sys.exit(f"Catalog import failed: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
