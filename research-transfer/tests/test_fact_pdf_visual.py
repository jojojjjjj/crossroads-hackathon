"""Check S2 image regions and the review and projection gates with synthetic inputs."""

from copy import deepcopy
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from facts_fixture import (A, PASSAGES, dependency, experiment, finding, human_action, make_pack,
                           method, minimal, setting, submit, unknown, work_at)

from fact_ledger import read_revision
from fact_projection import FactProjection
from fact_review import WithdrawalPolicy, approve_facts, record_review
from fact_validation import validate_facts
from sources import digest, write_json


def blank_png(width, height):
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = (b"\0" + b"\xff" * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


class PDFVisualFactTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.work = work_at(make_pack(root), root / "author")
        self.addCleanup(self.work.db.close)
        self.paper = self.work.catalog[A]
        raw, index, self.image_path = (self.work.sources / file for file in ("source.pdf", "index.json", "page-2.png"))
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b"%PDF-1.7\n% locked synthetic S2 source\n")
        write_json(index, {"format": "pdf", "pages": ["\n".join(PASSAGES.values()), ""], "visual_pages": [2]})
        # Blank pixels distinguish a locked image from a verified transcription.
        self.image_path.write_bytes(blank_png(100, 120))
        self.image_sha256 = digest(self.image_path.read_bytes())
        self.doc = self.work.save_source(A, {
            "url": self.paper["pdf_url"], "version": self.paper["version"], "format": "pdf",
            "raw": raw.name, "sha256": digest(raw.read_bytes()),
            "index": index.name, "index_sha256": digest(index.read_bytes()), "visual_pages": [2],
            "page_images": {"2": {"path": self.image_path.name, "sha256": self.image_sha256,
                                  "width": 100, "height": 120}},
        }, [])

    def make_draft(self):
        data = minimal(A, self.doc)
        for item in data["items"]:
            if item["kind"] == "evidence":
                del item["v1"]["anchor"]
                item["v1"].update(page=1, locator="PDF page 1")

        result = finding("f-visual", "e-fast")
        result["v1"].update(kind="measurement", metrics=[{"name": "Latency", "unit": "ms", "value": 12}])
        result["measurements"] = [{
            "experiment_id": "exp-a", "arm": "fast", "metric": "Latency", "units": "ms", "stat_scope": "p50",
            "denominator": "requests", "evidence_id": "e-fast", "span": "12", "value": 12, "printed_value": "12",
            "setting_ids": ["setup"], "unit_evidence": {"evidence_id": "e-unit", "span": "Latency (ms)"},
            "table_context": {"row_evidence": {"evidence_id": "e-row", "span": "Fast"},
                              "column_evidence": {"evidence_id": "e-column", "span": "p50 Latency requests"},
                              "table_evidence": [{"evidence_id": "e-caption", "span": "Trial A"}]},
        }]
        qualifier = unknown("u-visual-bound", "e-limit", "f-visual")
        qualifier.update(required_for_scope=True, evidence_ids=["e-qualifier"])
        regions = [
            ("e-caption", [0, 0, 100, 10], "Trial A"),
            ("e-row", [0, 20, 20, 30], "Fast"),
            ("e-column", [20, 10, 40, 20], "p50 Latency requests"),
            ("e-unit", [20, 20, 40, 30], "Latency (ms)"),
            ("e-fast", [20, 30, 40, 40], "12"),
            ("e-scope", [0, 40, 100, 50], PASSAGES["e-scope"]),
            ("e-setup", [0, 50, 100, 60], PASSAGES["e-setup"]),
            ("e-qualifier", [0, 110, 100, 120], "Data for independently seeded workers only."),
        ]
        data["items"].extend([result, qualifier, experiment("exp-a"), setting(), method("m-bound", "e-core")])
        data["items"].extend({
            "id": item_id, "kind": "evidence", "source_kind": "table", "source_group": "table-1",
            "support": "substantive", "pdf_visual": {"page": 2, "image_sha256": self.image_sha256,
                                                       "bbox": bbox, "transcription": transcription},
        } for item_id, bbox, transcription in regions)
        data["dependencies"].extend([dependency("m-bound", "f-visual"),
                                     dependency("m2", "f-visual", role="optional")])
        return data

    def validate(self, draft):
        return validate_facts(draft, self.paper, self.doc, self.work.sources)

    def test_slot_binds_separate_regions_and_transitive_qualifiers(self):
        draft = self.make_draft()
        validated = self.validate(draft)
        evidence = validated["evidence_checks"]
        self.assertTrue(evidence["e-core"]["matched"])
        self.assertFalse(evidence["e-fast"]["matched"])
        self.assertEqual(evidence["e-fast"]["verification"], "visual_review_required")
        self.assertEqual(evidence["e-fast"]["page"], 2)
        self.assertEqual(evidence["e-fast"]["image_sha256"], self.image_sha256)
        waiting = validated["visual_evidence_by_item"]
        ids = ["e-caption", "e-column", "e-fast", "e-qualifier", "e-row", "e-scope", "e-setup", "e-unit"]
        self.assertEqual(waiting["f-visual"], ids)
        self.assertEqual(waiting["m-bound"], ids)
        self.assertNotIn("m2", waiting)
        slot_id = "f-visual:measurement:0"
        slot = validated["slots"][slot_id]
        self.assertEqual(sorted(slot["premise"]["pdf_visual_regions"]), ids)
        self.assertEqual(slot["premise"]["pdf_visual_regions"]["e-unit"]["bbox"], [20, 20, 40, 30])
        self.assertEqual(slot["premise"]["pdf_visual_regions"]["e-qualifier"]["bbox"], [0, 110, 100, 120])

        qualifier = next(item for item in draft["items"] if item["id"] == "e-qualifier")
        qualifier["pdf_visual"]["bbox"] = [10, 110, 100, 120]
        changed = self.validate(draft)["slots"][slot_id]
        self.assertNotEqual(slot["premise_sha256"], changed["premise_sha256"])

    def test_rejects_wrong_page_wrong_image_and_invalid_pixel_bounds(self):
        draft = self.make_draft()
        for change, expected in (
            ({"page": 3}, "missing physical PDF page"),
            ({"page": 1}, "No locked image for PDF physical page 1"),
            ({"image_sha256": "a" * 64}, "image fingerprint mismatch"),
            ({"bbox": [90, 0, 101, 10]}, "region is outside the locked PDF page image"),
            ({"bbox": [90, 0, 80, 10]}, "region is outside the locked PDF page image"),
            ({"bbox": [10.0, 0, 80, 10]}, "region is outside the locked PDF page image"),
        ):
            with self.subTest(change=change):
                changed = deepcopy(draft)
                next(item for item in changed["items"] if item["id"] == "e-fast")["pdf_visual"].update(change)
                with self.assertRaisesRegex(ValueError, expected):
                    self.validate(changed)
        self.image_path.write_bytes(blank_png(99, 120))
        with self.assertRaisesRegex(ValueError, "Image SHA-256 differs"):
            self.validate(draft)

    def test_visual_evidence_cannot_supply_a_text_needle_or_undeclared_value(self):
        draft = self.make_draft()
        value = next(item for item in draft["items"] if item["id"] == "e-fast")
        value["v1_projection_needle"] = "Candidate transcription"
        with self.assertRaisesRegex(ValueError, "Invalid 0.2 draft"):
            self.validate(draft)
        del value["v1_projection_needle"]

        unit = next(item for item in draft["items"] if item["id"] == "e-unit")
        unit["source_group"] = "another-table"
        with self.assertRaisesRegex(ValueError, "in the same table or figure"):
            self.validate(draft)
        unit["source_group"] = value["source_group"]

        value["pdf_visual"]["transcription"] = "Between marked ticks"
        finding_item = next(item for item in draft["items"] if item["id"] == "f-visual")
        finding_item["measurements"][0]["span"] = "Between marked ticks"
        with self.assertRaisesRegex(ValueError, "Printed value and unit do not match"):
            self.validate(draft)

    def test_review_and_v1_projection_keep_visual_dependencies_pending(self):
        submitted = submit(self.work, self.make_draft())
        self.assertNotIn("issue", submitted)
        revision_id = submitted["fact_revision_id"]
        with self.work.transaction():
            for item_id in ("e-fast", "f-visual", "m-bound"):
                with self.assertRaisesRegex(ValueError, "locked PDF page image"):
                    record_review(self.work.db, human_action(self.work, revision_id, item_id))
            for item_id, decision in (("e-fast", "disputed"), ("f-visual", "insufficient")):
                review = record_review(self.work.db, human_action(self.work, revision_id, item_id, decision=decision))
                self.assertEqual(review["status"], "applied")
            with self.assertRaisesRegex(ValueError, "No item has passed"):
                approve_facts(self.work.db, revision_id)
            for item_id in ("e-core", "f2", "m2"):
                record_review(self.work.db, human_action(self.work, revision_id, item_id))
            approve_facts(self.work.db, revision_id)

        revision = read_revision(self.work.db, revision_id)
        projection = FactProjection({A: (revision, self.work.sources)}, self.work.catalog, {}, WithdrawalPolicy(())).compile()
        record, doc = projection.approved[A]
        self.assertEqual([item["id"] for item in record["methods"]], ["m2"])
        self.assertEqual([item["id"] for item in record["findings"]], ["f2"])
        self.assertEqual([item["id"] for item in record["evidence"]], ["e-core"])
        self.assertNotIn("page_images", doc)
        self.assertEqual(projection.receipts[A]["reasons"]["m-bound"], "visual_review_required")
