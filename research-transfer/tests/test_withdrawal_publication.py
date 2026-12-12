"""Exercise withdrawal through the package CLI and both of its workspaces."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from facts_fixture import A, SCRIPTS, accept, make_pack, minimal, prepare_source, submit, work_at

import library
from fact_ledger import read_withdrawals
from graph import read_graph
from library import Library, file_hash, open_release
from run import SCHEMA
from sources import write_json


class WithdrawalPublicationTests(unittest.TestCase):
    def test_public_token_withdrawal_applies_when_publishing_separate_author_work(self):
        relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        self.assertIsNotNone(relate, "Offline integration requires Relate 1.1.0")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pack, author, personal = make_pack(root), root / "author", root / "personal"

            def cli(input_pack, workspace, *commands):
                result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "run.py"), "--pack", str(input_pack),
                                         "--workspace", str(workspace), "--relate", relate, *commands],
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            work = work_at(pack, author)
            with closing(work.db):
                doc = prepare_source(work, A)
                revision = accept(work, submit(work, minimal(A, doc, expanded=True)))
            original, updated = root / "before.zip", root / "updated.zip"
            cli(pack, author, "publish-pack", "--version", "before", "--cutoff", "2026-12-05", "--output", str(original))
            original_hash = file_hash(original)
            with open_release(original) as (directory, manifest):
                base = Library(directory, manifest, None)
                published_token = base.receipts[A]["record_token"]
                self.assertNotEqual(published_token, revision)
                self.assertIn("f1", {f["id"] for f in base.records[A]["findings"]})

            request = {"paper_id": A, "entity_type": "item", "entity_id": "f1", "fact_revision_id": published_token,
                       "reviewer": "Fixture review lead", "reason": "This synthetic result was withdrawn"}
            action = root / "withdrawal.json"
            write_json(action, request)
            withdrawn = cli(original, personal, "fact-withdraw", "--file", str(action))
            write_json(action, {**request, "fact_revision_id": revision})
            self.assertEqual(cli(original, personal, "fact-withdraw", "--file", str(action)), withdrawn)
            rows = read_withdrawals(personal)
            self.assertEqual([(row["fact_revision_id"], row["entity_id"]) for row in rows], [(revision, "f1")])

            cli(original, personal, "publish-pack", "--version", "updated", "--cutoff", "2026-12-05",
                "--reviews-workspace", str(author), "--output", str(updated))
            with open_release(updated) as (directory, manifest):
                reader = Library(directory, manifest, None)
                self.assertEqual({item["id"] for item in reader.records[A]["methods"]}, {"m2"})
                self.assertEqual({item["id"] for item in reader.records[A]["findings"]}, {"f2"})
                self.assertEqual(len(reader.withdrawals), 1)
                nodes, _ = read_graph(relate, directory / "pilot.rl")
                self.assertNotIn(A + "#finding:f1", nodes["findings"])
                self.assertNotIn(A + "#m1", nodes["methods"])
            self.assertEqual(file_hash(original), original_hash)

    def test_publication_rejects_a_record_with_an_unaccounted_for_item(self):
        relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        self.assertIsNotNone(relate, "Offline integration requires Relate 1.1.0")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pack, author = make_pack(root), root / "author"
            work = work_at(pack, author)
            with closing(work.db):
                doc = prepare_source(work, A)
                accept(work, submit(work, minimal(A, doc, expanded=True)))

            write = library._write_projection_receipts

            def omit_review(db, snapshot, receipts):
                receipt = receipts[A]
                items = {key: item for key, item in receipt["items"].items() if key != "f1"}
                write(db, snapshot, {**receipts, A: {**receipt, "items": items}})

            output = root / "incomplete.zip"
            # A sealed record must account for each item before its proof can enforce withdrawals.
            with patch.object(library, "_write_projection_receipts", side_effect=omit_review):
                with self.assertRaisesRegex(ValueError, "Missing approved finding receipt"):
                    library.build_package(pack, author, author, "incomplete", "2026-12-05", output, relate, SCHEMA)
            self.assertFalse(output.exists())
