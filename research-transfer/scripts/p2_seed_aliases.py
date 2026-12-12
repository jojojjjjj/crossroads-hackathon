#!/usr/bin/env python3
"""Resolve reviewed seed identities to connect new OpenAlex citations to the base catalog."""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from catalog_import import FORMAT, catalog_keys, load_catalog, match_identity, normalized, save_snapshot
from openalex import OpenAlex, _equivalence, _identifier, _work
from sources import write_json


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.exit(1, "Seed snapshot already exists. Use the frozen file or choose another output path.\n")
    catalog = load_catalog(args.catalog)
    base = {paper["paper_id"]: paper for paper in catalog}
    known = defaultdict(set)
    for pid, paper in base.items():
        for alias in catalog_keys(paper):
            known[alias].add(pid)
    args.checkpoint.mkdir(parents=True, exist_ok=True)
    limited = False

    def lookup(paper):
        nonlocal limited
        pid = paper["paper_id"]
        key = pid.removeprefix("arxiv:").replace(":", "_").replace("/", "_")
        path = args.checkpoint / (key + ".json")
        if path.is_file():
            req = json.loads(path.read_text())
            if req["paper_id"] != pid:
                raise ValueError("Seed checkpoint identity mismatch: " + pid)
            if req.get("work") or req.get("permanent_miss"):
                if "retrieved_at" not in req:
                    req["retrieved_at"] = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                    req["timestamp_basis"] = "original response file modification time"
                return req
            remaining = max((int(q.get("retry_after") or 0) for q in req.get("queries", [])
                             if str(q.get("retry_after", "")).isdigit()), default=0)
            if remaining and req.get("retrieved_at"):
                remaining -= time.time() - datetime.fromisoformat(req["retrieved_at"]).timestamp()
                if remaining > 5:
                    limited = True
                    return req
                time.sleep(max(remaining, 0))
        if limited:
            return {"paper_id": pid, "status": "retry_after_rate_limit"}
        identifier = _identifier(paper.get("openalex_id")) or _identifier(paper.get("doi")) or _identifier(pid)
        if not identifier:
            return {"paper_id": pid, "status": "no_identifier_for_exact_lookup"}
        api = OpenAlex()
        row = api.request("p2_seed_by_id", identifier)
        error = api.queries[-1]
        if row is None and error.get("http_status") == 429:
            delay = str(error.get("retry_after", ""))
            if delay.isdigit() and int(delay) <= 5:
                time.sleep(int(delay) + 0.25)
                row = api.request("p2_seed_by_id", identifier)
        work = _work(row) if row else None
        resolution = {"input": identifier, "id": work["id"] if work else None,
                      "resolution": "identifier" if work else "identifier_unavailable"}
        codes = [entry.get("http_status") for entry in api.queries]
        if codes[-1] == 429:
            limited = True
        req = {"paper_id": pid, "work": work, "resolution": resolution, "queries": api.queries,
               "retrieved_at": timestamp(), "permanent_miss": not work and all(c in (200, 404) for c in codes)}
        write_json(path, req)
        return req

    results = [lookup(paper) for paper in catalog]
    works, queries, unlinked = [], [], []
    for req in results:
        pid, work = req["paper_id"], req.get("work")
        if not work:
            unlinked.append({"paper_id": pid, "resolution": req.get("resolution", req.get("status")),
                             "queries": req.get("queries", [])})
            continue
        identity, _ = match_identity(_equivalence(normalized(work)), base, known)
        if identity != pid:
            unlinked.append({"paper_id": pid, "resolution": "unconfirmed_identity",
                             "observed_work": work["id"], "queries": req["queries"]})
            continue
        qid = "seed-" + pid
        for number, query in enumerate(req["queries"], 1):
            queries.append({**query, "query_id": qid, "page": number, "retrieved_at": req["retrieved_at"],
                            "timestamp_basis": req.get("timestamp_basis", "lookup completed")})
        entry = {"branch": base[pid]["branch"], "reason": "Resolved a reviewed base paper for citation linking.",
                 "query_id": qid, "page": len(req["queries"]), "match": req["resolution"]["resolution"]}
        works.append({**work, "base_paper_id": pid, "p2_selection": entry})
    if not works:
        parser.exit(1, "No reviewed identities matched. Resume with the same checkpoint.\n")
    snapshot = {"format": FORMAT, "source": "OpenAlex", "retrieved_at": max(q["retrieved_at"] for q in queries),
                "selection": {"kind": "reviewed seed identity reconciliation", "base_papers": len(catalog)},
                "works": works, "queries": queries, "unlinked": unlinked}
    save_snapshot(args.output, snapshot)
    print(json.dumps({"matched": len(works), "unlinked": len(unlinked), "rate_limited": limited}))


if __name__ == "__main__":
    main()
