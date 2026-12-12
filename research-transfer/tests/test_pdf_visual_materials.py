"""Check PDF material readiness and immutable cache behavior without model calls."""

from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fact_ledger import locked_source
from offline_archive import OfflineArchive
from pdf_visual import prepare_page_images, verify_page_image
from records import canonical
from sources import digest, parse_archived_pdf, read_view


RAW = b"%PDF-materials-fixture"
TOOLS = {command: {"path": "/fixture/" + command} for command in ("pdfinfo", "pdftotext", "pdftoppm")}
PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR2UAAAAASUVORK5CYII=")


def poppler_output(output=b"", code=0):
    return CompletedProcess([], code, output, b"")


class ArchivedPDFMaterialsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        archive = self.root / "archive"
        archive.mkdir()
        self.sources = self.root / "workspace" / "sources"
        self.original = archive / "source.pdf"
        self.original.write_bytes(RAW)
        self.paper_id = "archive:PDF-01"
        self.url = "https://fixture.test/source.pdf"
        self.pin = {"format": "pdf", "version": "sha256-" + digest(RAW), "url": self.url, "sha256": digest(RAW)}
        manifest = archive / "offline-manifest.jsonl"
        manifest.write_text(canonical({
            "id": "PDF-01", "title": "Materials fixture", "offline_status": "已核验", "offline_file": "source.pdf",
            "offline_source": {"id": "PDF-01", "path": "source.pdf", "format": "pdf", "sha256": digest(RAW),
                               "bytes": len(RAW), "pages": 2, "source_locator": self.url},
        }) + "\n", encoding="utf-8")
        self.archive = OfflineArchive(manifest)

    def freeze(self, pages, visual_pages):
        core = canonical({"format": "pdf", "pages": pages, "layout": "poppler-layout/1",
                          "visual_pages": visual_pages}).encode()
        expected = self.pin | {"index_sha256": digest(core), "visual_pages": visual_pages}
        return locked_source(self.sources, expected, raw=RAW, index=core)

    def test_existing_text_rich_lock_reuses_exact_bytes_without_extra_poppler_calls(self):
        first = "Complete synthetic layout text with the original indentation.\n" * 44
        second = "  Another original page.\n"
        old = self.freeze([first, second], [])
        paths = {name: self.sources / old[name] for name in ("raw", "index", "read")}
        expected = {name: (path.read_bytes(), path.stat().st_ino) for name, path in paths.items()}
        self.assertEqual(expected["raw"][0], RAW)
        self.assertEqual(expected["read"][0], f"\n===== PDF page 1 =====\n{first}\n\n===== PDF page 2 =====\n{second}".encode())

        with patch("sources.subprocess.run", return_value=poppler_output(f"{first}\f{second}\f".encode())) as command:
            after, issues = self.archive.prepare(self.paper_id, self.sources, pdf_tools=TOOLS)
        command.assert_called_once()
        self.assertEqual(issues, [])
        self.assertEqual(after, old)
        self.assertEqual({name: (path.read_bytes(), path.stat().st_ino) for name, path in paths.items()}, expected)

    def test_sparse_text_is_preserved_alongside_whole_document_visual_flags(self):
        with patch("sources.subprocess.run", side_effect=[poppler_output(b"Sparse text\f\f"),
                                                           poppler_output(b"Pages: 2\n")]):
            index = parse_archived_pdf(RAW, TOOLS, 2)
        self.assertEqual(index["pages"], ["Sparse text", ""])
        self.assertEqual(index["visual_pages"], [1, 2])
        self.assertIn("[Sparse extractable text. Inspect this physical page.]\nSparse text", read_view(index))

    def test_text_failure_requires_valid_physical_count(self):
        with patch("sources.subprocess.run", side_effect=[poppler_output(code=1), poppler_output(b"Pages: 2\n")]):
            index = parse_archived_pdf(RAW, TOOLS, 2)
        self.assertEqual(index["pages"], ["", ""])
        self.assertEqual(index["visual_pages"], [1, 2])
        with patch("sources.subprocess.run", side_effect=[poppler_output(b"Sparse\f\f"),
                                                           poppler_output(b"Pages: 3\n")]):
            with self.assertRaisesRegex(ValueError, "differs from the archive receipt of 2"):
                parse_archived_pdf(RAW, TOOLS, 2)

    def test_partial_render_failure_keeps_original_and_concurrent_retries_share_complete_bundle(self):
        old = self.freeze(["", ""], [1, 2])
        locked_raw = self.sources / old["raw"]
        locked_inode = locked_raw.stat().st_ino
        poppler = [poppler_output(b"\f\f"), poppler_output(b"Pages: 2\n")]
        with (patch("sources.subprocess.run", side_effect=poppler),
              patch("pdf_visual._render_page", side_effect=[PNG, ValueError("Fixture render failure")])):
            ready, issues = self.archive.prepare(self.paper_id, self.sources, pdf_tools=TOOLS)
        self.assertIsNone(ready)
        self.assertIn("Fixture render failure", issues[0]["reason"])
        self.assertEqual(list(self.sources.rglob("*.png")), [])

        simultaneous = Barrier(2, timeout=10)

        def render(pdf, _pdftoppm, page):
            self.assertEqual(pdf.read_bytes(), RAW)
            if page == 1:
                simultaneous.wait()
            return PNG

        with patch("pdf_visual._render_page", side_effect=render), ThreadPoolExecutor(max_workers=2) as executor:
            earlier = executor.submit(prepare_page_images, self.sources, old, RAW, TOOLS)
            later = executor.submit(prepare_page_images, self.sources, old, RAW, TOOLS)
            self.assertEqual(earlier.result(timeout=15), later.result(timeout=15))
        self.assertEqual(len(list(self.sources.rglob("*.png"))), 2)
        self.assertEqual(list(self.sources.rglob(".render-*")), [])
        self.assertEqual((locked_raw.read_bytes(), locked_raw.stat().st_ino), (RAW, locked_inode))
        self.assertEqual(self.original.read_bytes(), RAW)

        images = earlier.result()
        document = old | {"page_images": images}
        self.assertEqual(verify_page_image(self.sources, document, 1)["path"], str(self.sources / images["1"]["path"]))
        images["1"]["width"] = 2
        with self.assertRaisesRegex(ValueError, "Image dimensions differ"):
            verify_page_image(self.sources, document, 1)


if __name__ == "__main__":
    unittest.main()
