"""Exercise A3 with controlled A1 material and the A2 validator boundary."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import explore_session as exploration


PAPERS = ("fixture:A", "fixture:B", "fixture:C", "fixture:D")


def ref(paper, view):
    return {"kind": "Paper", "id": paper, "view_id": view}


def evidence_id(paper):
    return f"{paper}#evidence:pinned"


def bundle(view="view-a", papers=PAPERS):
    selected = [ref(paper, view) for paper in papers]
    return {
        "schema_version": 1, "status": "ok", "view": {"id": view, "version": view, "cutoff": "2026-12-11",
                                                    "coverage": {"catalog_papers": len(papers)}},
        "request": {"schema_version": 1, "question": "How are the methods different?",
                    "entries": [{"kind": "ref", "ref": {"kind": "Paper", "id": PAPERS[0]}}],
                    "constraints": ["Limited measurements"], "limit": 8},
        "resolved": [{"entry_index": 0, "status": "exact", "refs": selected[:1], "matched_by": "stable ID"}],
        "nodes": [{"ref": ref(paper, view), "paper_ids": [paper], "review_status": "reviewed",
                   "fields": {"title": f"Paper {paper[-1]}", "version": "v1"},
                   "evidence_ids": [evidence_id(paper)]} for paper in papers],
        "edges": [], "leads": [], "retrieval": [], "issues": [],
        "evidence": [{"id": evidence_id(paper), "view_id": view, "paper_id": paper,
                      "document_id": f"{paper}@v1:pdf", "version": "v1", "sha256": "1" * 64,
                      "locator": "PDF page 3", "page": 3, "anchor": None,
                      "source_url": f"https://example.org/{paper[-1]}/v1.pdf#page=3",
                      "verification": "verified", "context": "Raw passage outside session state"}
                     for paper in papers],
    }


def synthesis(view="view-a", papers=PAPERS[:2], *, branch=True, gap=True):
    return {
        "schema_version": 1, "view_id": view, "locale": "en", "question": "How are the methods different?",
        "scope": "Compare the recorded operations",
        "routes": [{"id": f"route-{paper[-1]}", "label": f"Route {paper[-1]}",
                    "operation": f"Recorded operation from {paper}", "conditions": ["Matched input"],
                    "costs": ["One additional iteration"], "limitations": ["Limited sample"],
                    "representatives": [{"paper_ref": ref(paper, view), "reason": "Explains the operation",
                                         "evidence_ids": [evidence_id(paper)]}],
                    "claim_ids": [f"claim-{paper[-1]}"]} for paper in papers],
        "claims": [{"id": f"claim-{paper[-1]}", "text": f"The fixture reports a result for {paper}",
                    "basis": "paper_report", "refs": [ref(paper, view)], "status": "supported",
                    "evidence_refs": [{"id": evidence_id(paper), "view_id": view}]} for paper in papers],
        "branches": [{"id": "noise", "question": "What changes under noise?", "reason": "A related assumption",
                      "refs": [ref(PAPERS[0], view)]},
                     {"id": "scaling", "question": "How does it scale?", "reason": "A possible second question",
                      "refs": []}] if branch else [],
        "gaps": [{"id": "missing", "issue": "No matched benchmark",
                  "effect": "The costs cannot be compared", "next_query": "Matched benchmark"}] if gap else [],
    }


def event(event_id, revision, kind, **payload):
    return {"event_id": event_id, "expected_revision": revision, "kind": kind, "payload": payload}


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name) / "personal"
        self.material = bundle()
        self.validator = ModuleType("explore_routes")
        self.validator.validate_synthesis = Mock(return_value={"valid": True})
        module = patch.dict(sys.modules, {"explore_routes": self.validator})
        module.start()
        self.addCleanup(module.stop)
        initial = exploration.init_session(self.workspace, self.material, "Starting from paper A", locale="en")
        self.sid = initial["session_id"]
        self.root_center = initial["active_center_id"]
        self.directory = self.workspace / "explorations" / self.sid
        self.path = self.directory / "session.json"

    def state(self):
        return exploration.get_session(self.workspace, self.sid)

    def apply(self, data, material=None):
        return exploration.apply_event(self.workspace, self.sid, data, material=material)

    def progress(self, data=None, **payload):
        return self.apply(event("progress", 0, "record_progress", synthesis=data or synthesis(), **payload),
                          self.material)

    def cli(self, *args, workspace=None):
        output = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "run.py"), "--workspace",
             str(workspace or self.workspace), "explore", *args], cwd=self.workspace.parent,
            check=True, capture_output=True, text=True,
        )
        return json.loads(output.stdout)

    def test_unified_cli_checks_material_and_records_progress_without_authoring(self):
        workspace = self.workspace.parent / "cli-personal"
        material_path = workspace.parent / "material.json"
        synthesis_path = workspace.parent / "synthesis.json"
        event_path = workspace.parent / "event.json"
        comparison = synthesis()
        material_path.write_text(json.dumps(self.material), encoding="utf-8")
        synthesis_path.write_text(json.dumps(comparison), encoding="utf-8")
        check = self.cli("check", "--material", str(material_path), "--synthesis", str(synthesis_path),
                         workspace=workspace)
        self.assertTrue(check["valid"])
        self.assertFalse(workspace.exists())

        initial = self.cli("session", "init", "--material", str(material_path),
                           "--question", comparison["question"], "--locale", "en", workspace=workspace)
        event_path.write_text(json.dumps(event("first", initial["revision"], "record_progress",
                                               synthesis=comparison)), encoding="utf-8")
        receipt = self.cli("session", "apply", initial["session_id"], "--event", str(event_path),
                           "--material", str(material_path), workspace=workspace)
        self.assertEqual(receipt["revision"], 1)
        self.assertEqual([path.name for path in workspace.iterdir()], ["explorations"])

    def test_branch_return_resume_and_explicit_report(self):
        self.progress(displayed_route_ids=["route-B", "route-A"], next=["Check noise"])
        self.validator.validate_synthesis.assert_called_once()
        self.assertFalse((self.directory / "reports").exists())
        entered = self.apply(event("enter", 1, "enter_branch", branch_id="noise", reason="User chose noise"))
        target = entered["active_center_id"]
        self.assertNotEqual(target, self.root_center)
        selected = exploration.handoff(self.workspace, self.sid)
        self.assertEqual(selected["question"], "What changes under noise?")
        self.assertEqual(selected["constraints"], ["Limited measurements"])
        detail = synthesis(papers=(PAPERS[2],), branch=False, gap=False)
        detail.update(question="What changes under noise?", scope="Noise regime")
        self.apply(event("noise-progress", 2, "record_progress", synthesis=detail), self.material)
        self.apply(event("back", 3, "return", reason="User returned to the comparison"))
        short = synthesis(papers=(), branch=False, gap=False)
        self.apply(event("short", 4, "record_progress", synthesis=short, selected_route_id="route-B",
                         summary="Revisited the second paper's operation"), self.material)
        restored = self.cli("session", "get", self.sid)
        self.assertEqual(restored["active_center_id"], self.root_center)
        self.assertEqual(restored["initial_question"], "Starting from paper A")
        self.assertEqual(restored["centers"][self.root_center]["displayed_route_ids"], ["route-B", "route-A"])
        self.assertEqual(list(exploration.center_items(restored["centers"][self.root_center], "routes")),
                         ["route-A", "route-B"])
        self.assertEqual(restored["centers"][self.root_center]["gaps"][0]["id"], "missing")
        self.assertEqual(restored["history"][-1]["result"]["selected_route_id"], "route-B")
        self.assertEqual(self.cli("artifacts", "--session", self.sid)["artifacts"], [])

        receipt = self.cli("report", self.sid, "--expected-revision", str(restored["revision"]))
        artifact = receipt["artifact"]
        text = (self.workspace / artifact["path"]).read_text()
        for value in ("Route A", "Route B", "Route C", "No matched benchmark", "Proposed", "Explored",
                      "User chose noise", "User returned to the comparison", "https://example.org/A/v1.pdf#page=3"):
            self.assertIn(value, text)
        self.assertNotIn("Paper D", text)
        self.assertNotIn("Raw passage", self.path.read_text())
        self.assertEqual(artifact["route_ids"], ["route-A", "route-B", "route-C"])
        self.assertEqual(artifact["paper_ids"], list(PAPERS[:3]))
        self.assertEqual(artifact["status"], "partial")
        self.assertEqual(self.cli("artifacts")["artifacts"], [artifact])
        reopened = self.apply(event("reenter", receipt["revision"], "enter_branch", branch_id="noise"))
        self.assertEqual(reopened["active_center_id"], target)
        self.assertEqual(self.state()["centers"][target]["displayed_route_ids"], ["route-C"])

    def test_online_permission_is_exact_and_branch_local(self):
        self.progress()
        url = "https://example.org/A"
        scope = {"purpose": "Check the missing benchmark", "urls": [url]}
        other_scope = {"purpose": scope["purpose"], "urls": ["https://example.org/B"]}
        self.assertIsNone(exploration.online_access(self.state(), scope))
        decision = self.apply(event("grant", 1, "set_online_access", scope=scope, decision="granted", turn_id="u1"))
        self.assertEqual(decision["result"]["turn_id"], "u1")
        self.assertTrue(decision["result"]["decided_at"])
        self.assertIsNone(exploration.online_access(self.state(), scope["purpose"]))
        self.assertIsNone(exploration.online_access(self.state(), other_scope))
        different_purpose = {**scope, "purpose": "Inspect a different experiment in the same source"}
        self.assertIsNone(exploration.online_access(self.state(), different_purpose))
        self.apply(event("branch", 2, "enter_branch", branch_id="noise"))
        self.assertIsNone(exploration.online_access(self.state(), scope))
        self.apply(event("return", 3, "return"))
        self.assertEqual(exploration.online_access(self.state(), scope)["decision"], "granted")
        external = {"url": url, "retrieved_at": "2026-12-11T18:00:00+00:00",
                    "version": "2026-12-11", "status": "read"}
        narrow = synthesis(papers=(), branch=False, gap=False)
        rejected = event("outside", 4, "record_progress", synthesis=narrow, online_scope=scope,
                         external_sources=[{**external, "url": other_scope["urls"][0]}])
        with self.assertRaisesRegex(ValueError, "outside the granted scope"):
            self.apply(rejected, self.material)
        self.apply(event("read", 4, "record_progress", synthesis=narrow,
                         online_scope=scope, external_sources=[external]), self.material)
        with self.assertRaisesRegex(ValueError, "need an online grant"):
            self.apply(event("different-purpose", 5, "record_progress", synthesis=narrow,
                             online_scope=different_purpose, external_sources=[external]), self.material)
        self.apply(event("follow-up", 5, "record_progress", synthesis=narrow, turn_id="u3",
                         online_scope=scope, external_sources=[{**external, "status": "checked hardware settings"}]),
                   self.material)
        resumed = self.state()
        self.assertEqual(resumed["online_decisions"], [decision["result"]])
        reads = resumed["centers"][self.root_center]["external_sources"]
        self.assertEqual([row["decision_turn_id"] for row in reads], ["u1", "u1"])

        self.apply(event("decline", 6, "set_online_access", scope=scope, decision="declined", turn_id="u4"))
        self.assertEqual(exploration.online_access(self.state(), scope)["decision"], "declined")
        with self.assertRaisesRegex(ValueError, "need an online grant"):
            self.apply(event("attempt", 7, "record_progress", synthesis=narrow,
                             online_scope=scope, external_sources=[external]), self.material)
        self.assertEqual(self.state()["revision"], 7)

    def test_adoption_keeps_old_pins_and_marks_only_affected_items(self):
        self.progress(synthesis(papers=PAPERS, gap=False))
        newer = bundle("view-b", PAPERS[:2])
        newer["evidence"][0]["sha256"] = "2" * 64
        newer["evidence"][0]["version"] = "v2"
        newer["issues"] = [{"code": "evidence_withdrawn", "message": "Evidence withdrawn",
                            "refs": [{"kind": "Evidence", "id": evidence_id(PAPERS[2]), "view_id": "view-b"}]}]
        with self.assertRaisesRegex(ValueError, "adopt_view"):
            self.apply(event("mixed", 1, "record_progress", synthesis=synthesis("view-b")), newer)
        adopted = self.apply(event("switch", 1, "adopt_view", reason="Selected updated release"), newer)
        self.assertEqual(adopted["result"]["from_view_id"], "view-a")
        self.assertEqual(adopted["result"]["to_view_id"], "view-b")
        bound = {item["original"]["id"]: item for item in adopted["result"]["bindings"]}
        self.assertEqual([bound[evidence_id(paper)]["status"] for paper in PAPERS],
                         ["changed", "unchanged", "withdrawn", "unresolved"])
        self.assertEqual(bound[evidence_id(PAPERS[1])]["current"]["view_id"], "view-b")
        state = self.state()
        center = state["centers"][self.root_center]
        self.assertEqual(center["review"]["claim_ids"], ["claim-A", "claim-C", "claim-D"])
        self.assertEqual(center["review"]["route_ids"], ["route-A", "route-C", "route-D"])
        self.assertEqual(center["synthesis"]["view_id"], "view-a")
        self.assertEqual(state["source_refs"]["evidence"][0]["sha256"], "1" * 64)
        report = exploration.write_report(self.workspace, self.sid, expected_revision=2)["artifact"]
        self.assertIn("Needs review in the current view", (self.workspace / report["path"]).read_text())
        replacement = synthesis("view-b", PAPERS[:1], branch=False, gap=False)
        self.apply(event("reviewed-in-b", 3, "record_progress", synthesis=replacement), newer)
        state = self.state()
        self.assertEqual(state["centers"][self.root_center]["review"]["claim_ids"], ["claim-C", "claim-D"])
        citations = [row for row in state["source_refs"]["evidence"] if row["paper_id"] == PAPERS[0]]
        self.assertEqual([(row["view_id"], row["version"], row["sha256"]) for row in citations],
                         [("view-a", "v1", "1" * 64), ("view-b", "v2", "2" * 64)])

    def test_draft_withdrawal_overlay_and_removed_relation_require_review(self):
        subject, target = [ref(paper, "view-a") for paper in PAPERS[:2]]
        relation = {"kind": "CITES", "subject": subject, "object": target, "assertion_ids": []}
        self.material["edges"].append({**relation, "id": "citation-one", "review_status": "metadata_only",
                                       "direction": "directed", "source": {"provider": "fixture"},
                                       "evidence_by_endpoint": []})
        content = synthesis(branch=False, gap=False)
        content["claims"][0].update(basis="analysis", refs=[subject, target], evidence_refs=[], relation=relation)
        self.progress(content)
        filtered = deepcopy(self.material)
        filtered["edges"] = []
        filtered["view"]["draft_snapshot"] = {"id": "overlay", "withdrawals_sha256": "withheld"}
        filtered["issues"] = [{"code": "withdrawals_changed", "refs": []}]
        with self.assertRaisesRegex(ValueError, "withdrawal snapshot"):
            self.apply(event("implicit", 1, "record_progress", synthesis=content), filtered)
        result = self.apply(event("check-overlay", 1, "adopt_view"), filtered)["result"]
        self.assertEqual(result["from_view_id"], result["to_view_id"])
        self.assertEqual(result["to_withdrawals_sha256"], "withheld")
        self.assertEqual(result["bindings"][-1]["status"], "unresolved")
        self.assertEqual(self.state()["centers"][self.root_center]["review"]["claim_ids"], ["claim-A"])

    def test_same_view_mechanism_retrieval_merges_scope_but_rejects_changed_pins(self):
        mechanism = {"kind": "Mechanism", "id": "mechanism:tree-verification", "view_id": "view-a"}

        def material_for(papers):
            material = bundle(papers=papers)
            material["resolved"] = [{"entry_index": 0, "status": "exact", "refs": [mechanism]}]
            material["nodes"].append({
                "ref": mechanism, "review_status": "reviewed", "fields": {"name": "Tree verification"},
                "paper_ids": list(papers), "evidence_ids": [evidence_id(paper) for paper in papers],
            })
            return material

        narrow = material_for(PAPERS[:1])
        wide = material_for(PAPERS)
        first = exploration.init_session(self.workspace, narrow, "Tree verification", locale="en")
        sid = first["session_id"]
        progress = synthesis(papers=(), branch=False, gap=False)
        progress.update(question="Tree verification", claims=[
            {"id": "mechanism-note", "basis": "analysis", "status": "limited",
             "text": "The selected bundle describes uses of tree verification",
             "refs": [mechanism], "evidence_refs": []}
        ])

        def record(event_id, revision, material):
            data = event(event_id, revision, "record_progress", synthesis=progress)
            return exploration.apply_event(self.workspace, sid, data, material=material)

        self.assertEqual(record("expand", 0, wide)["revision"], 1)
        self.assertEqual(record("narrow-again", 1, narrow)["revision"], 2)
        state = exploration.get_session(self.workspace, sid)
        bound = state["source_refs"]["nodes"][0]
        self.assertEqual(bound["ref"], mechanism)
        self.assertEqual(bound["paper_ids"], list(PAPERS))
        self.assertEqual(bound["evidence_ids"], [evidence_id(paper) for paper in PAPERS])
        self.assertEqual(len(bound["sources"]), len(PAPERS))
        changed = deepcopy(narrow)
        changed["nodes"][-1]["fields"]["name"] = "Different mechanism"
        with self.assertRaisesRegex(ValueError, "Node changed within the same view"):
            record("changed-node", 2, changed)
        changed = deepcopy(narrow)
        changed["evidence"][0]["sha256"] = "3" * 64
        with self.assertRaisesRegex(ValueError, "Source fingerprint or location changed within the same view"):
            record("changed-source", 2, changed)
        self.assertEqual(exploration.get_session(self.workspace, sid), state)

    def test_unchanged_event_receipt_and_conflicting_writes(self):
        first = event("first", 0, "record_progress", synthesis=synthesis())
        receipt = self.apply(first, self.material)
        self.apply(event("enter", 1, "enter_branch", branch_id="noise"))
        self.assertEqual(self.apply(first), receipt)
        self.assertEqual(self.validator.validate_synthesis.call_count, 1)
        with self.assertRaisesRegex(ValueError, "already bound"):
            self.apply({**first, "expected_revision": 2}, self.material)
        changed = deepcopy(self.material)
        changed["request"]["question"] = "Changed"
        with self.assertRaisesRegex(ValueError, "already bound"):
            self.apply(first, changed)
        with self.assertRaisesRegex(ValueError, "Revision conflict"):
            self.apply(event("stale-return", 1, "return"))
        self.assertEqual(self.state()["revision"], 2)

    def test_concurrent_writers_serialize_at_the_session_revision(self):
        barrier = Barrier(2)

        def write(name):
            barrier.wait(timeout=5)
            try:
                return self.apply(event(name, 0, "set_online_access", turn_id=name, decision="declined",
                                        scope="Same gap"))["revision"]
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, ("one", "two")))
        self.assertEqual(results.count(1), 1)
        self.assertEqual(sum("Revision conflict" in value for value in results if isinstance(value, str)), 1)
        self.assertEqual(len(self.state()["online_decisions"]), 1)

    def test_invalid_progress_and_failed_writes_are_retryable(self):
        initial = self.path.read_bytes()
        first = event("first", 0, "record_progress", synthesis=synthesis())
        self.validator.validate_synthesis.return_value = {"valid": False, "issues": ["bad binding"]}
        with self.assertRaisesRegex(ValueError, "bad binding"):
            self.apply(first, self.material)
        self.assertEqual(self.path.read_bytes(), initial)
        self.validator.validate_synthesis.return_value = {"valid": True}
        with patch.object(exploration, "write_json", side_effect=OSError("injected write failure")):
            with self.assertRaisesRegex(OSError, "injected write failure"):
                self.apply(first, self.material)
        self.assertEqual(self.path.read_bytes(), initial)
        self.apply(first, self.material)

        with patch.object(exploration, "write_json", side_effect=OSError("injected write failure")):
            with self.assertRaisesRegex(OSError, "injected write failure"):
                exploration.write_report(self.workspace, self.sid, expected_revision=1)
        self.assertEqual(self.state()["revision"], 1)
        self.assertEqual(exploration.list_artifacts(self.workspace)["artifacts"], [])
        self.assertEqual(list((self.directory / "reports").glob("*.md")), [])
        receipt = exploration.write_report(self.workspace, self.sid, expected_revision=1)
        self.assertEqual(exploration.write_report(self.workspace, self.sid, expected_revision=1), receipt)
        self.assertEqual(len(list((self.directory / "reports").glob("*.md"))), 1)

    def test_artifact_index_is_read_only_and_reports_unavailable_entries(self):
        empty = self.workspace.parent / "uninitialized"
        self.assertEqual(self.cli("artifacts", workspace=empty), {"schema_version": 1, "artifacts": [], "issues": []})
        self.assertFalse(empty.exists())
        self.progress(synthesis(branch=False, gap=False))
        artifact = exploration.write_report(self.workspace, self.sid, expected_revision=1)["artifact"]
        self.assertEqual(artifact["status"], "available")
        path = self.workspace / artifact["path"]
        state = self.path.read_bytes()
        path.write_text("corrupt report")
        corrupt = exploration.list_artifacts(self.workspace)
        self.assertEqual(corrupt["artifacts"][0]["status"], "unreadable")
        self.assertEqual(corrupt["issues"][0]["code"], "artifact_unreadable")
        path.unlink()
        missing = exploration.list_artifacts(self.workspace, self.sid)
        self.assertEqual(missing["artifacts"][0]["status"], "missing")
        self.assertEqual(missing["issues"][0]["code"], "artifact_missing")
        self.assertEqual(self.path.read_bytes(), state)
        outside = self.workspace.parent / "external.md"
        outside.write_text("external bytes")
        path.symlink_to(outside)
        invalid = exploration.list_artifacts(self.workspace)
        self.assertEqual(invalid["artifacts"][0]["status"], "unreadable")
        self.assertEqual(outside.read_text(), "external bytes")
        self.path.write_text("broken")
        invalid = exploration.list_artifacts(self.workspace)
        self.assertEqual(invalid["issues"][0]["code"], "session_unreadable")
        self.assertEqual(invalid["artifacts"], [])


if __name__ == "__main__":
    unittest.main()
