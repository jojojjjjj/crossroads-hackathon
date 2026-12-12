"""Exercise the HTTP response boundary with a separate SQLite writer process."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock, Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from facts_fixture import A, SCRIPTS, accept, make_pack, minimal, prepare_source, submit, work_at
from fact_ledger import mark_pilot
from fact_validation import v1_item
from library import Library, open_release
from live_sync import LiveSync
from records import canonical
from server import Atlas, ExplorerServer, Handler
from sources import write_json


class QuietHandler(Handler):
    def log_message(self, *_):
        pass


@contextmanager
def serve(live, handler):
    with ExplorerServer(("127.0.0.1", 0), handler) as server:
        server.live = live
        server.city = server.city_ai = None
        server.city_sources = []
        server.city_lock = Lock()
        server.city_snapshots = {}
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def get(port, path):
    with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request("GET", path)
        with connection.getresponse() as response:
            return response.status, response.read()


class WithdrawalServingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.pack = make_pack(self.root)
        self.workspace = self.root / "author"
        self.authority = self.root / "authority"
        self.relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        self.assertIsNotNone(self.relate, "Offline integration requires the local Relate 1.1.0 binary")

    def publish(self, version):
        archive = self.root / (version + ".zip")
        self.cli(self.pack, self.workspace, "publish-pack", "--version", version,
                 "--cutoff", "2026-12-05", "--output", str(archive))
        directory, manifest = self.enterContext(open_release(archive))
        return archive, Library(directory, manifest, None)

    def prepare_live(self):
        author = work_at(self.pack, self.workspace)
        self.addCleanup(author.db.close)
        document = prepare_source(author, A)
        self.revision = accept(author, submit(author, minimal(A, document, expanded=True)))
        self.archive, base = self.publish("before")
        work_at(self.archive, self.authority, base).db.close()
        self.live = LiveSync(base, [self.authority, self.workspace], self.relate, Atlas, {}, latest_only=True)
        self.witness = A + "#evidence:e-main"

    def cli(self, pack, workspace, *args, timeout=20):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "run.py"), "--pack", str(pack), "--workspace",
             str(workspace), "--relate", self.relate, *args],
            capture_output=True, text=True, timeout=timeout,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def withdraw(self, *, timeout=20):
        action = self.root / "withdraw.json"
        write_json(action, {"paper_id": A, "entity_type": "item", "entity_id": "f1",
                            "fact_revision_id": self.revision, "reviewer": "Offline authority",
                            "reason": "Withdrawn measurement support"})
        self.cli(self.archive, self.authority, "fact-withdraw", "--file", str(action), timeout=timeout)

    def test_commit_between_rendering_and_headers_rejects_active_responses(self):
        self.prepare_live()
        self.enterContext(patch("city_layout.CACHE", self.root / "city-places.sqlite3"))
        graph_revision = self.live.state.graph.revision
        old_evidence = "/api/evidence?" + urlencode({"id": self.witness, "revision": graph_revision})
        city_evidence = "/api/city/evidence?" + urlencode({"id": self.witness})
        old_city_evidence = city_evidence + "&revision=" + graph_revision
        paths = [
            "/api/atlas?lang=en", "/api/library?lang=en", "/api/sync",
            "/api/library/paper?" + urlencode({"id": A}), old_evidence,
            "/en/source/?" + urlencode({"id": self.witness, "revision": graph_revision}),
            "/api/city/world?lang=en", "/api/city/paper?" + urlencode({"id": A}), old_city_evidence,
        ]
        arrived = Barrier(len(paths) + 1, timeout=8)
        pause = Event()
        resume = Event()

        class PausingHandler(QuietHandler):
            def send_content(self, status, content, media, *args, **kwargs):
                if pause.is_set() and status == 200:
                    arrived.wait()
                    if not resume.wait(8):
                        raise RuntimeError("Response was not released by the test")
                return super().send_content(status, content, media, *args, **kwargs)

        with serve(self.live, PausingHandler) as port:
            for path in paths:
                self.assertEqual(get(port, path)[0], 200, path)
            pause.set()
            with ThreadPoolExecutor(max_workers=len(paths)) as pool:
                responses = {path: pool.submit(get, port, path) for path in paths}
                try:
                    arrived.wait()
                    self.withdraw()
                finally:
                    pause.clear()
                    resume.set()
                for path, response in responses.items():
                    with self.subTest(path=path):
                        self.assertEqual(response.result()[0], 503)

            with patch.object(self.live, "build", side_effect=RuntimeError("Synthetic graph build failure")):
                with self.assertRaisesRegex(RuntimeError, "Synthetic graph build failure"):
                    self.live.state
                self.assertEqual(get(port, "/api/atlas")[0], 503)
            self.assertNotEqual(self.live.state.graph.revision, graph_revision)
            self.assertEqual(get(port, old_evidence)[0], 409)
            self.assertEqual(get(port, old_city_evidence)[0], 409)
            self.assertEqual(get(port, city_evidence)[0], 404)
            self.assertEqual(get(port, "/api/evidence?" + urlencode({"id": self.witness}))[0], 404)
            status, body = get(port, "/api/atlas?lang=en")
            self.assertEqual(status, 200)
            papers = {row["id"]: row for row in json.loads(body)["papers"]}
            self.assertEqual([method["id"] for method in papers[A]["methods"]], [A + "#m2"])

    def test_sqlite_lock_covers_headers_and_releases_before_body(self):
        self.prepare_live()
        sending_headers = Event()
        allow_headers = Event()
        sending_body = Event()
        allow_body = Event()

        class SlowHandler(QuietHandler):
            def end_headers(self):
                sending_headers.set()
                if not allow_headers.wait(8):
                    raise BrokenPipeError("Headers were not released by the test")
                return super().end_headers()

            def send_content(self, status, content, media, *args, **kwargs):
                write = self.wfile.write

                def write_when_released(data):
                    if data is content:
                        sending_body.set()
                        if not allow_body.wait(8):
                            raise BrokenPipeError("Body was not released by the test")
                    return write(data)

                with patch.object(self.wfile, "write", side_effect=write_when_released):
                    return super().send_content(status, content, media, *args, **kwargs)

        with serve(self.live, SlowHandler) as port, ThreadPoolExecutor(max_workers=1) as pool:
            try:
                with self.live.lock:
                    response = pool.submit(get, port, "/api/atlas")
                    self.assertTrue(sending_headers.wait(5))
                    with closing(sqlite3.connect(self.authority / "progress.sqlite3", timeout=0)) as writer:
                        with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                            writer.execute("BEGIN IMMEDIATE")
                allow_headers.set()
                self.assertTrue(sending_body.wait(5))
                self.withdraw(timeout=5)
            finally:
                allow_headers.set()
                allow_body.set()
            self.assertEqual(response.result()[0], 200)
            self.assertEqual(get(port, "/api/atlas")[0], 503)

    def test_startup_does_not_reuse_graph_with_blocked_assertions(self):
        author = work_at(self.pack, self.workspace)
        self.addCleanup(author.db.close)
        source = prepare_source(author, A)
        items = {item["id"]: item for item in minimal(A, source)["items"]}
        record = {
            "schema_version": "0.1", "paper_id": A,
            "document": {key: source[key] for key in ("url", "version")},
            "methods": [v1_item(items["m2"])], "findings": [v1_item(items["f2"])],
            "unknowns": [v1_item(items["u2"])],
            "evidence": [v1_item(items[key]) for key in ("e-core", "e-limit")],
            "relationships": [{"kind": "USES_MECHANISM", "subject": A + "#m2",
                               "object": "mechanism:readiness", "label": "Readiness",
                               "scope": "Scheduling", "evidence": [{"paper_id": A, "id": "e-core", "role": "use"}]}],
        }
        review = self.root / "legacy-review.jsonl"
        token = submit(author, record)["review_token"]
        review.write_text(canonical({"paper_id": A, "review_token": token, "decision": "verified",
                                     "reviewer": "Original reviewer", "note": "Original locked review"}) + "\n")
        with redirect_stdout(StringIO()):
            author.review(review)
        archive, base = self.publish("legacy")
        self.assertEqual(base.manifest["counts"]["relations"], 1)
        overlay = work_at(archive, self.authority, base)
        self.addCleanup(overlay.db.close)
        with overlay.transaction():
            mark_pilot(overlay.db)
        live = LiveSync(base, [self.authority], self.relate, Atlas, {})
        self.assertIn(A, live.active_state.graph.atlas.papers)
        self.assertEqual(live.active_state.graph.atlas.data["counts"]["relations"], 0)


if __name__ == "__main__":
    unittest.main()
