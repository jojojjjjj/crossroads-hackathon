"""Binding regressions for exploration output."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from explore_routes import validate_synthesis


VIEW = "selected-view"
FIRST = "paper:a#update"
SECOND = "paper:b#update"
PROOF_A = "paper:a#evidence:update"
PROOF_B = "paper:b#evidence:update"
UNRELATED = "paper:b#evidence:unrelated"
ASSERTION = "relation:modifies"


def ref(kind, identifier):
    return {"kind": kind, "id": identifier, "view_id": VIEW}


def evidence_ref(identifier):
    return {"id": identifier, "view_id": VIEW}


def node(kind, identifier, paper, evidence_ids=(), status="reviewed"):
    return {"ref": ref(kind, identifier), "paper_ids": [paper], "evidence_ids": list(evidence_ids),
            "fields": {}, "review_status": status}


def witness(identifier):
    paper = identifier.split("#", 1)[0]
    return {**evidence_ref(identifier), "paper_id": paper, "document_id": f"{paper}@v1:pdf",
            "version": "v1", "sha256": "1" * 64, "source_url": "https://example.test/paper.pdf#page=2",
            "locator": "PDF page 2", "verification": "verified"}


def assertion_node(identifier, kind, subject, target, evidence_ids):
    row = node("Assertion", identifier, subject.split("#", 1)[0], evidence_ids)
    row["fields"] = {"review": "verified", "kind": kind, "subject_id": subject, "object_id": target}
    return row


def assertion_edge(kind, subject, target, assertions, evidence_by_side, status="reviewed"):
    return {"kind": kind, "subject": subject, "object": target, "assertion_ids": assertions,
            "review_status": status, "evidence_by_endpoint": [
                {"endpoint": endpoint, "evidence_ids": ids}
                for endpoint, ids in zip((subject, target), evidence_by_side)]}


class ExploreRoutesTests(unittest.TestCase):
    def setUp(self):
        self.material = {
            "schema_version": 1, "view": {"id": VIEW},
            "nodes": [node("Method", FIRST, "paper:a", [PROOF_A]),
                      node("Method", SECOND, "paper:b", [PROOF_B]),
                      node("Paper", "paper:a", "paper:a"),
                      node("Paper", "paper:b", "paper:b"),
                      assertion_node(ASSERTION, "MODIFIES", FIRST, SECOND, [PROOF_A, PROOF_B])],
            "evidence": [witness(PROOF_A), witness(PROOF_B), witness(UNRELATED)],
            "edges": [],
            "issues": [{"code": "no_reviewed_relationships", "message": "No paths were returned.", "refs": []}],
        }
        self.synthesis = {
            "schema_version": 1, "view_id": VIEW, "locale": "en",
            "question": "How do the updates differ?", "scope": "The reported updates.",
            "claims": [{"id": "update", "text": "The paper describes this update.", "basis": "paper_report",
                        "refs": [ref("Method", SECOND)], "evidence_refs": [evidence_ref(PROOF_B)],
                        "status": "supported"}],
            "routes": [{"id": "updates", "label": "Update", "operation": "Apply the reported update.",
                        "conditions": [], "costs": [], "limitations": [], "claim_ids": ["update"],
                        "representatives": [{"paper_ref": ref("Paper", "paper:b"),
                                             "reason": "Describes the update.", "evidence_ids": [PROOF_B]}]}],
            "branches": [],
            "gaps": [{"id": "scope", "issue": "Relationship search was empty.", "effect": "Separate paper claims.",
                      "next_query": None}],
        }
        self.claim = self.synthesis["claims"][0]

    def test_a_material_gap_can_coexist_with_a_valid_content_comparison(self):
        self.synthesis["claims"].append({
            "id": "comparison", "text": "Conditions limit comparison.", "basis": "analysis", "status": "limited",
            "refs": [ref("Method", FIRST), ref("Method", SECOND)],
            "evidence_refs": [evidence_ref(PROOF_A), evidence_ref(PROOF_B)],
        })
        report = validate_synthesis(self.material, self.synthesis)
        self.assertTrue(report["valid"])
        self.assertEqual(self.material["issues"], report["issues"])
        self.assertEqual("limited", self.synthesis["claims"][1]["status"])

    def test_nearby_same_paper_evidence_does_not_support_a_different_method_node(self):
        self.claim["evidence_refs"] = [evidence_ref(UNRELATED)]
        with self.assertRaisesRegex(ValueError, "attached verified evidence"):
            validate_synthesis(self.material, self.synthesis)

    def test_node_reference_evidence_reference_and_witness_metadata_stay_pinned(self):
        for replacements, pattern in (
            ({"refs": [dict(ref("Method", SECOND), view_id="old-view")]}, "material node"),
            ({"evidence_refs": [dict(evidence_ref(PROOF_B), view_id="old-view")]}, "material evidence"),
            ({"evidence_refs": [dict(evidence_ref(PROOF_B), sha256="2" * 64)]}, "differs from"),
        ):
            with self.subTest(replacements=replacements):
                synthesis = deepcopy(self.synthesis)
                synthesis["claims"][0].update(replacements)
                with self.assertRaisesRegex(ValueError, pattern):
                    validate_synthesis(self.material, synthesis)

    def test_unverified_witness_and_catalog_only_representative_cannot_pass_as_facts(self):
        self.material["evidence"][1]["verification"] = "pending_review"
        with self.assertRaisesRegex(ValueError, "verified source witness"):
            validate_synthesis(self.material, self.synthesis)
        self.material["evidence"][1]["verification"] = "verified"
        self.material["nodes"][3]["review_status"] = "catalog_only"
        with self.assertRaisesRegex(ValueError, "reviewed paper"):
            validate_synthesis(self.material, self.synthesis)

    def lineage(self):
        subject, target = ref("Method", FIRST), ref("Method", SECOND)
        edge = assertion_edge("MODIFIES", subject, target, [ASSERTION], ([PROOF_A], [PROOF_B]))
        self.material["edges"] = [edge]
        self.claim.update(basis="reviewed_relation", refs=[subject, target, ref("Assertion", ASSERTION)],
                          evidence_refs=[evidence_ref(PROOF_A), evidence_ref(PROOF_B)],
                          relation={key: deepcopy(edge[key]) for key in ("kind", "subject", "object", "assertion_ids")})
        return subject, target

    def test_lineage_must_match_kind_direction_and_assertion(self):
        subject, target = self.lineage()
        self.assertTrue(validate_synthesis(self.material, self.synthesis)["valid"])
        for substitutions in ({"subject": target, "object": subject},
                              {"assertion_ids": ["relation:other"]}, {"kind": "BUILDS_ON"}):
            with self.subTest(substitutions=substitutions):
                altered = deepcopy(self.synthesis)
                altered["claims"][0]["relation"].update(substitutions)
                with self.assertRaisesRegex(ValueError, "match a material edge"):
                    validate_synthesis(self.material, altered)

    def test_lineage_requires_evidence_at_both_actual_assertion_endpoints(self):
        self.lineage()
        self.claim["evidence_refs"] = [evidence_ref(PROOF_A), evidence_ref(UNRELATED)]
        with self.assertRaisesRegex(ValueError, "outside the material edge"):
            validate_synthesis(self.material, self.synthesis)
        self.claim["evidence_refs"] = [evidence_ref(PROOF_A)]
        with self.assertRaisesRegex(ValueError, "each relationship endpoint"):
            validate_synthesis(self.material, self.synthesis)

    def test_bibliographic_edge_accepts_a_citation_but_cannot_become_lineage(self):
        subject, target = ref("Paper", "paper:a"), ref("Paper", "paper:b")
        edge = assertion_edge("CITES", subject, target, [], (), "metadata_only")
        self.material["edges"] = [edge]
        self.claim.update(basis="analysis", status="limited", refs=[subject, target], evidence_refs=[],
                          relation={key: deepcopy(edge[key]) for key in ("kind", "subject", "object", "assertion_ids")})
        self.assertTrue(validate_synthesis(self.material, self.synthesis)["valid"])
        self.claim["basis"] = "reviewed_relation"
        with self.assertRaisesRegex(ValueError, "basis"):
            validate_synthesis(self.material, self.synthesis)


    def test_shared_mechanism_resolves_two_reviewed_usage_assertions_for_one_mechanism(self):
        subject, target = ref("Method", FIRST), ref("Method", SECOND)
        first, second = "relation:uses-a", "relation:uses-b"
        mechanism = "mechanism:tree-verification"
        self.material["nodes"].extend((
            assertion_node(first, "USES_MECHANISM", FIRST, mechanism, [PROOF_A]),
            assertion_node(second, "USES_MECHANISM", SECOND, mechanism, [PROOF_B]),
        ))
        edge = assertion_edge("SHARED_MECHANISM", subject, target, [first, second],
                              ([PROOF_A], [PROOF_B]), "derived")
        edge["mechanism_id"] = mechanism
        self.material["edges"] = [edge]
        self.claim.update(basis="reviewed_relation",
                          refs=[subject, target, ref("Assertion", first), ref("Assertion", second)],
                          evidence_refs=[evidence_ref(PROOF_A), evidence_ref(PROOF_B)],
                          relation={key: edge[key] for key in ("kind", "subject", "object", "assertion_ids")})
        self.assertTrue(validate_synthesis(self.material, self.synthesis)["valid"])
        self.material["nodes"][-1]["fields"]["object_id"] = "mechanism:another-mechanism"
        with self.assertRaisesRegex(ValueError, "reviewed assertion endpoints"):
            validate_synthesis(self.material, self.synthesis)

    def test_same_paper_edge_needs_each_components_own_passage(self):
        other = "paper:b#framework"
        subject, target = ref("Method", SECOND), ref("Method", other)
        self.material["nodes"].append(node("Method", other, "paper:b", [UNRELATED]))
        edge = assertion_edge("SAME_PAPER_CONTEXT", subject, target, [],
                              ([PROOF_B], [UNRELATED]), "derived")
        edge["paper_id"] = "paper:b"
        self.material["edges"] = [edge]
        self.claim.update(basis="analysis", refs=[subject, target],
                          evidence_refs=[evidence_ref(PROOF_B), evidence_ref(UNRELATED)],
                          relation={key: edge[key] for key in ("kind", "subject", "object", "assertion_ids")})
        self.assertTrue(validate_synthesis(self.material, self.synthesis)["valid"])
        self.claim["evidence_refs"] = [evidence_ref(PROOF_B)]
        with self.assertRaisesRegex(ValueError, "each relationship endpoint"):
            validate_synthesis(self.material, self.synthesis)
