"""Render a research direction report from committed exploration content."""

import re
from urllib.parse import quote, urlsplit

from explore_session import _evidence_key, _node_key, center_items


EN = dict(title="Research direction", initial="Initial question", active="Current question",
          scope="Scope", constraints="Constraints", starts="Starting references", views="Data views", cutoff="cutoff",
          active_view="Current data view", reviewed="with reviewed methods", catalog="catalog papers",
          routes="Routes and conditions", claims="Claims and evidence", conditions="Conditions",
          costs="Costs", limitations="Limitations", representative="Representative work",
          gaps="Open questions and gaps", next="Possible next steps", lookup="Next lookup",
          branches="Branches", offered="Proposed", visited="Visited", explored="Explored",
          course="Exploration history", enter="Entered", returning="Returned to",
          adopted="Data view changed", rechecked="Sources rechecked",
          withdrawals="withdrawal snapshot changed", needs_review="Needs review in the current view",
          paper_report="Reported by the paper", reviewed_relation="Reviewed relationship",
          analysis="Exploration analysis", supported="Supported", limited="Limited",
          unverified="Unverified", external="External sources recorded during exploration",
          no_progress="This center has no recorded conclusions.")
ZH = dict(title="研究方向整理", initial="起始问题", active="当前问题", scope="范围",
          constraints="约束", starts="入口资料", views="数据视图", cutoff="截止", active_view="当前数据视图",
          reviewed="篇有已审方法", catalog="篇目录论文", routes="路线与适用条件",
          claims="结论与证据", conditions="成立条件", costs="代价", limitations="限制",
          representative="代表论文", gaps="待查问题和资料缺口", next="可继续探索的内容",
          lookup="补查方向", branches="分支", offered="已提示", visited="已进入", explored="已探索",
          course="探索经过", enter="进入", returning="返回", adopted="切换数据视图",
          rechecked="核对来源", withdrawals="撤回快照有变化",
          needs_review="需在当前视图复核", paper_report="论文报告", reviewed_relation="已审关系",
          analysis="本轮归纳", supported="有依据", limited="依据有限", unverified="待核实",
          external="探索期间记录的外部资料", no_progress="此中心尚未记录结论。")


def _text(value):
    if isinstance(value, dict):
        return " · ".join(f"{_text(key)} — {_text(item)}" for key, item in value.items())
    if isinstance(value, list):
        return " / ".join(map(_text, value))
    return re.sub(r"([\\`*_[\]<>])", r"\\\1", " ".join(str(value).splitlines()))


def _link(label, url):
    if isinstance(url, str):
        try:
            parsed = urlsplit(url)
            if parsed.scheme in ("http", "https") and parsed.hostname:
                target = quote(url, safe=":/?#[]@!$&()*+,;=%")
                return f"[{_text(label)}](<{target}>)"
        except ValueError:
            pass
    return _text(label)


class Citations:
    def __init__(self, state):
        self.nodes = {_node_key(row["ref"]): row for row in state["source_refs"]["nodes"]}
        self.evidence = {_evidence_key(row): row for row in state["source_refs"]["evidence"]}
        self.used_nodes = {}
        self.used_evidence = {}

    def node(self, ref):
        key = _node_key(ref)
        record = self.nodes[key]
        self.used_nodes[key] = record
        return _link(record["label"], record.get("source_url"))

    def passage(self, ref):
        key = _evidence_key(ref)
        record = self.evidence[key]
        self.used_evidence[key] = record
        label = " · ".join(str(record[field]) for field in ("paper_id", "version", "locator")
                           if record.get(field))
        return _link(label or record["id"], record.get("source_url"))

    def index(self):
        papers = {paper_id for row in self.used_nodes.values() for paper_id in row["paper_ids"]}
        papers.update(row["paper_id"] for row in self.used_evidence.values() if row.get("paper_id"))
        return {"paper_ids": sorted(papers), "node_refs": [row["ref"] for row in self.used_nodes.values()],
                "evidence_refs": list(self.used_evidence.values())}


def _sources(links):
    return " (" + " · ".join(dict.fromkeys(links)) + ")" if links else ""


def _route(lines, refs, labels, route, stale):
    suffix = f" — {labels['needs_review']}" if stale else ""
    lines.extend([f"#### {_text(route['label'])}{suffix}", "", _text(route["operation"]), ""])
    for field in ("conditions", "costs", "limitations"):
        if route[field]:
            lines.append(f"- **{labels[field]}** — {_text(route[field])}")
    for representative in route["representatives"]:
        paper = refs.node(representative["paper_ref"])
        links = [refs.passage({"view_id": representative["paper_ref"]["view_id"], "id": evidence_id})
                 for evidence_id in representative["evidence_ids"]]
        lines.append(f"- **{labels['representative']}** — {paper} · {_text(representative['reason'])}{_sources(links)}")
    if lines[-1]:
        lines.append("")


def _claim(refs, labels, claim, stale):
    basis = labels[claim["basis"]]
    status = labels["needs_review"] if stale else labels[claim["status"]]
    names = [refs.node(ref) for ref in claim["refs"]]
    passages = [refs.passage(ref) for ref in claim["evidence_refs"]]
    links = passages or names
    return f"- **{basis} · {status}** — {_text(claim['text'])}{_sources(links)}"


def _view_label(views, view_id):
    view = views[view_id]
    return f"{view.get('version') or view_id} [{view_id[:12]}]"


def _view_line(state, labels, view_id):
    view = state["views"][view_id]
    parts = [_text(_view_label(state["views"], view_id))]
    if view.get("cutoff"):
        parts.append(f"{labels['cutoff']} {_text(view['cutoff'])}")
    coverage = view.get("coverage") or {}
    for key, label in (("catalog_papers", "catalog"), ("reviewed_method_papers", "reviewed")):
        if key in coverage:
            parts.append(f"{_text(coverage[key])} {labels[label]}")
    if view_id == state["active_view_id"]:
        parts.append(labels["active_view"])
    return "- " + " · ".join(parts)


def render(state):
    """Return Markdown and its frontend index fields from the supplied revision."""
    labels = ZH if state["locale"] == "zh" else EN
    centers, views = state["centers"], state["views"]
    current = centers[state["active_center_id"]]
    lines = [f"# {labels['title']}", "", f"**{labels['initial']}** — {_text(state['initial_question'])}", "",
             f"**{labels['active']}** — {_text(current['question'])}", ""]
    refs = Citations(state)
    used_views = {state["active_view_id"]}
    route_ids = []
    partial = not bool(current["synthesis"])
    for center_id, center in centers.items():
        if not center["synthesis"] and center_id != state["active_center_id"]:
            continue
        lines.extend([f"## {_text(center['question'])}", "",
                      f"**{labels['scope']}** — {_text(center['scope'])}", ""])
        if center["constraints"]:
            lines.extend([f"**{labels['constraints']}** — {_text(center['constraints'])}", ""])
        if center["entry_refs"]:
            starting = " · ".join(dict.fromkeys(refs.node(ref) for ref in center["entry_refs"]))
            lines.extend([f"**{labels['starts']}** — {starting}", ""])
        if center["synthesis"] is None:
            lines.extend([labels["no_progress"], ""])
        for section in ("routes", "claims"):
            items = center_items(center, section)
            if not items:
                continue
            stale_ids = set(center["review"]["route_ids" if section == "routes" else "claim_ids"])
            partial = partial or bool(stale_ids)
            lines.extend([f"### {labels[section]}", ""])
            for view_id in dict.fromkeys(synthesis["view_id"] for synthesis, _ in items.values()):
                used_views.add(view_id)
                lines.extend([f"**{labels['views']}** — {_text(_view_label(views, view_id))}", ""])
                for synthesis, item in items.values():
                    if synthesis["view_id"] != view_id:
                        continue
                    stale = item["id"] in stale_ids
                    if section == "routes":
                        route_ids.append(item["id"])
                        _route(lines, refs, labels, item, stale)
                    else:
                        lines.append(_claim(refs, labels, item, stale))
                        partial = partial or item["status"] != "supported"
                if lines[-1]:
                    lines.append("")
        if center["gaps"]:
            partial = True
            lines.extend([f"### {labels['gaps']}", ""])
            for gap in center["gaps"]:
                parts = [_text(gap[field]) for field in ("issue", "effect") if gap.get(field)]
                if gap.get("next_query"):
                    parts.append(f"{labels['lookup']} — {_text(gap['next_query'])}")
                lines.append("- " + " · ".join(parts))
            lines.append("")
        if center["next"]:
            lines.extend([f"### {labels['next']}", "", *("- " + _text(item) for item in center["next"]), ""])
        if center["external_sources"]:
            lines.extend([f"### {labels['external']}", ""])
            for item in center["external_sources"]:
                parts = [_link(item["url"], item["url"]),
                         *(_text(item[field]) for field in ("version", "retrieved_at", "status"))]
                lines.append("- " + " · ".join(parts))
            lines.append("")
    if state["branches"]:
        lines.extend([f"## {labels['branches']}", ""])
        for branch in state["branches"].values():
            target = centers.get(branch["target_center_id"])
            status = "offered" if target is None else "explored" if target["synthesis"] else "visited"
            origins = [refs.node(ref) for ref in branch["refs"]]
            lines.append(f"- **{labels[status]}** — {_text(branch['question'])} · {_text(branch['reason'])}"
                         f"{_sources(origins)}")
        lines.append("")
    history = []
    for event in state["history"]:
        kind, result = event["kind"], event["result"]
        if kind in ("enter_branch", "return"):
            action = labels["enter" if kind == "enter_branch" else "returning"]
            reason = f" · {_text(result['reason'])}" if result.get("reason") else ""
            history.append(f"- **{action}** — {_text(result['question'])}{reason}")
        elif kind == "adopt_view":
            before, after = result["from_view_id"], result["to_view_id"]
            used_views.update((before, after))
            action = labels["rechecked"] if before == after else labels["adopted"]
            description = _text(_view_label(views, before))
            if before != after:
                description += f" → {_text(_view_label(views, after))}"
            if result["from_withdrawals_sha256"] != result["to_withdrawals_sha256"]:
                description += f" · {labels['withdrawals']}"
            if result.get("reason"):
                description += " · " + _text(result["reason"])
            history.append(f"- **{action}** — {description}")
    if history:
        lines.extend([f"## {labels['course']}", "", *history, ""])
    index = refs.index()
    used_views.update(ref["view_id"] for key in ("node_refs", "evidence_refs") for ref in index[key])
    view_ids = [view_id for view_id in views if view_id in used_views]
    lines.extend([f"## {labels['views']}", "", *(_view_line(state, labels, view) for view in view_ids), ""])
    index.update(status="partial" if partial else "available", view_ids=view_ids, route_ids=route_ids)
    return "\n".join(lines), index
