"""Exercise image-only archived PDFs through D3's offline CLI."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import unpack
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from facts_fixture import SCRIPTS, draft, evidence
from install_pdf_tools import check_pdf_tools


PAPER = "archive:SCAN-0001"
SELECTION = ("--stage", "remaining", "--paper", PAPER)
SOURCE_URL = "https://archive-source.test/temperature-scan.pdf"
EVIDENCE_ID = "e-temperature"


def temperature_scan():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject

    # Each physical page contains only a bitmap, spelling out 18 C and 21 C.
    panels = (
        ("  #   ###      ###", " ##   # #      #  ", "  #   # #      #  ", "  #   ###      #  ",
         "  #   # #      #  ", "  #   # #      #  ", " ###  ###      ###"),
        (" ###   #       ###", "   #  ##       #  ", "   #   #       #  ", " ###   #       #  ",
         " #     #       #  ", " #     #       #  ", " ###  ###      ###"),
    )
    writer = PdfWriter()
    for panel in panels:
        pixels = bytearray()
        for row in panel:
            bits = row.ljust(24).replace("#", "0").replace(" ", "1")
            pixels.extend(int(bits, 2).to_bytes(3, "big"))
        stream = DecodedStreamObject()
        stream.set_data(
            b"q\n108 0 0 42 36 39 cm\nBI /W 24 /H 7 /BPC 1 /CS /DeviceGray /F /ASCIIHexDecode ID\n"
            + pixels.hex().encode() + b">\nEI\nQ\n"
        )
        writer.add_blank_page(width=180, height=120).replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class OfflinePDFVisualFallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, issues = check_pdf_tools()
        if issues:
            raise unittest.SkipTest("D3 PDF tools unavailable: " + " ".join(issues))

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.workspace = self.root / "authoring"
        self.source = self.root / "archive" / "temperature-scan.pdf"
        self.source.parent.mkdir()
        self.manifest = self.source.parent / "offline-manifest.jsonl"
        self.source_bytes = temperature_scan()
        self.source.write_bytes(self.source_bytes)
        self.source_hash = sha256(self.source_bytes).hexdigest()
        entry = {
            "id": "SCAN-0001", "title": "Synthetic weather station scan", "authors": ["A. Example"],
            "year": 2026, "venue": "Synthetic Station Notes", "domain": "Meteorology",
            "offline_file": self.source.name, "offline_status": "已核验",
            "offline_source": {
                "id": "SCAN-0001", "path": self.source.name, "format": "pdf", "sha256": self.source_hash,
                "bytes": len(self.source_bytes), "pages": 2, "source_locator": SOURCE_URL,
            },
        }
        self.manifest.write_text(json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")

    def cli(self, *arguments, exit_code=0, json_result=True):
        command = [sys.executable, "-B", str(SCRIPTS / "run.py"), "--offline-manifest", str(self.manifest),
                   "--workspace", str(self.workspace), *arguments]
        result = subprocess.run(command, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
        return json.loads(result.stdout) if json_result else result.stderr or result.stdout

    def prepared_task(self):
        self.cli("build", *SELECTION)
        tasks = self.cli("next", *SELECTION)
        self.assertEqual(len(tasks), 1)
        return tasks[0]

    def visual_evidence(self, task, **patch):
        image = task["page_images"]["1"]
        width, height = image["width"], image["height"]
        return {"id": EVIDENCE_ID, "kind": "evidence", "source_kind": "figure", "support": "substantive",
                "pdf_visual": {"page": 1, "image_sha256": image["sha256"],
                               "bbox": [width // 8, height // 8, 7 * width // 8, 7 * height // 8],
                               "transcription": "18 C", **patch}}

    def submit(self, task, item, *, exit_code=0):
        result = draft(PAPER, task["document"], [item], [])
        Path(task["output"]).write_text(json.dumps(result), encoding="utf-8")
        return self.cli("submit", *SELECTION, exit_code=exit_code)[PAPER]

    def test_build_assign_submit_and_inspect_an_image_only_pdf(self):
        task = self.prepared_task()
        self.assertEqual(task["schema_version"], "0.2")
        self.assertEqual(task["input_mode"], "pdf_with_page_images")
        self.assertEqual(task["paper_id"], PAPER)
        self.assertEqual(task["input_hash"], self.source_hash)
        self.assertEqual(task["document"]["format"], "pdf")
        self.assertEqual(task["document"]["version"], "sha256-" + self.source_hash)
        self.assertEqual(Path(task["original"]).read_bytes(), self.source_bytes)
        self.assertEqual(self.source.read_bytes(), self.source_bytes)
        index_bytes = Path(task["index"]).read_bytes()
        self.assertEqual(sha256(index_bytes).hexdigest(), task["document"]["index_sha256"])
        self.assertEqual(json.loads(index_bytes)["pages"], ["", ""])
        self.assertEqual(set(task["page_images"]), {"1", "2"})
        for page, image in task["page_images"].items():
            with self.subTest(page=page):
                path = Path(image["path"])
                self.assertTrue(path.is_absolute())
                self.assertTrue(path.is_relative_to(self.workspace))
                png = path.read_bytes()
                self.assertEqual(sha256(png).hexdigest(), image["sha256"])
                self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                self.assertEqual(unpack(">II", png[16:24]), (image["width"], image["height"]))
        self.assertNotEqual(task["page_images"]["1"]["sha256"], task["page_images"]["2"]["sha256"])
        self.cli("resume", *SELECTION)
        self.assertEqual(self.cli("next", *SELECTION), [task])

        result = self.submit(task, self.visual_evidence(task))
        revision = result["fact_revision_id"]
        self.assertEqual(len(result["evidence_checks"]), 1)
        check = result["evidence_checks"][0]
        self.assertEqual(check["id"], EVIDENCE_ID)
        self.assertEqual(check["verification"], "visual_review_required")
        self.assertIs(check["matched"], False)
        self.assertEqual(check["page"], 1)
        self.assertEqual(check["image_sha256"], task["page_images"]["1"]["sha256"])
        inspected = self.cli("fact-inspect", revision)
        self.assertEqual(inspected["status"], "candidate")
        self.assertEqual(inspected["page_images"]["1"], task["page_images"]["1"])
        self.assertEqual(inspected["validation"]["evidence_checks"][EVIDENCE_ID], check)
        self.assertEqual(self.cli("next", *SELECTION), [])

        scope = inspected["items"][EVIDENCE_ID]
        local = self.cli("paper", PAPER)["draft"]["items"][0]
        self.assertEqual(local["review_status"], "pending_review")
        self.assertEqual(local["pdf_visual"], self.visual_evidence(task)["pdf_visual"])
        quick_check = self.root / "visual-check.jsonl"
        quick_check.write_text(json.dumps({
            "revision_id": revision, "item_id": EVIDENCE_ID, "decision": "supported",
            "note": "Checked 18 C in the indicated region on the original page.", "reviewer": "Second reader",
            "context_id": "independent-visual-check", "draft_sha256": inspected["draft_sha256"],
            **{name: scope[name] for name in ("dependency_digest", "evidence_digest")},
        }) + "\n", encoding="utf-8")
        recorded = self.cli("fact-check", "--file", str(quick_check))
        self.assertEqual(recorded[0]["status"], "recorded")
        checked = self.cli("paper", PAPER)
        self.assertEqual(checked["draft"]["items"][0]["review_status"], "double_checked")
        self.assertEqual(checked["evidence"], [])

        receipt = self.root / "review.jsonl"
        receipt.write_text(json.dumps({
            "revision_id": revision, "item_id": EVIDENCE_ID, "role": "full_audit", "decision": "verified",
            "note": "Synthetic review of the assigned original-page image.", "reviewer": "Offline verifier",
            "reviewer_family": "human", "context_id": "synthetic-visual-review",
            "draft_sha256": inspected["draft_sha256"],
            **{name: scope[name] for name in ("dependency_digest", "evidence_digest")},
        }) + "\n", encoding="utf-8")
        failure = self.cli("fact-review", "--file", str(receipt), exit_code=2, json_result=False)
        self.assertIn("locked pdf page image", failure.lower())
        self.cli("fact-approve", revision, exit_code=2, json_result=False)
        status = self.cli("status", "--detail")
        self.assertEqual(status["counts"]["published"], 0)
        self.assertEqual(status["counts"]["awaiting_review"], 1)

    def test_submit_rejects_incorrect_visual_locators(self):
        task = self.prepared_task()
        first = task["page_images"]["1"]
        second = task["page_images"]["2"]
        cases = (
            ("missing page", {"page": 3}, "missing physical PDF page"),
            ("image belongs to another page", {"image_sha256": second["sha256"]}, "image fingerprint mismatch"),
            ("region leaves the image", {"bbox": [0, 0, first["width"] + 1, first["height"]]},
             "region is outside"),
            ("empty region", {"bbox": [1, 1, 1, 2]}, "region is outside"),
        )
        for label, patch, issue in cases:
            with self.subTest(label=label):
                rejected = self.submit(task, self.visual_evidence(task, **patch), exit_code=2)
                self.assertIn(issue, rejected["issue"])
                self.assertNotIn("fact_revision_id", rejected)

        # Production evidence matching must still reject an image-only transcription as indexed text.
        textual = evidence("e-core")
        textual["v1"].pop("anchor")
        textual["v1"]["page"] = 1
        textual["original_excerpt"] = textual["v1_projection_needle"] = "18 C"
        rejected = self.submit(task, textual, exit_code=2)
        self.assertIn("Original evidence span is missing", rejected["issue"])

    def test_submit_rejects_replaced_image_bytes(self):
        task = self.prepared_task()
        first, second = (Path(task["page_images"][str(page)]["path"]) for page in (1, 2))
        original_image = first.read_bytes()
        first.write_bytes(second.read_bytes())
        failure = self.cli("next", *SELECTION, exit_code=2, json_result=False)
        self.assertIn("Image SHA-256 differs", failure)
        rejected = self.submit(task, self.visual_evidence(task), exit_code=2)
        self.assertIn("Image SHA-256 differs", rejected["issue"])
        self.assertNotIn("fact_revision_id", rejected)
        self.assertEqual(Path(task["original"]).read_bytes(), self.source_bytes)
        self.assertEqual(self.source.read_bytes(), self.source_bytes)
        first.write_bytes(original_image)
        self.assertIn("fact_revision_id", self.submit(task, self.visual_evidence(task)))

    def test_next_rejects_changed_pdf_before_handing_out_images(self):
        task = self.prepared_task()
        original = Path(task["original"])
        original.write_bytes(self.source_bytes + b"\n")
        failure = self.cli("next", *SELECTION, exit_code=2, json_result=False)
        self.assertIn("Pinned source fingerprint mismatch", failure)


if __name__ == "__main__":
    unittest.main()
