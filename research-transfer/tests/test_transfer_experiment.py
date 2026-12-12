"""C-T09–T11 protocol checks against two controlled C2 handoffs."""

from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from records import fingerprint
from transfer_experiment import build_experiment_plan, validate_experiment_plan


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "research_c"


def reference(ident, revision=1):
    identity = {"id": ident, "revision": revision}
    return {**identity, "fingerprint": fingerprint(identity)}


def fixture(name):
    case = json.loads((FIXTURES / f"c3_{name}.json").read_text(encoding="utf-8"))
    ident = case["fixture"]
    adaptation = {
        "view_id": "controlled-c3-view", "task_ref": reference(ident),
        "selection_ref": reference(f"{ident}-selection"), "candidate_ref": reference(f"{ident}-candidate"),
        "adaptation_ref": reference(f"{ident}-adaptation"), "status": "ready_for_design",
        "target": case["target"], "hard_constraints": case["hard_constraints"],
        "hypotheses": [case["hypothesis"]],
        "mappings": [{"id": "controlled-mapping", "hypothesis_ids": [case["hypothesis"]["id"]]}],
        "joint_checks": [],
    }
    stage1 = {"task_ref": adaptation["task_ref"], "view": {"id": adaptation["view_id"]}}
    selection = {"selection_ref": adaptation["selection_ref"], "candidate_refs": [adaptation["candidate_ref"]]}
    return (stage1, selection, adaptation), case["resources"], case["draft"]


def confirm_slot(resources):
    return [
        {**resource, "availability": "available", "basis": "受控预约回执确认 30 分钟独占窗口。"}
        if resource["id"] == "slot" else resource for resource in resources
    ]


class ExperimentPlanTests(unittest.TestCase):
    def setUp(self):
        # Exercise C3 independently of the C1/C2 checkout and its fixtures.
        self.validator = Mock(side_effect=self.validate_c2_fixture)
        module = SimpleNamespace(validate_adaptation=self.validator)
        patcher = patch.dict(sys.modules, {"transfer_adaptation": module})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def validate_c2_fixture(stage1, selection, adaptation, *, current_view_id=None):
        if stage1["task_ref"] != adaptation["task_ref"] or selection["selection_ref"] != adaptation["selection_ref"]:
            raise ValueError("Invalid C2 selection")
        if current_view_id is not None and current_view_id != adaptation["view_id"]:
            raise ValueError("The active C2 view changed")
        return deepcopy(adaptation)

    def test_offline_handoff_preserves_target_and_uses_confirmed_resources(self):
        context, resources, draft = fixture("offline")
        inventory = [*resources, {"id": "irrelevant", "description": "Unused server", "basis": "Unknown to user",
                                  "availability": "unknown"}]
        plan = build_experiment_plan(*context, inventory, draft, current_view_id="controlled-c3-view")
        self.validator.assert_called_once_with(*context, current_view_id="controlled-c3-view")
        self.assertEqual(plan["status"], "ready_for_handoff")
        self.assertEqual(plan["execution_status"], "not_run")
        self.assertEqual(plan["target"], context[-1]["target"])
        self.assertEqual(plan["hard_constraints"], context[-1]["hard_constraints"])
        self.assertEqual(plan["hypothesis"], context[-1]["hypotheses"][0])
        self.assertEqual(plan["resources"], resources)
        self.assertEqual(plan["resource_gaps"], [])
        self.assertEqual(plan["protocol"]["comparison"], draft["comparison"])
        self.assertEqual(plan["protocol"]["failure_protocol"], draft["failure_protocol"])
        self.assertEqual(plan["protocol"]["steps"], draft["steps"])
        self.assertEqual(plan["protocol"]["scope"], draft["scope"])
        self.assertEqual(validate_experiment_plan(*context, json.loads(json.dumps(plan)),
                                                  current_resources=inventory), plan)

    def test_online_draft_can_resume_after_booking_single_required_slot(self):
        context, resources, draft = fixture("online")
        pending = build_experiment_plan(*context, resources, draft)
        self.assertEqual(pending["status"], "draft")
        self.assertEqual(pending["execution_status"], "not_run")
        self.assertEqual(pending["resource_gaps"], [{
            "resource_id": "slot", "availability": "unknown", "use": draft["requirements"][-1]["use"],
            "question": draft["requirements"][-1]["question"],
        }])
        self.assertEqual(pending["missing_sections"], [])
        available = confirm_slot(resources)
        with self.assertRaisesRegex(ValueError, "resources changed"):
            validate_experiment_plan(*context, pending, current_resources=available)
        ready = build_experiment_plan(*context, available, draft, previous=pending)
        self.assertEqual(ready["status"], "ready_for_handoff")
        self.assertEqual(ready["previous_experiment_ref"], pending["experiment_ref"])
        self.assertEqual(ready["experiment_ref"]["revision"], 2)
        self.assertEqual(ready["experiment_ref"]["id"], pending["experiment_ref"]["id"])
        self.assertEqual(build_experiment_plan(*context, available, draft, previous=ready), ready)
        self.assertEqual(len(ready["protocol"]["comparison"]["combination"]["isolations"]), 4)
        self.assertEqual(validate_experiment_plan(*context, ready, current_resources=available), ready)

    def test_missing_or_unavailable_input_requires_a_specific_question(self):
        context, resources, draft = fixture("online")
        declared = draft["requirements"][-1]
        partial = {"hypothesis_id": draft["hypothesis_id"], "requirements": [declared]}
        absent = build_experiment_plan(*context, resources[:-1], partial)
        self.assertEqual(absent["resource_gaps"][0]["availability"], "unknown")
        self.assertIn("inputs", absent["missing_sections"])
        resources[-1]["availability"] = "unavailable"
        blocked = build_experiment_plan(*context, resources, partial)
        self.assertEqual(blocked["resource_gaps"][0]["availability"], "unavailable")
        del declared["question"]
        with self.assertRaisesRegex(ValueError, r"requirement slot\.question"):
            build_experiment_plan(*context, resources, partial)
        with self.assertRaisesRegex(ValueError, "requires protocol sections"):
            build_experiment_plan(*context, confirm_slot(resources), partial)

    def test_changed_confirmed_input_invalidates_saved_handoff(self):
        context, resources, draft = fixture("offline")
        plan = build_experiment_plan(*context, resources, draft)
        resources[0]["availability"] = "unavailable"
        with self.assertRaisesRegex(ValueError, "resources changed"):
            validate_experiment_plan(*context, plan, current_resources=resources)
        with self.assertRaisesRegex(ValueError, r"requirement recordings\.question"):
            build_experiment_plan(*context, resources, draft, previous=plan)

    def test_evidence_view_and_adaptation_revision_gate_reuse(self):
        context, resources, draft = fixture("offline")
        plan = build_experiment_plan(*context, resources, draft)
        with self.assertRaisesRegex(ValueError, "C2 view changed"):
            validate_experiment_plan(*context, plan, current_view_id="replacement-view")
        stage1, selection, adaptation = context
        revised = {**adaptation, "adaptation_ref": reference(adaptation["adaptation_ref"]["id"], 2)}
        with self.assertRaisesRegex(ValueError, "current adaptation revision"):
            validate_experiment_plan(stage1, selection, revised, plan)
        with self.assertRaisesRegex(ValueError, "current adaptation revision"):
            build_experiment_plan(stage1, selection, revised, resources, draft, previous=plan)
        new_plan = build_experiment_plan(stage1, selection, revised, resources, draft)
        self.assertEqual(new_plan["experiment_ref"]["revision"], 1)
        self.assertNotEqual(new_plan["experiment_ref"]["id"], plan["experiment_ref"]["id"])

    def test_blocked_or_changed_scope_requires_another_adaptation(self):
        context, resources, draft = fixture("offline")
        for status in ("blocked", "alternate_scope"):
            with self.subTest(status=status):
                context[-1]["status"] = status
                with self.assertRaisesRegex(ValueError, "requires a ready_for_design adaptation"):
                    build_experiment_plan(*context, resources, draft)

    def test_hypothesis_must_be_critical_untested_and_mapped(self):
        context, resources, draft = fixture("offline")
        draft["hypothesis_id"] = "not-in-adaptation"
        with self.assertRaisesRegex(ValueError, "critical untested"):
            build_experiment_plan(*context, resources, draft)
        draft["hypothesis_id"] = context[-1]["hypotheses"][0]["id"]
        context[-1]["hypotheses"][0]["priority"] = "secondary"
        with self.assertRaisesRegex(ValueError, "critical untested"):
            build_experiment_plan(*context, resources, draft)
        context[-1]["hypotheses"][0]["priority"] = "critical"
        context[-1]["mappings"][0]["hypothesis_ids"] = []
        with self.assertRaisesRegex(ValueError, "linked to the adaptation"):
            build_experiment_plan(*context, resources, draft)

    def test_resource_references_must_be_declared(self):
        context, resources, draft = fixture("offline")
        draft["inputs"][0]["resource_id"] = "imagined-data"
        with self.assertRaisesRegex(ValueError, "lacks a resource requirement"):
            build_experiment_plan(*context, resources, draft)
        draft["inputs"][0]["resource_id"] = "recordings"
        draft["steps"][0]["resource_ids"] = ["imagined-tool"]
        with self.assertRaisesRegex(ValueError, "distinct declared entries"):
            build_experiment_plan(*context, resources, draft)

    def test_hard_limit_binding_covers_constraints_at_the_same_measurement_scope(self):
        context, resources, draft = fixture("online")
        resources = confirm_slot(resources)
        draft["metrics"][1]["scope"] = "server-only time"
        with self.assertRaisesRegex(ValueError, "field, unit and scope must match constraint deadline"):
            build_experiment_plan(*context, resources, draft)
        deadline_check = draft["constraint_checks"][1]
        deadline_check.pop("metric_id")
        with self.assertRaisesRegex(ValueError, "explicit verification limit"):
            build_experiment_plan(*context, resources, draft)
        draft["constraint_checks"].remove(deadline_check)
        with self.assertRaisesRegex(ValueError, "every frozen hard constraint"):
            build_experiment_plan(*context, resources, draft)

    def test_combination_can_limit_inference_to_the_joint_effect(self):
        context, resources, draft = fixture("online")
        resources = confirm_slot(resources)
        comparison = draft["comparison"]
        combination = comparison.pop("combination")
        with self.assertRaisesRegex(ValueError, "requires component contrasts or a joint-effect"):
            build_experiment_plan(*context, resources, draft)
        comparison["combination"] = combination
        combination["isolations"][0]["from_arm_id"] = "hysteresis-only"
        with self.assertRaisesRegex(ValueError, "differing by one component"):
            build_experiment_plan(*context, resources, draft)
        draft["arms"] = [draft["arms"][0], draft["arms"][-1]]
        comparison["combination"] = {"isolations": [], "interpretation": "仅估计组合效果，各组件和交互效应留待后续。"}
        plan = build_experiment_plan(*context, resources, draft)
        self.assertEqual(plan["status"], "ready_for_handoff")
        self.assertEqual(plan["protocol"]["comparison"]["combination"]["isolations"], [])

    def test_plan_cannot_override_task_or_record_a_result(self):
        context, resources, draft = fixture("offline")
        plan = build_experiment_plan(*context, resources, draft)
        for key, replacement in (("target", {}), ("hard_constraints", []), ("execution_status", "success")):
            with self.subTest(key=key):
                altered = {**plan, key: replacement}
                with self.assertRaisesRegex(ValueError, "does not match its validated design"):
                    validate_experiment_plan(*context, altered)
        draft["target"] = {"question": "A different question"}
        with self.assertRaisesRegex(ValueError, "unexpected fields.*target"):
            build_experiment_plan(*context, resources, draft)


if __name__ == "__main__":
    unittest.main()
