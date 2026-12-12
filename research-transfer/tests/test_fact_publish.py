"""Publish real compatibility packages and reopen through independent readers."""

from contextlib import closing, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from facts_fixture import (A, B, METHOD_QUALITY, PASSAGES, SCRIPTS, accept, attach_relation, dependency,
                           evidence, human_action, make_pack, method, minimal, prepare_source,
                           quantitative, submit, work_at)

from fact_ledger import PILOT, read_authoring
from fact_review import record_review
from fact_validation import v1_item
from graph import read_graph
from library import Library, open_release, read_db
from live_sync import LiveSync
from paper_catalog import PaperCatalog
from records import canonical, fingerprint, strict_loads
from route_evidence import resolve_evidence
from source_conflicts import record_conflict
from server import Atlas
from sources import write_json
from verify_library import clean_client, run as run_clean


class PublishingTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pack = make_pack(self.root)
        self.workspace = self.root / "author"
        self.work = work_at(self.pack, self.workspace)
        self.addCleanup(self.work.db.close)
        self.relate = shutil.which(os.environ.get("RELATE_BIN", "relate"))
        self.assertIsNotNone(self.relate, "Offline integration requires the local Relate 1.1.0 binary")

    def cli(self, *commands, pack=None, workspace=None):
        result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "run.py"),
                                 "--pack", str(pack or self.pack), "--workspace", str(workspace or self.workspace),
                                 "--relate", self.relate, *commands], capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def publish(self, name, *, pack=None, workspace=None):
        output = self.root / (name + ".zip")
        result = self.cli("publish-pack", "--version", name, "--cutoff", "2026-12-05", "--output", str(output),
                          pack=pack, workspace=workspace)
        return output, result

    def library(self, archive):
        context = open_release(archive)
        directory, manifest = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return Library(directory, manifest, None)

    def test_version_source_conflict_survives_catalog_and_reviewed_projection(self):
        doc = prepare_source(self.work, A)
        draft = quantitative(A, doc)
        result = submit(self.work, draft)
        rev = result["fact_revision_id"]
        disputed = human_action(self.work, rev, "f11", decision="disputed")
        self.assertIn("f11", [item["id"] for item in draft["items"]])
        declaration = {
            "status": "unresolved", "scope": "Trial A latency difference against Control",
            "statements": [
                {"anchor": "e-prose-one", "locator": "Results paragraph", "needle": "improved by 5 ms",
                 "statement": PASSAGES["e-prose-one"]},
                {"anchor": "e-control", "locator": "Trial A Control row", "needle": "Latency 16 ms",
                 "statement": PASSAGES["e-control"]},
            ],
        }
        with self.work.transaction():
            ordinary = record_review(self.work.db, disputed)
        request = {"paper_id": A, "version": "v1", "source_sha256": doc["sha256"],
                   "review_token": ordinary["review_token"], "scope": declaration["scope"],
                   "statements": declaration["statements"]}
        with self.assertRaisesRegex(ValueError, "explicitly declare"):
            with self.work.transaction():
                record_conflict(self.work.db, request, self.work.sources)
        with self.work.transaction():
            accepted = record_review(self.work.db, {**disputed, "context_id": "separate-source-review",
                                                   "source_conflicts": [declaration]})
        request["review_token"] = accepted["review_token"]
        with self.assertRaisesRegex(ValueError, "differs from"):
            with self.work.transaction():
                record_conflict(self.work.db, {**request, "version": "v2"}, self.work.sources)
        with self.assertRaisesRegex(ValueError, "differs from"):
            with self.work.transaction():
                record_conflict(self.work.db, {**request, "source_sha256": "0" * 64}, self.work.sources)
        with self.work.transaction():
            conflict_id = record_conflict(self.work.db, request, self.work.sources)
            self.assertEqual(conflict_id, record_conflict(self.work.db, request, self.work.sources))
        catalog_pack, _ = self.publish("conflict-catalog")
        entry = self.library(catalog_pack).paper(A)
        self.assertEqual(entry["review_status"], "catalog_only")
        self.assertTrue(entry["source_conflict"])
        self.assertEqual(entry["source_conflicts"][0]["id"], conflict_id)
        self.assertEqual(len(PaperCatalog(catalog_pack, {}, set()).paper(A, "zh")["source_conflicts"]), 1)

        accept(self.work, result, decisions={"f11": "disputed"})
        reviewed_pack, _ = self.publish("conflict-reviewed", pack=catalog_pack)
        library = self.library(reviewed_pack)
        self.assertEqual(library.paper(A)["review_status"], "reviewed")
        self.assertEqual(library.paper(A)["source_conflicts"], entry["source_conflicts"])
        self.assertTrue(library.paper(A)["source_conflict"])
        self.assertFalse(library.paper(B)["source_conflict"])
        self.assertNotIn("f11", [item["id"] for item in library.records[A]["findings"]])
        self.assertFalse(any(ref["id"].endswith("conflict-0") for ref in library.witnesses.values()))

        self.cli("pin-paper", A, "--version", "v2", "--branch", "Scheduling", pack=reviewed_pack)
        next_work = work_at(self.pack, self.workspace)
        self.addCleanup(next_work.db.close)
        future = prepare_source(next_work, A)
        accept(next_work, submit(next_work, minimal(A, future)))
        next_pack, _ = self.publish("new-edition", pack=reviewed_pack)
        self.assertFalse(self.library(next_pack).paper(A)["source_conflict"])

    def legacy(self):
        source = prepare_source(self.work, A)
        data = minimal(A, source)
        values = {item["id"]: item for item in data["items"]}
        record = {"schema_version": "0.1", "paper_id": A,
                  "document": {key: source[key] for key in ("url", "version")},
                  "methods": [v1_item(values["m2"])], "findings": [v1_item(values["f2"])],
                  "unknowns": [v1_item(values["u2"])], "relationships": [],
                  "evidence": [v1_item(values[key]) for key in ("e-core", "e-limit")]}
        receipt = {"paper_id": A, "review_token": submit(self.work, record)["review_token"],
                   "decision": "verified", "reviewer": "Original reviewer", "note": "Original locked review."}
        path = self.root / "legacy.jsonl"
        path.write_text(canonical(receipt) + "\n")
        with redirect_stdout(StringIO()):
            self.work.review(path)
        return self.publish("legacy-base")[0]

    def test_pin_pending_issue_and_candidate_keep_base_then_withdraw(self):
        archive = self.legacy()
        base = self.library(archive)
        personal = self.root / "personal"
        self.cli("pin-paper", A, "--version", "v2", "--branch", "Changed", pack=archive, workspace=personal)
        pinned, _ = self.publish("pinned-base", pack=archive, workspace=personal)
        pinned = self.library(pinned)
        self.assertEqual(pinned.original_jobs[A], base.original_jobs[A])
        self.assertEqual(pinned.base_catalog[A]["version"], "v1")
        self.assertEqual(pinned.base_catalog[A]["branch"], "Scheduling")
        self.assertEqual(pinned.witnesses, base.witnesses)

        work = work_at(archive, personal, base)
        self.addCleanup(work.db.close)
        source = prepare_source(work, A)
        self.assertIn("fact_revision_id", submit(work, minimal(A, source)))
        invalid = quantitative(A, source)
        next(item for item in invalid["items"] if item["id"] == "f10-result")["measurements"][0]["units"] = "watts"
        self.assertIn("issue", submit(work, invalid))
        candidate_archive, report = self.publish("candidate-base", pack=archive, workspace=personal)
        candidate = self.library(candidate_archive)
        self.assertEqual(report["ledger_extensions"]["mode"], PILOT)
        self.assertEqual(candidate.original_jobs[A], base.original_jobs[A])
        self.assertEqual(candidate.witnesses, base.witnesses)
        live = LiveSync(base, [personal], self.relate, Atlas, {})
        old = live.state.graph
        self.assertEqual(old.atlas.papers[A]["version"], "v1")

        withdrawal = self.root / "withdraw.json"
        write_json(withdrawal, {"paper_id": A, "entity_type": "revision", "entity_id": A,
                               "fact_revision_id": base.receipts[A]["record_token"],
                               "reviewer": "Offline authority", "reason": "Reopened the original proof."})
        self.cli("fact-withdraw", "--file", str(withdrawal), pack=archive, workspace=personal)
        current = live.state
        self.assertNotIn(A, current.graph.atlas.papers)
        self.assertIsNone(current.atlas_at(old.revision))
        self.assertEqual(current.catalog.paper(A, "en")["methods"], [])
        withdrawn, _ = self.publish("withdrawn-base", pack=archive, workspace=personal)
        reopened = self.library(withdrawn)
        self.assertEqual(reopened.paper(A)["review_status"], "catalog_only")
        self.assertEqual(reopened.paper(A)["evidence"], [])
        self.assertFalse(any(key.startswith(A + "@") for key in
                             read_graph(self.relate, reopened.directory / "pilot.rl")[0]["documents"]))
        derived, _ = self.publish("withdrawn-derived", pack=withdrawn, workspace=self.root / "empty")
        self.assertEqual(self.library(derived).withdrawals, reopened.withdrawals)
        self.assertIn(A, base.records)

    def test_formal_revision_replaces_catalog_document_and_graph_together(self):
        archive = self.legacy()
        base = self.library(archive)
        personal = self.root / "personal"
        self.cli("pin-paper", A, "--version", "v2", "--branch", "Replacement", pack=archive, workspace=personal)
        work = work_at(archive, personal, base)
        self.addCleanup(work.db.close)
        source = prepare_source(work, A)
        revision = accept(work, submit(work, minimal(A, source)))
        output, _ = self.publish("approved-v2", pack=archive, workspace=personal)
        selected = self.library(output)
        self.assertEqual(selected.base_catalog[A]["version"], "v2")
        self.assertEqual(selected.documents[A]["version"], "v2")
        self.assertEqual(selected.base_catalog[A]["branch"], "Replacement")
        self.assertEqual(selected.projection_receipts[A]["fact_revision_id"], revision)
        nodes, _ = read_graph(self.relate, selected.directory / "pilot.rl")
        self.assertTrue(all(row["version"] == "v2" for row in nodes["documents"].values()))
        self.assertTrue(all(row["version"] == "v2" for row in selected.witnesses.values()))

    def test_fixed_point_resigns_and_reopens_in_clean_reader(self):
        doc_a, doc_b = (prepare_source(self.work, pid) for pid in (A, B))
        left = minimal(A, doc_a, expanded=True)
        quantitative_items = quantitative(A, doc_a)["items"]
        present = {item["id"] for item in left["items"]}
        left["items"].extend(item for item in quantitative_items if item["id"] not in present)
        left["items"].extend([
            {"id": "baseline", "kind": "baseline_characterization", "evidence_ids": ["e-main"]},
            {"id": "mechanism", "kind": "within_paper_mechanism", "evidence_ids": ["e-core"], "scope_ref": "m2"},
        ])
        left["items"].append({"id": "old-shared", "kind": "relation", "v1": {
            "kind": "USES_MECHANISM", "subject": A + "#m2", "object": "mechanism:readiness",
            "scope": "Within-paper observation", "label": "Readiness",
            "evidence": [{"paper_id": A, "id": "e-core", "role": "mechanism"}],
        }})
        left["dependencies"].append(dependency("old-shared", "e-core"))
        revision = accept(self.work, submit(self.work, left))
        right = minimal(B, doc_b)
        attach_relation(right, "ties-first", A, revision, "m1", "f1", "e-main")
        attach_relation(right, "ties-second", A, revision, "m2", "f2", "e-external")
        accept(self.work, submit(self.work, right))
        initial, _ = self.publish("before-dispute")
        initial_library = self.library(initial)
        self.assertEqual(initial_library.manifest["counts"]["relations"], 2)
        self.assertEqual(initial_library.manifest["counts"]["mechanisms"], 0)
        with self.work.transaction():
            record_review(self.work.db, human_action(self.work, revision, "f1", decision="disputed",
                                                     context="second-independent-reading"))

        output, report = self.publish("facts-only-pilot")
        with clean_client(output, Path(self.relate)) as (client, installed, command, environment):
            readout = strict_loads(run_clean([*command, "paper", A], environment, client))
            self.assertEqual([item["id"] for item in readout["methods"]], [A + "#m2"])
            self.assertEqual(readout["methods"][0]["quality"], METHOD_QUALITY)
            self.assertTrue(any(item["id"] == A + "#evidence:e-external" for item in readout["evidence"]))
            self.assertTrue(readout["evidence"])
            reopened = self.library(installed)
            nodes, edges = read_graph(self.relate, installed / "pilot.rl")
            self.assertEqual(set(nodes["methods"]), {A + "#m2", B + "#m2"})
            self.assertEqual(set(nodes["findings"]), {A + "#finding:f2", B + "#finding:f2", A + "#finding:f10-result"})
            self.assertEqual(len(nodes["relations"]), 1)
            assertion, = nodes["relations"].values()
            provenance = strict_loads(assertion["review_provenance"])
            self.assertEqual(provenance["item_id"], "ties-second")
            self.assertTrue(provenance["reviews"])
            self.assertEqual(nodes["mechanisms"], {})
            self.assertEqual(reopened.records[A]["unknowns"], [v1_item(next(i for i in left["items"] if i["id"] == "u2"))])
            self.assertEqual(reopened.documents[A]["index_sha256"], doc_a["index_sha256"])
            self.assertEqual(set(nodes["evidence"]), set(reopened.witnesses))
            self.assertTrue(any(edge[2] == A + "#evidence:e-external" for edge in edges))
            for dropped in ("e-main", "e-dead", "e-unused", "e-prose-one", "e-prose-two", "e-control"):
                self.assertNotIn(A + "#evidence:" + dropped, reopened.witnesses)
            receipt = reopened.projection_receipts[A]
            token = fingerprint([reopened.records[A], doc_a["sha256"], doc_a["index_sha256"]])
            self.assertEqual(receipt["projected_record_token"], token)
            self.assertNotEqual(initial_library.receipts[A]["record_token"], token)
            self.assertEqual(reopened.receipts[A]["review"]["review_token"], token)
            self.assertEqual(reopened.receipts[A]["review"]["kind"], "derived_projection")
            self.assertEqual(receipt["items"]["setup"]["kind"], "setting")
            self.assertEqual(receipt["reasons"]["f11"], "unresolved_source_dispute")
            self.assertEqual(receipt["reasons"]["f12"], "unresolved_source_dispute")
            self.assertEqual(receipt["items"]["m2"]["method_uid"], "persistent-m2")
            self.assertEqual(reopened.mode, PILOT)
            with closing(read_db(installed / "progress.sqlite3")) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("SELECT count(*) FROM projection_receipts").fetchone(), (2,))
            relocated = self.root / "relocated-sources"
            shutil.copytree(self.work.sources, relocated)
            for eid, witness in reopened.witnesses.items():
                doc = nodes["documents"][witness["document_id"]]
                matched = resolve_evidence(witness, {**doc, "paper_id": witness["paper_id"]},
                                           reopened.documents[witness["paper_id"]], relocated)
                self.assertEqual(matched["verification"], "verified", eid)
            r3 = reopened.r3(self.relate, A + "#m2", 3, B + "#m2", "cross-branch")
            question = {"question_id": "pilot-scope", "question": "Is latency known for this route?",
                        "target_method_id": A + "#m2", "candidate_method_id": B + "#m2",
                        "dimensions": [{"id": "latency", "requirement": "Check the latency", "required": True,
                                        "checks": [{"id": "latency-limit", "method_id": A + "#m2", "field": "Latency",
                                                    "unit": "ms", "scope": {"statistic": "p50"}, "op": "le", "expected": 20}]}]}
            self.assertEqual(reopened.r4(self.relate, question, r3)["status"], "unknown")
            question.update(reviewed_documents={A: doc_a["sha256"]}, annotations=[{
                "candidate_method_id": B + "#m2", "check_id": "latency-limit", "evidence_ids": [A + "#evidence:e-prose-one"],
                "evidence_scope": "method_paper_experiment",
            }])
            with self.assertRaisesRegex(ValueError, "Missing reviewed supplement method"):
                reopened.r4(self.relate, question, r3)
            out = os.environ.get("BLOCK1_ARTIFACT_DIR")
            if out:
                destination = Path(out)
                destination.mkdir(parents=True, exist_ok=True)
                zip_path = destination / output.name
                shutil.copyfile(output, zip_path)
                write_json(destination / "publish-reopen.json",
                           {"publication": {**report, "output": str(zip_path)}, "clean_read_only_reopen": True,
                            "verified_evidence": len(reopened.witnesses), "sqlite_integrity": "ok",
                            "projection_receipts": len(reopened.projection_receipts), "published_methods": sorted(nodes["methods"]),
                            "published_findings": sorted(nodes["findings"]), "removed_disputed_evidence": True,
                            "relation_item": provenance["item_id"], "derived_token": token,
                            "previous_token": initial_library.receipts[A]["record_token"], "r4_rejected_disputed_span": True})

    def test_v1_needle_that_omits_the_printed_value_cannot_publish_that_finding(self):
        doc = prepare_source(self.work, A)
        data = quantitative(A, doc)
        item = next(item for item in data["items"] if item["id"] == "e-fast")
        item["v1_projection_needle"] = "Trial A Fast"
        result = submit(self.work, data)
        self.assertEqual(next(row for row in result["evidence_checks"] if row["id"] == "e-fast")["matched"], False)
        accept(self.work, result)
        archive, _ = self.publish("table-title-only")
        library = self.library(archive)
        self.assertEqual([item["id"] for item in library.records[A]["findings"]], ["f2"])
        self.assertEqual(library.projection_receipts[A]["reasons"]["e-fast"], "v1_evidence_unavailable")

    def test_any_complete_required_group_can_support_a_method(self):
        doc = prepare_source(self.work, A)
        data = minimal(A, doc, expanded=True)
        data["dependencies"].extend([dependency("m2", "f1", group="partial"),
                                     dependency("m2", "e-core", group="partial")])
        data["dependencies"] = [dep for dep in data["dependencies"]
                                if not (dep["item_id"] == "m1" and dep["target"]["item_id"] == "f1")]
        data["dependencies"].extend([dependency("m1", "f1"), dependency("m1", "e-core")])
        accept(self.work, submit(self.work, data), decisions={"f1": "disputed"})
        archive, _ = self.publish("required-groups")
        self.assertEqual([item["id"] for item in self.library(archive).records[A]["methods"]], ["m2"])

    def test_authoritative_item_withdrawal_prunes_dependent_relations(self):
        doc_a, doc_b = (prepare_source(self.work, pid) for pid in (A, B))
        revision = accept(self.work, submit(self.work, minimal(A, doc_a, expanded=True)))
        right = minimal(B, doc_b)
        attach_relation(right, "ties-first", A, revision, "m1", "f1", "e-main")
        accept(self.work, submit(self.work, right))
        archive, _ = self.publish("before-item-withdrawal")
        with self.work.transaction():
            self.work.withdraw({"paper_id": A, "entity_type": "item", "entity_id": "f1", "fact_revision_id": revision,
                                "reviewer": "Offline authority", "reason": "Withdrawn measurement support"})
        output, _ = self.publish("item-withdrawal")
        base = self.library(archive)
        reopened = self.library(output)
        self.assertEqual([m["id"] for m in reopened.records[A]["methods"]], ["m2"])
        self.assertEqual(reopened.manifest["counts"]["relations"], 0)
        self.assertEqual(reopened.projection_receipts[A]["reasons"]["f1"], "withdrawn")
        live = LiveSync(base, [self.workspace], self.relate, Atlas, {})
        self.assertEqual([m["id"] for m in live.state.graph.atlas.papers[A]["methods"]], [A + "#m2"])
        self.assertEqual(live.state.graph.atlas.data["relations"], [])

    def test_circular_claims_without_grounded_backing_are_catalog_only(self):
        doc = prepare_source(self.work, A)
        data = minimal(A, doc)
        for item in data["items"]:
            if item["kind"] == "evidence":
                item["support"] = "locator_only"
        data["items"].append(method("m1", "e-core"))
        data["dependencies"] = [dependency("m1", "m2"), dependency("m2", "m1")]
        accept(self.work, submit(self.work, data))
        archive, _ = self.publish("circular")
        library = self.library(archive)
        self.assertEqual(library.paper(A)["review_status"], "catalog_only")
        self.assertEqual(library.projection_receipts[A]["reasons"]["m1"], "no_grounded_backing")
        self.assertEqual(library.projection_receipts[A]["reasons"]["m2"], "no_grounded_backing")

    def test_legacy_minimum_downgrades_whole_paper_and_keeps_author_facts_and_reason(self):
        doc = prepare_source(self.work, A)
        data = minimal(A, doc)
        data["dependencies"] = [dependency("m2", "e-core")]
        revision = accept(self.work, submit(self.work, data), decisions={"f2": "disputed"})
        archive, _ = self.publish("catalog-only")
        library = self.library(archive)
        self.assertEqual(library.paper(A)["review_status"], "catalog_only")
        self.assertEqual(library.projection_receipts[A]["catalog_only_reason"], "v1_minimum_method_finding_evidence")
        self.assertNotIn(A, library.records)
        self.assertEqual(read_authoring(self.workspace).facts[A].revision_id, revision)
        self.assertEqual(read_authoring(self.workspace).facts[A].reviews["m2"]["full_audit"]["decision"], "verified")
        saved = self.work.db.execute("SELECT receipt_data FROM projection_receipts WHERE paper_id=?", (A,)).fetchone()
        self.assertEqual(strict_loads(saved[0])["catalog_only_reason"], "v1_minimum_method_finding_evidence")

    def test_optional_benefit_is_removed_or_queued_for_semantic_revision(self):
        doc = prepare_source(self.work, A)
        data = minimal(A, doc, expanded=True)
        data["items"].extend([method("m3", "e-alt", operation="The fallback always improves latency."), evidence("e-alt")])
        data["dependencies"].extend([dependency("m2", "f1", role="optional"), dependency("m3", "e-alt"),
                                     dependency("m3", "f1", role="optional", affects=True)])
        revision = accept(self.work, submit(self.work, data), decisions={"f1": "disputed"})
        archive, _ = self.publish("optional-benefit")
        library = self.library(archive)
        item = library.records[A]["methods"][0]
        self.assertEqual(item, v1_item(data["items"][0]))
        receipt = library.projection_receipts[A]
        self.assertEqual(receipt["pending_semantic_revision_items"], ["m3"])
        self.assertEqual(receipt["reasons"]["m3"], "claim_narrowing_requires_review")
        revisions = self.work.db.execute("SELECT status,validation_data FROM fact_revisions ORDER BY submitted_at").fetchall()
        self.assertEqual([row["status"] for row in revisions], ["active_approved", "candidate"])
        pending = strict_loads(revisions[1]["validation_data"])
        self.assertEqual(pending["based_on"], revision)
        self.assertEqual(pending["item_ids"], ["m3"])
