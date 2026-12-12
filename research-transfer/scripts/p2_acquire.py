#!/usr/bin/env python3
"""Checkpoint OpenAlex title searches and freeze screened P2 catalog batches."""

import argparse
import concurrent.futures
import gzip
import hashlib
import sqlite3
import tempfile
from contextlib import closing
import json
from pathlib import Path
import re
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from zipfile import ZipFile, ZipInfo

from catalog_import import FORMAT
from openalex import OpenAlex, _work


ROOT = Path(__file__).resolve().parents[2]
EVALUATION, FOUNDATION, ATTENTION = "评估与负载", "共同基础", "注意力内核"
SERVING, SPECULATIVE, CACHE = "在线服务调度", "投机解码", "KV缓存与复用"
# Search narrow kernel, workload and architecture topics before the larger branches.
QUERIES = [
    (EVALUATION, "LLM inference benchmark"),
    (ATTENTION, "attention kernel"),
    (FOUNDATION, "LLM inference quantization"),
    (EVALUATION, "LLM serving benchmark"),
    (ATTENTION, "FlashAttention"),
    (FOUNDATION, "LLM inference acceleration"),
    (SERVING, "LLM serving"),
    (CACHE, "KV cache"),
    (SPECULATIVE, "speculative decoding"),
    (EVALUATION, "long context benchmark"),
    (EVALUATION, "LLM inference workload"),
    (ATTENTION, "sparse attention inference"),
    (FOUNDATION, "low-bit LLM inference"),
    (EVALUATION, "LLM inference performance"),
    (ATTENTION, "linear attention language models"),
    (FOUNDATION, "mixture of experts inference"),
    (SERVING, "language model serving"),
    (CACHE, "key value cache"),
    (SPECULATIVE, "parallel decoding language models"),
    (EVALUATION, "long-context evaluation"),
    (ATTENTION, "efficient attention long context"),
    (FOUNDATION, "weight-only quantization"),
    (EVALUATION, "long context retrieval benchmark"),
    (ATTENTION, "attention accelerator transformer"),
    (FOUNDATION, "grouped query attention"),
    (SERVING, "LLM scheduling"),
    (CACHE, "prefix caching"),
    (SPECULATIVE, "draft model decoding"),
    (EVALUATION, "LLM inference energy"),
    (ATTENTION, "sparse attention transformer inference"),
    (FOUNDATION, "language model inference quantization"),
    (SERVING, "prefill decoding"),
    (EVALUATION, "LLM serving performance"),
    (ATTENTION, "attention GPU transformer"),
    (FOUNDATION, "LLM inference accelerator"),
    (SPECULATIVE, "speculative sampling language"),
    (EVALUATION, "LLM serving workload"),
    (ATTENTION, "flash attention"),
    (SERVING, "language model inference serving"),
    (FOUNDATION, "LLM inference efficiency"),
    (EVALUATION, "long context language models benchmark"),
    (CACHE, "KV cache compression"),
    (FOUNDATION, "multi-head latent attention"),
    (FOUNDATION, "rotary position embedding"),
    (ATTENTION, "attention decoding"),
    (EVALUATION, "LLM inference latency"),
    (ATTENTION, "block sparse attention"),
    (EVALUATION, "benchmarking language model serving"),
    (EVALUATION, "long context position benchmark"),
    (ATTENTION, "attention prefill"),
    (FOUNDATION, "multi query attention"),
    (EVALUATION, "characterizing LLM inference"),
    (ATTENTION, "paged attention"),
    (EVALUATION, "LLM inference profiling"),
    (EVALUATION, "LLM inference simulator"),
    (ATTENTION, "sparse attention long context"),
    (FOUNDATION, "positional interpolation language models"),
    (EVALUATION, "LLM serving traces"),
    (EVALUATION, "LLM inference benchmarking"),
    (ATTENTION, "attention mask inference"),
    (EVALUATION, "needle haystack long context"),
    (ATTENTION, "sliding window attention language models"),
]
# Require a positive title-level mechanism or systems context for every query.
PATTERNS = {
    EVALUATION: (
        r"\b(?:benchmark\w*|evaluat\w*|profil\w*|workload\w*|measure\w*|characteri[sz]\w*|performance|energy|latency|throughput|simulat\w*|carbon|efficiency|assess\w*)\b",
        r"(?:\bllms?\b|language models?|long.context|\bllm.serving\b|\bllm.inference\b)",
    ),
    FOUNDATION: (
        r"(?:quantiz\w*|low.bit|\bint[248]\b|weight.only|mixture.of.experts|\bmoe\b|group(ed)?.query|accelerat\w*|inference efficien\w*|efficient.*inference|multi.query)",
        r"(?:\bllms?\b|language models?|\binference\b|group(ed)?.query attention|weight.only quantization.*transformer)",
    ),
    ATTENTION: (
        r"(?:\battention\b|flash.?attention|flash.?infer)",
        r"(?:kernel|flash.?attention|flash.?infer|sparse|linear attention|accelerat\w*|\bgpus?\b|long.context|transformer|hardware|\bllms?\b)",
    ),
    SERVING: (
        r"(?:serving|schedul\w*|prefill|batching|resource allocation|disaggregat\w*)",
        r"(?:\bllms?\b|language models?|\bprefill\b.*decod\w*|decod\w*.*\bprefill\b)",
    ),
    CACHE: (
        r"(?:\bkv[ -]?cache\w*|key.value cach\w*|\bkv cach\w*|prefix cach\w*)",
        r"(?:\bkv[ -]?cache\w*|key.value cach\w*|\bkv cach\w*|\bllms?\b|language models?)",
    ),
    SPECULATIVE: (
        r"(?:speculati\w* decod\w*|speculative sampl\w*|draft model|parallel decod\w*)",
        r"(?:speculati\w* decod\w*|\bllms?\b|language models?|autoregressive)",
    ),
}
EXCLUDE = re.compile(
    r"\b(?:video|diffusion|image|visual|vision|multimodal|multi-modal|speech|robotics|protein|genome|genomic|patholog\w*|segmentation|electrocardi\w*|radiology|astronom\w*|recommendation|recommender|clinical|attack\w*|malicious|malware|exploit\w*|adversarial|poison\w*|jailbreak\w*|side.channel|backdoor|federated|watermark\w*|training.only|treatment|diagnosis|magnetic resonance|graph neural|object detection)\b",
    re.I,
)
SOURCE_CUTOFF = "2026-11-21"
RULESET = "p2-inference-titles-v3"
# Limit first-release acquisition to arXiv and established scholarly publication channels.
DOI_PREFIXES = {
    "10.48550",
    "10.18653",
    "10.1145",
    "10.1109",
    "10.23919",
    "10.1016",
    "10.1007",
    "10.1162",
    "10.5555",
    "10.1609",
    "10.52202",
    "10.15695",
    "10.14778",
    "10.2312",
}
EXTRA_EXCLUDE = re.compile(
    r"\b(?:audio|speaker|acoustic|speech|point.cloud|agricultur\w*|maize|crop|surgical|"
    r"motor imagery|eeg|ecg|forensics|astronomy|brain|disease|cancer|patient|medical|"
    r"satellite|anomaly detection|outlier detection|fault diagnos\w*|remote sensing|"
    r"forecast\w*|time.series|multivariate|side.channels?|timing leak\w*|privacy|"
    r"defen[cs]e|security|secure|quadrature|gauss sums|change.point|regression|"
    r"trajectory|pedestrian|drones?|manufactur\w*|offloading tasks|job.shop|"
    r"hyperspectral|reinforcement learning training|efficient rl training|train on prefill|"
    r"protein|biomed\w*|biolog\w*|spatial transcript\w*|molecular|dna|multimedia|"
    r"wireless|re.identification|game.theoretic|spatiotemporal|action recognition|"
    r"geometric|\bvlms?\b|\bmllms?\b|speaker verification|self.driving|autonomous driving|agent orchestration|vulnerabilit\w*|fuzzing|"
    r"fuzz test\w*|security|fuzzbench|logical inference|inference capability|cross.cultural|life sciences|"
    r"child gaze|super.resolution|gaussian mixture|capacity estimation|late in training|debris detection|"
    r"zooplankton|\w*\sclassification|batter(?:y|ies)|hallucination detectors?|feature extraction|"
    r"post.quantum|text.to.image|video generation|bayesian network|computational fluid|reinforcement learning training)\b",
    re.I,
)
LANGUAGE = re.compile(
    r"(?:\bllms?\b|language model(?:l?ing|s)?|\bgpts?\b|autoregressive (?:transformers?|models?)|long.context decod|autoregressive decod)",
    re.I,
)
TRANSFORMER = re.compile(r"\btransformers?\b", re.I)
SYSTEMS = re.compile(
    r"inference|serving|latenc\w*|throughput|workload|performance|memory|hardware|gpu|accelerat\w*|decod\w*|efficien\w*|compute|speed|prefill|on.device|mobile|edge|low.precision",
    re.I,
)
PERFORMANCE = re.compile(
    r"inference|serving|workload|latenc\w*|throughput|power|energy|long.context.*retriev|retriev.*long.context|needle.in.a.haystack|context window",
    re.I,
)
BRANCH_REASONS = {
    EVALUATION: "performance, workload or long-context retrieval measurement",
    FOUNDATION: "an inference architecture, accelerator or quantization technique",
    ATTENTION: "an efficient attention implementation or long-context attention mechanism",
    SERVING: "language-model serving or autoregressive request scheduling",
    CACHE: "KV-cache management or inference-time prefix reuse",
    SPECULATIVE: "drafting, verification or speculative/parallel token decoding",
}


def primary_branch(title, queried_branch):
    title = title.casefold()
    if re.search(
        r"benchmark|characteriz.{0,30}workload|trace(?:lab|[- ]based)|measur.{0,25}latency|workload dataset",
        title,
    ):
        return EVALUATION
    if re.search(
        r"speculative (?:decod|sampl)|speculation control|tree speculation|draft tree|draft model|multiple decoding heads",
        title,
    ):
        return SPECULATIVE
    if re.search(r"\bkv[ -]?cach|key[ -]?value cach|prefix cach|context cach", title):
        return CACHE
    if re.search(r"flash[ -]?attention|sparse attention|attention kernel|mixed.precision attention", title):
        return ATTENTION
    if re.search(r"quantiz|low.bit", title):
        return FOUNDATION
    return queried_branch


def strict_selection(work, branch, query):
    title = work["title"].casefold().replace("–", "-").replace("‐", "-")
    prefix = (work.get("doi") or "").lower().removeprefix("https://doi.org/").split("/")[0]
    has_arxiv = any(
        "arxiv.org/" in str(loc.get("landing_page_url") or "").lower() for loc in work.get("locations", [])
    )
    if prefix not in DOI_PREFIXES and not has_arxiv:
        return None, "source_outside_first_pass"
    if EXTRA_EXCLUDE.search(title) or EXCLUDE.search(title):
        return None, "outside_text_inference"
    language = LANGUAGE.search(title)
    deployment = SYSTEMS.search(title)
    architecture = re.search(
        r"grouped.query attention|multi[ -](?:head latent|query) attention|rotary position|position(?:al)? interpolation",
        title,
    )
    if branch == FOUNDATION and architecture:
        eligible = (
            language
            or TRANSFORMER.search(title)
            or re.search(
                r"grouped.query attention|multi[ -](?:head latent|query) attention|rotary position embed", title
            )
        )
    elif branch == EVALUATION and query in {
        "LLM serving traces",
        "LLM inference simulator",
        "needle haystack long context",
        "long context position benchmark",
        "characterizing LLM inference",
        "LLM inference profiling",
        "LLM inference latency",
    }:
        eligible = (
            (language or "long-context" in title)
            and re.search(r"serving|inference|retrieval|needle.in.a.haystack", title)
            and re.search(
                r"latenc|profil|simulat|traces?|characteri[sz]|(?:needle|retriev|position).*(?:long.context|benchmark)|(?:long.context|benchmark).*(?:needle|retriev|position)",
                title,
            )
        )
    elif branch == EVALUATION:
        eligible = (
            (language or re.search(r"long.context", title))
            and PERFORMANCE.search(title)
            and re.search(
                r"serving|engine|hardware|benchmark.{0,15}(?:local|llm inference)|"
                r"llm inference benchmark|latenc|throughput|cost|inference performance|"
                r"power|energy|workload|deployment|compute|scaling|optimiz|on.device|"
                r"arithmetic intensity|gpu|memory|carbon|retriev|context window|long.context.*needle",
                title,
            )
        )
    elif branch == FOUNDATION:
        # Statistical inference using generic mixtures of experts and numerical quantization do not identify LLM inference.
        eligible = (
            (language or (TRANSFORMER.search(title) and deployment))
            and deployment
            and re.search(
                r"quantiz|low.bit|grouped.query|accelerat|mixture.of.experts|mixture.of.expert|"
                r"\bmoe\b|inference efficien|efficien.*inference",
                title,
            )
        )
    elif branch == ATTENTION:
        flash = re.search(r"flash[ -]?attention|flashinfer", title)
        mechanism = re.search(
            r"sparse attention|linear attention|"
            r"attention (?:kernel|accelerat|implementation)|"
            r"(?:accelerat|kernel|long.context|hardwar|inference|gpu|efficient).*attention|"
            r"attention.*(?:inference|long.context|accelerat|kernel|gpu)",
            title,
        )
        eligible = flash or (
            mechanism
            and (
                language
                or (TRANSFORMER.search(title) and deployment)
                or re.search(
                    r"(?:long.context.*(?:inference|decoding)|(?:inference|decoding).*long.context)", title
                )
            )
        )
    elif branch == SERVING:
        eligible = re.search(
            r"\b(?:llm|language.model)s?[- ]+(?:inference|serving|inferencing|deployment)|"
            r"(?:serving|schedulers?|schedul\w*|inference|decode|deploying).*"
            r"(?:large.language.models?|\bllms?\b)|"
            r"(?:prefill.*decod|decod.*prefill)",
            title,
        )
        if query == "LLM scheduling":
            eligible = eligible and re.search(
                r"inference|serving|gpu|llm requests?|decoding|prefill|token.gen|batching", title
            )
    elif branch == CACHE:
        eligible = re.search(r"\bkv[ -]?cach|\bkey[ -]?value cach", title) or (language and "cach" in title)
    else:
        eligible = re.search(r"speculati\w* decod", title) or (
            language and re.search(r"draft|parallel decod|speculative sampl", title)
        )
    if not eligible:
        return None, "missing_inference_context"
    return f'Title identifies {BRANCH_REASONS[branch]}. Selected by OpenAlex title query "{query}".', None


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(path):
    with gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else path.open(encoding="utf-8") as f:
        return json.load(f)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)
    tmp.replace(path)


def source_key(index):
    return f"q{index + 1:02}"


def criteria(raw, branch):
    title = (raw.get("display_name") or "").lower().replace("–", "-").replace("‐", "-")
    if not raw.get("authorships") or raw.get("type") not in {"article", "preprint", "proceedings-article"}:
        return None
    if branch == FOUNDATION and re.search(
        r"grouped.query attention|multi[ -](?:head latent|query) attention|rotary position|position(?:al)? interpolation",
        title,
    ):
        return "Candidate positional or attention architecture for transformer inference."
    if branch == ATTENTION and re.search(
        r"paged.attention|block.sparse attention|sparse attention|sliding.window attention|attention.*(?:prefill|decoding)|(?:prefill|decoding).*attention",
        title,
    ):
        return "Candidate inference-time attention implementation."
    if branch == EVALUATION and re.search(
        r"benchmark|evaluat|characteri[sz]|profil|traces?|simulat|latenc|throughput|needle|haystack", title
    ):
        return "Candidate performance or long-context measurement."
    if EXCLUDE.search(title) or not all(re.search(p, title) for p in PATTERNS[branch]):
        return None
    return (
        "Title matches the inference branch screen: "
        + ", ".join(re.search(p, title)[0] for p in PATTERNS[branch])
        + "."
    )


def fetch(task, pages, failed, offline):
    i, page = task
    branch, term = QUERIES[i]
    qid = source_key(i)
    path = pages / f"{qid}-p{page:02}.json.gz"
    if path.is_file():
        return path
    if offline:
        return None
    filt = f"from_publication_date:2017-01-01,to_publication_date:{SOURCE_CUTOFF},title.search:{term}"
    api = OpenAlex()
    query = {"filter": filt, "per_page": 100, "page": page}
    payload = api.request(qid, **query)
    lookup = {
        "query_id": qid,
        "branch": branch,
        "term": term,
        "page": page,
        "parameters": query,
        "retrieved_at": now(),
        **api.queries[-1],
    }
    error = failed / f"{qid}-p{page:02}.json"
    if payload is None:
        write(error, lookup)
        return None
    selected = []
    for raw in payload["results"]:
        reason = criteria(raw, branch)
        if reason:
            work = _work(raw)
            work["p2_selection"] = {
                "branch": branch,
                "reason": reason,
                "query_id": qid,
                "page": page,
                "retrieved_at": lookup["retrieved_at"],
            }
            selected.append(work)
    write(path, {"query": lookup, "works": selected})
    error.unlink(missing_ok=True)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data-packs/p2")
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "workspace/p2/acquisition")
    parser.add_argument("--target", type=int, default=929)
    parser.add_argument("--batch-size", type=int, default=150)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--pages", type=int, default=8)
    parser.add_argument(
        "--export-checkpoints",
        action="store_true",
        help="Save a portable checksum-verified archive of cached pages and failed responses.",
    )
    parser.add_argument("--cached-only", action="store_true", help="Use saved pages without network requests.")
    parser.add_argument(
        "--coverage-first",
        action="store_true",
        help="Allocate remaining places to least-filled branches, prioritizing citations to mapped seed papers.",
    )

    parser.add_argument(
        "--priority-list", type=Path, help="Restrict newly allocated entries to this ordered title-review list."
    )
    args = parser.parse_args()
    if min(args.target, args.batch_size, args.workers, args.pages) < 1:
        parser.error("Use positive limits")
    # SQLite provides an OS-released process lock across Mac, Linux and Windows.
    key = hashlib.sha256(str(args.output.resolve()).encode()).hexdigest()
    lock_path = Path(tempfile.gettempdir()) / f"crossroads-p2-{key}.sqlite3"
    with closing(sqlite3.connect(lock_path, timeout=5)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        run(args)


def export_checkpoints(checkpoint, output):
    archive = output / "page-checkpoints.zip"
    tmp = archive.with_suffix(".tmp")
    paths = sorted((checkpoint / "pages").glob("q*-p*.json.gz"))
    errors = sorted((checkpoint / "errors").glob("q*-p*.json"))
    with ZipFile(tmp, "w") as out:
        for path in paths + errors:
            # Fixed zip metadata makes this archive reproducible from the same cached bytes.
            info = ZipInfo(path.relative_to(checkpoint).as_posix())
            out.writestr(info, path.read_bytes())
    tmp.replace(archive)
    write(
        output / "page-checkpoints.json",
        {
            "file": archive.name,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "bytes": archive.stat().st_size,
            "successful_pages": len(paths),
            "failed_pages": len(errors),
            "contents": "First-stage title/type selections, public API query metadata, per-page retrieval timestamps and failed request receipts.",
        },
    )


def run(args):
    output = args.output
    pages = args.checkpoint / "pages"
    failed = args.checkpoint / "errors"
    snaps = output / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)
    archive = output / "page-checkpoints.zip"
    if archive.is_file():
        metadata = read(output / "page-checkpoints.json")
        if hashlib.sha256(archive.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError("Portable page-checkpoint checksum mismatch")
        with ZipFile(archive) as saved:
            for name in saved.namelist():
                if not re.fullmatch(r"(pages/q\d+-p\d+\.json\.gz|errors/q\d+-p\d+\.json)", name):
                    raise ValueError("Unexpected checkpoint entry")
                dest = args.checkpoint / name
                recovered = args.checkpoint / "pages" / (Path(name).stem + ".json.gz")
                if name.startswith("errors/") and recovered.is_file():
                    continue
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dest.with_suffix(dest.suffix + ".tmp")
                    tmp.write_bytes(saved.read(name))
                    tmp.replace(dest)
    base_plan = {
        "source": "OpenAlex",
        "screen": RULESET,
        "cutoff": SOURCE_CUTOFF,
        "first_publication_date": "2017-01-01",
        "per_page": 100,
        "order": "OpenAlex default relevance",
        "query_plan": [
            {"query_id": source_key(i), "branch": b, "title_search": t} for i, (b, t) in enumerate(QUERIES)
        ],
    }
    plan_path = output / "acquisition-plan.json"
    if plan_path.exists():
        previous = read(plan_path)
        old_queries = previous["query_plan"]
        if base_plan["query_plan"][: len(old_queries)] != old_queries or any(
            previous[k] != base_plan[k] for k in base_plan if k != "query_plan"
        ):
            raise ValueError("Existing query IDs and query settings are immutable. Append new queries.")
    write(plan_path, base_plan)
    seen = set()
    batches = []
    count = 0
    branch_counts = Counter()

    def record_batch(path, bundle):
        nonlocal count
        ids = {w["id"] for w in bundle["works"]}
        if ids & seen or len(ids) != len(bundle["works"]):
            raise ValueError("Repeated Work ID in frozen snapshots")
        seen.update(ids)
        branch_counts.update(w["p2_selection"]["branch"] for w in bundle["works"])
        count += len(ids)
        batches.append(
            {
                "path": "snapshots/" + path.name,
                "works": len(ids),
                "retrieved_at": bundle["retrieved_at"],
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "status": "complete",
            }
        )

    old_status = output / "acquisition-status.json"
    try:
        previous_status = read(old_status) if old_status.exists() else {}
    except (ValueError, UnicodeError):
        corrupted = old_status.read_bytes()
        digest = hashlib.sha256(corrupted).hexdigest()
        saved = args.checkpoint / f"damaged-status-{digest}.json"
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(corrupted)
        previous_status = {}

    previous_digests = {Path(b["path"]).name: b["sha256"] for b in previous_status.get("batches", [])}
    historical_pages = previous_status.get("completed_pages", [])
    for entry in historical_pages:
        if not (pages / entry["checkpoint"]).is_file():
            raise ValueError(
                "Missing historical page. Restore page-checkpoints.zip before continuing: "
                + entry["checkpoint"]
            )

    for old in sorted(snaps.glob("batch-*.json.gz")):
        if (
            old.name in previous_digests
            and previous_digests[old.name] != hashlib.sha256(old.read_bytes()).hexdigest()
        ):
            raise ValueError("Frozen batch checksum mismatch: " + old.name)
        document = read(old)
        expected = len(batches) + 1
        if (
            old.name != f"batch-{expected:03}.json.gz"
            or document.get("format") != FORMAT
            or document.get("source") != "OpenAlex"
            or document["selection"]["batch"] != expected
        ):
            raise ValueError("Missing or misnumbered frozen batch: " + old.name)
        record_batch(old, document)
    if set(previous_digests) - {Path(b["path"]).name for b in batches}:
        raise ValueError("The historical status names a missing frozen snapshot.")
    lookup_by_page = {}
    for b in batches:
        for entry in read(output / b["path"])["queries"]:
            lookup_by_page[entry["query_id"], entry["page"]] = entry
    pending = {}
    exclusions_path = output / "title-exclusions.json"
    exclusions = read(exclusions_path) if exclusions_path.exists() else {}
    completed = {}
    exhausted = set()
    seen_hits = set()
    hit_count = 0
    strict_rejections = {}
    priority_rows = read(args.priority_list)["works"] if args.priority_list else []
    priority = {r["work_id"]: r for r in priority_rows}
    if len(priority) != len(priority_rows):
        raise ValueError("Repeated ID in priority list")
    seed_file = output / "seed-aliases.json.gz"
    seed_ids = {w["id"] for w in read(seed_file)["works"]} if seed_file.exists() else set()

    def flush(n):
        if args.priority_list:
            chosen = [pending[r["work_id"]] for r in priority_rows if r["work_id"] in pending][:n]
        elif args.coverage_first:
            grouped = defaultdict(deque)
            ranked = sorted(pending.values(), key=lambda w: -len(set(w["referenced_works"]) & seed_ids))
            for work in ranked:
                grouped[work["p2_selection"]["branch"]].append(work)
            loads = branch_counts.copy()
            chosen = []
            for _ in range(n):
                branch = min(grouped, key=lambda b: (loads[b], b))
                chosen.append(grouped[branch].popleft())
                loads[branch] += 1
                if not grouped[branch]:
                    del grouped[branch]
        else:
            chosen = list(pending.values())[:n]
        keys = {(w["p2_selection"]["query_id"], w["p2_selection"]["page"]) for w in chosen}
        logs = [lookup_by_page[k] for k in sorted(keys)]
        path = snaps / f"batch-{len(batches) + 1:03}.json.gz"
        bundle = {
            "format": FORMAT,
            "source": "OpenAlex",
            "retrieved_at": max(log["retrieved_at"] for log in logs),
            "selection": {
                "ruleset": RULESET,
                "batch": len(batches) + 1,
                "candidate_type": "title-screened catalog metadata",
                "allocation": (
                    "ordered, individually title-screened seed-citing shortlist"
                    if args.priority_list
                    else "least-filled branches, seed citations, then query order"
                    if args.coverage_first
                    else "query order"
                ),
                **(
                    {
                        "priority_list": args.priority_list.name,
                        "priority_sha256": hashlib.sha256(args.priority_list.read_bytes()).hexdigest(),
                    }
                    if args.priority_list
                    else {}
                ),
            },
            "queries": logs,
            "works": chosen,
        }
        write(path, bundle)
        record_batch(path, bundle)
        for w in chosen:
            pending.pop(w["id"])
        print(f"{path.name}: {len(chosen)} works; {count} frozen", flush=True)

    def retry_time():
        deadlines = []
        for f in failed.glob("*.json"):
            info = read(f)
            if info.get("http_status") == 429:
                try:
                    deadlines.append(
                        datetime.fromisoformat(info["retrieved_at"])
                        + timedelta(seconds=int(info.get("retry_after") or 60))
                    )
                except (ValueError, TypeError):
                    pass
        return max(deadlines, default=None)

    skipped = []

    def progress(final=False):
        errors = [read(f) for f in sorted(failed.glob("*.json"))]
        prior_errors = previous_status.get("failure_history", previous_status.get("failed_pages", []))
        history = {(e["query_id"], e["page"], e["retrieved_at"]): e for e in prior_errors + errors}
        status = {
            "updated": now(),
            "target_openalex_work_ids": args.target,
            "frozen_work_ids": count,
            "status": "target_reached" if count >= args.target else "partial",
            "batches": batches,
            "deferred_pages": skipped,
            "retry_not_before": retry_time().isoformat() if retry_time() else None,
            "completed_pages": list(completed.values()),
            "failed_pages": errors,
            "failure_history": list(history.values()),
            "returned_page_hits": sum(q["returned"] for q in completed.values()),
            "initial_title_type_hits": sum(q["screened_hits"] for q in completed.values()),
            "strict_rejections": strict_rejections,
            "screened_page_hits": hit_count,
            "unique_screened_hits_seen": len(seen_hits),
            "repeated_work_id_page_hits": hit_count - len(seen_hits),
            "unique_screened_unfrozen": len(seen_hits - seen),
        }
        write(output / "acquisition-status.json" if final else args.checkpoint / "run-progress.json", status)

    stable_status = (
        previous_status.get("batches") == batches
        and previous_status.get("frozen_work_ids") == count
        and bool(previous_status.get("completed_pages"))
        and previous_status.get("status") == "target_reached"
        and previous_status.get("target_openalex_work_ids", count + 1) <= count
        and previous_status.get("unique_screened_hits_seen", 0) >= count
        and previous_status.get("screened_page_hits", 0) >= previous_status.get("unique_screened_hits_seen", 0)
        and previous_status.get("returned_page_hits") == sum(q["returned"] for q in historical_pages)
    )
    rebuild = count >= args.target and not stable_status
    if count >= args.target and stable_status:
        if args.export_checkpoints:
            export_checkpoints(args.checkpoint, output)
        print(f"Already frozen {count} works")
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        max_pages = max([args.pages] + [e["page"] for e in historical_pages])
        for page in range(1, max_pages + 1):
            if count >= args.target and not historical_pages and not rebuild:
                break
            # Interleave six branches in each page before taking the next group; freeze stable output order.
            indices = [i for i in range(len(QUERIES)) if i not in exhausted]
            for offset in range(0, len(indices), args.workers):
                if count >= args.target and not historical_pages and not rebuild:
                    break
                group = indices[offset : offset + args.workers]
                deadline = retry_time()
                offline = (
                    args.cached_only
                    or count >= args.target
                    or (deadline is not None and deadline > datetime.now(timezone.utc))
                )
                paths = list(pool.map(lambda i: fetch((i, page), pages, failed, offline), group))
                for i, path in zip(group, paths):
                    qid = source_key(i)
                    if path is None:
                        if offline:
                            skipped.append(
                                {
                                    "query_id": qid,
                                    "page": page,
                                    "reason": "no checkpoint; offline or Retry-After active",
                                }
                            )
                        exhausted.add(i)
                        continue
                    doc = read(path)
                    q = doc["query"]
                    lookup_by_page[qid, page] = q
                    completed[qid, page] = {**q, "screened_hits": len(doc["works"]), "checkpoint": path.name}
                    if q["returned"] < 100 or page * 100 >= q["total_reported"]:
                        exhausted.add(i)
                    accepted = 0
                    for work in doc["works"]:
                        reason, reject = strict_selection(work, QUERIES[i][0], QUERIES[i][1])
                        wid = work["id"].rsplit("/", 1)[-1]
                        if wid in exclusions:
                            reject = "individual_title_exclusion"
                        if reject:
                            strict_rejections[reject] = strict_rejections.get(reject, 0) + 1
                            continue
                        accepted += 1
                        assigned = primary_branch(work["title"], QUERIES[i][0])
                        work["p2_selection"]["branch"] = assigned
                        work["p2_selection"]["reason"] = (
                            f"Title identifies {BRANCH_REASONS[assigned]}. "
                            f'Selected by OpenAlex title query "{QUERIES[i][1]}".'
                        )
                        hit_count += 1
                        seen_hits.add(work["id"])
                        if work["id"] not in seen and (not args.priority_list or work["id"] in priority):
                            if args.priority_list:
                                decision = priority[work["id"]]
                                if (
                                    decision["title"] != work["title"]
                                    or not set(work["referenced_works"]) & seed_ids
                                ):
                                    raise ValueError("Priority row title/seed citation mismatch: " + work["id"])
                                work["p2_selection"].update(
                                    branch=decision["branch"], reason=decision["reason"]
                                )
                            pending.setdefault(work["id"], work)
                    completed[qid, page]["accepted_hits"] = accepted
                while (
                    not (args.coverage_first or args.priority_list)
                    and len(pending) >= min(args.batch_size, args.target - count)
                    and count < args.target
                ):
                    flush(min(args.batch_size, args.target - count))
                progress()
        while pending and count < args.target:
            flush(min(len(pending), args.batch_size, args.target - count))
    if rebuild and seen - seen_hits:
        raise ValueError(
            "The preserved pages do not cover every frozen Work ID. Restore the portable page checkpoints."
        )
    progress(final=True)
    if args.export_checkpoints:
        export_checkpoints(args.checkpoint, output)


if __name__ == "__main__":
    main()
