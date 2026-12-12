"""Reconcile synthetic session logs without launching a desktop or provider."""

from copy import deepcopy
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from facts_fixture import A, accept, dependency, human_action, make_pack, measurement, minimal, prepare_source, quantitative, work_at

from fact_attempts import usage_report
from fact_desktop import reconcile, register_dispatch, register_plan
from fact_ledger import head, read_authoring, read_revision, utc_now
from fact_review import approved_item, approve_facts, record_review, review_inputs, slot_premises
from records import canonical
from release_graph import select_release
from sources import digest, write_json


class DesktopReceiptsTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / "author"
        self.work = work_at(make_pack(self.root), self.workspace)
        self.addCleanup(self.work.db.close)
        self.doc = prepare_source(self.work, A)
        self.skill = self.root / "SKILL.md"
        self.skill.write_text("Assigned source reading instructions.")
        self.sessions = self.root / "sessions" / "2026" / "12" / "05"
        self.sessions.mkdir(parents=True)
        self.files = {str(path): digest(path.read_bytes())
                      for path in (self.skill, self.work.sources / self.doc["read"])}

    def plan(self, role="s1_base", *, revision=None, model="gpt-6.2-sol", scope=None, retry=None):
        spec = {"context_root": str(self.root), "role": role, "paper_id": A, "revision_id": revision,
                "model": model, "effort": "low", "skill": str(self.skill), "files": self.files,
                "instructions": "Use the sealed evidence and return the requested result."}
        if revision is None:
            spec["source_version_id"] = head(self.work.db, A)["source_version_id"]
        if scope:
            fact = read_revision(self.work.db, revision)
            spec["scope"] = {item: review_inputs(fact, item) for item in scope}
        with self.work.transaction():
            return register_plan(self.work.db, spec, retry_of=retry)

    def dispatch(self, plan, context=None):
        context = context or str(uuid4())
        with self.work.transaction():
            register_dispatch(self.work.db, attempt_id=plan["attempt_id"], context_id=context,
                              created_new=True, preview=plan["prompt"])
        return context

    def complete(self, plan, context, result, *, rogue_path=None, aborted=False, other_model=None):
        output = Path(plan["output"])
        write_json(output, result)
        started = utc_now()
        turn = "turn-" + context
        events = [
            {"type": "session_meta", "payload": {"id": context, "originator": "Codex Desktop",
                                                 "cwd": str(self.root), "parent_thread_id": None}},
            {"type": "turn_context", "payload": {"turn_id": turn, "model": other_model or plan["model"],
                                                "effort": plan["effort"]}},
            {"type": "event_msg", "timestamp": started, "payload": {"type": "task_started", "turn_id": turn}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                   "content": [{"text": plan["prompt"]}]}},
            {"type": "response_item", "payload": {"type": "function_call", "namespace": "functions",
                                                   "name": "exec_command",
                                                   "arguments": canonical({"cmd": "cat " + shlex.quote(str(self.skill)),
                                                                            "login": False})}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch",
                                                   "input": f"*** Begin Patch\n*** Add File: {output}\n+{{}}\n*** End Patch"}},
            {"type": "token_usage_record", "payload": {
                "turn_token_usage": {"input_tokens": 30, "cached_input_tokens": 4, "output_tokens": 10,
                                     "reasoning_output_tokens": 3, "total_tokens": 40}}},
        ]
        if rogue_path:
            events.append({"type": "event_msg", "payload": {"type": "item_completed",
                           "item": {"type": "CommandExecution", "command": ["cat", rogue_path]}}})
        events.append({"type": "event_msg", "timestamp": utc_now(),
                       "payload": {"type": "turn_aborted" if aborted else "task_complete", "duration_ms": 2}})
        path = self.sessions / ("rollout-" + context + ".jsonl")
        path.write_text("".join(canonical(row) + "\n" for row in events))
        with self.work.transaction():
            return reconcile(self.work.db, plan["attempt_id"], self.root / "sessions")

    def submitted(self, data):
        plan = self.plan()
        receipt = self.complete(plan, self.dispatch(plan), data)
        self.assertEqual(receipt["status"], "verified", receipt)
        return self.work.submit_fact_draft(A, data, writer_attempt=plan["attempt_id"])

    def test_fresh_registration_reconciles_and_retries_same_input_once(self):
        plan = self.plan()
        self.assertEqual(plan, self.plan())
        context = self.dispatch(plan)
        with self.work.transaction():
            result = reconcile(self.work.db, plan["attempt_id"], self.root / "sessions")
        self.assertEqual(result["status"], "pending_reconciliation")
        with self.assertRaisesRegex(ValueError, "reconciled failure"):
            self.plan(retry=plan["attempt_id"])
        failed = self.complete(plan, context, minimal(A, self.doc), aborted=True)
        self.assertEqual(failed["status"], "failed")
        retry = self.plan(retry=plan["attempt_id"])
        self.assertEqual(retry, self.plan(retry=plan["attempt_id"]))
        self.assertNotEqual(plan["output"], retry["output"])
        with self.assertRaisesRegex(ValueError, "cannot be reused"):
            self.dispatch(retry, context)
        result = self.complete(retry, self.dispatch(retry), minimal(A, self.doc))
        self.assertEqual(result["status"], "verified", result)
        counts = usage_report(self.work.db)["groups"]
        self.assertEqual(counts["failure_retry"]["desktop_chats"], 2)
        self.assertEqual(counts["failure_retry"]["non_cached_tokens"], 52)
        self.assertEqual(counts["failure_retry"]["total_tokens"], 80)
        self.assertEqual(counts["production"]["total_tokens"], 0)

    def test_unassigned_history_read_and_route_mismatch_reject_attestation(self):
        plan = self.plan()
        result = self.complete(plan, self.dispatch(plan), minimal(A, self.doc),
                               rogue_path=str(self.root / "historical" / "draft.json"),
                               other_model="gpt-6.1-terra")
        self.assertEqual(result["status"], "rejected")
        self.assertIn("Read outside the assigned files", result["problems"])
        self.assertIn("Observed model or effort differs from the dispatch", result["problems"])

    def test_heterogeneous_desktop_receipt_with_stale_head_is_history_only(self):
        data = minimal(A, self.doc)
        old = self.submitted(data)["fact_revision_id"]
        with self.assertRaisesRegex(ValueError, "heterogeneous"):
            self.plan("full_audit", revision=old, scope=["m2"])
        plan = self.plan("full_audit", revision=old, model="gpt-6.1-terra", scope=["m2"])
        context = self.dispatch(plan)
        action = human_action(self.work, old, "m2")
        for field in ("reviewer_family", "reviewer", "context_id"):
            action.pop(field)
        latest = deepcopy(data)
        latest["items"][0]["v1"]["conditions"] = ["execute after readiness"]
        current = self.work.submit_fact_draft(A, latest)["fact_revision_id"]
        receipt = self.complete(plan, context, [action])
        self.assertEqual(receipt["status"], "late")
        self.assertEqual(receipt["role"], "full_audit")
        with self.work.transaction():
            result = record_review(self.work.db, {**action, "attempt_id": plan["attempt_id"]})
        self.assertEqual(result["status"], "late")
        self.assertNotEqual(old, current)
        self.assertEqual(read_revision(self.work.db, current).reviews, {})
        self.assertEqual(read_authoring(self.workspace).facts, {})

    def test_s4_patch_changes_premise_requires_new_blind_and_write_after_review(self):
        original = quantitative(A, self.doc)
        original["dependencies"].append(dependency("m2", "f10-result", role="optional"))
        parent = accept(self.work, self.submitted(original))
        patched = deepcopy(original)
        item = next(item for item in patched["items"] if item["id"] == "f10-result")
        item["measurements"] = [measurement("e-fast-b", 21, experiment_id="exp-b")]
        item["v1"].update(evidence_ids=["e-fast-b"], metrics=[{"name": "Latency", "unit": "ms", "value": 21}])
        patch = self.plan("patch", revision=parent, model="gpt-6.1-terra", scope=["f10-result"])
        self.assertEqual(self.complete(patch, self.dispatch(patch), patched)["status"], "verified")
        result = self.work.submit_fact_draft(A, patched, parent=parent, patch_items=["f10-result"],
                                             writer_attempt=patch["attempt_id"])
        child = result["fact_revision_id"]
        invalidation = result["invalidated_slots"]["f10-result:measurement:0"]
        self.assertEqual(invalidation["status"], "stale_slot_invalidated")
        self.assertNotEqual(invalidation["old"]["premise_sha256"], invalidation["new"]["premise_sha256"])
        with self.work.transaction():
            approve_facts(self.work.db, child)
        partial = read_authoring(self.workspace).facts[A]
        self.assertEqual(partial.revision_id, child)
        self.assertNotIn("m2", result["patch_changed_items"])
        self.assertTrue(approved_item(partial, "m2"))
        self.assertFalse(approved_item(partial, "f10-result"))
        projected = select_release(self.work.catalog, [(read_authoring(self.workspace), self.workspace)])
        self.assertIn("f2", projected.receipts[A]["items"])
        self.assertNotIn("f10-result", projected.receipts[A]["items"])
        with self.work.transaction():
            record_review(self.work.db, human_action(self.work, child, "f10-result", role="patch_reverify"))
        self.assertFalse(approved_item(read_revision(self.work.db, child), "f10-result"))
        blind = human_action(self.work, child, "f10-result", role="blind_numeric")
        blind["slot_premises"] = slot_premises(read_revision(self.work.db, parent).validation, "f10-result")
        with self.assertRaisesRegex(ValueError, "current premises"):
            with self.work.transaction():
                record_review(self.work.db, blind)
        blind["slot_premises"] = slot_premises(read_revision(self.work.db, child).validation, "f10-result")
        with self.work.transaction():
            record_review(self.work.db, blind)
            approve_facts(self.work.db, child)
        self.assertEqual(read_authoring(self.workspace).facts[A].revision_id, child)
        self.assertTrue(approved_item(read_revision(self.work.db, child), "f10-result"))
        retry = self.work.submit_fact_draft(A, patched, parent=parent, patch_items=["f10-result"],
                                            writer_attempt=patch["attempt_id"])
        self.assertEqual(retry["fact_revision_id"], child)
        second_edit = deepcopy(patched)
        next(item for item in second_edit["items"] if item["id"] == "f10-result")["v1"]["costs"] = ["More time"]
        second = self.work.submit_fact_draft(A, second_edit, parent=parent, patch_items=["f10-result"],
                                             writer_attempt=patch["attempt_id"])
        self.assertIn("did not attest this patch", second["issue"])
