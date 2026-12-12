"""Exercise withdrawal through sealed revisions, release selection and packed readers."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory, gettempdir
import unittest
from unittest.mock import patch

from facts_fixture import (A, B, accept, attach_relation, dependency, evidence, finding, human_action, method,
                           minimal, prepare_source, submit, work_at)

from fact_ledger import read_authoring, read_revision
from fact_review import approve_facts, record_review
from fact_validation import v1_item
from graph import read_graph
from release_graph import select_release
from records import canonical, strict_loads
import test_fact_desktop
import test_fact_publish


class WithdrawalTests(unittest.TestCase):
    def setUp(self):
        self.desktop = test_fact_desktop.DesktopReceiptsTests()
        self.addCleanup(self.desktop.doCleanups)
        temporary = TemporaryDirectory(dir=Path(gettempdir()).resolve())
        with patch.object(test_fact_desktop, "TemporaryDirectory", return_value=temporary):
            self.desktop.setUp()
        self.work = self.desktop.work
        self.root = self.desktop.root
        self.publisher = test_fact_publish.PublishingTests()
        self.addCleanup(self.publisher.doCleanups)
        self.publisher.root = self.root
        self.publisher.workspace = self.desktop.workspace
        self.publisher.pack = self.root / "pack"
        self.publisher.relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        self.original = minimal(A, self.desktop.doc, expanded=True)
        self.parent = accept(self.work, self.desktop.submitted(self.original))

    def publish(self, version, **kwargs):
        self.assertIsNotNone(self.publisher.relate, "Offline integration requires the local Relate 1.1.0 binary")
        archive, _ = self.publisher.publish(version, **kwargs)
        return archive, self.publisher.library(archive)

    def withdraw(self, item=None, *, work=None):
        work = work or self.work
        with work.transaction():
            return work.withdraw({"paper_id": A, "entity_type": "item" if item else "revision", "entity_id": item or A,
                                  "fact_revision_id": self.parent, "reviewer": "Offline authority",
                                  "reason": "The original proof requires further work."})

    def patch_f2(self):
        proposed = deepcopy(self.original)
        next(item for item in proposed["items"] if item["id"] == "f2")["v1"]["costs"] = ["Scheduling overhead"]
        plan = self.desktop.plan("patch", revision=self.parent, model="gpt-6.1-terra", scope=["f2"])
        receipt = self.desktop.complete(plan, self.desktop.dispatch(plan), proposed)
        self.assertEqual(receipt["status"], "verified", receipt)
        result = self.work.submit_fact_draft(A, proposed, parent=self.parent, patch_items=["f2"],
                                             writer_attempt=plan["attempt_id"])
        self.assertIn("fact_revision_id", result, result)
        return result

    def approve_patch(self, result):
        child = result["fact_revision_id"]
        with self.work.transaction():
            for item in result["patch_changed_items"]:
                record_review(self.work.db, human_action(self.work, child, item, role="patch_reverify"))
            approve_facts(self.work.db, child)
        return child

    def assert_only_second_method(self, library):
        self.assertEqual([item["id"] for item in library.records[A]["methods"]], ["m2"])
        self.assertEqual([item["id"] for item in library.records[A]["findings"]], ["f2"])
        self.assertFalse(any(ref["anchor"] == "e-main" for ref in library.paper(A)["evidence"]))
        nodes, _ = read_graph(self.publisher.relate, library.directory / "pilot.rl")
        self.assertEqual({item for item in nodes["methods"] if item.startswith(A + "#")}, {A + "#m2"})
        self.assertEqual({item for item in nodes["findings"] if item.startswith(A + "#")}, {A + "#finding:f2"})

    def test_item_withdrawal_prevents_later_carry_and_preserves_safe_derived_records(self):
        historic_archive, historic = self.publish("parent")
        withdrawal_id = self.withdraw("f1")
        clean_archive, clean = self.publish("pruned-parent", pack=historic_archive)
        self.assert_only_second_method(clean)
        child = self.approve_patch(self.patch_f2())
        self.assertNotIn("f1", set(read_revision(self.work.db, child).reviews))
        right = minimal(B, prepare_source(self.work, B))
        attach_relation(right, "ties-first", A, child, "m1", "f1", "e-main")
        accept(self.work, submit(self.work, right))
        _, current = self.publish("pruned-child", pack=clean_archive)
        self.assert_only_second_method(current)
        self.assertEqual(current.records[B]["relationships"], [])
        self.assertEqual(current.manifest["counts"]["relations"], 0)
        self.assertEqual(current.projection_receipts[A]["reasons"]["f1"], "withdrawn")
        _, carried = self.publish("derived-from-pruned-parent", pack=clean_archive, workspace=self.root / "empty")
        self.assert_only_second_method(carried)
        self.assertEqual(carried.original_jobs[A], clean.original_jobs[A])
        self.assertEqual(carried.withdrawals[0]["withdrawal_id"], withdrawal_id)
        self.assertIn("f1", {item["id"] for item in historic.records[A]["findings"]})

    def test_existing_carried_child_and_old_pack_remain_blocked_after_item_withdrawal(self):
        ancestor_archive, ancestor = self.publish("ancestor")
        child = self.approve_patch(self.patch_f2())
        child_reviews = read_revision(self.work.db, child).reviews["f1"]
        carried = strict_loads(child_reviews["full_audit"]["receipt_data"])
        self.assertIn("carried_from", carried)
        right = minimal(B, prepare_source(self.work, B))
        attach_relation(right, "ties-first", A, child, "m1", "f1", "e-main")
        accept(self.work, submit(self.work, right))
        old_archive, old = self.publish("unpruned-child")
        self.assertEqual(old.manifest["counts"]["relations"], 1)
        self.assertEqual(old.projection_receipts[A]["items"]["f1"]["reviews"][0]["origin_revision_id"], self.parent)
        authority = work_at(ancestor_archive, self.root / "authority", ancestor)
        self.addCleanup(authority.db.close)
        self.withdraw("f1", work=authority)
        overlay = select_release(self.work.catalog, [(read_authoring(authority.root), authority.root),
                                                     (read_authoring(self.work.root), self.work.root)])
        self.assertEqual([item["id"] for item in overlay.approved[A][0]["findings"]], ["f2"])
        self.assertEqual(overlay.approved[B][0]["relationships"], [])
        _, derived = self.publish("derived-from-unpruned-child", pack=old_archive, workspace=authority.root)
        self.assertNotIn(A, derived.records)
        self.assertEqual(derived.projection_receipts[A]["catalog_only_reason"], "inherited_withdrawal_requires_authoring")
        self.assertNotIn(B, derived.records)
        self.assertEqual(derived.manifest["counts"]["relations"], 0)
        incomplete = deepcopy(old.baseline())
        del incomplete["projection_receipts"][A]["items"]["f1"]
        selection = select_release(self.work.catalog, [(read_authoring(authority.root), authority.root)],
                                   baseline=incomplete)
        self.assertNotIn(A, selection.approved)

        self.withdraw("f1")
        with self.work.transaction():
            recheck = record_review(self.work.db, human_action(self.work, child, "f1", context="fresh-f1-review"))
        self.assertEqual(recheck["status"], "late")
        _, current = self.publish("reviewed-with-tombstone")
        self.assert_only_second_method(current)
        self.assertIn("f1", {item["id"] for item in old.records[A]["findings"]})

        independent = deepcopy(self.original)
        independent["items"].extend([method("m3", "e-alt"), finding("f3", "e-alt"), evidence("e-alt")])
        independent["dependencies"].append(dependency("m3", "f3"))
        accept(self.work, submit(self.work, independent))
        _, replacement = self.publish("independent-new-fact")
        self.assertEqual({item["id"] for item in replacement.records[A]["findings"]}, {"f2", "f3"})

    def test_whole_revision_withdrawal_requires_fresh_independent_review_for_replacement(self):
        result = self.patch_f2()
        child = result["fact_revision_id"]
        self.assertTrue(read_revision(self.work.db, child).reviews["e-core"])
        self.withdraw()
        with self.assertRaisesRegex(ValueError, "No item has passed"):
            with self.work.transaction():
                approve_facts(self.work.db, child)
        self.approve_patch(result)
        _, partial = self.publish("stale-review-cutoff")
        self.assertNotIn(A, partial.records)
        with self.work.transaction():
            record_review(self.work.db, human_action(self.work, child, "e-core", context="fresh-evidence-review"))
        replacement_archive, replacement = self.publish("fresh-review-cutoff")
        self.assert_only_second_method(replacement)
        self.assertEqual(replacement.projection_receipts[A]["reasons"]["f1"], "requires_fresh_review_after_withdrawal")
        _, inherited = self.publish("derived-fresh-review", pack=replacement_archive, workspace=self.root / "empty")
        self.assert_only_second_method(inherited)

    def test_legacy_dependents_do_not_keep_withdrawn_relationships_in_sqlite(self):
        document = prepare_source(self.work, B)
        right = minimal(B, document)
        attach_relation(right, "ties-first", A, self.parent, "m1", "f1", "e-main")
        collections = {"method": "methods", "finding": "findings", "evidence": "evidence",
                       "unknown": "unknowns", "relation": "relationships"}
        legacy = {"schema_version": "0.1", "paper_id": B,
                  "document": {key: document[key] for key in ("url", "version")},
                  **{name: [] for name in collections.values()}}
        for item in right["items"]:
            legacy[collections[item["kind"]]].append(v1_item(item))
        approval = {"paper_id": B, "review_token": submit(self.work, legacy)["review_token"], "decision": "verified",
                    "reviewer": "Offline original reviewer", "note": "Checked the pinned paper and relation."}
        receipts = self.root / "v1-review.jsonl"
        receipts.write_text(canonical(approval) + "\n", encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.work.review(receipts)

        original_archive, original = self.publish("mixed-before-withdrawal")
        self.assertEqual(original.manifest["counts"]["relations"], 1)
        self.withdraw("f1")
        _, current = self.publish("mixed-after-withdrawal", pack=original_archive)
        self.assert_only_second_method(current)
        self.assertEqual(current.manifest["counts"]["relations"], 0)
        self.assertNotIn(B, current.records)
        self.assertEqual(current.projection_receipts[B]["catalog_only_reason"], "legacy_dependency_withdrawn")
        self.assertTrue(original.records[B]["relationships"])
