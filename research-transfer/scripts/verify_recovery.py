#!/usr/bin/env python3
"""Exercise submission, SQLite crash recovery and review invalidation in a temporary personal library."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from sources import digest, paper_key


SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
RUN = SCRIPTS / "run.py"
FIXTURES = ROOT / "data-packs/pilot"
PAPER = "arxiv:2509.12211"
SUBMIT = ("submit", "--stage", "remaining", "--paper", PAPER)


def execute(command, expected=0):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
    if result.returncode != expected:
        raise ValueError(f"Expected exit {expected}, got {result.returncode}: {result.stderr or result.stdout}")
    return result


def check(value, message):
    if not value:
        raise ValueError(message)


def job(workspace):
    with closing(sqlite3.connect((workspace / "progress.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM job WHERE paper_id=?", (PAPER,)).fetchone()
        check(row is not None, "Missing personal SQLite checkpoint")
        return dict(row)


def interrupt_review(cli, receipt):
    # Pause the real CLI immediately before COMMIT, after its UPDATE is visible on the writer connection.
    stop = next(i for i, line in enumerate(RUN.read_text().splitlines(), 1) if line.strip() == "self.db.commit()")
    probe = ('!print("pending_review", self.db.in_transaction, '
             'bool(self.db.execute("SELECT review_data FROM job").fetchone()[0]), flush=True)')
    debugger = [sys.executable, "-u", "-m", "pdb", "-c", f"break {RUN}:{stop}", "-c", "continue",
                "-c", probe, "-c", '!__import__("os").kill(__import__("os").getpid(), __import__("signal").SIGKILL)']
    result = execute([*debugger, *cli[1:], "review", "--file", receipt], -signal.SIGKILL)
    check("pending_review True True" in result.stdout, "The interruption missed the pending review transaction")
    return result.returncode


def verify(archive, cached_source):
    with TemporaryDirectory(prefix="crossroads-personal-recovery-") as trial:
        root = Path(trial).resolve()
        base, workspace = root / "base", root / "personal"
        cli = [sys.executable, RUN, "--pack", base, "--workspace", workspace]

        def query(*args):
            return json.loads(execute([*cli, *args]).stdout)

        execute([sys.executable, RUN, "install-pack", archive, "--destination", base])
        execute([sys.executable, SCRIPTS / "catalog_import.py", "--workspace", workspace,
                 "--catalog", base / "papers.jsonl", "--snapshot", FIXTURES / "openalex-extension.json"])
        query("pin-paper", PAPER, "--version", "v1", "--branch", "KV cache compression")
        original_record = FIXTURES / "extension-example/record.json"
        receipt = FIXTURES / "extension-example/review.jsonl"
        record = json.loads(original_record.read_text(encoding="utf-8"))
        if cached_source:
            cache = workspace / "sources" / paper_key(PAPER) / digest(record["document"]["url"].encode())[:20]
            cache.mkdir(parents=True)
            shutil.copyfile(cached_source, cache / "source.html")
        query("build", "--stage", "remaining", "--paper", PAPER)
        task, = query("next", "--stage", "remaining", "--paper", PAPER)
        output = Path(task["output"])
        checkpoint = job(workspace)
        missing = execute([*cli, *SUBMIT], 2)
        check(str(output) in missing.stderr and PAPER in missing.stderr and job(workspace) == checkpoint,
              "Missing-file submission did not identify the required file or changed the checkpoint")

        shutil.copyfile(original_record, output)
        submitted = query(*SUBMIT)[PAPER]
        initial = job(workspace)
        check(initial["record_token"] == json.loads(receipt.read_text())["review_token"] == submitted["review_token"],
              "The source or extraction differs from the reviewed TinyServe fixture")
        check(submitted["evidence_checks"] and all(item["matched"] for item in submitted["evidence_checks"]),
              "Original-source evidence failed")
        interrupted = interrupt_review(cli, receipt)
        check(job(workspace) == initial, "Restart did not roll back the interrupted review")
        query("resume", "--stage", "remaining", "--paper", PAPER)
        check(job(workspace) == initial and not query("next", "--stage", "remaining", "--paper", PAPER),
              "Resume changed the saved extraction or requeued it")
        query("review", "--file", receipt)
        approved = job(workspace)
        check(json.loads(approved["review_data"]) == json.loads(receipt.read_text()), "Review did not persist")
        query(*SUBMIT)
        check(job(workspace) == approved, "Identical resubmission changed the saved decision")

        # Add a clarification to the limitation without changing any evidence locator.
        record["unknowns"][0]["reason"] += " Per-request matched measurements would be needed."
        output.write_text(json.dumps(record), encoding="utf-8")
        changed = query(*SUBMIT)[PAPER]["review_token"]
        revised = job(workspace)
        check(changed != submitted["review_token"] and revised["record_token"] == changed and revised["review_data"] is None,
              "Edited submission did not invalidate the review")
        stale = execute([*cli, "review", "--file", receipt], 2)
        check("Review does not match the current record" in stale.stderr and job(workspace) == revised,
              "The previous decision could be applied to the edited record")
        return {
            "base_version": json.loads((base / "manifest.json").read_text())["version"],
            "paper_id": PAPER, "document_sha256": task["input_hash"],
            "missing_file": {"exit_code": missing.returncode, "stderr": missing.stderr.strip().replace(str(root), "$TRIAL"),
                             "checkpoint_unchanged": True},
            "evidence_locations_checked": len(submitted["evidence_checks"]),
            "interruption": {"command": "review", "exit_code": interrupted, "signal": "SIGKILL",
                             "point": "after SQLite UPDATE and before COMMIT", "rollback_verified": True,
                             "resume_preserved_submission": True, "duplicate_extraction_tasks": 0},
            "identical_resubmission": {"token": submitted["review_token"], "review_preserved": True},
            "changed_resubmission": {"token": changed, "review_cleared": True, "stale_review_exit_code": stale.returncode},
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT / "data-packs/releases/crossroads-inference-0.1.0.zip")
    parser.add_argument("--source-html", type=Path, help="Use a cached, original TinyServe v1 HTML for offline replay")
    args = parser.parse_args()
    print(json.dumps(verify(args.archive, args.source_html), indent=2))
