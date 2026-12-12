"""Exercise authoring-only check receipts with synthetic locked originals."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from facts_fixture import A, B, PASSAGES, dependency, make_pack, minimal, prepare_source, quantitative, submit, work_at
from test_fact_pdf_visual import blank_png

from fact_double_check import double_check_states, record_double_check
from fact_ledger import read_revision, record_withdrawal
from fact_review import approve_facts, inspection
from library import pin_paper
from records import canonical
from sources import digest, write_json


class DoubleCheckTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.work = work_at(make_pack(root), root / "author")
        self.addCleanup(self.work.db.close)
        self.document = prepare_source(self.work, A)

    def submit(self, data=None):
        result = submit(self.work, data if data is not None else minimal(A, self.document))
        self.assertIn("fact_revision_id", result, result)
        return result["fact_revision_id"]

    def action(self, revision_id, item_id="f2", *, context="independent-check", decision="supported"):
        report = inspection(self.work.db, revision_id)
        item = report["items"][item_id]
        return {"revision_id": revision_id, "item_id": item_id, "draft_sha256": report["draft_sha256"],
                "dependency_digest": item["dependency_digest"], "evidence_digest": item["evidence_digest"],
                "reviewer": "Source reviewer", "context_id": context, "decision": decision,
                "note": "Compared the conclusion and conditions against the locked original."}

    def record(self, action, *, known_withdrawals=()):
        with self.work.transaction():
            return record_double_check(self.work.db, action, sources_dir=self.work.sources,
                                       known_withdrawals=known_withdrawals)

    def states(self, revision_id):
        return double_check_states(self.work.db, read_revision(self.work.db, revision_id))

    def withdraw(self, paper, revision, *, item=None):
        with self.work.transaction():
            record_withdrawal(self.work.db, paper_id=paper, entity_type="item" if item else "revision",
                              entity_id=item or paper, fact_revision_id=revision, reviewer="Synthetic operator",
                              reason="Original evidence needs a correction.")

    def test_seals_exact_replays_and_keeps_conflicting_checks_pending(self):
        revision = self.submit()
        action = self.action(revision)
        self.assertEqual(self.states(revision), {})
        first = self.record(action)
        self.assertEqual(self.record(action), first)
        result = self.states(revision)["f2"]
        self.assertEqual(result["status"], "double_checked")
        self.assertEqual(len(result["receipts"]), 1)
        self.assertEqual(result["receipts"][0]["double_check_token"], first["double_check_token"])
        self.assertEqual(result["receipts"][0]["reviewer"], action["reviewer"])
        with self.assertRaisesRegex(ValueError, "Context already recorded"):
            self.record({**action, "decision": "disputed"})
        self.record(self.action(revision, context="independent-dispute", decision="disputed"))
        self.record(self.action(revision, context="later-support"))
        result = self.states(revision)["f2"]
        self.assertEqual(result["status"], "pending_review")
        self.assertEqual({receipt["decision"] for receipt in result["receipts"]}, {"supported", "disputed"})
        self.assertEqual(inspection(self.work.db, revision)["items"]["f2"]["reviews"], {})
        with self.work.transaction(), self.assertRaisesRegex(ValueError, "No item has passed"):
            approve_facts(self.work.db, revision)

    def test_refuses_wrong_binding_same_writer_and_old_head(self):
        first = self.submit()
        action = self.action(first)
        for field in ("draft_sha256", "dependency_digest", "evidence_digest"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "does not match"):
                self.record({**action, field: "0" * 64})
        revision = read_revision(self.work.db, first)
        validation = {**revision.validation, "draft_writer": {"context_id": "writer", "model_family": "fixture"}}
        with self.work.transaction():
            self.work.db.execute("UPDATE fact_revisions SET validation_data=? WHERE fact_revision_id=?",
                                 (canonical(validation), first))
        with self.assertRaisesRegex(ValueError, "separate reviewer context"):
            self.record({**action, "context_id": "writer"})
        self.record(action)
        replacement = minimal(A, self.document)
        replacement["items"][0]["v1"]["name"] = "Revised method name"
        second = self.submit(replacement)
        self.assertNotEqual(first, second)
        self.assertEqual(self.states(first), {})
        self.assertEqual(self.states(second), {})
        with self.assertRaisesRegex(ValueError, "current validated fact revision"):
            self.record(action)
        second_action = self.action(second)
        pin_paper(self.work.catalog, self.work.root, A, "v2", None, None, "Scheduling")
        with self.assertRaisesRegex(ValueError, "current pinned original"):
            self.record(second_action)

    def test_tombstoned_dependency_invalidates_the_check_but_other_results_remain(self):
        revision = self.submit()
        dependent = self.action(revision)
        independent = self.action(revision, "e-unused")
        self.record(dependent)
        self.record(independent)
        self.withdraw(A, revision, item="e-core")
        self.assertEqual(set(self.states(revision)), {"e-unused"})
        with self.assertRaisesRegex(ValueError, "withdrawn facts"):
            self.record(dependent)
        with self.assertRaisesRegex(ValueError, "withdrawn facts"):
            self.record({**dependent, "context_id": "post-withdrawal"})

    def test_failed_submission_blocks_double_checks_until_the_head_validates(self):
        revision = self.submit()
        action = self.action(revision)
        self.record(action)
        invalid = minimal(A, self.document)
        invalid["items"][3]["original_excerpt"] = "Text absent from the locked original."
        result = submit(self.work, invalid)
        self.assertIn("issue", result)
        self.assertEqual(self.states(revision), {})
        with self.assertRaisesRegex(ValueError, "current validated fact revision"):
            self.record(action)

    def test_optional_unrelated_evidence_does_not_block_an_item_check(self):
        data = minimal(A, self.document)
        data["dependencies"].append(dependency("f2", "e-external", role="optional", paper=B, revision="0" * 64))
        revision = self.submit(data)
        self.record(self.action(revision))
        self.assertEqual(self.states(revision)["f2"]["status"], "double_checked")

    def test_whole_withdrawal_requires_a_fresh_check_on_the_replacement(self):
        old = self.submit()
        replacement = minimal(A, self.document)
        replacement["items"][0]["v1"]["name"] = "Revised method name"
        current = self.submit(replacement)
        action = self.action(current)
        self.record(action)
        self.withdraw(A, old)
        self.assertEqual(self.states(current), {})
        with self.assertRaisesRegex(ValueError, "predates a withdrawal"):
            self.record(action)
        self.record({**action, "context_id": "fresh-after-withdrawal"})
        self.assertEqual(len(self.states(current)["f2"]["receipts"]), 1)

    def test_missing_external_support_and_source_comparisons_can_be_flagged(self):
        data = quantitative(A, self.document)
        data["dependencies"].append(dependency("f2", "m2", role="scope", paper=B, revision="0" * 64))
        revision = self.submit(data)
        with self.assertRaisesRegex(ValueError, "required fact or its locked original is unavailable"):
            self.record(self.action(revision))
        with self.assertRaisesRegex(ValueError, "disputed original comparison"):
            self.record(self.action(revision, "f11"))
        self.record(self.action(revision, decision="insufficient"))
        self.record(self.action(revision, "f11", decision="disputed"))
        self.assertEqual(self.states(revision)["f2"]["status"], "pending_review")
        self.assertEqual(self.states(revision)["f11"]["status"], "pending_review")

    def test_known_external_original_is_checked_and_its_withdrawal_is_applied(self):
        source = prepare_source(self.work, B)
        target = self.submit(minimal(B, source))
        data = minimal(A, self.document)
        data["dependencies"].append(dependency("f2", "m2", role="scope", paper=B, revision=target))
        revision = self.submit(data)
        action = self.action(revision)
        self.record(action)
        self.assertEqual(self.states(revision)["f2"]["status"], "double_checked")
        withdrawal = {"paper_id": B, "entity_type": "item", "entity_id": "e-core", "fact_revision_id": target,
                      "committed_at": "2026-12-10T00:00:00+00:00"}
        with self.assertRaisesRegex(ValueError, "withdrawn facts"):
            self.record(action, known_withdrawals=(withdrawal,))
        self.withdraw(B, target, item="e-core")
        self.assertEqual(self.states(revision), {})

    def test_verifies_locked_physical_page_image_and_original_bytes_on_write(self):
        root = self.work.sources
        raw, index, image = (root / name for name in ("fixture.pdf", "fixture-index.json", "fixture-page-2.png"))
        raw.write_bytes(b"%PDF-1.7\n% synthetic S2 draft\n")
        write_json(index, {"format": "pdf", "pages": ["\n".join(PASSAGES.values()), ""]})
        pixels = blank_png(100, 120)
        image.write_bytes(pixels)
        document = self.work.save_source(A, {
            "url": self.work.catalog[A]["pdf_url"], "version": self.work.catalog[A]["version"], "format": "pdf",
            "raw": raw.name, "sha256": digest(raw.read_bytes()), "index": index.name,
            "index_sha256": digest(index.read_bytes()), "visual_pages": [2],
            "page_images": {"2": {"path": image.name, "sha256": digest(pixels), "width": 100, "height": 120}},
        }, [])
        data = minimal(A, document)
        for item in data["items"]:
            if item["kind"] != "evidence":
                continue
            if item["id"] != "e-core":
                item["v1"].pop("anchor")
                item["v1"].update(page=1, locator="PDF page 1")
                continue
            for field in ("v1", "matcher_version", "original_excerpt", "v1_projection_needle"):
                del item[field]
            item["pdf_visual"] = {"page": 2, "image_sha256": digest(pixels), "bbox": [0, 0, 100, 120],
                                  "transcription": PASSAGES["e-core"]}
        revision = self.submit(data)
        action = self.action(revision)
        image.write_bytes(blank_png(100, 121))
        with self.assertRaisesRegex(ValueError, "SHA-256 differs"):
            self.record(action)
        image.write_bytes(pixels)
        self.record(action)
        self.assertEqual(self.states(revision)["f2"]["status"], "double_checked")
        (root / document["raw"]).write_bytes(b"replaced original")
        with self.assertRaisesRegex(ValueError, "Pinned source fingerprint mismatch"):
            self.record(action)
