"""Audit the catalog-only P2 expansion against the frozen pilot and the selected OpenAlex snapshots."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil

from catalog_import import catalog_keys, load_snapshot, work_number
from graph import query_graph, read_graph
from library import DEFAULT_RELEASE, Library, file_hash, open_release
from records import fingerprint
from sources import atomic_write


BASE_SHA256 = "864599e7c759fc4657b887a874c24ddd9f722d28f81ab3720d125eeee00eaaa6"
METHOD_KINDS = {"BUILDS_ON", "MODIFIES", "USES_MECHANISM"}
CITATION_PROPERTIES = ("source", "retrieved_at", "source_url", "citing_openalex_id", "cited_openalex_id")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_reviews(base, candidate, relate):
    require(candidate.records == base.records and candidate.receipts == base.receipts,
            "Approved paper records or review receipts changed")
    require(candidate.documents == base.documents and candidate.witnesses == base.witnesses,
            "Pinned source documents or evidence witnesses changed")
    require(candidate.studies == base.studies, "Inherited prior-work screenings or questions changed")
    for pid in base.records:
        for key in ("version", "version_url", "version_date", "pdf_url", "branch"):
            require(candidate.catalog[pid].get(key) == base.catalog[pid].get(key),
                    f"Baseline {key} changed for {pid}")

    nodes, edges = read_graph(relate, candidate.directory / "pilot.rl")
    base_nodes, base_edges = read_graph(relate, base.directory / "pilot.rl")
    for kind in ("documents", "methods", "evidence", "findings", "relations", "mechanisms"):
        require(nodes[kind] == base_nodes[kind], f"Reviewed graph records changed: {kind}")
    reviewed_edges = {edge: n for edge, n in edges.items() if edge[1] != "CITES"}
    require(reviewed_edges == {e: n for e, n in base_edges.items() if e[1] != "CITES"},
            "Reviewed graph edges or evidence roles changed")
    require(nodes["papers"].keys() == candidate.catalog.keys(), "Graph/catalog paper IDs differ")
    for pid, paper in candidate.catalog.items():
        state = "reviewed" if pid in candidate.records else "catalog_only"
        require(nodes["papers"][pid].get("review_status") == state and
                nodes["papers"][pid].get("openalex_id") == paper.get("openalex_id") and
                nodes["papers"][pid].get("branch") == paper.get("branch") and
                nodes["papers"][pid]["title"] == paper["title"], f"Graph/catalog metadata differ for {pid}")

    method_ids = {rid for rid, data in nodes["relations"].items() if data["kind"] in METHOD_KINDS}
    signature = {"assertions": {rid: nodes["relations"][rid] for rid in sorted(method_ids)},
                 "edges": sorted((s, k, t, role or "", n) for (s, k, t, role), n in reviewed_edges.items()
                                 if s in method_ids)}
    expected_counts = {"reviewed_papers": len(candidate.records), "methods": len(nodes["methods"]),
                       "evidence": len(candidate.witnesses), "reviewed_method_relations": len(method_ids)}
    require(all(candidate.manifest["counts"][k] == v for k, v in expected_counts.items()),
            "Manifest reviewed counts differ from the independent graph and ledger check")
    return nodes, {**expected_counts, "inherited_documents": len(candidate.documents),
                   "review_receipts": len(candidate.receipts), "witnesses_sha256": fingerprint(candidate.witnesses),
                   "inherited_prior_work_entries": len(candidate.studies["bibliography"]),
                   "method_assertions_and_endpoints_sha256": fingerprint(signature)}


def verify_citations(base, candidate, nodes, snapshots, relate):
    # Reconstruct the selected providers' outgoing lists separately from the publisher's merge function.
    aliases = {}
    identities = {}
    for pid, paper in candidate.catalog.items():
        for token in catalog_keys(paper):
            if token.startswith(("arxiv:", "https://doi.org/", "https://openalex.org/W")):
                require(identities.setdefault(token, pid) == pid, f"Identifier shared by two catalog entries: {token}")
        for value in [paper.get("openalex_id"), *paper.get("openalex_ids", [])]:
            if value:
                wid = work_number(value)
                require(aliases.setdefault(wid, pid) == pid, f"Conflicting catalog aliases for {wid}")
    targets = defaultdict(set)
    stamps = {}
    for citation in base.base_citations:
        for row in citation.get("observations", [citation]):
            wid = row["citing_openalex_id"]
            stamps[wid] = row["retrieved_at"]
            targets[wid].add(row["cited_openalex_id"])

    selected = defaultdict(set)
    receipts = []
    for path in snapshots:
        snapshot = load_snapshot(path)
        queries = {(row.get("query_id"), row.get("page")): row for row in snapshot["queries"]}
        receipts.append({"file": path.name, "sha256": file_hash(path), "works": len(snapshot["works"]),
                         "selection": snapshot["selection"], "retrieved_at": snapshot["retrieved_at"]})
        for work in snapshot["works"]:
            wid = work_number(work["id"])
            require(wid in aliases, f"Selected Work {wid} has no catalog identity")
            if work.get("base_paper_id"):
                require(work["base_paper_id"] in base.records and aliases[wid] == work["base_paper_id"],
                        f"Seed metadata resolved to the wrong reviewed paper: {wid}")
            observed = snapshot["retrieved_at"]
            if selection := work.get("p2_selection"):
                query = queries[(selection["query_id"], selection["page"])]
                observed = query["retrieved_at"]
                selected[aliases[wid]].add((selection["branch"], selection["reason"], query["url"]))
            else:
                require(aliases[wid] in base.catalog, f"Seed metadata resolved outside the baseline: {wid}")
            observed = datetime.fromisoformat(observed).astimezone(timezone.utc).isoformat()
            saved = candidate.catalog[aliases[wid]]
            require(any(p["source"] == "OpenAlex" and p["source_url"] == work["id"]
                        and p["retrieved_at"] >= observed for p in saved.get("provenance", [])),
                    f"No source receipt for {wid}")
            if work["references_available"] and observed >= stamps.get(wid, ""):
                targets[wid] = {work_number(ref) for ref in work["referenced_works"]}
                stamps[wid] = observed
    added = candidate.catalog.keys() - base.catalog.keys()
    require(added and added <= selected.keys() and base.catalog.keys() <= candidate.catalog.keys(),
            "Derived catalog additions differ from the selection or a base paper disappeared")
    for pid in added:
        paper = candidate.catalog[pid]
        origin = paper.get("catalog_selection", {})
        require((paper.get("branch"), origin.get("reason"), origin.get("query_url")) in selected[pid],
                f"Missing acquisition provenance or incorrect catalog branch for {pid}")
    expected = set()
    for src, refs in targets.items():
        for dst in refs:
            citing, cited = aliases[src], aliases.get(dst, "openalex:" + dst)
            if citing != cited:
                expected.add((citing, cited, src, dst, stamps[src]))
    receipts_seen = set()
    edges = {}
    for row in candidate.base_citations:
        citing, cited = row["citing_id"], row["cited_id"]
        for obs in row.get("observations", [row]):
            require(obs["source"] == "OpenAlex" and obs["source_url"] == "https://openalex.org/" + obs["citing_openalex_id"],
                    f"Incorrect citation origin for {citing} -> {cited}")
            receipts_seen.add((citing, cited, obs["citing_openalex_id"], obs["cited_openalex_id"], obs["retrieved_at"]))
        edges[citing, cited] = {key: row[key] for key in CITATION_PROPERTIES}
    require(receipts_seen == expected, f"Stored outgoing lists differ from snapshots: {len(expected - receipts_seen)} missing, "
            f"{len(receipts_seen - expected)} extra observations")
    rows, = query_graph(relate, candidate.directory / "pilot.rl",
                        "MATCH (s)-[r:CITES]->(t) RETURN s.id AS src, t.id AS dst, properties(r) AS props;")
    require(len(rows) == len(edges) and {(r["src"], r["dst"]): r["props"] for r in rows} == edges,
            "Relate citation directions, endpoints or provenance differ from SQLite")
    external = {dst for _, dst in edges if dst not in candidate.catalog}
    require(nodes["citation_stubs"].keys() == external, "External citation endpoints differ from graph stubs")
    require(all(key == "openalex:" + row["openalex_id"] for key, row in nodes["citation_stubs"].items()),
            "External citation endpoint has the wrong Work ID")
    counts = candidate.manifest["counts"]
    require(len(edges) == counts["openalex_citations"] == counts["edges"]["CITES"] and
            counts["papers"] == len(candidate.catalog) and counts["citation_stubs"] == len(external),
            "Manifest citation or catalog totals differ from the reopened graph")
    internal = sum(dst in candidate.catalog for _, dst in edges)
    return {"distinct_doi_arxiv_work_aliases": len(identities), "directed_citations": len(edges),
            "edition_observations": len(expected),
            "citing_catalog_papers": len({src for src, _ in edges}), "catalog_to_catalog": internal,
            "catalog_to_external": len(edges) - internal, "external_target_stubs": len(external)}, receipts


def audit(base_path, candidate_path, snapshots, relate):
    require(file_hash(base_path) == BASE_SHA256, "Base archive differs from the pinned 0.1.0 release")
    with open_release(base_path) as (old_dir, old_manifest), open_release(candidate_path) as (new_dir, new_manifest):
        require(new_manifest["base_version"] == old_manifest["version"], "Incorrect base version")
        base, candidate = Library(old_dir, old_manifest, None), Library(new_dir, new_manifest, None)
        nodes, reviews = verify_reviews(base, candidate, relate)
        citations, batches = verify_citations(base, candidate, nodes, snapshots, relate)
        added = candidate.catalog.keys() - base.catalog.keys()
        links_to_seed = Counter(row["citing_id"] for row in candidate.base_citations if row["cited_id"] in base.records)
        pid = min(added, key=lambda key: (-links_to_seed[key], key))
        sample = candidate.paper(pid)
        require(sample["review_status"] == "catalog_only" and not sample["methods"] and not sample["evidence"],
                "Sample added paper is incorrectly labeled as reviewed")
        require(any(row["paper_id"] == pid for row in candidate.search(pid, 10)["papers"]),
                "New sample paper could not be found by its catalog ID")
        branches = Counter(p["branch"] for p in candidate.catalog.values())
        new_branches = Counter(candidate.catalog[key]["branch"] for key in added)
        counts = {"catalog_papers": len(candidate.catalog), "added_catalog_papers": len(added), **citations, **reviews}
        return {"passed": True, "version": new_manifest["version"], "cutoff": new_manifest["cutoff"],
                "base_sha256": BASE_SHA256, "candidate_sha256": file_hash(candidate_path),
                "candidate_bytes": candidate_path.stat().st_size, "counts": counts,
                "branches": {k: {"catalog": n, "added": new_branches[k]} for k, n in sorted(branches.items())},
                "selected_batches": batches,
                "package_only_lookup": {"paper_id": pid, "title": sample["paper"]["title"],
                                        "source_url": sample["paper"]["source_url"], "review_status": sample["review_status"],
                                        "outgoing_citations_to_reviewed_papers": links_to_seed[pid]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--relate", default=shutil.which("relate") or "workspace/tools/relate")
    parser.add_argument("--snapshots", nargs="+", type=Path, required=True,
                        help="Exact set of selected snapshot files used for this release")
    parser.add_argument("--output", type=Path, help="Save the JSON audit result")
    parser.add_argument("--trial", action="store_true", help="Label an isolated publication trial")
    args = parser.parse_args()
    try:
        if args.output and args.output.resolve() in {p.resolve() for p in [args.base, args.pack, *args.snapshots]}:
            raise ValueError("The audit output must be separate from its inputs")
        report = audit(args.base, args.pack, args.snapshots, args.relate)
        report["scope"] = ("Isolated publication trial, retained for verification." if args.trial
                           else "Published P2 candidate and its selected acquisition snapshots.")
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        parser.exit(1, f"P2 audit failed: {error}\n")
    output = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        atomic_write(args.output, output.encode("utf-8"))
    print(output, end="")


if __name__ == "__main__":
    main()
