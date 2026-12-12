"""Replay C4 through run.py using reviewed publications and a controlled snow-depth task."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[2] / "scripts"
DEFAULT_PACK = HERE.parents[3] / "data-packs/releases/crossroads-cross-disciplinary-0.3.1.zip"
sys.path.insert(0, str(SCRIPTS))

from route_evidence import resolve_evidence

CT = "archive:MATH-0151"
SNOW = "archive:EARTH-0158"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path, help="New or empty temporary directory")
    parser.add_argument("--pack", type=Path, default=DEFAULT_PACK, help="Override the 0.3.1 library")
    parser.add_argument("--sources", type=Path, help="Optional local pinned CT and snow originals")
    args = parser.parse_args()
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    if any(scratch.iterdir()):
        parser.error("Use a fresh temporary directory")
    workspace = scratch / "personal"
    runner = [sys.executable, "-B", str(SCRIPTS / "run.py"), "--workspace", str(workspace),
              "--pack", str(args.pack.resolve())]

    def save(name, data):
        path = scratch / (name + ".json")
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return str(path)

    def cli(output, *command):
        raw = subprocess.check_output([*runner, *map(str, command)], text=True, encoding="utf-8")
        result = json.loads(raw)
        save(output, result)
        return result

    c1 = json.loads((HERE / "snow-0.3.1.json").read_text())
    fixture = json.loads((HERE / "c4_snow.json").read_text())
    material = cli("material", "explore", "fetch", "--request", save("request", c1["request"]))
    material_path = str(scratch / "material.json")
    nodes = {row["ref"]["id"]: row for row in material["nodes"]}
    evidence = {row["id"]: row for row in material["evidence"]}
    view = material["view"]["id"]
    before = cli("paper-before", "paper", CT)
    state = cli("session", "explore", "session", "init", "--material", material_path, "--locale", "zh",
                "--question", c1["request"]["question"])
    sid, revision = state["session_id"], state["revision"]

    def apply(event_id, kind, payload, *, with_material=False):
        nonlocal revision
        event = {"event_id": event_id, "kind": kind, "expected_revision": revision, "payload": payload}
        command = ["explore", "session", "apply", sid, "--event", save(event_id + "-event", event)]
        if with_material:
            command += ["--material", material_path]
        receipt = cli(event_id, *command)
        revision = receipt["revision"]
        return receipt["result"]

    task = c1["task"]
    task["entries"] = [{"role": row["role"], "text": row["text"],
                        "ref": material["resolved"][row["entry_index"]]["refs"][0]} for row in c1["entry_roles"]]
    proposals = c1["proposals"]
    for proposal in proposals:
        for source in proposal["sources"]:
            source["method_ref"] = nodes[source.pop("method_id")]["ref"]
        for checked in proposal["prior_work"]["checked"]:
            checked["ref"] = nodes[checked.pop("node_id")]["ref"]

    draft = fixture["adaptation"]
    fact, = draft["source_facts"]
    fact["method_ref"] = proposals[0]["sources"][0]["method_ref"]
    synthesis = {"schema_version": 1, "view_id": view, "question": c1["request"]["question"],
                 "scope": "稀疏观测的逆问题与当前雪深估计", "locale": "zh", "routes": [], "gaps": [], "branches": [],
                 "claims": [{"id": "ct-operation", "basis": "paper_report", "status": "supported",
                             "text": fact["statement"], "refs": [fact["method_ref"]],
                             "evidence_refs": [{"id": fact["evidence_ids"][0], "view_id": view}]}]}
    apply("explain-in-a", "record_progress", {"turn_id": "a-initial", "synthesis": synthesis}, with_material=True)
    screened = apply("screen", "transfer_screen", {"turn_id": task["user_turn_id"], "task": task,
                                                  "proposals": proposals}, with_material=True)
    assert screened["phase"] == "awaiting_selection"
    decision = {"candidate_set_ref": screened["candidate_set_ref"], "turn_id": "choose-demo",
                "kind": "displayed", "positions": [2, 1], "decided_at": "2026-12-11T17:00:00-05:00",
                "user_text": "选第二条和第一条。先把第一条写成详细计划，第二条留到下一轮。"}
    picked = apply("select", "transfer_select", {"turn_id": decision["turn_id"], "decision": decision})
    assert [row["id"] for row in picked["selected_candidate_refs"]] == ["ensemble-update", "gradient-update"]
    draft["candidate_ref"] = picked["selected_candidate_refs"][1]

    def original(ident):
        witness = evidence[ident]
        document = nodes[witness["document_id"]]["fields"]
        checked = resolve_evidence(witness, document, document, args.sources)
        if checked["verification"] != "verified":
            raise ValueError(f"{ident}: {checked['reason']}")
        return {key: witness[key] for key in ("paper_id", "version", "sha256", "locator", "page", "anchor")}

    if args.sources:
        fact["original"] = original(fact["evidence_ids"][0])
    else:
        fact["original_gap"] = "本次未提供锁定 PDF 原件，核对层级为发布摘录。"
    retrieval = cli("targeted-search", "transfer", "prior-work", sid, "--expected-revision", revision,
                    "--material", material_path, "--draft", save("variant", draft),
                    "--question", fixture["targeted_question"], "--protocol", save("protocol", fixture["protocol"]))
    snow = next(row for row in retrieval["search"]["candidates"] if SNOW in row["paper_ids"])
    snow_witness = SNOW + "#evidence:ev-stations"
    if args.sources:
        reading = {**fixture["prior_reading"], "original": original(snow_witness)}
    else:
        reading = {"status": "published_excerpt", "reason": "可核对站点资料的发布摘录，原文待查。"}
    draft["prior_work"] = {"retrieval": retrieval, "readings": [
        {"work_id": snow["work_id"], **reading, "evidence_ids": [snow_witness]},
    ]}
    adapted = apply("adapt", "transfer_adapt", {"turn_id": "choose-demo", "draft": draft}, with_material=True)
    assert adapted["paths"][1]["phase"] == "designing"

    design = {"turn_id": "choose-demo", "resources": [], "draft": fixture["plan"],
              "adaptation_ref": adapted["paths"][1]["adaptation_ref"]}
    designed = apply("design", "transfer_design", design)
    assert designed["paths"][1]["phase"] == "awaiting_resources"
    apply("pause", "transfer_pause", {"turn_id": "explain-demo", "reason": "用户请 A 补充解释原 CT 失配。"})
    shorter = {**synthesis, "claims": [
        {**synthesis["claims"][0], "id": "ct-start", "text": "原 CT 示例用近似逆初始化，再迭代得到当前估计。"},
    ]}
    apply("a-followup", "record_progress", {"turn_id": "explain-demo", "synthesis": shorter}, with_material=True)
    apply("resume", "transfer_resume", {"turn_id": "continue-demo"})

    restored = cli("restored", "transfer", "get", sid)
    assert restored["progress"] == designed
    plan = restored["round"]["paths"]["gradient-update"]["experiments"][-1]
    adaptation = restored["round"]["paths"]["gradient-update"]["adaptations"][-1]["record"]
    assert adaptation["prior_work"]["conclusion"] == ("close_work" if args.sources else "unresolved")
    assert plan["execution_status"] == "not_run"
    assert not cli("unrequested-artifacts", "explore", "artifacts", "--session", sid)["artifacts"]
    report = cli("c-report", "transfer", "report", sid, "--expected-revision", revision, "--event-id", "c-report")
    cli("a-report", "explore", "report", sid, "--expected-revision", report["revision"], "--event-id", "a-report")
    index = cli("artifacts", "explore", "artifacts", "--session", sid)
    assert {row["kind"] for row in index["artifacts"]} == {"direction_report", "transfer_report"}
    assert before == cli("paper-after", "paper", CT)
    print(json.dumps({"session_id": sid, "workspace": str(workspace), "phase": restored["progress"]["phase"],
                      "prior_work": adaptation["prior_work"]["conclusion"], "plan": plan["execution_status"],
                      "report": str(workspace / report["artifact"]["path"])}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
