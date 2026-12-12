#!/usr/bin/env python3
"""Replay the two frozen domain-only requests against the unmodified inference pilot."""

import argparse
import json
from pathlib import Path
import shutil

from verify_library import clean_client, ensure, file_hash, run


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "data-packs/pilot/t5"
EXPECTED = {"paged-decode": ("partial", "conditional_test"),
            "contiguous-decode": ("conflict", "reject_under_stated_conditions")}


def check_case(archive, relate, case, output):
    with clean_client(archive, relate) as (client, _, command, env):
        def stage(filename, *args):
            text = run([*command, *args], env, client)
            (client / filename).write_text(text, encoding="utf-8")
            return json.loads(text) if filename.endswith(".json") else text

        flags = [x for constraint in case["constraints"] for x in ("--constraint", constraint)]
        r2 = stage("r2.json", "research", "--domain", case["domain"], *flags)
        ensure(r2["request"]["constraints"] == case["constraints"] and r2["candidates"], "Domain discovery failed")
        primary = stage("cross-branch.json", "r3", "--r2", "r2.json")
        ensure(primary["node_id"] == "X1" and not primary["routes"]
               and primary["domain_selection"]["branch_scope"] == "cross-branch", "Expected a scoped cross-branch gap")
        r3 = stage("r3.json", "r3", "--r2", "r2.json", "--scope", "within-branch")
        # Introduce the source-read question only after discovery and route traversal are complete.
        protocol = FIXTURES / (case["id"] + ".json")
        shutil.copyfile(protocol, client / "question.json")
        r4 = stage("r4.json", "r4", "--question", "question.json", "--r3", "r3.json")
        r5 = stage("r5.json", "r5", "--question", "question.json", "--r4", "r4.json")
        args = ("r6", "--question", "question.json", "--r4", "r4.json", "--r5", "r5.json")
        card = stage("r6.json", *args, "--format", "json")
        markdown = stage("card.md", *args)
        selection = r3["domain_selection"]
        ensure(selection["discovery_sha256"] == r2["discovery_sha256"] and selection["evidence"],
               "The selected bottleneck is missing its discovery receipt or sources")
        ensure(all(r["domain_selection"] == selection for r in (r4, r5, card)), "Lost the original domain or constraints")
        ensure((r4["status"], card["transfer_decision"]) == EXPECTED[case["id"]], "Incorrect deployment decision")
        ensure(r5["assessment_sha256"] == r4["assessment_sha256"] and card["screening_sha256"] == r5["screening_sha256"],
               "Mismatched assessment and screening")
        scope = r5["search"]["scope"]
        ensure(not scope["question_reading_collection_available"] and card["verdict"] == "not_assessed",
               "A new question inherited an unrelated prior-work conclusion")
        for step in r4["route_steps"]:
            for side in ("source", "destination"):
                refs = [r4["evidence"][eid] for eid in step[side + "_evidence_ids"]]
                ensure(refs and all(ref["version"] and ref["sha256"] and ref["source_url"] in markdown for ref in refs),
                       "Missing a pinned source on a route endpoint")
        for dim in r4["dimensions"]:
            for check in dim["checks"]:
                if check["status"] in ("supported", "conflict"):
                    ensure(any(obs["status"] == check["status"] and obs["source_urls"]
                               for obs in check["observations"]), "A checked condition lacks source evidence")
        case_dir = output / case["id"]
        case_dir.mkdir(parents=True, exist_ok=True)
        for name in ("r2.json", "cross-branch.json", "r3.json", "r4.json", "r5.json", "r6.json", "card.md"):
            shutil.copyfile(client / name, case_dir / name)
        return {"case": case["id"], "discovery_sha256": r2["discovery_sha256"], "protocol_sha256": r4["protocol_sha256"],
                "domain_matches": r2["search"]["matching_methods"], "seed_rank": selection["rank"],
                "seed": selection["method_id"], "cross_primary_routes": len(primary["routes"]),
                "within_primary_routes": len(r3["routes"]), "assessed_candidate": r4["candidate_method_id"],
                "condition_checks": {c["id"]: c["status"] for d in r4["dimensions"] for c in d["checks"]},
                "local_works_scanned": scope["unique_local_papers_scanned"], "r5_candidates": scope["returned"],
                "r5_cutoff": scope["cutoff"], "screening": card["verdict"], "transfer_decision": card["transfer_decision"],
                "assessment_sha256": r4["assessment_sha256"], "screening_sha256": r5["screening_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / "data-packs/releases/crossroads-inference-0.1.0.zip")
    parser.add_argument("--relate", default="relate")
    parser.add_argument("--output", type=Path, required=True, help="Directory for the stage reports and generated cards")
    args = parser.parse_args()
    cli = shutil.which(args.relate)
    if not cli:
        parser.error("Relate CLI 1.1.0 is required")
    inputs = FIXTURES / "requests.json"
    cases = json.loads(inputs.read_text(encoding="utf-8"))["cases"]
    results = [check_case(args.archive.resolve(), Path(cli).resolve(), c, args.output) for c in cases]
    summary = {"archive_sha256": file_hash(args.archive), "requests_sha256": file_hash(inputs),
               "offline_clean_client_passed": True, "results": results}
    report = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    (args.output / "acceptance.json").write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
