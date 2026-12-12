"""C-T01–T06 boundary fixtures and an optional real 0.3.1 material replay."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from transfer import freeze_task, screen_candidates, select_candidates, selected_candidates


# All witness rows constructed here are controlled fixtures.
VIEW = "controlled-c1-fixture"
METHOD = "fixture:source#update"
EVIDENCE = "fixture:source#evidence:update"
DOCUMENT = "fixture:source@v1:pdf"
SAME_SCOPE = {"field": "latency", "unit": "ms", "scope": "arrival to output on the specified device"}


def node_ref(kind, ident):
    return {"kind": kind, "id": ident, "view_id": VIEW}


def controlled_material():
    pin = {"paper_id": "fixture:source", "version": "v1", "sha256": "a" * 64}
    return {
        "schema_version": 1, "view": {"id": VIEW, "version": "controlled", "cutoff": "2026-12-11"},
        "retrieval": [{"channel": "content", "query": ["fixture operation"], "status": "ok",
                       "matched_total": 1, "returned": 1, "limit": 5, "truncated": False}],
        "issues": [], "edges": [],
        "nodes": [
            {"ref": node_ref("Method", METHOD), "fields": {"operation": "Test update."},
             "paper_ids": [pin["paper_id"]], "evidence_ids": [EVIDENCE], "review_status": "reviewed"},
            {"ref": node_ref("Document", DOCUMENT), "fields": pin,
             "paper_ids": [pin["paper_id"]], "evidence_ids": [], "review_status": "reviewed"},
            {"ref": node_ref("Paper", "fixture:catalog"), "fields": {"title": "Fixture update"},
             "paper_ids": ["fixture:catalog"], "evidence_ids": [], "review_status": "catalog_only"},
        ],
        "evidence": [
            {**pin, "id": EVIDENCE, "view_id": VIEW, "document_id": DOCUMENT,
             "locator": "Controlled example, p. 1", "page": 1, "verification": "verified",
             "source_url": "https://example.invalid/fixture.pdf#page=1", "context": "The fixture update uses residuals.",
             "context_status": "published_excerpt"},
        ],
    }


def task_input():
    return {
        "id": "controlled-task", "user_turn_id": "task-turn",
        "target": {
            "question": "Estimate the current state.", "bottleneck": "Sparse observations.",
            "outcome": "Improve estimation error.", "input": "Current observations.",
            "output": "Current state.", "success": "Reduce held-out error within the latency limit.",
        },
        "hard_constraints": [{"id": "deadline", "text": "Respond within 10 ms.",
                              "measurement": {**SAME_SCOPE, "op": "<=", "value": 10}}],
    }


def condition(status, value=None, **fields):
    check = {"status": status, "reason": "Controlled fixture condition", **fields}
    if value is not None:
        check["observation"] = {**SAME_SCOPE, "value": value}
    return check


def proposal(task, ident, *, checks=None, **fields):
    return {
        "id": ident, "task_ref": task["task_ref"], "label": ident, "mechanism_key": ident,
        "target_location": "State correction", "rationale": "The target exposes a residual.",
        "adaptation": "Connect the residual to the target operator.", "expected_effect": "Improve error.",
        "primary_risk": "Sparse inputs may make the operator uninformative.", "reason": "Controlled fixture path.",
        "sources": [{"method_ref": node_ref("Method", METHOD), "operation": "Use residuals.", "evidence_ids": [EVIDENCE]}],
        "target_basis": {"reason": "User specified the current observations."},
        "condition_checks": [{"constraint_id": "deadline", "original": condition("supported", 10)}]
        if checks is None else checks,
        "prior_work": {"retrieval_indices": [0], "conclusion": "unresolved", "checked": [],
                       "gaps": ["Controlled fixture has no further sources."]},
        **fields,
    }


def choose(stage, *, kind="displayed", turn="selection-turn", **what):
    return {
        "candidate_set_ref": stage["candidate_set_ref"], "kind": kind, "turn_id": turn, **what,
        "decided_at": "2026-12-11T16:45:00-05:00", "user_text": "User decision in test.",
    }


class TransferScreeningTests(unittest.TestCase):
    def setUp(self):
        self.material = controlled_material()
        self.task = freeze_task(task_input(), self.material)

    def screen(self, *proposals, **fields):
        return screen_candidates(self.task, self.material, proposals, **fields)

    def test_ct01_source_only_then_a_handoff_inputs(self):
        draft = task_input()
        target = draft["target"]
        draft["target"] = None
        draft["target_options"] = ["Check current state estimation", "Explain residual correction"]
        draft["entries"] = [{"role": "source", "text": "Known method", "ref": node_ref("Method", METHOD)}]
        only_source = freeze_task(draft, self.material)
        stage = screen_candidates(only_source, self.material, [])
        self.assertEqual(stage["stage"], "needs_target")
        self.assertEqual(stage["displayed_candidate_refs"], [])
        self.assertEqual(stage["task"]["target_options"], draft["target_options"])
        with self.assertRaisesRegex(ValueError, "user-confirmed target"):
            screen_candidates(only_source, self.material, [proposal(only_source, "first")])

        draft["target"] = target
        draft["user_turn_id"] = "target-turn"
        draft["context"] = {"session_id": "from-a", "active_center_id": "center", "active_view_id": VIEW}
        next_task = freeze_task(draft, self.material, previous=only_source)
        new_stage = screen_candidates(next_task, self.material, [proposal(next_task, "first")], previous=stage)
        self.assertEqual(new_stage["task"]["context"], draft["context"])
        self.assertEqual(next_task["previous_task_ref"], only_source["task_ref"])
        self.assertEqual(new_stage["task"]["entries"][0]["role"], "source")

    def test_ct02_scope_changes_require_revised_task(self):
        candidate = proposal(self.task, "offline", scope_change="Estimate from the complete recording after acquisition.")
        stage = self.screen(candidate)
        self.assertEqual(stage["stage"], "no_candidates")
        self.assertEqual(stage["candidates"][0]["status"], "alternate_scope")
        self.assertEqual(stage["task"]["target"], task_input()["target"])
        with self.assertRaisesRegex(ValueError, "eligible"):
            select_candidates(stage, choose(stage, kind="explicit_initial", turn="task-turn", candidate_ids=["offline"]))
        tampered = deepcopy(self.task)
        tampered["target"]["output"] = "Whole recording"
        with self.assertRaisesRegex(ValueError, "task_ref"):
            screen_candidates(tampered, self.material, [])
        draft = task_input()
        draft["hard_constraints"][0]["measurement"]["value"] = 5
        with self.assertRaisesRegex(ValueError, "new user decision reference"):
            freeze_task(draft, self.material, previous=self.task)
        draft["user_turn_id"] = "revised-deadline"
        new_task = freeze_task(draft, self.material, previous=self.task)
        with self.assertRaisesRegex(ValueError, "current frozen task"):
            screen_candidates(new_task, self.material, [candidate], previous=stage)
        with self.assertRaisesRegex(ValueError, "expected conflict"):
            screen_candidates(new_task, self.material, [proposal(new_task, "first")], previous=stage)

    def test_ct03_operation_can_be_grounded_without_route(self):
        before = deepcopy(self.material)
        stage = self.screen(proposal(self.task, "first"))
        self.assertEqual(stage["candidates"][0]["graph_assertion_ids"], [])
        self.assertEqual(stage["evidence_refs"][0]["document_id"], DOCUMENT)
        self.assertEqual(stage["evidence_refs"][0]["sha256"], "a" * 64)
        self.assertEqual(self.material, before)
        changed_view = {**self.material, "view": {"id": "changed-view"}}
        with self.assertRaisesRegex(ValueError, "Rebind the task"):
            screen_candidates(self.task, changed_view, [proposal(self.task, "first")])
        with self.assertRaisesRegex(ValueError, "No reviewed graph assertion"):
            self.screen(proposal(self.task, "first", graph_assertion_ids=["made-up-edge"]))
        changed = deepcopy(self.material)
        changed["evidence"][0]["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "document-bound"):
            screen_candidates(self.task, changed, [proposal(self.task, "first")])

    def test_ct04_keyword_and_semantic_duplicates_have_audit_records(self):
        keyword = proposal(self.task, "keyword", sources=[
            {"method_ref": node_ref("Paper", "fixture:catalog"), "operation": "Shared keyword", "evidence_ids": []},
        ])
        second = "fixture:second"
        second_method = second + "#second-update"
        second_document = second + "@v1:pdf"
        second_evidence = second + "#evidence:other"
        self.material["nodes"].extend((
            {"ref": node_ref("Method", second_method), "fields": {"operation": "A second residual update."},
             "paper_ids": [second], "evidence_ids": [second_evidence], "review_status": "reviewed"},
            {"ref": node_ref("Document", second_document),
             "fields": {"paper_id": second, "version": "v1", "sha256": "b" * 64},
             "paper_ids": [second], "evidence_ids": [], "review_status": "reviewed"},
        ))
        self.material["evidence"].append({
            **self.material["evidence"][0], "id": second_evidence, "document_id": second_document,
            "paper_id": second, "sha256": "b" * 64, "source_url": "https://example.invalid/fixture-two.pdf#page=1",
        })
        a = proposal(self.task, "different-paper", mechanism_key="Residual Correction")
        b = proposal(self.task, "same-use", mechanism_key=" residual  correction ", sources=[
            {"method_ref": node_ref("Method", second_method), "operation": "Use residuals.", "evidence_ids": [second_evidence]},
        ])
        stage = self.screen(keyword, a, b)
        self.assertEqual([r["id"] for r in stage["displayed_candidate_refs"]], ["different-paper"])
        self.assertEqual([row["status"] for row in stage["candidates"]], ["excluded", "selectable", "duplicate"])
        self.assertEqual(stage["candidates"][2]["duplicate_of"], "different-paper")
        restored = self.screen(keyword, a, b, previous=stage, restore_ids=["same-use"])
        self.assertEqual([r["id"] for r in restored["displayed_candidate_refs"]], ["same-use"])
        self.assertEqual(restored["candidates"][1]["duplicate_of"], "same-use")
        wrong_owner = deepcopy(self.material)
        wrong_owner["nodes"][0]["evidence_ids"] = []
        with self.assertRaisesRegex(ValueError, "not attributed"):
            screen_candidates(self.task, wrong_owner, [a])

    def test_ct05_keeps_original_conflict_and_rechecks_restoration(self):
        hard = {"constraint_id": "deadline", "original": condition("conflict", 23)}
        changed = {**hard, "adapted": condition("unknown", change="Run only one correction per arrival.")}
        other_scope = condition("unknown", 2)
        other_scope["observation"]["scope"] = "isolated compute kernel"
        pending = {"constraint_id": "deadline", "original": other_scope}
        proposals = [
            proposal(self.task, "hard", checks=[hard]), proposal(self.task, "adapted", checks=[changed]),
            proposal(self.task, "pending", checks=[pending]),
        ]
        stage = self.screen(*proposals, restore_ids=["hard"])
        self.assertEqual([row["status"] for row in stage["candidates"]], ["excluded", "conditional", "conditional"])
        self.assertEqual(stage["candidates"][1]["condition_checks"][0], {
            "constraint_id": "deadline", "original": {**hard["original"], "evidence_ids": []},
            "adapted": {**changed["adapted"], "evidence_ids": []},
        })
        hidden = self.screen(*proposals, previous=stage, suppress_ids=["adapted"])
        self.assertEqual(hidden["candidates"][1]["status"], "suppressed")
        conflicting = proposal(self.task, "adapted", checks=[hard])
        restored = self.screen(proposals[0], conflicting, proposals[2], previous=hidden, restore_ids=["adapted"])
        self.assertEqual(restored["candidates"][1]["status"], "excluded")
        revised = task_input()
        revised["user_turn_id"] = "limit-turn"
        revised["hard_constraints"][0]["measurement"]["value"] = 5
        new_task = freeze_task(revised, self.material, previous=self.task)
        under_new_limit = screen_candidates(
            new_task, self.material, [proposal(new_task, "adapted", checks=[hard])],
            previous=hidden, restore_ids=["adapted"],
        )
        self.assertEqual(under_new_limit["stage"], "no_candidates")
        self.assertEqual(under_new_limit["candidates"][0]["status"], "excluded")
        with self.assertRaisesRegex(ValueError, "each frozen hard constraint"):
            self.screen(proposal(self.task, "unchecked", checks=[]))
        changed["adapted"]["status"] = "supported"
        with self.assertRaisesRegex(ValueError, "adapted C1 condition"):
            self.screen(proposals[1])

    def test_ct06_multi_select_tracks_display_and_initial_request(self):
        proposals = [proposal(self.task, ident) for ident in ("first", "second", "third")]
        stage = self.screen(*proposals, limit=2)
        self.assertEqual(stage["stage"], "awaiting_selection")
        decision = choose(stage, positions=[2, 1])
        selection = select_candidates(stage, decision)
        resumed_stage, resumed_selection = json.loads(json.dumps([stage, selection]))
        self.assertEqual([row["id"] for row in selected_candidates(resumed_stage, resumed_selection)], ["second", "first"])
        self.assertEqual(selection["task_ref"], self.task["task_ref"])
        with self.assertRaisesRegex(ValueError, "eligible"):
            select_candidates(stage, choose(stage, candidate_ids=["third"]))
        explicit = choose(stage, kind="explicit_initial", turn="task-turn", candidate_ids=["third"])
        explicit_selection = select_candidates(stage, explicit)
        self.assertEqual(explicit_selection["candidate_refs"][0]["id"], "third")
        with self.assertRaisesRegex(ValueError, "target-setting user turn"):
            select_candidates(stage, {**explicit, "turn_id": "unrelated"})
        updated = self.screen(*reversed(proposals), previous=stage)
        with self.assertRaisesRegex(ValueError, "different candidate set revision"):
            selected_candidates(updated, selection)

    def test_prior_work_uses_reading_and_retrieval_evidence(self):
        prior = {"retrieval_indices": [0], "conclusion": "same_application", "gaps": [], "checked": [
            {"ref": node_ref("Paper", "fixture:catalog"), "status": "metadata_only"},
        ]}
        with self.assertRaisesRegex(ValueError, "checked passage"):
            self.screen(proposal(self.task, "first", prior_work=prior))
        with self.assertRaisesRegex(ValueError, "completed empty search"):
            self.screen(proposal(self.task, "first", prior_work={**prior, "conclusion": "no_match"}))
        self.material["retrieval"][0].update(status="empty", matched_total=0, returned=0)
        stage = self.screen(proposal(self.task, "first", prior_work={**prior, "conclusion": "no_match", "checked": []}))
        self.assertEqual(stage["retrieval"][0]["status"], "empty")

    def test_no_network_or_promotion_for_an_unresolved_url(self):
        external = "https://example.invalid/outside-library"
        self.material["issues"] = [{"code": "entry_missing", "message": "URL missing locally", "refs": []}]
        draft = {**task_input(), "entries": [{"role": "source", "text": external}]}
        with patch("socket.socket", side_effect=AssertionError("C1 attempted a network operation")):
            task = freeze_task(draft, self.material)
            stage = screen_candidates(task, self.material, [], gaps=["External source unavailable in this view."])
        self.assertEqual(stage["stage"], "no_candidates")
        self.assertEqual(stage["evidence_refs"], [])
        self.assertEqual(stage["issues"][0]["code"], "entry_missing")
        self.assertEqual(stage["task"]["entries"][0]["text"], external)


def prepare_snow_sample(material, fixture):
    """Bind the reviewed example's stable IDs to the supplied real material."""
    refs = {node["ref"]["id"]: node["ref"] for node in material["nodes"]}
    entries = []
    for row in fixture["entry_roles"]:
        resolved = material["resolved"][row["entry_index"]]
        if resolved["status"] != "exact" or len(resolved["refs"]) != 1:
            raise ValueError("Expected an exact local match for a snow example entry")
        entries.append({"role": row["role"], "text": row["text"], "ref": resolved["refs"][0]})
    task = freeze_task({**fixture["task"], "entries": entries}, material)
    proposals = deepcopy(fixture["proposals"])
    for row in proposals:
        row["task_ref"] = task["task_ref"]
        for source in row["sources"]:
            source["method_ref"] = refs[source.pop("method_id")]
        for check in row["prior_work"]["checked"]:
            check["ref"] = refs[check.pop("node_id")]
    return task, proposals


class TransferReleaseReplay(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("C1_RELEASE_MATERIAL"), "Set C1_RELEASE_MATERIAL to the real A1 0.3.1 export")
    def test_release_candidate_and_selection(self):
        material = json.loads(Path(os.environ["C1_RELEASE_MATERIAL"]).read_text(encoding="utf-8"))
        fixture = json.loads((Path(__file__).parent / "fixtures/research_c/snow-0.3.1.json").read_text(encoding="utf-8"))
        self.assertEqual(material["view"]["version"], "0.3.1")
        self.assertEqual(material["request"], fixture["request"])
        self.assertTrue(any(row["code"] == "no_reviewed_relationships" for row in material["issues"]))

        task, proposals = prepare_snow_sample(material, fixture)
        stage = screen_candidates(task, material, proposals)
        self.assertEqual(stage["stage"], "awaiting_selection")
        self.assertEqual([candidate["status"] for candidate in stage["candidates"]], ["conditional", "conditional"])
        self.assertTrue(all(row["graph_assertion_ids"] == [] for row in stage["candidates"]))
        self.assertIn("archive:MATH-0151#evidence:algorithm", {row["id"] for row in stage["evidence_refs"]})
        self.assertIn("archive:MATH-0012#evidence:ev-gain", {row["id"] for row in stage["evidence_refs"]})
        selection = select_candidates(stage, choose(stage, positions=[2, 1]))
        self.assertEqual([row["id"] for row in selected_candidates(stage, selection)], ["ensemble-update", "gradient-update"])


if __name__ == "__main__":
    unittest.main()
