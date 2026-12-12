"""Verify exploration bindings against a small, sealed release."""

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

from facts_fixture import A, B, SCRIPTS, accept, make_pack, minimal, prepare_source, submit, work_at

from explore_query import fetch
from fact_drafts import DraftReader
from fact_ledger import record_withdrawal
from library import Library, build_package, file_hash, open_release
from records import fingerprint
from run import SCHEMA


def request(*ids, question=None, **options):
    return {"schema_version": 1, "question": question or ids[0],
            "entries": [{"kind": "text", "text": ident} for ident in ids], **options}


class ExploreQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        if not cls.relate:
            raise RuntimeError("Offline integration requires Relate 1.1.0")
        pack = make_pack(cls.root)
        cls.author = cls.root / "author"
        work = work_at(pack, cls.author)
        with closing(work.db):
            cls.revision = accept(work, submit(work, minimal(A, prepare_source(work, A), expanded=True)))
            cls.candidate = submit(work, minimal(B, prepare_source(work, B)))["fact_revision_id"]
        cls.release = cls.root / "before.zip"
        build_package(pack, cls.author, cls.author, "fixture", "2026-12-05", cls.release, cls.relate, SCHEMA)
        directory, manifest = cls.enterClassContext(open_release(cls.release))
        cls.library = Library(directory, manifest, None)

    def test_exploration_cli_default_is_separate_from_the_legacy_default(self):
        with TemporaryDirectory(dir=self.root) as directory:
            workspace = Path(directory) / "personal"
            path = Path(directory) / "request.json"
            path.write_text(json.dumps(request(A)), encoding="utf-8")
            command = [sys.executable, "-B", str(SCRIPTS / "run.py"), "--workspace", str(workspace)]

            def query(*args):
                result = subprocess.run([*command, *args], check=True, capture_output=True, text=True)
                return json.loads(result.stdout)

            default = query("explore", "fetch", "--request", str(path))
            explicit = query("--pack", str(self.release), "explore", "fetch", "--request", str(path))
            legacy = query("status")
            self.assertEqual(default["view"]["version"], "0.3.1")
            self.assertEqual(explicit["view"]["version"], "fixture")
            self.assertEqual(explicit["resolved"][0]["refs"][0]["id"], A)
            self.assertEqual(legacy["coverage"]["package_version"], "0.1.0")
            self.assertFalse(workspace.exists())

    def test_url_binding_preserves_known_locators_and_unavailable_editions(self):
        known = "https://arxiv.org/html/2601.01001v1#e-main"
        unavailable = "https://arxiv.org/html/2601.01001v2#e-main"
        unknown = "https://example.invalid/research/2601.01001#other"
        with patch("socket.socket.connect", side_effect=AssertionError("Exploration attempted a connection")):
            bundle = fetch(self.library, request(known, unavailable, unknown), relate=None)
        first, second, third = bundle["resolved"]
        self.assertEqual(first["refs"][0]["id"], A + "#evidence:e-main")
        self.assertEqual(first["requested_location"]["anchor"], "e-main")
        self.assertEqual(second["status"], "candidates")
        self.assertEqual(second["requested_location"]["version"], "v2")
        self.assertEqual(third["status"], "missing")
        evidence = next(row for row in bundle["evidence"] if row["id"] == first["refs"][0]["id"])
        self.assertEqual((evidence["version"], evidence["source_url"], evidence["page"]), ("v1", known, None))
        self.assertTrue({"graph_unavailable", "source_version_unavailable", "entry_missing"} <=
                        {row["code"] for row in bundle["issues"]})

    def test_content_reports_budget_and_draft_items_remain_reading_leads(self):
        draft = DraftReader((self.author,))
        original_hash = file_hash(self.author / "progress.sqlite3")
        text = "这个问题的条件是什么？"
        bundle = fetch(self.library, request(B, question=text, query_terms=["readiness", "source reconciliation"], limit=2),
                       relate=self.relate, draft_reader=draft)
        self.assertEqual(bundle["request"]["question"], text)
        self.assertTrue(any(row["channel"] == "content" and row["matched_total"] for row in bundle["retrieval"]))
        self.assertTrue(any(row["truncated"] for row in bundle["retrieval"]))
        self.assertFalse(any(row["paper_id"] == B for row in bundle["evidence"]))
        self.assertTrue(any(row["paper_id"] == B and row["review_status"] == "catalog_only" for row in bundle["leads"]))
        leads = [row for row in bundle["leads"] if row.get("fact_revision_id") == self.candidate]
        self.assertTrue(leads)
        self.assertTrue(all(row["review_status"] == "model_extracted" and row["source"]["sha256"] for row in leads))
        self.assertEqual(file_hash(self.author / "progress.sqlite3"), original_hash)

    def test_withdrawal_epochs_change_the_effective_view_and_disable_old_graph(self):
        method, finding = A + "#m1", A + "#finding:f1"
        before_request = request(method, finding)
        before = fetch(self.library, before_request, relate=self.relate)
        view = before["view"]
        self.assertEqual(view["id"], fingerprint([view["release_sha256"], view["local_catalog_sha256"],
                                                 view["graph_sha256"], view["projection_snapshot_id"]]))
        self.assertTrue(all(row["status"] == "exact" for row in before["resolved"]))
        authority = self.root / "authority"
        work = work_at(self.release, authority, self.library)
        draft = DraftReader((authority,))
        graph_hash = file_hash(self.library.directory / "pilot.rl")
        prior = view["id"]
        with closing(work.db):
            unchanged = fetch(self.library, before_request, relate=self.relate, draft_reader=draft)
            self.assertEqual(unchanged["view"]["id"], prior)
            for count, item in enumerate(("f1", "e-core"), 1):
                with work.transaction():
                    record_withdrawal(work.db, paper_id=A, entity_type="item", entity_id=item,
                                      fact_revision_id=self.revision, reviewer="Fixture verifier", reason="Withdrawn fixture item")
                scope = request(method, finding, expected_view_id=prior)
                scope["entries"].append({"kind": "ref", "ref": before["resolved"][0]["refs"][0]})
                with patch("explore_graph.neighbors", side_effect=AssertionError("The old graph should be excluded")):
                    current = fetch(self.library, scope, relate=self.relate, draft_reader=draft)
                effective = current["view"]
                self.assertEqual(effective["base_view_id"], view["id"])
                self.assertEqual(effective["effective_withdrawal_count"], count)
                self.assertNotEqual(effective["id"], prior)
                self.assertEqual(effective["id"], fingerprint([view["id"], effective["effective_withdrawals_sha256"]]))
                self.assertTrue(all(row["status"] == "missing" for row in current["resolved"]))
                self.assertFalse(current["evidence"])
                self.assertTrue({"view_changed", "graph_withdrawal_mismatch"} <= {row["code"] for row in current["issues"]})
                prior = effective["id"]
        self.assertEqual(file_hash(self.library.directory / "pilot.rl"), graph_hash)
