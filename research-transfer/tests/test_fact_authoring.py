"""Exercise the authoring interface with locally pinned source bytes."""

from argparse import Namespace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from run import Work


from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO

from fact_attempts import usage_report
from fact_ledger import read_authoring
from fact_review import approve_facts, inspection, record_review
from facts_fixture import (A, accept, human_action, make_pack, measurement, minimal, prepare_source, quantitative,
                           submit, work_at)
from records import strict_loads
from sources import write_json


class IsolatedAuthoringTests(unittest.TestCase):
    def test_bare_pack_writes_only_to_explicit_author_record_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pack, workspace, records = root / "pack", root / "author", root / "drafts"
            pack.mkdir()
            (pack / "papers.jsonl").write_text('{"paper_id":"arxiv:2601.01001"}\n')
            work = Work(Namespace(pack=pack, workspace=workspace, records_dir=records, relate=None))
            self.addCleanup(work.db.close)
            self.assertEqual(work.records_dir, records)
            self.assertTrue(records.is_dir())
            self.assertFalse((pack / "records").exists())


class FactAuthoringTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "author"
        self.pack = make_pack(self.root)
        self.work = work_at(self.pack, self.workspace)
        self.addCleanup(self.work.db.close)
        self.source = prepare_source(self.work, A)

    def test_s2_rejects_wrong_units(self):
        data = quantitative(A, self.source)
        row = next(item for item in data["items"] if item["id"] == "f10-result")
        row["measurements"][0]["units"] = "s"
        result = submit(self.work, data)
        self.assertIn("unit", result["issue"])
        usage = usage_report(self.work.db)
        self.assertEqual(usage["groups"]["failure_retry"]["attempts"], 1)

    def test_s2_rejects_setting_from_another_experiment(self):
        data = quantitative(A, self.source)
        row = next(item for item in data["items"] if item["id"] == "f10-result")
        row["measurements"] = [measurement("e-fast-b", 21, experiment_id="exp-b", setting_ids=["setup"])]
        self.assertIn("another experiment or arm", submit(self.work, data)["issue"])

    def test_s2_rejects_setting_from_another_control_arm(self):
        data = quantitative(A, self.source)
        row = next(item for item in data["items"] if item["id"] == "f10-result")
        row["measurements"] = [measurement("e-control", 16, arm="control", setting_ids=["setup"])]
        self.assertIn("another experiment or arm", submit(self.work, data)["issue"])

    def test_s2_preserves_settings_and_each_printed_comparison(self):
        result = submit(self.work, quantitative(A, self.source))
        revision = accept(self.work, result)
        approved = read_authoring(self.workspace).facts[A]
        self.assertEqual(approved.revision_id, revision)
        self.assertEqual(approved.items["setup"]["applies_to"][0]["arm"], "fast")
        self.assertTrue(any(dep["target_item_id"] == "setup" and dep["role"] == "binding"
                            for dep in approved.dependencies["f10-result"]))
        f11 = approved.validation["comparisons"]["f11"][0]
        f12 = approved.validation["comparisons"]["f12"][0]
        self.assertEqual([f11["status"], f12["status"]], ["disputed", "disputed"])
        self.assertEqual(f11["dispute_id"], "dispute-f11")
        self.assertEqual(f12["prose"]["against_arm"], "alt")
        self.assertEqual(f12["prose"]["evidence_id"], "e-prose-two")
        self.assertEqual(f11["prose"]["value"], 5)
        self.assertEqual([row["value"] for row in f11["table_arms"]], [12, 16])
        self.assertEqual([row["evidence_id"] for row in f11["table_arms"]], ["e-fast", "e-control"])
        self.assertEqual(f11["recomputed"], "-4")
        self.assertEqual(set(approved.validation["audit_sections"]), {"abstract", "body", "tables_figures", "footnotes"})

    def test_late_receipt_archives_old_revision_and_cannot_approve_current_head(self):
        data = minimal(A, self.source)
        older = submit(self.work, data)["fact_revision_id"]
        action = human_action(self.work, older, "m2")
        edited = deepcopy(data)
        edited["items"][0]["v1"]["conditions"] = ["commit first"]
        current = submit(self.work, edited)["fact_revision_id"]
        with self.work.transaction():
            receipt = record_review(self.work.db, action)
        self.assertEqual(receipt["status"], "late")
        self.assertEqual(inspection(self.work.db, current)["items"]["m2"]["reviews"], {})
        self.assertEqual(inspection(self.work.db, older)["items"]["m2"]["reviews"], {})
        self.assertIsNone(read_authoring(self.workspace).facts.get(A))
        with self.assertRaisesRegex(ValueError, "current S2 revision"):
            with self.work.transaction():
                approve_facts(self.work.db, older)
        with self.assertRaisesRegex(ValueError, "No item"):
            with self.work.transaction():
                approve_facts(self.work.db, current)

    def test_new_source_and_unreviewed_submission_preserve_legacy_selection(self):
        items = minimal(A, self.source)["items"]
        from fact_validation import v1_item
        record = {"schema_version": "0.1", "paper_id": A,
                  "document": {key: self.source[key] for key in ("version", "url")},
                  "methods": [v1_item(items[0])], "findings": [v1_item(items[1])], "unknowns": [],
                  "relationships": [], "evidence": [v1_item(items[3])]}
        submitted = submit(self.work, record)
        review = self.root / "review.jsonl"
        write_json(review, {"paper_id": A, "review_token": submitted["review_token"], "decision": "verified",
                            "reviewer": "Original reviewer", "note": "Checked the source."})
        review.write_text(review.read_text().replace("\n", "") + "\n")
        with redirect_stdout(StringIO()):
            self.work.review(review)
        original = read_authoring(self.workspace).jobs[A]
        self.work.catalog[A] = {**self.work.catalog[A], "version": "v2",
                                "version_url": self.work.catalog[A]["version_url"][:-1] + "2",
                                "pdf_url": self.work.catalog[A]["pdf_url"][:-1] + "2"}
        source = prepare_source(self.work, A)
        submit(self.work, minimal(A, source))
        self.assertEqual(read_authoring(self.workspace).jobs[A], original)
        self.assertEqual(strict_loads(original["source_data"])["version"], "v1")
        self.assertTrue((self.work.sources / strict_loads(original["source_data"])["raw"]).is_file())
