#!/usr/bin/env python3
"""Replay the StreamingLLM acceptance case using only a release archive and the distributed Skill."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


SEED = "arxiv:2309.17453#rolling-cache"
MID = "arxiv:2410.10819#head-selective-cache"
END = "arxiv:2502.14866#hybrid-block-sparse-attention"
QUESTION = "streamingllm-lserve-fixed-memory"

# Install this guard before importing any application modules. Log denied operations so even
# an application that catches a connection or filesystem error cannot mask an online fallback.
GUARD = """
import os, sys
from pathlib import Path

log = Path(os.environ["CROSSROADS_GUARD_LOG"])
checkout = Path(os.environ["CROSSROADS_ORIGINAL_CHECKOUT"])
runtime = Path(sys.prefix).resolve()
release = Path(os.environ["CROSSROADS_INSTALLED_LIBRARY"])
cli = os.environ["CROSSROADS_VERIFIER_RELATE"]


def audit(event, args):
    forbidden = event in ("urllib.Request", "socket.connect", "socket.getaddrinfo")
    if event == "subprocess.Popen":
        forbidden = str(args[0]) != cli
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        forbidden = path.is_relative_to(checkout) and not path.is_relative_to(runtime)
        if os.environ.get("CROSSROADS_READONLY") and path.is_relative_to(release):
            forbidden |= bool(args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
    if forbidden:
        with log.open("a") as out:
            out.write(event + "\\n")
        raise PermissionError("Offline acceptance guard denied " + event)


if os.environ.get("OPENALEX_API_KEY"):
    raise RuntimeError("Offline acceptance requires an empty OpenAlex key")
sys.addaudithook(audit)
"""


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def run(command, environment, cwd, *, script=None):
    result = subprocess.run(command, input=script, capture_output=True, text=True, env=environment,
                            cwd=cwd, timeout=180)
    if result.returncode:
        raise RuntimeError("Acceptance command failed: " + str(result.stderr or result.stdout)[:1600])
    return result.stdout


@contextmanager
def clean_client(archive, relate):
    original = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="crossroads clean client ") as temporary:
        root = Path(temporary).resolve()
        skill = root / "research-transfer"
        shutil.copytree(original / "research-transfer", skill, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        # Keep dependency installation outside the test environment; no other checkout files are copied.
        distribution = root / "download.zip"
        shutil.copyfile(archive, distribution)
        cli = root / "relate"
        shutil.copy2(relate, cli)
        client, package, guard = root / "client", root / "installed", root / "guard"
        client.mkdir()
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(GUARD, encoding="utf-8")
        log = root / "guard.log"
        environment = dict(os.environ, PYTHONPATH=str(guard), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                           CROSSROADS_GUARD_LOG=str(log), CROSSROADS_ORIGINAL_CHECKOUT=str(original),
                           CROSSROADS_VERIFIER_RELATE=str(cli), CROSSROADS_INSTALLED_LIBRARY=str(package))
        environment.pop("OPENALEX_API_KEY", None)
        run([sys.executable, "-c", "import sitecustomize; assert sitecustomize.audit"], environment, client)
        entry = [sys.executable, str(skill / "scripts" / "run.py")]
        run([*entry, "install-pack", str(distribution), "--destination", str(package)], environment, client)
        hashes = {p.name: file_hash(p) for p in package.iterdir()}
        ensure(set(hashes) == {"manifest.json", "pilot.rl", "progress.sqlite3", "papers.jsonl", "studies.json"},
               "Unexpected files in the installed release")
        environment["CROSSROADS_READONLY"] = "1"
        personal = client / "empty user workspace"
        command = [*entry, "--workspace", str(personal), "--pack", str(package), "--relate", str(cli)]
        yield client, package, command, environment
        ensure(not log.is_file(), "A query attempted a forbidden operation")
        ensure(not personal.exists() or not list(personal.rglob("*")), "A query created local workspace data")
        ensure(hashes == {p.name: file_hash(p) for p in package.iterdir()}, "A query changed the installed release")


def verify(archive, relate):
    with clean_client(archive, relate) as (client, package, command, environment):
        cli = environment["CROSSROADS_VERIFIER_RELATE"]
        manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))

        def query(*args, save=None):
            output = run([*command, *args], environment, client)
            if save:
                (client / save).write_text(output, encoding="utf-8")
            return json.loads(output)

        search = query("search", "--query", "KV cache", "--limit", "5")
        paper = query("paper", MID.split("#")[0])
        ensure(search["papers"] and any(m["id"] == MID for m in paper["methods"]), "Local catalog query failed")
        ensure(paper["review_status"] == "reviewed" and paper["evidence"], "Missing published paper evidence")
        common = query("r3", "--method", SEED)
        targeted = query("r3", "--method", SEED, "--to", END, save="r3.json")
        branches = []
        for r3 in (common, targeted):
            route = next((r for r in r3["routes"] if r["candidate_method_id"] == END), None)
            ensure(route is not None, "The reviewed route is missing from R3")
            lineage = [(s["from_method_id"], s["to_method_id"], s["kind"]) for s in route["steps"]]
            ensure(lineage == [(SEED, MID, "MODIFIES"), (MID, END, "BUILDS_ON")], "Unexpected method lineage")
            for step in route["steps"]:
                ensure(all(step.get(k) for k in ("kept","changed","reported_conditions","open_conditions"))
                       and step["review_provenance"]["decision"] == "verified", "Missing reviewed method conditions")
                for side, method in (("source", step["from_method_id"]), ("destination", step["to_method_id"])):
                    ids = step[side + "_evidence_ids"]
                    refs = [r3["evidence"][eid] for eid in ids]
                    ensure(refs and all(ref["paper_id"] == method.split("#")[0] and ref["verification"] == "verified"
                                        and ref["sha256"] and ref["version"] and ref["context"] for ref in refs),
                           "A method step is missing a reviewed witness on " + side)
                    ensure(step[side + "_locations"] == [r["source_url"] for r in refs], "Source locators disagree")
            branches.append(lineage)
        assessment = query("r4", "--question", QUESTION, "--r3", "r3.json", save="r4.json")
        screening = query("r5", "--question", QUESTION, "--r4", "r4.json", save="r5.json")
        card = query("r6", "--question", QUESTION, "--r4", "r4.json", "--r5", "r5.json", "--format", "json")
        markdown = run([*command, "r6", "--question", QUESTION, "--r4", "r4.json", "--r5", "r5.json"], environment, client)
        r3_steps = next(r["steps"] for r in targeted["routes"] if r["candidate_method_id"] == END)
        for step, assessed in zip(r3_steps, assessment["route_steps"], strict=True):
            ensure(all(assessed.get(k) == step[k] for k in ("kept", "changed", "direction", "review_provenance",
                       "reported_conditions", "open_conditions", "source_locations", "destination_locations")),
                   "R4 lost a reviewed operation or its evidence")
            ensure(all(value in markdown for value in [step["kept"], step["changed"], *step["reported_conditions"],
                       *step["open_conditions"], *step["source_locations"], *step["destination_locations"]]),
                   "The rendered card lost an operation, condition or original source link")
        scope = screening["search"]["scope"]
        ensure(scope["mode"] == "local_published_and_user_data" and scope["package_cutoff"] == manifest["cutoff"],
               "R5 did not identify its local coverage and cutoff")
        ensure(card["screening_sha256"] == screening["screening_sha256"]
               and screening["assessment_sha256"] == assessment["assessment_sha256"], "Broken R4–R6 receipt chain")

        graph = package / "pilot.rl"
        statement = ("MATCH (s)-[r:CITES]->(t) RETURN s.id AS citing_id,t.id AS cited_id, "
                     "properties(r) AS metadata;")
        envelope = json.loads(run([str(cli), "query", "-d", str(graph), "--read-only", "--mode", "envelope",
                                   "--no-agent-mode", "--no-safe", "--max-rows", "0"], environment, client, script=statement))
        citations = {(row["citing_id"], row["cited_id"]): row["metadata"] for row in envelope["rows"]}
        with sqlite3.connect((package / "progress.sqlite3").as_uri() + "?mode=ro&immutable=1", uri=True) as db:
            ledger = [json.loads(v) for (v,) in db.execute("SELECT data FROM citation")]
        ensure(len(citations) == len(ledger) == manifest["counts"]["openalex_citations"], "Citation count differs")
        for edge in ledger:
            meta = citations[edge["citing_id"], edge["cited_id"]]
            ensure(meta["source"] == "OpenAlex" and meta["retrieved_at"]
                   and all(meta[k] == edge[k] for k in meta), "Citation metadata or direction mismatch")
        return {"version": manifest["version"], "archive_sha256": file_hash(archive), "archive_bytes": archive.stat().st_size,
                "counts": manifest["counts"], "route": branches[0], "r5_cutoff": scope["package_cutoff"],
                "r6_verdict": card["verdict"], "screening_sha256": screening["screening_sha256"],
                "old_checkout_reads_or_network_attempts": 0, "verified_read_only_install": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--relate", default="relate")
    args = parser.parse_args()
    executable = shutil.which(args.relate)
    if not executable:
        parser.error("Relate CLI 1.1.0 is required")
    print(json.dumps(verify(args.archive.resolve(), Path(executable).resolve()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
