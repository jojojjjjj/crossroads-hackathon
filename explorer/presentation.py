"""Render an edition without changing the source graph or its evidence anchors."""
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent


def read_locale(filename):
    return json.loads((HERE / "locales" / filename).read_text(encoding="utf-8"))


UI = read_locale("interface.json")
EN = read_locale("research.en.json")
CATALOG_EN = read_locale("catalog.en.json")
TITLES = read_locale("titles.zh.json")
# The pilot's selection notes and extracted methods support these browsing groups.
# The catalog remains authoritative whenever a paper already has a subbranch.
BROWSE_GROUPS = {
    (group["branch"], paper_id): group
    for group in read_locale("browse-groups.json") for paper_id in group["papers"]
}
# A deeper topic is available only while its reviewed method is in the paper.
MECHANISM_GROUPS = {
    (topic["branch"], topic["topic"], method): child
    for topic in read_locale("browse-mechanisms.json")
    for child in topic["children"] for method in child["methods"]
}
HAN = re.compile(r"[\u3400-\u9fff]")
CN_TERMS = {
    "KV缓存与复用": "键值缓存与复用", "beam search": "束搜索", "token/s": "词元/秒",
    "Inference enc. + dec.": "编码与解码推理", "Improved cache hit": "缓存命中改善",
    "Our policy": "本文策略", "Attention masking effect": "注意力掩码的影响",
    "Efficiency and limitations": "效率与局限", "Production deployment": "生产部署",
    "decode-maximal batching": "解码优先组批", "Cache-aware scheduling": "缓存感知调度",
    "Local scheduler": "局部调度器", "stall-free batching": "不停顿组批",
    "Shared prefix": "共享前缀", "LM-Eval Results": "语言模型评测结果",
    "Needle Retrieval": "针检索", "Passage Retrieval": "段落检索",
    "Limitations": "局限", "Setup": "实验设置", "Streaming Buffer": "流式缓冲区",
    "Retr.Semantic": "语义检索", "Avg. bit": "平均位宽", "Avg.": "均值",
    "Memory": "内存", "Full": "完整缓存", "Virtual Token Counter": "虚拟词元计数器",
    "Multi-Query Attention": "多查询注意力", "Speculative Sampling": "投机采样",
    "Recurrent Drafter": "ReDrafter", "Draft & Verify": "草拟与验证",
    "profiling": "性能剖析", "scaffold": "支架缓存", "worker": "工作实例",
    "batch": "批量", "beam": "束宽", "query": "查询", "head": "头", "tile": "分块",
    "token": "词元", "Top-K": "前 K 项", "top-k": "前 k 项", "TopK": "前 K 项",
    "HTML": "网页", "PDF": "文档", "API": "接口", "nucleus": "核采样",
}
TERM_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(map(re.escape, sorted(CN_TERMS, key=len, reverse=True))) + r")(?![A-Za-z0-9])")


def chinese(text):
    localized = TERM_PATTERN.sub(lambda match: CN_TERMS[match[0]], text)
    return re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", localized)


def english(text):
    if not text:
        return text
    if text in EN:
        return EN[text]
    if HAN.search(text):
        return "English translation pending."
    return text.replace("，", ", ")


def page(edition, filename="index.html"):
    template = (HERE / "static" / filename).read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: escape(UI[edition][m[1]], quote=True), template).encode()


def browse_fields(paper, edition):
    branch = paper["branch"]
    if paper.get("primary_topic_path"):
        def label(topic):
            return chinese(topic) if edition == "zh" else CATALOG_EN.get(topic, EN.get(topic, topic))

        path = [{"key": topic, "label": label(topic), "origin": "catalog"}
                for topic in paper["primary_topic_path"][1:]]
        first = path[0] if path else {"key": "", "label": "", "origin": "none"}
        return {"branchKey": branch, "branch": label(branch), "subbranch": first["label"],
                "subbranchKey": first["key"], "subbranchLabel": first["label"],
                "subbranchOrigin": first["origin"], "topicPath": path}
    # Existing links use the English branch name as the identifier.
    branch_key = EN.get(branch, branch)
    catalog = paper["subbranch"]
    catalog_label = chinese(catalog) if edition == "zh" else EN.get(catalog, catalog)
    key, label, origin = catalog, catalog_label, "catalog"
    if not catalog:
        group = BROWSE_GROUPS.get((branch, paper["id"]))
        key, label, origin = (group["key"], group[edition], "atlas") if group else ("", "", "none")
    path = [{"key": key, "label": label, "origin": origin}] if key else []
    for method in paper.get("methods", []):
        detail = MECHANISM_GROUPS.get((branch, key, method.get("id")))
        if detail and method.get("evidence"):
            path.append({"key": detail["key"], "label": detail[edition], "origin": "atlas"})
            break
    return {
        "branchKey": branch_key, "branch": chinese(branch) if edition == "zh" else branch_key,
        "subbranch": catalog_label, "subbranchKey": key,
        "subbranchLabel": label, "subbranchOrigin": origin, "topicPath": path,
    }


def localize_atlas(data, edition):
    tr = english if edition == "en" else chinese
    papers = []
    for paper in data["papers"]:
        title = paper["title"]
        zh_title = TITLES.get(title, title)
        name = paper["name"]
        if edition == "zh":
            name = (chinese(name) if name != title.split(":")[0] else zh_title.split("：")[0])
            title = zh_title
        methods = []
        aliases = [paper["title"], zh_title, paper["name"]]
        for m in paper["methods"]:
            methods.append({
                "id": m.get("id"), "name": tr(m["name"]), "operation": tr(m["operation"]),
                "conditions": [tr(v) for v in m["conditions"]],
                "costs": [tr(v) for v in m["costs"]], "evidence": m["evidence"],
            })
            for key in ("name", "operation"):
                aliases.extend((m[key], english(m[key]), chinese(m[key])))
        papers.append({**paper, "title": title, "name": name, **browse_fields(paper, edition),
                       "version": tr(paper["version"]), "methods": methods, "searchAliases": aliases,
                       "findings": [{**f, "claim": tr(f["claim"])} for f in paper["findings"]],
                       "unknowns": [{k: tr(v) for k, v in u.items()} for u in paper["unknowns"]]})
    relations = []
    for item in data["relations"]:
        record = dict(item)
        for k in ("method", "targetMethod", "scope", "changed", "kept", "mechanism"):
            if record.get(k):
                record[k] = tr(record[k])
        if "scopes" in record:
            record["scopes"] = [tr(v) for v in record["scopes"]]
        record["evidence"] = [{**e, "role": tr(e["role"])} for e in record["evidence"]]
        relations.append(record)
    return {**data, "papers": papers, "relations": relations}


def localize_evidence(item, edition):
    result = dict(item)
    tr = english if edition == "en" else chinese
    for k in ("version", "locator"):
        result[k] = tr(result[k])
    if edition == "en":
        result.pop("paraphrase", None)
        if "issue" in result:
            result["issue"] = UI["en"]["sourceUnavailable"]
    else:
        result["paraphrase"] = chinese(result["paraphrase"])
    return result


def original_page(item, paper):
    """Read a pinned passage in its original language, outside the Chinese edition."""
    data = localize_evidence(item, "en")
    if "context" in data:
        left, hit, right = map(escape, data["context"])
        passage = f'<blockquote class="source-passage"><p>{left}<mark>{hit}</mark>{right}</p></blockquote>'
    else:
        passage = f'<p class="reader-issue">{escape(UI["en"]["sourceUnavailable"])}</p>'
    paper_path = "/en/?" + urlencode({"paper": paper["id"], "tab": "paper"})
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Original passage · {escape(paper["name"])} · Crossroads</title>
<link rel="icon" href="/mark.svg"><link rel="stylesheet" href="/atlas.css">
<link rel="stylesheet" href="/reader.css"><link rel="stylesheet" href="/worldtree.css"></head>
<body class="source-page"><header class="source-mast"><nav aria-label="Research atlas">
<a class="source-home" href="/en/"><img src="/mark.svg" width="28" height="28" alt="">Crossroads</a>
<a href="{escape(paper_path)}">Paper details</a></nav></header>
<main class="source-reader"><div class="source-heading">
<p class="source-kicker">Original passage</p><h1>{escape(paper["title"])}</h1>
</div><div class="source-sheet"><dl class="source-metadata">
<div><dt>Location</dt><dd>{escape(data["locator"])}</dd></div>
<div><dt>Version</dt><dd>{escape(data["version"])}</dd></div></dl>
{passage}
<a class="source-out" href="{escape(data["url"])}" rel="noreferrer">Open the published source <span aria-hidden="true">↗</span></a>
</div></main></body></html>""".encode()
