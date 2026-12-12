"""Exercise offline JATS authoring and publication through the normal CLI."""

from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from facts_fixture import PASSAGES, SCRIPTS, minimal
from sources import locate, parse_archived_pdf, read_view


PAPER = "archive:DEMO-0001"
DOI = "10.1234/offline-demo"
PMC = "PMC1234567"
SOURCE_URL = "https://archive-source.test/efetch.fcgi?db=pmc&id=1234567&retmode=xml"
CATALOG_URL = "https://archive-catalog.test/PMC1234567/fullTextXML"
SOURCE_PATH = "按学科分类/一篇合成论文.xml"


class OfflineArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.archive = self.root / "offline-library"
        self.workspace = self.root / "authoring"
        self.manifest = self.archive / "offline-manifest.jsonl"
        self.source = self.archive / SOURCE_PATH
        self.source.parent.mkdir(parents=True)
        paragraphs = "".join(
            f'<p id="{key}">{escape(PASSAGES[key])}</p>'
            for key in ("e-core", "e-limit", "e-unused")
        )
        filler = escape("Independent replay of the original synthetic design. " * 55)
        self.raw = (
            f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<article article-type="research-article"><front><article-meta>'
            f'<article-id pub-id-type="doi">{DOI}</article-id>'
            f'<article-id pub-id-type="pmcid">{PMC}</article-id>'
            f'<title-group><article-title>Synthetic scheduling</article-title></title-group>'
            f'</article-meta></front><body><sec id="methods"><title>Methods</title>'
            f'{paragraphs}<p>{filler}</p></sec></body></article>'
        ).encode()
        self.source.write_bytes(self.raw)
        self.source_hash = sha256(self.raw).hexdigest()
        manifest_row = {
            "id": "DEMO-0001", "title": "Synthetic scheduling", "authors": ["A. Example"],
            "year": 2026, "venue": "Synthetic Journal", "doi": DOI, "domain": "Computer science",
            "classification": {"一级学科": "Computer science", "二级主题": "Systems", "三级子方向": "Scheduling"},
            "version": "Publisher-hosted article XML", "fulltext_url": CATALOG_URL,
            "offline_file": SOURCE_PATH, "offline_status": "已核验",
            "offline_source": {
                "id": "DEMO-0001", "path": SOURCE_PATH, "format": "jats", "sha256": self.source_hash,
                "bytes": len(self.raw), "source": "下载全文", "source_locator": SOURCE_URL,
                "catalog_entrypoint": CATALOG_URL, "catalog_source_version": "Publisher-hosted article XML",
                "checked_utc": "2026-12-04T05:00:00Z", "actual_doi": DOI, "actual_pmcid": PMC,
            },
        }
        self.manifest.write_text(json.dumps(manifest_row, ensure_ascii=False) + "\n", encoding="utf-8")
        self.relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))

    def cli(self, *arguments, release=None, local_workspace=False, exit_code=0, json_result=True):
        command = [sys.executable, "-B", str(SCRIPTS / "run.py")]
        if release:
            command.extend(("--pack", str(release)))
            if local_workspace:
                command.extend(("--workspace", str(self.workspace)))
        else:
            command.extend(("--offline-manifest", str(self.manifest), "--workspace", str(self.workspace)))
        if self.relate:
            command.extend(("--relate", self.relate))
        environment = {**os.environ, "PATH": str(self.root / "empty-bin")}
        result = subprocess.run([*command, *arguments], capture_output=True, text=True, timeout=90, env=environment)
        self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
        return json.loads(result.stdout) if json_result else result.stdout or result.stderr

    def test_publishes_a_reviewed_jats_article_from_the_offline_manifest(self):
        selection = ("--stage", "remaining", "--paper", PAPER)
        self.cli("build", *selection)
        assignments = self.cli("next", *selection)
        self.assertEqual(len(assignments), 1)
        task = assignments[0]
        self.assertEqual(task["paper_id"], PAPER)
        self.assertEqual(task["schema_version"], "0.2")
        document = task["document"]
        self.assertEqual(document["format"], "jats")
        self.assertEqual(document["url"], SOURCE_URL)
        self.assertEqual(document["sha256"], self.source_hash)
        self.assertEqual(document["version"], "sha256-" + self.source_hash)
        locked = self.workspace / "sources" / document["raw"]
        self.assertEqual(locked.suffix, ".xml")
        self.assertEqual(locked.read_bytes(), self.raw)
        self.assertEqual(Path(task["original"]), locked)
        self.assertEqual(Path(task["index"]), self.workspace / "sources" / document["index"])
        self.assertEqual(self.cli("evidence", PAPER, "e-core", json_result=False).strip(), PASSAGES["e-core"])
        self.cli("resume", *selection)
        self.assertEqual(self.cli("next", *selection), assignments)

        draft = minimal(PAPER, document)
        Path(task["output"]).write_text(json.dumps(draft), encoding="utf-8")
        revision = self.cli("submit", *selection)[PAPER]["fact_revision_id"]
        self.assertEqual(self.cli("status")["counts"]["awaiting_review"], 1)
        self.assertEqual(self.cli("next", *selection), [])
        inspected = self.cli("fact-inspect", revision)

        lookup = self.cli("search", "--query", "output distribution")
        self.assertEqual([(row["paper_id"], row["draft_revision_id"]) for row in lookup["papers"]], [(PAPER, revision)])
        local = self.cli("paper", PAPER)
        self.assertEqual(local["review_status"], "catalog_only")
        self.assertEqual({item["id"]: item["review_status"] for item in local["draft"]["items"]}["f2"], "model_extracted")
        scope = inspected["items"]["f2"]
        check = self.root / "quick-check.jsonl"
        check.write_text(json.dumps({
            "revision_id": revision, "item_id": "f2", "draft_sha256": inspected["draft_sha256"],
            "dependency_digest": scope["dependency_digest"], "evidence_digest": scope["evidence_digest"],
            "decision": "supported", "reviewer": "Second reader", "context_id": "independent-quick-check",
            "note": "Reopened the pinned JATS anchor and checked the output-distribution conclusion.",
        }) + "\n", encoding="utf-8")
        checked = self.cli("fact-check", "--file", str(check))
        self.assertEqual(checked[0]["status"], "recorded")
        self.assertEqual(self.cli("fact-check", "--file", str(check)), checked)
        local = self.cli("paper", PAPER)
        self.assertEqual({item["id"]: item["review_status"] for item in local["draft"]["items"]}["f2"], "double_checked")
        self.cli("fact-approve", revision, exit_code=2, json_result=False)

        receipts = self.root / "reviews.jsonl"
        with receipts.open("w", encoding="utf-8") as file:
            for item, scope in inspected["items"].items():
                file.write(json.dumps({
                    "revision_id": revision, "item_id": item, "role": "full_audit", "decision": "verified",
                    "note": "Checked the synthetic article and its locked original.", "reviewer": "Offline verifier",
                    "reviewer_family": "human", "context_id": "independent-synthetic-review",
                    "draft_sha256": inspected["draft_sha256"],
                    **{field: scope[field] for field in ("dependency_digest", "evidence_digest")},
                }) + "\n")
        self.cli("fact-review", "--file", str(receipts))
        self.cli("fact-approve", revision)
        self.assertIsNotNone(self.relate, "Offline publication requires a local Relate 1.1.0 binary")
        release = self.root / "reviewed.zip"
        self.cli("publish-pack", "--version", "offline-demo", "--cutoff", "2026-12-05", "--output", str(release))

        self.assertEqual(self.source.read_bytes(), self.raw)
        with ZipFile(release) as archive:
            bibliography = archive.read("papers.jsonl").decode()
        self.assertNotIn(str(self.archive), bibliography)
        self.assertNotIn(SOURCE_PATH, bibliography)
        paper = self.cli("paper", PAPER, release=release)
        self.assertEqual(paper["review_status"], "reviewed")
        self.assertEqual(paper["paper"]["doi"], DOI)
        matches = self.cli("search", "--query", PMC, release=release)
        self.assertEqual([row["paper_id"] for row in matches["papers"]], [PAPER])
        witness = self.cli("evidence", PAPER, "e-core", release=release)
        self.assertEqual(witness["sha256"], self.source_hash)
        self.assertIn(PASSAGES["e-core"], witness["context"])
        withdrawal = self.root / "withdrawal.json"
        withdrawal.write_text(json.dumps({"paper_id": PAPER, "entity_type": "item", "entity_id": "e-core",
                                          "fact_revision_id": revision, "reviewer": "Maintainer",
                                          "reason": "The evidence was withdrawn."}), encoding="utf-8")
        self.cli("fact-withdraw", "--file", str(withdrawal))
        for release_path in (None, release):
            with self.subTest(release=release_path):
                local = self.cli("paper", PAPER, release=release_path, local_workspace=True)
                self.assertEqual(local["methods"], [])
                self.assertEqual(local["evidence"], [])
                self.assertNotIn("f2", {item["id"] for item in local.get("draft", {}).get("items", [])})
                found = self.cli("search", "--query", "output distribution",
                                 release=release_path, local_workspace=True)
                self.assertEqual(found["papers"], [])

    def test_rejects_changed_original_and_recovers_after_exact_bytes_return(self):
        selection = ("--stage", "remaining", "--paper", PAPER)
        self.cli("build", *selection)
        initial = self.cli("next", *selection)
        self.assertEqual(len(initial), 1)

        tampered = self.raw.replace(b"Synthetic scheduling", b"Synthetic schedulinh")
        self.assertNotEqual(tampered, self.raw)
        self.assertEqual(len(tampered), len(self.raw))
        self.source.write_bytes(tampered)
        self.cli("resume", *selection, exit_code=2)
        status = self.cli("status", "--detail")
        self.assertEqual(status["counts"]["failed"], 1)
        self.assertIn("SHA-256", status["papers"][0]["failed_attempts"][0]["reason"])
        self.assertEqual(self.cli("next", *selection), [])
        self.assertEqual((self.workspace / "sources" / initial[0]["document"]["raw"]).read_bytes(), self.raw)

        self.source.write_bytes(self.raw)
        self.cli("resume", *selection)
        self.assertEqual(self.cli("next", *selection), initial)


class ArchivePDFLayoutTests(unittest.TestCase):
    def test_embedded_form_feed_does_not_move_physical_page_locations(self):
        text = b"An anchored passage about the original protocol. " * 60
        pdf_tools = {command: {"path": "/fixture/" + command} for command in ("pdfinfo", "pdftotext")}
        outputs = [b"page one\fform-feed inside text\fsecond physical page\f", b"Pages: 2\n",
                   text + b"quoted\fvalue", b""]
        with patch("sources.subprocess.run", side_effect=[subprocess.CompletedProcess([], 0, data, b"")
                                                         for data in outputs]) as run:
            index = parse_archived_pdf(b"%PDF-fixture", pdf_tools, 2)
        self.assertIn("quoted\nvalue", locate(index, {"page": 1}))
        self.assertEqual(locate(index, {"page": 2}), "")
        self.assertEqual(index["visual_pages"], [2])
        self.assertIn("PDF page 2 =====\n[No extractable text.", read_view(index))
        self.assertIn("-nopgbrk", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
