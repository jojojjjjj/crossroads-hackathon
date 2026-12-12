"""Small self-contained research papers with locked HTML and explicit fact scopes."""

from argparse import Namespace
from html import escape
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "research-transfer/scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "explorer"))

from fact_review import approve_facts, inspection, record_review
from records import canonical
from run import Work
from sources import digest, parse_html, read_view, write_json


A = "arxiv:2601.01001"
B = "arxiv:2601.01002"
PASSAGES = {
    "e-core": "Independent scheduling preserves the output distribution by construction.",
    "e-main": "The separate runtime defers materialization until an input is committed.",
    "e-alt": "The fallback mode decouples readiness from execution.",
    "e-limit": "The guarantee requires independently seeded workers.",
    "e-external": "The follow-up can independently inspect the full readiness protocol.",
    "e-dead": "The superseded variant ties readiness to a provisional batch.",
    "e-scope": "Trial A assigns Fast, Control, and Alt. Trial B assigns Fast and Control.",
    "e-setup": "Trial A Fast uses batch size 8. The setup is printed in a separate section.",
    "e-fast": "Trial A Fast requests p50 Latency 12 ms.",
    "e-control": "Trial A Control requests p50 Latency 16 ms.",
    "e-fast-b": "Trial B Fast requests p50 Latency 21 ms.",
    "e-prose-one": "Trial A Fast requests p50 Latency improved by 5 ms against Control.",
    "e-prose-two": "Trial A Fast requests p50 Latency changed by -4 ms against Alt.",
    "e-unused": "A decorative observation unrelated to the research question.",
}
TABLE = {"e-fast", "e-control", "e-fast-b"}
METHOD_QUALITY = {"kind": "same_distribution", "reference": "Output distribution argument in the original paper."}


def metadata(pid, version="v1"):
    arxiv = pid.split(":", 1)[1] + version
    return {"paper_id": pid, "title": "Readiness proof" if pid == A else "Source reconciliation",
            "version": version, "version_url": "https://arxiv.org/abs/" + arxiv,
            "pdf_url": "https://arxiv.org/pdf/" + arxiv, "source_url": "https://arxiv.org/abs/" + arxiv,
            "branch": "Scheduling" if pid == A else "Kernels", "first_public_date": "2026-01-02"}


def make_pack(root, papers=(A, B)):
    path = root / "pack"
    path.mkdir()
    (path / "papers.jsonl").write_text("".join(canonical(metadata(paper)) + "\n" for paper in papers))
    return path


def work_at(pack, workspace, base=None):
    return Work(Namespace(pack=pack, workspace=workspace, relate=None, isolated_records=True), base)


def prepare_source(work, paper_id):
    paper = work.catalog[paper_id]
    folder = work.sources / "incoming" / (paper_id.split(":")[-1] + "-" + paper["version"])
    folder.mkdir(parents=True, exist_ok=True)
    articles = "".join(f'<p id="{key}">{escape(text)}</p>' for key, text in PASSAGES.items())
    html = f"<article>{articles}<p>{'Independent replay of the original design. ' * 80}</p></article>".encode()
    raw, index, view = (folder / name for name in ("source.html", "index.json", "read.txt"))
    raw.write_bytes(html)
    parsed = parse_html(html)
    write_json(index, parsed)
    view.write_text(read_view(parsed))
    return work.save_source(paper_id, {
        "url": paper["version_url"].replace("/abs/", "/html/"), "version": paper["version"], "format": "html",
        "sha256": digest(html), "index_sha256": digest(index.read_bytes()),
        **{key: str(path.relative_to(work.sources)) for key, path in (("raw", raw), ("index", index), ("read", view))},
    }, [])


def evidence(key):
    return {"id": key, "kind": "evidence", "matcher_version": "locked-span/1",
            "support": "substantive", "source_kind": "table" if key in TABLE else "prose",
            "original_excerpt": PASSAGES[key], "v1_projection_needle": PASSAGES[key],
            "v1": {"id": key, "anchor": key, "locator": key, "paraphrase": PASSAGES[key]}}


def method(key, ref, *, known=False, operation=None):
    return {"id": key, "kind": "method", "method_uid": "persistent-" + key,
            "v1": {"id": key, "name": "Method " + key, "phase": "execution",
                   "bottleneck": "Readiness coordination", "operation": operation or PASSAGES[ref],
                   "conditions": [], "costs": [], "evidence_ids": [ref],
                   **({"quality": METHOD_QUALITY} if known else {})},
            **({"quality_evidence_ids": [ref]} if known else {})}


def finding(key, ref, methods=()):
    return {"id": key, "kind": "finding", "method_refs": list(methods),
            "v1": {"id": key, "kind": "theory", "claim": PASSAGES[ref],
                   "conditions": [], "costs": [], "evidence_ids": [ref]}}


def unknown(key, ref, scope):
    return {"id": key, "kind": "unknown", "scope_ref": scope, "evidence_ids": [ref],
            "v1": {"field": "boundary for " + scope, "reason": PASSAGES[ref]}}


def dependency(owner, target, *, role="backing", group="core", paper=None, revision=None, affects=False):
    return {"item_id": owner, "role": role,
            "target": {"item_id": target, **({"paper_id": paper, "revision_id": revision} if paper else {})},
            **({"backing_group": group} if role == "backing" else {}), **({"affects_claim": True} if affects else {})}


def minimal(pid, doc, *, expanded=False):
    items = [method("m2", "e-core", known=True), finding("f2", "e-core", ["m2"]),
             unknown("u2", "e-limit", "m2"), *(evidence(key) for key in ("e-core", "e-limit", "e-unused"))]
    edges = [dependency("m2", "f2")]
    if expanded:
        items += [method("m1", "e-main"), finding("f1", "e-main"), finding("f-linked", "e-dead", ["m1"]),
                  unknown("u1", "e-dead", "m1"), evidence("e-main"), evidence("e-dead"), evidence("e-external")]
        edges += [dependency("m1", "f1")]
    return draft(pid, doc, items, edges)


def draft(pid, doc, items, edges):
    return {"schema_version": "0.2", "paper_id": pid,
            "document": {key: doc[key] for key in ("url", "version", "sha256", "index_sha256")},
            "items": items, "dependencies": edges}


def experiment(key):
    is_a = key == "exp-a"
    return {"id": key, "kind": "experiment", "label": "Trial A" if is_a else "Trial B",
            "arms": {"fast": "Fast", "control": "Control", **({"alt": "Alt"} if is_a else {})},
            "stat_scopes": ["p50"], "evidence_ids": ["e-scope"]}


def setting():
    return {"id": "setup", "kind": "setting", "printed": "batch size 8",
            "applies_to": [{"experiment_id": "exp-a", "arm": "fast", "evidence_id": "e-setup",
                            "span": "Trial A Fast uses batch size 8."}]}


def measurement(ref, value, *, arm="fast", experiment_id="exp-a", setting_ids=()):
    return {"experiment_id": experiment_id, "arm": arm, "setting_ids": list(setting_ids), "metric": "Latency",
            "units": "ms", "stat_scope": "p50", "denominator": "requests", "evidence_id": ref,
            "span": PASSAGES[ref], "value": value, "printed_value": str(value)}


def quantitative(pid, doc):
    data = minimal(pid, doc)
    value = finding("f10-result", "e-fast", ["m2"])
    value["v1"].update(kind="measurement", metrics=[{"name": "Latency", "unit": "ms", "value": 12}])
    value["measurements"] = [measurement("e-fast", 12, setting_ids=["setup"])]
    items = [experiment("exp-a"), experiment("exp-b"), setting(), value,
             *(evidence(key) for key in ("e-scope", "e-setup", "e-fast", "e-control", "e-fast-b",
                                         "e-prose-one", "e-prose-two"))]
    for n, ref, original, other in ((11, "e-prose-one", 5, "control"), (12, "e-prose-two", -4, "alt")):
        item = finding(f"f{n}", ref)
        item["v1"].update(kind="measurement", metrics=[{"name": "Latency", "unit": "ms", "value": original}])
        item["comparisons"] = [{"dispute_id": f"dispute-f{n}", "formula": "difference",
                                "prose": {**measurement(ref, original), "against_arm": other},
                                "table_arms": [measurement("e-fast", 12), measurement("e-control", 16, arm="control")]}]
        items.append(item)
    data["items"].extend(items)
    return data


def attach_relation(data, item_id, target, revision, target_method, target_finding, target_evidence):
    owner = data["paper_id"]
    value = {"kind": "BUILDS_ON", "subject": owner + "#m2", "object": target + "#" + target_method,
             "scope": "The reviewed proofs establish a narrower execution condition.",
             "kept": "Preserves readiness tracking", "changed": "Separates the run signal",
             "reported_conditions": ["independently seeded workers"], "open_conditions": ["mixed workloads"],
             "evidence": [{"paper_id": owner, "id": "e-core", "role": "successor_method"},
                          {"paper_id": target, "id": target_evidence, "role": "prior_method"}]}
    data["items"].append({"id": item_id, "kind": "relation", "v1": value})
    data["dependencies"].extend((
        dependency(item_id, "m2", role="endpoint"),
        dependency(item_id, target_method, role="endpoint", paper=target, revision=revision),
        dependency(item_id, target_finding, paper=target, revision=revision),
        dependency(item_id, target_evidence, role="evidence", paper=target, revision=revision),
    ))


def submit(work, data):
    path = work.records_dir / "draft.json"
    write_json(path, data)
    return work.submit_one(data["paper_id"], path)


def human_action(work, revision, item, *, decision="verified", role="full_audit", context=None):
    ready = inspection(work.db, revision)
    return {"revision_id": revision, "item_id": item, "role": role, "decision": decision,
            "note": "Independently checked against the locked source.", "reviewer": "Offline verifier",
            "reviewer_family": "human", "context_id": context or revision + ":" + role,
            "draft_sha256": ready["draft_sha256"],
            **{key: ready["items"][item][key] for key in ("dependency_digest", "evidence_digest")}}


def accept(work, result, *, decisions=None):
    revision = result["fact_revision_id"]
    with work.transaction():
        for item in inspection(work.db, revision)["items"]:
            record_review(work.db, human_action(work, revision, item, decision=(decisions or {}).get(item, "verified")))
        approve_facts(work.db, revision)
    return revision
