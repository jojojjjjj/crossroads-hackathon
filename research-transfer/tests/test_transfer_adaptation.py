"""Controlled C2 boundary tests. Real-source checks are recorded separately."""

from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from transfer import freeze_task, screen_candidates, select_candidates
from transfer_adaptation import build_adaptation, search_adaptation_prior_work, validate_adaptation


class AdaptationTests(unittest.TestCase):
    def setUp(self):
        self.view = {"id": "published-view", "release_sha256": "r", "local_catalog_sha256": "c",
                     "graph_sha256": "g", "projection_snapshot_id": None}
        self.material = {"schema_version": 1, "view": self.view, "nodes": [], "evidence": [], "edges": [],
                         "retrieval": [], "issues": []}
        titles = {"source": "Source gradient", "prior": "Masked field using a bounded update"}
        for paper, title in titles.items():
            self.material["nodes"] += [
                self.node("Paper", paper, paper, {"title": title}),
                self.node("Document", paper + "@v1:pdf", paper, self.pin(paper)),
                self.node("Method", paper + "#update", paper, {"operation": "Update from the residual."},
                          [self.eid(paper)]),
            ]
            self.material["evidence"].append({
                **self.pin(paper), "id": self.eid(paper), "view_id": self.view["id"],
                "document_id": paper + "@v1:pdf", "source_url": self.pin(paper)["url"] + "#page=2",
                "page": 2, "locator": "Page 2", "verification": "verified", "context": "Controlled excerpt.",
                "context_status": "published_excerpt", "full_text_status": "not_checked",
            })
        self.library = SimpleNamespace(
            publication=self.view, manifest={}, cutoff="2026-12-11", records={}, studies={}, documents={},
            citations=[], catalog={paper: {"paper_id": paper, "title": title, "publication_year": 2025}
                                   for paper, title in titles.items()},
        )
        self.target = {
            "question": "Update current field estimates under a state bound.", "bottleneck": "State allocation",
            "outcome": "Lower missing-cell error", "input": "Current mask and observed cells",
            "output": "Current reconstructed field", "success": "Lower error with the same input and state bound",
        }
        self.measurement = {"field": "state_cells", "unit": "cells", "scope": "desktop case", "value": 16}
        self.limit = {"id": "state-bound", "text": "At most eight live state cells",
                      "measurement": {**self.measurement, "value": 8, "op": "<="}}
        self.task = freeze_task({"id": "target", "user_turn_id": "ask", "target": self.target,
                                 "hard_constraints": [self.limit]}, self.material)
        self.original = {"status": "conflict", "reason": "The original retains sixteen state cells.",
                         "observation": self.measurement, "evidence_ids": [self.eid("source")]}

    def ref(self, kind, ident):
        return {"id": ident, "kind": kind, "view_id": self.view["id"]}

    def node(self, kind, ident, paper, fields, evidence_ids=()):
        return {"ref": self.ref(kind, ident), "paper_ids": [paper], "fields": fields,
                "review_status": "reviewed", "evidence_ids": list(evidence_ids)}

    @staticmethod
    def pin(paper):
        return {"paper_id": paper, "version": "v1", "sha256": ("a" if paper == "source" else "b") * 64,
                "url": f"https://example.test/{paper}.pdf", "format": "pdf"}

    @staticmethod
    def eid(paper):
        return paper + "#evidence:steps"

    def inputs(self, *, combined=False):
        variants = [("chosen", ["source", "prior"] if combined else ["source"]), ("other", ["source"])]
        proposals = [{
            "id": ident, "task_ref": self.task["task_ref"], "label": ident, "mechanism_key": ident,
            "target_location": "Field update", "rationale": "The residual gives an update signal.",
            "adaptation": "Bound the state", "expected_effect": "Lower error", "primary_risk": "State loss",
            "reason": "Relevant operation", "target_basis": {"reason": "Requested setting"},
            "sources": [{"method_ref": self.ref("Method", paper + "#update"), "operation": "Residual update",
                         "evidence_ids": [self.eid(paper)]} for paper in papers],
            "condition_checks": [{"constraint_id": "state-bound", "original": self.original, "adapted": {
                "status": "unknown", "reason": "Bounded state variant is untested.", "change": "Cap state."
            }}], "prior_work": {"retrieval_indices": [], "conclusion": "unresolved", "checked": [], "gaps": []},
        } for ident, papers in variants]
        stage1 = screen_candidates(self.task, self.material, proposals)
        selection = select_candidates(stage1, {"candidate_set_ref": stage1["candidate_set_ref"], "kind": "displayed",
                                               "positions": [1], "turn_id": "choose", "user_text": "First",
                                               "decided_at": "2026-12-11T17:00:00-05:00"})
        draft = {
            "candidate_ref": selection["candidate_refs"][0],
            "source_facts": [
                {"id": paper, "method_ref": self.ref("Method", paper + "#update"),
                 "kind": "operation", "statement": "Update using the residual.", "scope": "Original setting",
                 "evidence_ids": [self.eid(paper)]}
                for paper in variants[0][1]
            ],
            "mappings": [
                {"id": paper, "source_fact_ids": [paper], "target_object": "Current field", "action": "adapt",
                 "implementation": "Bound the residual update state.", "reason": "The target limits state.",
                 "constraint_ids": ["state-bound"], "hypothesis_ids": ["h-state"],
                 "failure_condition": "Missing-cell error increases."}
                for paper in variants[0][1]
            ],
            "steps": ["Compute the residual on the observed cells.", "Retain at most eight live state cells."],
            "condition_checks": [{"constraint_id": "state-bound", "original": self.original,
                                  "adapted": {"status": "unknown", "basis": "untested", "change": "Cap state.",
                                              "reason": "Proposed allocation has not been observed."}}],
            "hypotheses": [{"id": "h-state", "statement": "Eight live cells retain useful information.",
                            "expected_effect": "Lower missing-cell error", "failure_condition": "Error increases.",
                            "priority": "critical"}],
        }
        return stage1, selection, deepcopy(draft)

    def search(self, stage1, selection, draft, terms=("bounded residual on sparse mountain stations",)):
        draft["prior_work"] = {"retrieval": search_adaptation_prior_work(
            stage1, selection, self.material, self.library, draft, "Is this specific update already used here?",
            {"terms": list(terms)}, limit=2,
        )}

    def test_ready_keeps_original_conflict_and_bounded_empty_search(self):
        stage1, selection, draft = self.inputs()
        self.search(stage1, selection, draft)
        adaptation = build_adaptation(stage1, selection, self.material, draft)
        self.assertEqual(adaptation["status"], "ready_for_design")
        self.assertEqual(adaptation["target"], self.target)
        self.assertEqual(adaptation["hard_constraints"], [self.limit])
        row = adaptation["condition_checks"][0]
        self.assertEqual((row["screening"]["status"], row["original"]["status"], row["adapted"]["status"]),
                         ("conflict", "conflict", "unknown"))
        self.assertEqual(adaptation["hypotheses"][0]["status"], "untested")
        self.assertEqual(adaptation["prior_work"]["conclusion"], "no_match")
        self.assertEqual(adaptation["prior_work"]["retrieval"]["search"]["scope"]["matched_families_before_limit"], 0)
        self.assertEqual(validate_adaptation(stage1, selection, adaptation), adaptation)
        self.assertEqual(build_adaptation(stage1, selection, self.material, draft, previous=adaptation), adaptation)
        draft["hypotheses"][0]["expected_effect"] = "Lower error at both tested masks"
        revised = build_adaptation(stage1, selection, self.material, draft, previous=adaptation)
        self.assertEqual(revised["previous_adaptation_ref"], adaptation["adaptation_ref"])
        self.assertEqual(revised["adaptation_ref"]["revision"], 2)
        self.assertEqual(revised["hypotheses"][0]["id"], "h-state")
        revised["steps"].append("Undocumented step")
        with self.assertRaisesRegex(ValueError, "stored revision"):
            validate_adaptation(stage1, selection, revised)

    def test_selection_gates_search_and_build_and_view_gates_resume(self):
        stage1, selection, draft = self.inputs()
        self.search(stage1, selection, draft)
        adaptation = build_adaptation(stage1, selection, self.material, draft)
        changed = select_candidates(stage1, {**selection["decision"], "positions": [2]})
        with self.assertRaisesRegex(ValueError, "selected candidate"):
            self.search(stage1, changed, draft)
        with self.assertRaises(ValueError):
            build_adaptation(stage1, None, self.material, draft)
        with self.assertRaisesRegex(ValueError, "selected candidate"):
            validate_adaptation(stage1, changed, adaptation)
        with self.assertRaisesRegex(ValueError, "active source view changed"):
            validate_adaptation(stage1, selection, adaptation, current_view_id="new-withdrawal-view")

    def test_prior_work_requires_current_variant_and_pinned_reading(self):
        stage1, selection, draft = self.inputs()
        self.search(stage1, selection, draft, terms=("masked field",))
        partial = build_adaptation(stage1, selection, self.material, draft)
        self.assertEqual(partial["prior_work"]["conclusion"], "unresolved")
        self.assertEqual(partial["prior_work"]["readings"][0]["status"], "not_read")
        comparison = {"relation": "same_application", "operation": "Bounded residual update",
                      "target": "Masked fields", "conditions": "Only current samples",
                      "difference": "The controlled target uses the same operation and input semantics."}
        reading = {"work_id": "prior", "status": "metadata_only", "reason": "Read title", "comparison": comparison}
        draft["prior_work"]["readings"] = [reading]
        with self.assertRaisesRegex(ValueError, "actual pinned-original"):
            build_adaptation(stage1, selection, self.material, draft)
        reading.update(status="original_read", reason="Checked methods page", original={
            **self.pin("prior"), "sha256": self.pin("source")["sha256"], "page": 2, "locator": "Methods page 2",
        })
        with self.assertRaisesRegex(ValueError, "pinned version"):
            build_adaptation(stage1, selection, self.material, draft)
        reading["original"]["sha256"] = self.pin("prior")["sha256"]
        adaptation = build_adaptation(stage1, selection, self.material, draft)
        self.assertEqual(adaptation["prior_work"]["conclusion"], "same_application")
        draft["steps"].append("Change the proposed operation")
        with self.assertRaisesRegex(ValueError, "proposed variant"):
            build_adaptation(stage1, selection, self.material, draft)

    def test_scope_and_evidence_checks_are_independent(self):
        stage1, selection, draft = self.inputs()
        self.search(stage1, selection, draft)
        draft["source_facts"][0]["evidence_ids"] = [self.eid("prior")]
        with self.assertRaisesRegex(ValueError, "does not belong"):
            build_adaptation(stage1, selection, self.material, draft)
        draft["source_facts"][0]["evidence_ids"] = [self.eid("source")]
        draft["condition_checks"][0]["original"]["observation"]["scope"] = "different hardware"
        with self.assertRaisesRegex(ValueError, "must be unknown"):
            build_adaptation(stage1, selection, self.material, draft)
        draft["condition_checks"][0]["original"]["status"] = "unknown"
        draft["condition_checks"][0]["adapted"].pop("change")
        with self.assertRaisesRegex(ValueError, "addressing original conflict"):
            build_adaptation(stage1, selection, self.material, draft)
        draft["condition_checks"][0]["adapted"]["change"] = "Keep no more than eight live cells."
        draft["target"] = {**self.target, "input": "Future cells"}
        with self.assertRaisesRegex(ValueError, "frozen task"):
            build_adaptation(stage1, selection, self.material, draft)

    def test_joint_checks_interaction_and_fatal_counterevidence(self):
        stage1, selection, draft = self.inputs(combined=True)
        self.search(stage1, selection, draft)
        with self.assertRaisesRegex(ValueError, "shared premise"):
            build_adaptation(stage1, selection, self.material, draft)
        joint = {"id": "shared-live-bound", "method_refs": [fact["method_ref"] for fact in draft["source_facts"]],
                 "interface": "Both components hold state across the update.",
                 "joint_premise": "The state buffers can coexist under the total limit.",
                 "interaction_cost": "Simultaneous live cells count against the same bound.",
                 "status": "unknown", "basis": "untested", "reason": "Separate use leaves peak occupancy open.",
                 "hypothesis_ids": ["h-state"], "failure_condition": "The live state union exceeds eight cells."}
        draft["joint_checks"] = [joint]
        self.search(stage1, selection, draft)
        ready = build_adaptation(stage1, selection, self.material, draft)
        self.assertEqual(ready["joint_checks"][0]["status"], "unknown")

        joint.update(status="conflict", basis="by_design",
                     reason="Both components require four disjoint persistent cells plus a scratch cell.")
        draft.pop("prior_work")
        draft["next_options"] = [{"action": "revise_adaptation", "reason": "Try serializing the two updates."}]
        blocked = build_adaptation(stage1, selection, self.material, draft, previous=ready)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["blockers"][0]["kind"], "joint_premise")
        self.assertEqual(validate_adaptation(stage1, selection, blocked)["status"], "blocked")

        draft.pop("joint_checks")
        draft["counterevidence"] = [{"id": "invalid-interface", "reason": "New evidence rules out this input shape.",
                                     "evidence_ids": [self.eid("prior")]}]
        blocked = build_adaptation(stage1, selection, self.material, draft, previous=blocked)
        self.assertEqual(blocked["blockers"][0]["kind"], "counterevidence")

    def test_a_scope_change_is_saved_as_an_optional_branch(self):
        stage1, selection, draft = self.inputs()
        draft["scope_change"] = "Use a future window as a distinct offline task."
        adaptation = build_adaptation(stage1, selection, self.material, draft)
        self.assertEqual(adaptation["status"], "alternate_scope")
        self.assertEqual(adaptation["target"], self.target)


if __name__ == "__main__":
    unittest.main()
