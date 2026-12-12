"""Replay two controlled goals against a real A view and pinned local originals."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from explore_query import fetch
from library import Library, open_release
from route_evidence import resolve_evidence
from transfer import freeze_task, screen_candidates, select_candidates, selected_candidates
from transfer_adaptation import build_adaptation, search_adaptation_prior_work, validate_adaptation


CT = "archive:MATH-0151"
MRI = "archive:MATH-0018"
SNOW = "archive:EARTH-0158"
METHOD = CT + "#partially-learned-gradient-descent"
ALGORITHM = CT + "#evidence:algorithm"
TRAINING = CT + "#evidence:training"
TABLE = CT + "#evidence:table-learned"
STATIONS = SNOW + "#evidence:ev-stations"
IMS = SNOW + "#evidence:ev-ims"


def original(material, evidence_id, source_dir):
    evidence = next(row for row in material["evidence"] if row["id"] == evidence_id)
    document = next(row["fields"] for row in material["nodes"] if row["ref"]["id"] == evidence["document_id"])
    result = resolve_evidence(evidence, document, document, source_dir)
    if result["verification"] != "verified":
        raise ValueError(f"Original {evidence_id} unavailable ({result['reason']})")
    return {key: evidence[key] for key in ("paper_id", "version", "sha256", "locator", "page", "anchor")}


def select(material, task, checks, method, change, baseline_evidence):
    frozen = freeze_task(task, material)
    proposal = {
        "id": "gradient-update", "task_ref": frozen["task_ref"], "label": "Separate the residual update",
        "mechanism_key": "explicit discrepancy gradient", "target_location": "Field or image update",
        "rationale": "The target can evaluate a forward operator on the current estimate.",
        "adaptation": change, "reason": "A source-backed operator with a specific counterpart.",
        "expected_effect": "Better reconstruction with the available observations.",
        "primary_risk": "The original evidence is for a different acquisition and objective.",
        "sources": [{"method_ref": method, "operation": "Use the loss and regularizer gradients in the update.",
                     "evidence_ids": [ALGORITHM]}],
        "target_basis": {"reason": "The controlled target fixes the output and available input.",
                         "evidence_ids": baseline_evidence},
        "condition_checks": checks,
        "prior_work": {"retrieval_indices": [], "conclusion": "unresolved", "checked": [],
                       "gaps": ["Specific implementation comparison follows selection."]},
    }
    stage1 = screen_candidates(frozen, material, [proposal])
    assert stage1["stage"] == "awaiting_selection"
    selection = select_candidates(stage1, {
        "candidate_set_ref": stage1["candidate_set_ref"], "kind": "displayed", "positions": [1],
        "turn_id": task["id"] + "-choose", "decided_at": "2026-12-11T17:00:00-05:00",
        "user_text": "展开这一条。",
    })
    return stage1, selection, selected_candidates(stage1, selection)[0]["candidate_ref"]


def ct_facts(material, sources, method, finding):
    return [
        {"id": "ct-update", "kind": "operation", "method_ref": method, "evidence_ids": [ALGORITHM],
         "original": original(material, ALGORITHM, sources), "scope": "2D CT, Algorithm 3",
         "statement": "Concatenate the current image, memory and both gradients before the learned update."},
        {"id": "ct-training", "kind": "premise", "method_ref": method, "evidence_ids": [TRAINING],
         "original": original(material, TRAINING, sources), "scope": "Simulated ellipse and head CT training",
         "statement": "The supervised update was fitted on paired data, then fine-tuned for the head setting."},
        {"id": "ct-result", "kind": "reported_result", "method_ref": method, "finding_ref": finding,
         "evidence_ids": [TABLE], "original": original(material, TABLE, sources),
         "scope": "Table 1, modified Shepp–Logan phantom in the ellipse CT evaluation",
         "statement": "The paper reports 32.02 dB for the learned reconstruction and 29.83 dB for its TV baseline."},
    ]


def snow_fixture(material, library, sources, method, finding):
    task = {
        "id": "c2-snow", "user_turn_id": "ask-snow", "baseline": "Station-only current-time interpolation.",
        "target": {"question": "Estimate the current snow-depth field from sparse timely observations.",
                   "bottleneck": "Station samples leave spatial gaps.",
                   "outcome": "Lower held-out same-time station MAE",
                   "input": "Current station depths received by the deadline and static terrain",
                   "output": "Nonnegative snow-depth raster at the same time",
                   "success": "Lower held-out station MAE within the operational deadline"},
        "hard_constraints": [
            {"id": "no-paired-training", "text": "No paired snow-depth fields for training."},
            {"id": "causal-deadline", "text": "Only timely inputs, with an output before the processing deadline."},
        ],
    }
    original_training = {"status": "conflict", "reason": "The original update learns from paired examples.",
                         "evidence_ids": [TRAINING]}
    original_deadline = {"status": "unknown", "reason": "The CT timings and deployment boundary differ.",
                         "evidence_ids": [TABLE]}
    change = "Use a weighted station residual and an analytic terrain regularizer without fitting a depth network."
    stage1, selection, candidate_ref = select(material, task, [
        {"constraint_id": "no-paired-training", "original": original_training,
         "adapted": {"status": "unknown", "reason": "Performance of the analytic update is open.", "change": change}},
        {"constraint_id": "causal-deadline", "original": original_deadline},
    ], method, change, [STATIONS, IMS])
    target_reads = [original(material, ident, sources) for ident in (STATIONS, IMS)]
    draft = {
        "candidate_ref": candidate_ref, "source_facts": ct_facts(material, sources, method, finding),
        "condition_checks": [
            {"constraint_id": "no-paired-training", "original": original_training,
             "adapted": {"status": "supported", "basis": "by_design", "change": change,
                         "reason": "All update terms use station residuals and a fixed terrain regularizer."}},
            {"constraint_id": "causal-deadline", "original": original_deadline,
             "adapted": {"status": "unknown", "basis": "untested",
                         "reason": "Timestamp gating is explicit. End-to-end runtime is unmeasured."}},
        ],
        "mappings": [{
            "id": "ct-to-stations", "source_fact_ids": ["ct-update", "ct-training"],
            "target_object": "Station-sampled grid and terrain gradients", "action": "adapt",
            "implementation": change, "reason": "Station sampling gives a forward operator with an adjoint.",
            "constraint_ids": ["no-paired-training", "causal-deadline"], "target_evidence_ids": [STATIONS, IMS],
            "hypothesis_ids": ["h-snow-heldout-mae"],
            "failure_condition": "The smoothing removes structure and same-time station holdout error increases.",
        }],
        "steps": [
            "Freeze the arrival cutoff and build the sparse grid-to-station interpolator H_t using available observations.",
            "Initialize x with the station-only interpolation on the same grid and project onto nonnegative values.",
            "For a bounded number of steps, evaluate H_t^T W(H_t x - y_t) and the fixed terrain regularizer gradient.",
            "Subtract a controlled step of the two gradients, project to nonnegative values, and return the last completed iterate.",
        ],
        "hypotheses": [{"id": "h-snow-heldout-mae", "priority": "critical",
                        "statement": "The explicit residual and terrain prior recover useful spatial structure.",
                        "expected_effect": "Improve same-time held-out station MAE under the deadline.",
                        "failure_condition": "Sparse geometry or smoothing increases error or misses the deadline."}],
    }
    search = search_adaptation_prior_work(
        stage1, selection, material, library, draft, "Has this causal snow-depth update already been applied?",
        {"terms": ["partially learned gradient descent for snow depth",
                   "causal current snow depth field",
                   "snow depth reconstruction from station residual gradients"]}, limit=8,
    )
    draft["prior_work"] = {"retrieval": search, "gaps": [
        "The exact-phrase local pass omits other terms and reanalysis nomenclature.",
        "Station records in the background paper are daily. The operational arrival window remains a task assumption.",
    ]}
    result = build_adaptation(stage1, selection, material, draft)
    assert result["prior_work"]["conclusion"] == "no_match"
    assert result["condition_checks"][0]["screening"]["status"] == "conflict"
    return {"stage1": stage1, "selection": selection, "target_originals": target_reads,
            "adaptation": validate_adaptation(stage1, selection, result)}


def mri_fixture(material, library, sources, method, finding):
    task = {
        "id": "c2-mri", "user_turn_id": "ask-mri", "baseline": "Zero-filled Fourier inverse.",
        "target": {"question": "Adapt the explicit residual update to noisy undersampled MRI.",
                   "bottleneck": "The acquired k-space is incomplete and noisy.",
                   "outcome": "Evaluate reconstruction error on held-out images",
                   "input": "Masked noisy complex k-space, sampling mask and noise estimate",
                   "output": "Reconstructed complex MR image",
                   "success": "Improve reconstruction error over the baseline for the fixed mask and noise setting"},
        "hard_constraints": [{"id": "no-reference-at-inference",
                              "text": "Inference uses no clean reference image."}],
    }
    condition = {"status": "supported", "reason": "The source inference loop uses measured data and fitted weights.",
                 "evidence_ids": [ALGORITHM]}
    change = "Use a masked Fourier adjoint, per-stage learned proximal updates, and residual-plus-penalty stopping."
    stage1, selection, candidate_ref = select(material, task, [
        {"constraint_id": "no-reference-at-inference", "original": condition},
    ], method, change, [])
    draft = {
        "candidate_ref": candidate_ref, "source_facts": ct_facts(material, sources, method, finding),
        "condition_checks": [{"constraint_id": "no-reference-at-inference", "original": condition, "adapted": {
            "status": "supported", "basis": "by_design",
            "reason": "The test rule sets the clean feasible penalty reference to zero before inference.",
        }}],
        "mappings": [{
            "id": "ct-to-mri", "source_fact_ids": ["ct-update"], "target_object": "Complex masked k-space",
            "action": "adapt", "implementation": change,
            "reason": "The MRI operator and stage-specific proximal map use the same residual role.",
            "constraint_ids": ["no-reference-at-inference"], "hypothesis_ids": ["h-mri-noise-stop"],
            "failure_condition": "The criterion stops substantially before useful reconstruction at the target noise.",
        }],
        "steps": [
            "Initialize from zero-filled inverse Fourier data.",
            "Train stage-specific proximal maps and an input-convex penalty offline from paired data.",
            "Take a data consistency step using the masked Fourier adjoint and apply that stage's proximal map.",
            "Stop at the residual-plus-penalty threshold using the supplied noise estimate, or at the trained stage cap.",
        ],
        "hypotheses": [{"id": "h-mri-noise-stop", "priority": "critical",
                        "statement": "The stopping rule remains informative on the proposed mask and noise setting.",
                        "expected_effect": "Improve held-out reconstruction against the zero-filled inverse.",
                        "failure_condition": "The threshold misses useful iterates or requires target clean images."}],
    }
    search = search_adaptation_prior_work(
        stage1, selection, material, library, draft, "Is this MRI combination of unfolded PGD and stopping a precedent?",
        {"terms": ["PGD-Net+", "deep unfolding as iterative regularization for imaging inverse problems",
                   "MRI reconstruction"]}, limit=8,
    )
    prior_ids = [MRI + "#evidence:" + eid for eid in ("ev-test", "ev-mri", "ev-noise")]
    passages = [original(material, eid, sources) for eid in prior_ids]
    draft["prior_work"] = {"retrieval": search, "readings": [{
        "work_id": MRI, "status": "original_read", "reason": "Read Algorithm 2, MRI architecture, and noisy runs.",
        "original": {**passages[1], "locator": "PDF pp. 8, 11, 17; Algorithm 2 and §§4.2, 5.4"},
        "evidence_ids": prior_ids,
        "comparison": {"relation": "same_application", "operation": change,
                       "target": "Noisy undersampled knee and brain MRI reconstruction",
                       "conditions": "Masked Fourier operator, complex channels, per-stage U-Nets and noise threshold.",
                       "difference": "The proposed data and noise protocol may differ from these reported experiments."},
    }], "gaps": ["This match covers the mechanism in MRI. Performance for the proposed mask and noise is open."]}
    result = build_adaptation(stage1, selection, material, draft)
    assert result["prior_work"]["conclusion"] == "same_application"
    assert result["hypotheses"][0]["status"] == "untested"
    return {"stage1": stage1, "selection": selection, "adaptation": validate_adaptation(stage1, selection, result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("sources", type=Path, help="Read-only locked source directory corresponding to the pack")
    parser.add_argument("output", type=Path, help="Existing temporary directory for the two replay JSON files")
    parser.add_argument("--relate")
    args = parser.parse_args()
    finding_id = CT + "#finding:main-ellipse-result"
    evidence = [ALGORITHM, TRAINING, TABLE, STATIONS, IMS] + [
        MRI + "#evidence:" + eid for eid in ("ev-test", "ev-mri", "ev-noise")
    ]
    request = {"schema_version": 1, "question": "Compare explicit gradient updates and two target settings.",
               "entries": [{"kind": "text", "text": ident}
                           for ident in [METHOD, finding_id, SNOW, MRI, *evidence]], "limit": 24}
    with open_release(args.pack) as (directory, manifest):
        library = Library(directory, manifest, None)
        material = fetch(library, request, relate=args.relate)
        refs = {node["ref"]["id"]: node["ref"] for node in material["nodes"]}
        for name, fixture in (("snow", snow_fixture), ("mri", mri_fixture)):
            result = fixture(material, library, args.sources, refs[METHOD], refs[finding_id])
            (args.output / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
            plan = result["adaptation"]
            prior = plan["prior_work"]
            print(name, plan["status"], prior["conclusion"], prior["retrieval"]["search"]["scope"])


if __name__ == "__main__":
    main()
