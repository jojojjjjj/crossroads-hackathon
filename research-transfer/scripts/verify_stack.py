#!/usr/bin/env python3
"""Verify Relate 1.1.0 against the eight-paper calibration pack in a temporary directory."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from graph import query_graph


ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "data-packs" / "pilot"
ARXIV = "https://arxiv.org/html/"
MAGIC = ARXIV + "2408.11049v5#S3.SS3"
TRIFORCE = ARXIV + "2404.11912v3#S4.SS3"
DISTSERVE = ARXIV + "2401.09670v3#S4"
SPLITWISE = ARXIV + "2311.18677v2#S4.SS3"
TAICHI = ARXIV + "2508.01989v1#S2.T2"
COUNTS = "MATCH (n) RETURN count(n) AS nodes; MATCH ()-[r]->() RETURN count(r) AS edges;"
WITHDRAW = "MATCH (a:Assertion {id:'magic-sparse-mechanism'}) DETACH DELETE a;"


def expect(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def check_queries(results, fixture, withdrawn):
    pairs, paths, comparisons, kinds, negatives = results
    methods = {row["method_id"]: row["name"] for row in fixture["methods"]}
    mechanisms = {row["mechanism_id"]: row["name"] for row in fixture["mechanisms"]}

    expected_pairs = [(mechanisms["pd-kv-move"], methods["dist-pd"], DISTSERVE,
                       methods["split-pd"], SPLITWISE)]
    expected_paths = []
    if not withdrawn:
        sparse = mechanisms["sparse-draft-full-verify"]
        expected_pairs.append((sparse, methods["magic-self"], MAGIC, methods["tri-self"], TRIFORCE))
        expected_paths.append({"target": methods["stream-window"], "uses_target": methods["tri-small"],
                               "mechanism": sparse, "candidate": methods["magic-self"],
                               "candidate_evidence": MAGIC})
    actual_pairs = [(r["mechanism"], r["method1"], r["source1"], r["method2"], r["source2"])
                    for r in pairs]
    expect("Shared mechanisms and both paper anchors", sorted(actual_pairs), sorted(expected_pairs))
    expect("Candidate path", paths, expected_paths)

    settings = [(r["ttft_ms"], r["tpot_ms"], r["aggregation_pct"], r["disaggregation_pct"],
                 r["experiment_type"], r["qps"], r["evidence"]) for r in comparisons]
    expect("TaiChi conditions, ranking and evidence", sorted(settings),
           [(5000, 250, 97, 42, "simulation", 12, TAICHI),
            (6000, 100, 16, 50, "simulation", 12, TAICHI),
            (16000, 60, 7, 98, "simulation", 12, TAICHI)])
    expect("Assertions by kind", sorted((r["kind"], r["records"]) for r in kinds),
           [("BUILDS_ON", 2), ("CITES", 2), ("MODIFIES", 1), ("USES_MECHANISM", 3 if withdrawn else 4)])
    expect("Unsupported inheritances", negatives, [{"unsupported_inheritances": 0}])


def verify(cli, pack):
    release = json.loads(subprocess.check_output([cli, "--version", "--json"], text=True, timeout=10))
    expect("Relate release", release["version"], "1.1.0")
    fixture_path = pack / "calibration.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    cypher = (pack / "calibration.cypher").read_text(encoding="utf-8")
    writes, marker, reads = cypher.partition("// BEGIN READ-ONLY CHECKS")
    if not marker:
        raise ValueError("Missing read-only checks marker in calibration.cypher")
    with tempfile.TemporaryDirectory(prefix="crossroads stack ") as temporary:
        source = Path(temporary) / "original location" / "pilot.rl"
        destination = Path(temporary) / "new location" / "pilot.rl"
        source.parent.mkdir()
        destination.parent.mkdir()
        for _ in range(2):
            query_graph(cli, source, writes, read_only=False, parameter_files={"fixture": fixture_path})
            check_queries(query_graph(cli, source, reads), fixture, withdrawn=False)
            expect("Graph size after import", query_graph(cli, source, COUNTS),
                   [[{"nodes": 53}], [{"edges": 87}]])

        # Each CLI call closes its database. Move the bundle and open it at the destination.
        source.rename(destination)
        check_queries(query_graph(cli, destination, reads), fixture, withdrawn=False)
        expect("Relocated graph size", query_graph(cli, destination, COUNTS),
               [[{"nodes": 53}], [{"edges": 87}]])

        # This engine probe withdraws one assertion in a disposable graph.
        # The application publishes approved records through graph.rebuild_graph().
        query_graph(cli, destination, WITHDRAW, read_only=False)
        check_queries(query_graph(cli, destination, reads), fixture, withdrawn=True)
        expect("Graph size after withdrawal", query_graph(cli, destination, COUNTS),
               [[{"nodes": 52}], [{"edges": 84}]])
    return {"relate": release["version"], "platform": [release["os"], release["arch"]],
            "fixture": "eight-paper calibration", "imports": 2, "relocated_read_only": True,
            "shared_pairs": 2, "candidate_paths": 1, "slo_rows": 3, "unsupported_inheritances": 0,
            "withdrawal": {"removed_assertions": 1, "removed_edges": 3, "remaining_candidate_paths": 0}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relate", default="relate", help="Relate 1.1.0 executable or path")
    parser.add_argument("--pack", type=Path, default=PACK, help="Directory containing the calibration pack")
    args = parser.parse_args()
    cli = shutil.which(args.relate)
    if not cli:
        parser.exit(1, "Could not find Relate 1.1.0. Supply its executable path with --relate.\n")
    try:
        result = verify(cli, args.pack.resolve())
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Calibration check failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
