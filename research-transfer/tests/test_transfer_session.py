"""Regression checks for shared A/C session transitions and publication boundaries."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

import explore_session as explore
from test_explore_session import event
import test_transfer_adaptation as adaptation_fixtures
from transfer_session import prior_work, progress


class TransferSessionTests(unittest.TestCase):
    def setUp(self):
        source = adaptation_fixtures.AdaptationTests()
        source.setUp()
        self.source = source
        self.material = source.material
        self.material.update(request={"entries": [], "constraints": [source.limit["text"]]}, resolved=[])
        self.task = {"id": "target", "user_turn_id": "ask", "target": source.target,
                     "hard_constraints": [source.limit]}
        candidate_set, _, self.draft = source.inputs()
        self.proposals = [{key: value for key, value in row.items()
                           if key not in ("candidate_ref", "task_ref", "duplicate_of", "status", "screening_reason")}
                          for row in candidate_set["candidates"]]
        other = self.proposals[1]
        other["sources"][0].update(method_ref=source.ref("Method", "prior#update"), evidence_ids=[source.eid("prior")])
        other["condition_checks"] = deepcopy(other["condition_checks"])
        other["condition_checks"][0]["original"] = {"status": "unknown", "reason": "Needs a target-side check."}
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name) / "personal"
        self.sid = explore.init_session(self.workspace, self.material, "Explain the residual update", locale="en")["session_id"]

    def state(self):
        return explore.get_session(self.workspace, self.sid)

    def current(self):
        state = self.state()
        return state["centers"][state["active_center_id"]]["transfer_rounds"][-1]

    def apply(self, kind, *, material=None, turn="u1", **payload):
        revision = self.state()["revision"]
        return explore.apply_event(self.workspace, self.sid, event(f"e{revision}", revision, kind,
                                                                    turn_id=turn, **payload), material=material)

    def screen(self, *, material=None, **options):
        material = self.material if material is None else material
        return self.apply("transfer_screen", material=material, turn=options.pop("turn", "ask"),
                          proposals=options.pop("proposals", self.proposals), **options)

    def decision(self, turn, **selection):
        return {"turn_id": turn, "kind": "displayed", "user_text": "Review these paths in this order.",
                "decided_at": "2026-12-11T17:15:00-05:00", **selection}

    def select(self, positions, turn="choose"):
        ref = self.current()["stage1"]["candidate_set_ref"]
        return self.apply("transfer_select", turn=turn, decision=self.decision(
            turn, candidate_set_ref=ref, positions=positions))

    def adapt(self, *, read_original=False):
        current = self.current()
        draft = {**deepcopy(self.draft), "candidate_ref": current["stage1"]["displayed_candidate_refs"][0]}
        retrieval = prior_work(self.workspace, self.sid, self.state()["revision"], self.material, self.source.library,
                               draft, "Has this precise update been tried?", {"terms": ["masked field"]})
        draft["prior_work"] = {"retrieval": retrieval}
        if read_original:
            draft["prior_work"]["readings"] = [{
                "work_id": "prior", "status": "original_read", "reason": "Read page 2 in the fixture.",
                "original": {**self.source.pin("prior"), "page": 2, "locator": "Methods, page 2"},
                "comparison": {"relation": "close_work", "operation": "Bounded residual updates",
                               "target": "Masked fields", "conditions": "Observed cells only",
                               "difference": "This plan measures another state bound."},
            }]
        self.apply("transfer_adapt", material=self.material, draft=draft)
        return draft, self.current()["paths"]["chosen"]["adaptations"][-1]["record"]["adaptation_ref"]

    def test_multiselect_adoption_pause_resume_reports_and_rebuttal(self):
        self.screen(task=self.task)
        with self.assertRaisesRegex(ValueError, "explicitly selected"):
            self.apply("transfer_adapt", material=self.material, draft=self.draft)
        picked = self.select([2, 1])["result"]
        self.assertEqual([ref["id"] for ref in picked["selected_candidate_refs"]], ["other", "chosen"])
        draft, adaptation_ref = self.adapt(read_original=True)
        self.apply("transfer_design", adaptation_ref=adaptation_ref, resources=[], draft={
            "hypothesis_id": "h-state", "requirements": [{
                "resource_id": "input", "use": "Reveal state loss", "question": "Which same-time masks are available?",
            }],
        })
        self.apply("transfer_pause", reason="Explain the residual in A")
        self.assertEqual(progress(self.state())["mode"], "explore")
        self.assertEqual(explore.handoff(self.workspace, self.sid)["question"], "Explain the residual update")
        self.assertEqual(explore.list_artifacts(self.workspace)["artifacts"], [])
        self.apply("transfer_resume")
        restored = subprocess.run([sys.executable, "-B", str(SKILL / "scripts/run.py"), "--workspace",
                                   str(self.workspace), "transfer", "get", self.sid],
                                  capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(restored.stdout)["progress"], progress(self.state()))
        rev = self.state()["revision"]
        report = explore.write_report(self.workspace, self.sid, expected_revision=rev, kind="transfer_report")
        self.assertEqual(report, explore.write_report(self.workspace, self.sid,
                                                      expected_revision=rev, kind="transfer_report"))
        artifact = report["artifact"]
        self.assertEqual([row["paper_id"] for row in artifact["original_reads"]], ["prior"])
        self.assertIn("Design only · experiment pending", (self.workspace / artifact["path"]).read_text())
        self.assertIn("original", (self.workspace / artifact["path"]).read_text())
        draft["counterevidence"] = [{"id": "state-loss", "reason": "Controlled counterexample", "work_ids": ["prior"]}]
        draft["next_options"] = [{"action": "select_another", "reason": "Evaluate the other displayed path."}]
        result = self.apply("transfer_adapt", material=self.material, draft=draft)["result"]
        self.assertEqual({row["candidate_ref"]["id"]: row["phase"] for row in result["paths"]}["chosen"], "blocked")
        self.apply("transfer_return", reason="Return after reading the counterexample")
        self.assertEqual(progress(self.state())["phase"], "awaiting_selection")
        self.assertEqual(self.current()["selection"]["decision"]["positions"], [2, 1])
        self.select([2], "choose-again")
        self.assertEqual(progress(self.state())["selected_candidate_refs"][0]["id"], "other")
        self.assertEqual(len(self.current()["paths"]["chosen"]["experiments"]), 1)

    def test_screen_restore_new_limits_and_explicit_initial(self):
        decision = self.decision("ask", candidate_ids=["other"])
        result = self.screen(task=self.task, limit=1, initial_decision={**decision, "kind": "explicit_initial"})["result"]
        self.assertEqual(result["displayed_candidate_refs"][0]["id"], "chosen")
        self.assertEqual(result["selected_candidate_refs"][0]["id"], "other")
        self.screen(suppress_ids=["other"])
        self.assertEqual(self.current()["stage1"]["candidates"][1]["status"], "suppressed")
        restored = self.screen(restore_ids=["other"], limit=1)["result"]
        self.assertEqual(restored["displayed_candidate_refs"][0]["id"], "other")
        hard_limit = {"id": "inputs", "text": "Use only observed cells."}
        task = {**self.task, "user_turn_id": "add-limit", "hard_constraints": [self.source.limit, hard_limit]}
        proposals = deepcopy(self.proposals)
        for row in proposals:
            row["condition_checks"].append({"constraint_id": "inputs",
                                            "original": {"reason": "Check source information.", "status": "unknown"}})
        self.screen(turn="add-limit", task=task, proposals=proposals)
        self.assertEqual(self.current()["stage1"]["task"]["hard_constraints"][-1], hard_limit)
        self.assertEqual(progress(self.state())["phase"], "awaiting_selection")

    def test_adopt_view_reviews_only_affected_candidate_and_artifact(self):
        self.screen(task=self.task)
        self.select([1, 2])
        rev = self.state()["revision"]
        report = explore.write_report(self.workspace, self.sid, expected_revision=rev, kind="transfer_report")["artifact"]
        newer = deepcopy(self.material)
        newer["view"].update(id="new-view", release_sha256="new-release")
        for row in newer["nodes"]:
            row["ref"]["view_id"] = "new-view"
        for row in newer["evidence"]:
            row["view_id"] = "new-view"
        evidence = self.source.eid("source")
        newer["evidence"] = [row for row in newer["evidence"] if row["id"] != evidence]
        newer["issues"] = [{"code": "evidence_withdrawn", "refs": [{"kind": "Evidence", "id": evidence,
                                                                    "view_id": "new-view"}]}]
        self.apply("adopt_view", material=newer)
        result = progress(self.state())
        self.assertEqual(set(result["candidate_review"]), {"chosen"})
        self.assertEqual([row["phase"] for row in result["paths"]], ["needs_review", "adapting"])
        index = explore.list_artifacts(self.workspace)["artifacts"][0]
        self.assertEqual(index["id"], report["id"])
        self.assertEqual(index["sha256"], report["sha256"])
        self.assertEqual({row["status"] for row in index["source_review"]}, {"withdrawn", "unresolved"})

        candidate = result["selected_candidate_refs"][1]
        view_library = deepcopy(self.source.library)
        view_library.publication = newer["view"]
        draft = {"candidate_ref": candidate, "scope_change": "User may consider an alternate scope.",
                 "condition_checks": [{"constraint_id": "state-bound",
                                       "original": {"status": "unknown", "reason": "No comparable state measure."},
                                       "adapted": {"status": "unknown", "basis": "untested",
                                                   "reason": "No state measure for this variant."}}]}
        search = prior_work(self.workspace, self.sid, self.state()["revision"], newer, view_library, draft,
                            "Compare the selected untouched path in the new view", {"terms": ["masked field"]})
        self.assertEqual(search["view_id"], "new-view")
        result = self.apply("transfer_adapt", material=newer, draft=draft)["result"]
        self.assertEqual(result["paths"][1]["phase"], "alternate_scope")
        self.assertEqual(self.current()["paths"]["other"]["selection"]["decision"]["positions"], [1, 2])

    def test_online_authorization_uses_the_shared_scope(self):
        url = "https://example.org/original.pdf"
        scope = {"purpose": "Check the original method", "urls": [url]}
        external = {"url": url, "retrieved_at": "2026-12-11T17:20:00-05:00", "version": "v1", "status": "read"}
        with self.assertRaisesRegex(ValueError, "need an online grant"):
            self.screen(task=self.task, online_scope=scope, external_sources=[external])
        self.apply("set_online_access", decision="granted", scope=scope)
        with self.assertRaisesRegex(ValueError, "outside the granted scope"):
            self.screen(task=self.task, online_scope=scope,
                        external_sources=[{**external, "url": "https://example.org/another.pdf"}])
        self.screen(task=self.task, online_scope=scope, external_sources=[external])
        self.assertEqual(self.current()["external_sources"][0]["decision_turn_id"], "u1")
        self.apply("set_online_access", decision="declined", scope=scope, turn="decline")
        with self.assertRaisesRegex(ValueError, "need an online grant"):
            self.screen(online_scope=scope, external_sources=[external])
        self.assertEqual(explore.online_access(self.state(), scope)["decision"], "declined")


if __name__ == "__main__":
    unittest.main()
