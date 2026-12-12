"""Check the current paper-level draft reader against synthetic ledgers and originals."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from facts_fixture import (A, B, PASSAGES, accept, attach_relation, human_action, make_pack, minimal, prepare_source,
                           submit, work_at)
import test_fact_pdf_visual

from fact_double_check import record_double_check
from fact_drafts import DraftReader
from fact_ledger import record_withdrawal
from fact_review import approve_facts, inspection, record_review
from library import pin_paper
from records import fingerprint


def items(draft):
    return {item["id"]: item for item in draft["items"]}


def check_action(work, revision, item_id, *, decision="supported", context="independent"):
    inspected = inspection(work.db, revision)
    scope = inspected["items"][item_id]
    return {"revision_id": revision, "item_id": item_id, "draft_sha256": inspected["draft_sha256"],
            **{key: scope[key] for key in ("dependency_digest", "evidence_digest")}, "decision": decision,
            "reviewer": "Source reviewer", "context_id": context, "note": "Compared with the exact original."}


class DraftReaderTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pack = make_pack(self.root)
        self.work = self.workspace("author")
        self.doc = prepare_source(self.work, A)

    def workspace(self, name):
        work = work_at(self.pack, self.root / name)
        self.addCleanup(work.db.close)
        return work

    def revised(self, document, name="A newer draft method"):
        data = minimal(A, document)
        next(item for item in data["items"] if item["id"] == "m2")["v1"]["name"] = name
        return data

    def test_text_draft_uses_current_valid_head_and_reads_strict_source_on_demand(self):
        reader = DraftReader([self.work.root], catalog_sha256=fingerprint(self.work.catalog))
        self.assertIsNone(reader.paper(A))
        first = submit(self.work, minimal(A, self.doc))["fact_revision_id"]
        with patch("fact_drafts._verified_index", side_effect=AssertionError("summary read a source")):
            summary = reader.summary()
        self.assertEqual(summary.withdrawals, ())
        self.assertIn(PASSAGES["e-core"], summary.papers[A]["search_text"])
        initial = reader.paper(A)
        self.assertEqual(initial["draft_tag"], summary.papers[A]["draft_tag"])
        self.assertEqual(initial["fact_revision_id"], first)
        self.assertEqual(items(initial)["f2"]["review_status"], "model_extracted")
        evidence = items(initial)["e-core"]["evidence"]
        self.assertEqual(evidence["excerpt"], PASSAGES["e-core"])
        self.assertTrue(evidence["source_url"].endswith("#e-core"))
        with self.work.transaction():
            record_double_check(self.work.db, check_action(self.work, first, "f2"), sources_dir=self.work.sources)
        checked = reader.paper(A)
        self.assertEqual(items(checked)["f2"]["review_status"], "double_checked")
        self.assertNotEqual(checked["draft_tag"], initial["draft_tag"])
        with self.work.transaction():
            record_double_check(self.work.db, check_action(self.work, first, "m2"), sources_dir=self.work.sources)
            problem = check_action(self.work, first, "f2", decision="disputed", context="independent-dispute")
            record_double_check(self.work.db, problem, sources_dir=self.work.sources)
        disputed = items(reader.paper(A))
        self.assertEqual(disputed["f2"]["review_status"], "pending_review")
        self.assertEqual(disputed["m2"]["review_reason"], "required_support_disputed")

        revised = self.revised(self.doc)
        second = submit(self.work, revised)["fact_revision_id"]
        self.assertEqual(reader.paper(A)["fact_revision_id"], second)
        self.assertEqual(items(reader.paper(A))["f2"]["review_status"], "model_extracted")
        bad = submit(self.work, {**revised, "items": []})
        self.assertIn("issue", bad)
        self.assertEqual(reader.paper_snapshot(A), (None, ()))
        self.assertNotIn(A, reader.summary().papers)
        self.assertEqual(submit(self.work, revised)["fact_revision_id"], second)

        raw = self.work.sources / self.doc["raw"]
        original = raw.read_bytes()
        raw.write_bytes(b"changed original")
        self.assertIsNone(reader.paper(A))
        raw.write_bytes(original)
        self.assertEqual(reader.paper(A)["fact_revision_id"], second)
        pin_paper(self.work.catalog, self.work.root, A, "v2", None, None, "Scheduling")
        self.assertIsNone(reader.paper(A))

    def test_cross_workspace_required_edges_recheck_current_versions_and_withdrawals(self):
        parent = accept(self.work, submit(self.work, minimal(A, self.doc)))
        doc_b = prepare_source(self.work, B)
        right = minimal(B, doc_b)
        attach_relation(right, "exact-relation", A, parent, "m2", "f2", "e-core")
        submit(self.work, right)
        later = self.workspace("later")
        reader = DraftReader((self.work.root, later.root))
        self.assertIn("exact-relation", items(reader.paper(B)))
        self.assertEqual(reader.paper(A)["fact_revision_id"], parent)

        doc_a = prepare_source(later, A)
        self.assertIsNone(reader.paper(A))
        self.assertNotIn("exact-relation", items(reader.paper(B)))
        replacement = submit(later, self.revised(doc_a))["fact_revision_id"]
        self.assertEqual(reader.paper(A)["fact_revision_id"], replacement)
        self.assertNotIn("exact-relation", items(reader.paper(B)))
        right = minimal(B, doc_b)
        attach_relation(right, "exact-relation", A, replacement, "m2", "f2", "e-core")
        submit(self.work, right)
        before = reader.paper(B)
        self.assertIn("exact-relation", items(before))

        with self.work.transaction():
            withdrawal = record_withdrawal(self.work.db, paper_id=A, entity_type="item", entity_id="f2",
                                           fact_revision_id=parent, reviewer="Owner", reason="Refuted by an audit")
        left = items(reader.paper(A))
        self.assertNotIn("f2", left)
        self.assertNotIn("m2", left)
        after, epoch = reader.paper_snapshot(B)
        self.assertEqual([row["withdrawal_id"] for row in epoch], [withdrawal])
        self.assertNotIn("exact-relation", items(after))
        self.assertIn("f2", items(after))
        self.assertNotEqual(after["draft_tag"], before["draft_tag"])
        summary = reader.summary()
        self.assertNotIn("Separates the run signal", summary.papers[B]["search_text"])
        self.assertEqual(after["draft_tag"], summary.papers[B]["draft_tag"])

    def test_revision_withdrawal_requires_fresh_formal_evidence_before_redelivery(self):
        first = accept(self.work, submit(self.work, minimal(A, self.doc)))
        next_revision = submit(self.work, self.revised(self.doc))["fact_revision_id"]
        with self.work.transaction():
            record_review(self.work.db, human_action(self.work, next_revision, "e-core"))
            record_withdrawal(self.work.db, paper_id=A, entity_type="revision", entity_id=A,
                              fact_revision_id=first, reviewer="Owner", reason="Review withdrawn")
        reader = DraftReader([self.work.root])
        self.assertIsNone(reader.paper(A))
        self.assertNotIn(A, reader.summary().papers)
        with self.work.transaction():
            record_double_check(self.work.db, check_action(self.work, next_revision, "e-core"),
                                sources_dir=self.work.sources)
        self.assertIsNone(reader.paper(A))
        with self.work.transaction():
            record_review(self.work.db, human_action(self.work, next_revision, "e-core", context="fresh-core"))
        self.assertEqual(set(items(reader.paper(A))), {"e-core"})

    def test_empty_workspace_and_catalog_binding(self):
        missing = self.root / "missing"
        reader = DraftReader([missing], catalog_sha256="a" * 64)
        self.assertEqual(reader.paper_snapshot(A), (None, ()))
        self.assertEqual(reader.summary().papers, {})
        self.assertFalse(missing.exists())
        with self.assertRaisesRegex(ValueError, "different offline catalog"):
            DraftReader([self.work.root], catalog_sha256="a" * 64).summary()

    def test_visual_page_and_exact_double_check_do_not_grant_formal_approval(self):
        visual = test_fact_pdf_visual.PDFVisualFactTests()
        visual.setUp()
        self.addCleanup(visual.doCleanups)
        work = visual.work
        revision = submit(work, visual.make_draft())["fact_revision_id"]
        reader = DraftReader([work.root])
        before = reader.paper(A)
        visual_finding = items(before)["f-visual"]
        self.assertEqual(visual_finding["review_status"], "pending_review")
        self.assertEqual(visual_finding["measurements"][0]["units"], "ms")
        locator = items(before)["e-fast"]["evidence"]
        self.assertEqual(locator["page"], 2)
        self.assertEqual(locator["bbox"], [20, 30, 40, 40])
        self.assertTrue(locator["source_url"].endswith("#page=2"))
        self.assertTrue(reader.page_image(A, revision, "e-fast").startswith(b"\x89PNG"))
        self.assertIsNone(reader.page_image(A, "0" * 64, "e-fast"))

        with work.transaction():
            record_double_check(work.db, check_action(work, revision, "f-visual"), sources_dir=work.sources)
        checked = items(reader.paper(A))["f-visual"]
        self.assertEqual(checked["review_status"], "double_checked")
        self.assertEqual(checked["review_scope"], "item")
        with work.transaction(), self.assertRaisesRegex(ValueError, "No item has passed"):
            approve_facts(work.db, revision)

        locked_image = work.sources / visual.doc["page_images"]["2"]["path"]
        locked_image.write_bytes(b"tampered image")
        self.assertIsNone(reader.page_image(A, revision, "e-fast"))
        after = items(reader.paper(A))
        self.assertNotIn("e-fast", after)
        self.assertNotIn("f-visual", after)
        self.assertIn("f2", after)


if __name__ == "__main__":
    unittest.main()
