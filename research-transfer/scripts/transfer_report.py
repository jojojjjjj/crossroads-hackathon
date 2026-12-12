"""Render a saved transfer round and its citations for the shared report index."""

from explore_report import Citations, EN, ZH, _link, _sources, _text, _view_line
from records import fingerprint
from transfer_session import _round, progress


LABELS = {
    "en": {
        "title": "Cross-direction research transfer", "target": "Target and user requirements",
        "target_fields": ("Question", "Bottleneck", "Desired outcome", "Input", "Output", "Success criterion"),
        "baseline": "Current baseline", "unknowns": "Open conditions", "choices": "Candidate paths",
        "screened": "Other screened paths", "decision": "User selection", "source": "Published operation",
        "basis": "Target basis", "inference": "Transfer hypothesis", "change": "Proposed adaptation",
        "risk": "Risk", "initial": "Initial screening", "facts": "Source facts and original conditions",
        "mappings": "Source-to-target mappings and proposed steps", "conditions": "Condition checks",
        "source_conflict": "Unresolved source discrepancy",
        "hypotheses": "Untested hypotheses", "prior_work": "Targeted prior work",
        "screen_check": "Screening", "original": "Original", "adapted": "Adapted",
        "blocked": "Blocking findings", "next": "Next options", "experiment": "Minimum experiment design",
        "not_run": "Design only · experiment pending", "resources": "Resources", "external": "External reading records",
        "protocol": ("Assumptions", "Inputs", "Components", "Arms", "Comparison", "Measurement",
                     "Failure accounting", "Hard limits", "Execution steps", "Decision criteria", "Scope limits"),
    },
    "zh": {
        "title": "跨方向借鉴", "target": "目标与用户要求",
        "target_fields": ("问题", "瓶颈", "预期改善", "输入", "输出", "成功标准"),
        "baseline": "现有基线", "unknowns": "待核条件", "choices": "候选路径",
        "screened": "其他筛选记录", "decision": "用户选择", "source": "已审来源操作",
        "basis": "目标依据", "inference": "借鉴假设", "change": "拟议改造",
        "risk": "主要风险", "initial": "已有工作初查", "facts": "来源事实与原始设置",
        "mappings": "来源与目标的对应和拟议步骤", "conditions": "条件核对",
        "source_conflict": "来源差异待核",
        "hypotheses": "待验证假设", "prior_work": "针对性已有工作阅读",
        "screen_check": "初筛", "original": "原方法", "adapted": "改造版本",
        "blocked": "阻断依据", "next": "后续选择", "experiment": "最小验证实验设计",
        "not_run": "设计阶段 · 实验待执行", "resources": "资源", "external": "外部资料查阅记录",
        "protocol": ("假设前提", "输入", "组件", "实验臂", "对照", "测量", "失败记录",
                     "硬限制保障", "执行步骤", "判据", "外推范围"),
    },
}

PROTOCOL_FIELDS = ("assumptions", "inputs", "components", "arms", "comparison", "metrics",
                   "failure_protocol", "constraint_checks", "steps", "decision", "scope")


STATUS_ZH = {
    "transfer": "跨方向借鉴", "explore": "暂回方向探索", "needs_target": "待确定目标",
    "no_candidates": "暂无合格候选", "awaiting_selection": "待选择", "adapting": "待展开适配",
    "designing": "待设计实验", "awaiting_resources": "待确认资源", "blocked": "遇到阻断",
    "alternate_scope": "可选改题", "design_ready": "设计可交接", "paths_in_progress": "各路径分别推进",
    "needs_review": "待复核来源", "selectable": "可选", "conditional": "有条件可选", "excluded": "已排除",
    "duplicate": "同机制重复", "suppressed": "已隐藏", "supported": "有依据", "conflict": "冲突", "unknown": "待核",
    "original_read": "已读锁定原文", "published_excerpt": "已读发布摘录", "verified_locator": "已核定位",
    "metadata_only": "仅目录线索", "not_read": "未读", "unavailable": "原文不可用",
    "no_match": "本次检索未见匹配", "same_application": "已有相同应用", "close_work": "已有相近工作",
    "unresolved": "待核对", "withdrawn": "已撤回", "changed": "来源已变",
    "operation": "操作", "premise": "前提", "reported_result": "原论文所报结果",
    "draft": "资源草案", "ready_for_handoff": "可交接", "source": "来源", "target": "目标", "background": "背景",
}


def _status(labels, value):
    if labels is LABELS["zh"] and value in STATUS_ZH:
        return STATUS_ZH[value]
    return value.replace("_", " ")


def _bullet(label, value, links=()):
    return f"- **{label}** — {_text(value)}{_sources(links)}"


def _heading(lines, text, level):
    lines.extend(["", f"{'#' * level} {text}", ""])


def _passages(refs, view, ids):
    return [refs.passage({"id": ident, "view_id": view}) for ident in ids]


def _original(ref, reads, view):
    if not ref:
        return []
    row = {"view_id": view, **ref}
    reads.append(row)
    return [_link(" · ".join(ref[key] for key in ("paper_id", "version", "locator")), ref["source_url"])]


def _external(lines, label, records):
    if records:
        _heading(lines, label, 4)
        for row in records:
            lines.append(_bullet(row["status"], [row["version"], row["retrieved_at"], row["scope"]["purpose"]],
                                 [_link(row["url"], row["url"])]))


def _candidate(lines, labels, refs, row):
    view = row["sources"][0]["method_ref"]["view_id"]
    for source in row["sources"]:
        links = [refs.node(source["method_ref"]), *_passages(refs, view, source["evidence_ids"])]
        lines.append(_bullet(labels["source"], source["operation"], links))
    target = row["target_basis"]
    lines.append(_bullet(labels["basis"], target["reason"], _passages(refs, view, target["evidence_ids"])))
    for label, fields in (("inference", ("target_location", "rationale", "expected_effect")),
                          ("change", ("adaptation",)), ("risk", ("primary_risk", "screening_reason"))):
        lines.append(_bullet(labels[label], [row[field] for field in fields]))
    prior = row["prior_work"]
    lines.append(_bullet(labels["initial"], [_status(labels, prior["conclusion"]), *prior["gaps"]]))
    for check in prior["checked"]:
        lines.append(_bullet(_status(labels, check["status"]), check["ref"]["id"],
                             [refs.node(check["ref"]), *_passages(refs, view, check["evidence_ids"])]))


def _adaptation(lines, labels, refs, row, reads):
    view = row["view_id"]
    _heading(lines, labels["facts"], 4)
    for fact in row["source_facts"]:
        links = [refs.node(fact["method_ref"]), *_passages(refs, view, fact["evidence_ids"]),
                 *_original(fact.get("original"), reads, view)]
        values = [fact["statement"], fact["scope"], _status(labels, fact["read_status"])]
        if fact.get("original_gap"):
            values.append(fact["original_gap"])
        lines.append(_bullet(_status(labels, fact["kind"]), values, links))
    for source in row["source_conflicts"]:
        for conflict in source["conflicts"]:
            lines.append(_bullet(labels["source_conflict"], [source["paper_id"], conflict["scope"]]))
            for side in conflict["statements"]:
                lines.append(f"  - {_text(side['statement'])}"
                             f"{_sources([_link(side['locator'], side['source_url'])])}")
    _heading(lines, labels["mappings"], 4)
    for mapping in row["mappings"]:
        fields = ("target_object", "implementation", "reason", "failure_condition")
        lines.append(_bullet(mapping["action"], [mapping[key] for key in fields],
                             _passages(refs, view, mapping["target_evidence_ids"])))
    lines.extend(f"{i}. {_text(step)}" for i, step in enumerate(row["steps"], 1))
    _heading(lines, labels["conditions"], 4)
    for condition in row["condition_checks"]:
        for key, label in (("screening", "screen_check"), ("original", "original"), ("adapted", "adapted")):
            check = condition[key]
            lines.append(_bullet(f"{_text(condition['constraint_id'])} · {labels[label]}",
                                 [_status(labels, check["status"]), check["reason"], *([check["change"]] if "change" in check else [])],
                                 _passages(refs, view, check["evidence_ids"])))
    for check in row["joint_checks"]:
        fields = ("interface", "joint_premise", "interaction_cost", "reason", "failure_condition")
        lines.append(_bullet(_status(labels, check["status"]), [check[key] for key in fields],
                             _passages(refs, view, check["evidence_ids"])))
    _heading(lines, labels["hypotheses"], 4)
    for hypothesis in row["hypotheses"]:
        lines.append(_bullet(_text(hypothesis["id"]),
                             [hypothesis[key] for key in ("statement", "expected_effect", "failure_condition")]))
    prior = row["prior_work"]
    if prior:
        _heading(lines, labels["prior_work"], 4)
        search = prior["retrieval"]["search"]
        scope = search["scope"]
        lines.extend([_text(prior["retrieval"]["question"]),
                      _bullet(_status(labels, prior["conclusion"]), [prior["scope_note"], search["status"]]),
                      _bullet("Local R5", {key: scope[key] for key in (
                          "terms", "cutoff", "date_from", "date_to", "catalog_papers", "reviewed_method_papers",
                          "matched_families_before_limit", "returned", "candidate_list_truncated")})])
        for reading in prior["readings"]:
            links = [*_passages(refs, view, reading.get("evidence_ids", [])),
                     *_original(reading.get("original"), reads, view)]
            work = next(row for row in search["candidates"] if row["work_id"] == reading["work_id"])
            values = [work["title"], reading["reason"]]
            if comparison := reading.get("comparison"):
                values.extend(comparison[key] for key in ("operation", "target", "conditions", "difference"))
            lines.append(_bullet(_status(labels, reading["status"]), values, links))
        lines.extend(f"- {_text(gap)}" for gap in [*search["gaps"], *prior["gaps"]])
    if row["blockers"] or row["scope_change"]:
        _heading(lines, labels["blocked"], 4)
        for blocker in row["blockers"]:
            lines.append(_bullet(_text(blocker["id"]), blocker["reason"]))
        if row["scope_change"]:
            lines.append(f"- {_text(row['scope_change'])}")
        for option in row["next_options"]:
            lines.append(_bullet(labels["next"], [option["action"], option["reason"]]))


def _experiment(lines, labels, plan):
    _heading(lines, labels["experiment"], 4)
    lines.extend([_bullet(labels["not_run"], _status(labels, plan["status"])),
                  _bullet(_text(plan["hypothesis"]["id"]), plan["hypothesis"]["statement"])])
    for resource in plan["resources"]:
        lines.append(_bullet(labels["resources"], [resource["description"], resource["availability"], resource["basis"]]))
    for gap in plan["resource_gaps"]:
        lines.append(_bullet(_text(gap["resource_id"]), [gap["use"], gap["question"]]))
    protocol = plan["protocol"]
    for label, field in zip(labels["protocol"], PROTOCOL_FIELDS, strict=True):
        if field in protocol:
            rows = protocol[field] if isinstance(protocol[field], list) else [protocol[field]]
            lines.extend(_bullet(label, row) for row in rows)


def render(state):
    """Render Markdown and the frontend references from the same saved revision."""
    stage = progress(state)
    if stage is None:
        raise ValueError("No transfer round is saved in the active exploration center")
    current = _round(state)
    saved = current["stage1"]
    task = saved["task"]
    locale = state["locale"]
    labels = LABELS[locale]
    common = ZH if locale == "zh" else EN
    question = state["centers"][state["active_center_id"]]["question"]
    lines = [f"# {labels['title']}", "", f"**{common['active']}** — {_text(question)}",
             "", f"{_status(labels, stage['mode'])} · {_status(labels, stage['phase'])}"]
    _heading(lines, labels["target"], 2)
    if task["target"] is None:
        lines.extend(f"- {_text(option)}" for option in task["target_options"])
    else:
        for label, key in zip(labels["target_fields"], ("question", "bottleneck", "outcome", "input", "output", "success"),
                              strict=True):
            lines.append(_bullet(label, task["target"][key]))
    lines.extend(f"- {_text(row['text'])}" for row in task["hard_constraints"])
    for key in ("baseline", "unknowns"):
        if task[key]:
            lines.append(_bullet(labels[key], task[key]))

    refs = Citations(state)
    for entry in task["entries"]:
        links = [refs.node(entry["ref"])] if "ref" in entry else []
        lines.append(_bullet(_status(labels, entry["role"]), entry["text"], links))
    if current["selection"]:
        decision = current["selection"]["decision"]
        ids = [ref["id"] for ref in stage["selected_candidate_refs"]]
        value = [decision["user_text"], decision["decided_at"], ids]
        lines.append(_bullet(labels["decision"], value))
    _heading(lines, labels["choices"], 2)
    lines.extend(f"- {_text(gap)}" for gap in saved["gaps"])
    paths = {path["candidate_ref"]["id"]: path for path in stage["paths"]}
    by_id = {row["id"]: row for row in saved["candidates"]}
    visible = [ref["id"] for ref in saved["displayed_candidate_refs"]]
    visible.extend(ident for ident in paths if ident not in visible)
    reads = []
    relation_refs = {}
    for bindings in current["candidate_bindings"].values():
        relation_refs.update((fingerprint(ref), ref) for ref in bindings["relation_refs"])
        for ref in bindings["node_refs"]:
            refs.node(ref)
        for ref in bindings["evidence_refs"]:
            refs.passage(ref)
    for ident in visible:
        candidate = by_id[ident]
        path = paths.get(ident)
        phase = path["phase"] if path else candidate["status"]
        _heading(lines, f"{_text(candidate['label'])} · {_status(labels, phase)}", 3)
        _candidate(lines, labels, refs, candidate)
        review = path["review"] if path else stage["candidate_review"].get(ident, [])
        if review:
            for change in review:
                original = change["original"]
                ident_or_kind = original.get("id") or original["kind"]
                lines.append(_bullet(common["needs_review"], [_status(labels, change["status"]), ident_or_kind]))
        if path and path["adaptation_ref"]:
            details = current["paths"][ident]
            latest = details["adaptations"][-1]
            for ref in latest["bindings"]["node_refs"]:
                refs.node(ref)
            for ref in latest["bindings"]["evidence_refs"]:
                refs.passage(ref)
            _adaptation(lines, labels, refs, latest["record"], reads)
            _external(lines, labels["external"], latest["external_sources"])
            if path["experiment_ref"]:
                plan = next(row for row in details["experiments"] if row["experiment_ref"] == path["experiment_ref"])
                _experiment(lines, labels, plan)

    other = [row for ident, row in by_id.items() if ident not in visible]
    if other:
        _heading(lines, labels["screened"], 3)
        lines.extend(_bullet(_text(row["label"]), [_status(labels, row["status"]), row["screening_reason"]]) for row in other)
    _external(lines, labels["external"], current["external_sources"])
    index = refs.index()
    view_ids = {state["active_view_id"], saved["view"]["id"]}
    view_ids.update(ref["view_id"] for field in ("node_refs", "evidence_refs") for ref in index[field])
    view_ids = [view_id for view_id in state["views"] if view_id in view_ids]
    _heading(lines, common["views"], 2)
    lines.extend(_view_line(state, common, view_id) for view_id in view_ids)
    status = "available" if stage["phase"] == "design_ready" and not stage["candidate_review"] and not saved["gaps"] else "partial"
    index.update(status=status, view_ids=view_ids, route_ids=[], center_id=state["active_center_id"],
                 source_revision=state["revision"], transfer=stage, relation_refs=list(relation_refs.values()),
                 original_reads=list({fingerprint(row): row for row in reads}.values()))
    return "\n".join([*lines, ""]), index
