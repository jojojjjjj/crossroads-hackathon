#!/usr/bin/env python3
"""Replay frozen P2 OpenAlex batches, with a transactional receipt next to the imported rows."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from catalog_import import check_destinations, import_snapshot, load_catalog, load_snapshot, work_number
from library import file_hash, verify


def replay(base, workspace, acquisition, through):
    catalog_path = base / "papers.jsonl"
    check_destinations(workspace, catalog_path, None)
    manifest = verify(base)
    catalog = load_catalog(catalog_path)
    source = json.loads((acquisition / "acquisition-status.json").read_text(encoding="utf-8"))
    batches = source["batches"]
    if not batches or (through is not None and not 1 <= through <= len(batches)):
        raise ValueError(f"Choose one of the {len(batches)} frozen batches")
    completed = []
    work_ids = set()
    for number, item in enumerate(batches[:through], 1):
        path = acquisition / f"snapshots/batch-{number:03}.json.gz"
        if (item["status"] != "complete" or item["path"] != path.relative_to(acquisition).as_posix()
                or file_hash(path) != item["sha256"]):
            raise ValueError(f"Incomplete batch or checksum mismatch: {path}")
        snapshot = load_snapshot(path)
        if snapshot["selection"]["batch"] != number or len(snapshot["works"]) != item["works"]:
            raise ValueError(f"Batch header does not match acquisition manifest: {path}")
        if not all(work.get("p2_selection") for work in snapshot["works"]):
            raise ValueError(f"A work is missing its catalog selection: {path}")
        receipt = import_snapshot(workspace, snapshot, catalog,
                                  batch=(number, item["sha256"], manifest["files"]["papers.jsonl"]["sha256"]))
        completed.append(receipt)
        work_ids.update(work_number(work["id"]) for work in snapshot["works"])
        print(f"Batch {number:03}: {receipt['status']}, catalog {receipt['catalog_total']}", file=sys.stderr)
    with closing(sqlite3.connect((workspace / "catalog.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        selected_papers = {pid for wid, pid in db.execute("SELECT wid,paper_id FROM works") if wid in work_ids}
    base_ids = {paper["paper_id"] for paper in catalog}
    rows = sum(r["selected_rows"] for r in completed)
    return {"base_version": manifest["version"], "base_papers": len(catalog), "batches": completed,
            "selected_rows": rows, "unique_work_ids": len(work_ids), "unique_selected_papers": len(selected_papers),
            "same_work_id_repeats": rows - len(work_ids), "additional_edition_ids": len(work_ids) - len(selected_papers),
            "selected_papers_already_in_base": len(selected_papers & base_ids),
            "rows_consolidated": sum(r["rows_consolidated"] for r in completed),
            "net_new": sum(r["net_new"] for r in completed), "catalog_total": completed[-1]["catalog_total"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="Installed, checksum-verified base library")
    parser.add_argument("--workspace", required=True, type=Path, help="Independent P2 build workspace")
    parser.add_argument("--acquisition", type=Path, default=Path(__file__).resolve().parents[2] / "data-packs/p2")
    parser.add_argument("--through", type=int, help="Last sequential batch to replay (default: all frozen batches)")
    args = parser.parse_args()
    try:
        report = replay(args.base, args.workspace, args.acquisition, args.through)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        parser.exit(1, f"P2 import failed: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
