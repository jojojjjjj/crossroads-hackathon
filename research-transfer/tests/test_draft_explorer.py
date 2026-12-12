"""Exercise local draft updates and image responses through the paper library."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from facts_fixture import A, PASSAGES, human_action, minimal, submit
from test_fact_drafts import check_action
import test_fact_pdf_visual
import test_offline_archive
import test_withdrawal_serving

from fact_double_check import record_double_check
from fact_review import approve_facts, record_review
from live_sync import LiveSync
from offline_archive import OfflineArchive
from run import Work
from server import Atlas


PAPER = test_offline_archive.PAPER
get, serve = test_withdrawal_serving.get, test_withdrawal_serving.serve


def endpoint(path, **params):
    return path + "?" + urlencode(params)


def await_change(predicate):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        if predicate():
            return
        sleep(0.02)
    raise AssertionError("The local library did not publish the expected update")


class DraftExplorerTests(unittest.TestCase):
    def payload(self, port, path):
        status, body = get(port, path)
        self.assertEqual(status, 200, body.decode())
        return json.loads(body)

    def test_offline_library_refreshes_item_reviews_without_rebuilding_the_atlas(self):
        fixture = test_offline_archive.OfflineArchiveTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        archive = OfflineArchive(fixture.manifest)
        args = Namespace(pack=archive.root, workspace=fixture.workspace, isolated_records=True, relate=None)
        work = Work(args, archive=archive)
        self.addCleanup(work.db.close)
        document, issues = archive.prepare(PAPER, work.sources)
        source = work.save_source(PAPER, document, issues)
        revision = submit(work, minimal(PAPER, source))["fact_revision_id"]
        live = LiveSync(None, [work.root], None, Atlas, {}, archive=archive, poll_seconds=0.03)
        path = endpoint("/api/library/paper", id=PAPER, lang="en")

        with (patch.object(live, "collect", wraps=live.collect) as collect,
              patch.object(live, "draft_reader", wraps=live.draft_reader) as reader,
              patch.object(live, "build", side_effect=AssertionError("Offline drafts must not build an atlas")) as build,
              live, serve(live, test_withdrawal_serving.QuietHandler) as port):
            await_change(lambda: collect.call_count >= 3)
            self.assertEqual(reader.call_count, 0)
            catalog = self.payload(port, "/api/library?lang=en")
            self.assertEqual(catalog["coverage"]["reviewed"], 0)
            self.assertEqual(catalog["papers"][0]["topicPath"][-1]["key"], "Scheduling")
            self.assertFalse(catalog["papers"][0]["inAtlas"])
            first = self.payload(port, path)
            self.assertEqual(first["reviewStatus"], "catalog_only")
            self.assertEqual(first["methods"], [])
            self.assertEqual(first["draft"]["fact_revision_id"], revision)
            self.assertNotIn("withdrawals", first["draft"])
            items = {item["id"]: item for item in first["draft"]["items"]}
            self.assertEqual(items["f2"]["review_status"], "model_extracted")
            self.assertEqual(items["e-core"]["evidence"]["excerpt"], PASSAGES["e-core"])
            initial = self.payload(port, "/api/sync")
            with work.transaction():
                record_double_check(work.db, check_action(work, revision, "f2"), sources_dir=work.sources)
            await_change(lambda: live.active_state.catalog.revision != initial["library"])
            checked = self.payload(port, path)
            items = {item["id"]: item for item in checked["draft"]["items"]}
            self.assertEqual(items["f2"]["review_status"], "double_checked")
            self.assertNotEqual(checked["draftTag"], first["draftTag"])
            self.assertEqual(self.payload(port, "/api/sync")["atlas"], initial["atlas"])
            self.assertEqual(self.payload(port, "/api/atlas?lang=en")["papers"], [])
            build.assert_not_called()

    def test_locked_image_and_detail_observe_the_same_withdrawal(self):
        fixture = test_fact_pdf_visual.PDFVisualFactTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        work = fixture.work
        revision = submit(work, fixture.make_draft())["fact_revision_id"]
        with work.transaction():
            for item_id in ("e-core", "f2", "m2"):
                record_review(work.db, human_action(work, revision, item_id))
            approve_facts(work.db, revision)
        live = LiveSync(None, [work.root], None, Atlas, {}, archive=SimpleNamespace(catalog=work.catalog))
        paper = endpoint("/api/library/paper", id=A)
        image = endpoint("/api/library/draft-image", id=A, revision=revision, item="e-fast")
        ready, release, waiting = Barrier(3, timeout=8), Event(), Event()

        class PausingHandler(test_withdrawal_serving.QuietHandler):
            def send_content(self, status, *args, **kwargs):
                if waiting.is_set() and status == 200:
                    ready.wait()
                    if not release.wait(8):
                        raise RuntimeError("The response was not released")
                return super().send_content(status, *args, **kwargs)

        with serve(live, PausingHandler) as port, ThreadPoolExecutor(max_workers=2) as pool:
            graph_revision = live.active_state.graph.revision
            initial = self.payload(port, paper)["draft"]
            evidence = next(item["evidence"] for item in initial["items"] if item["id"] == "e-fast")
            self.assertEqual(evidence["page"], 2)
            self.assertTrue(evidence["source_url"].endswith("#page=2"))
            path = work.sources / fixture.doc["page_images"]["2"]["path"]
            png = path.read_bytes()
            self.assertEqual(get(port, image), (200, png))
            path.write_bytes(b"changed")
            self.assertEqual(get(port, image)[0], 404)
            path.write_bytes(png)

            waiting.set()
            responses = [pool.submit(get, port, route) for route in (paper, image)]
            try:
                ready.wait()
                with work.transaction():
                    work.withdraw({"paper_id": A, "entity_type": "item", "entity_id": "e-fast",
                                   "fact_revision_id": revision, "reviewer": "Synthetic authority",
                                   "reason": "Image support withdrawn in the response race."})
            finally:
                waiting.clear()
                release.set()
            self.assertEqual([response.result()[0] for response in responses], [503, 503])
            self.assertEqual(live.state.graph.revision, graph_revision)
            self.assertEqual(get(port, image)[0], 404)
            revised = self.payload(port, paper)["draft"]
            self.assertNotIn("f-visual", {item["id"] for item in revised["items"]})


if __name__ == "__main__":
    unittest.main()
