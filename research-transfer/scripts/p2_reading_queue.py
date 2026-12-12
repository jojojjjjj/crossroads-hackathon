#!/usr/bin/env python3
"""Prioritize catalog-only papers for source review against published inference methods."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re

from library import DEFAULT_RELEASE, Library, file_hash, open_release
from openalex import _identifier, _title_key
from sources import atomic_write, write_json


# Each phrase must occur in the title. The question is an instruction for the next reader.
# A paper-level citation can rank a match higher but never establishes a method relationship.
READING_QUESTIONS = {
    "评估与负载": [
        ("2404.06654#ruler-long-context", ("longbench", "needle in a haystack", "long context retrieval", "long context evaluation", "evaluating long context memory", "long context benchmark", "benchmark for long context"),
         "Record the retrieval task, context length, target depth, distractors and score. Does the experiment vary depth separately from length?"),
        ("2401.17644#burst-trace", ("workload characterization", "workload evolution", "serving workloads", "workload trace", "arrival trace", "bursty workloads", "characterizing coding agent workloads"),
         "Locate the origin of the arrival trace and the joint input/output length distribution. Is end-to-end tail latency measured under the replayed load?"),
        ("2405.05465#profile-driven-simulation", ("simulator for llm inference", "simulation framework", "serving simulator", "inference simulator", "serving simulation", "workload simulator"),
         "Identify the measured hardware and model used for calibration. Was latency prediction validated on held-out request shapes or arrival rates?"),
        ("2511.16682#scenario-controller", ("inference benchmark", "inference benchmarking", "benchmarking inference", "benchmarking large language model", "benchmarking llm", "llm inference benchmark"),
         "Locate the benchmark driver and its offered-load rule. Can prefill time, decode time and complete-request percentiles be reproduced for the same requests?"),
    ],
    "共同基础": [
        ("2305.13245#grouped-query-attention", ("grouped query attention", "grouped query", "group query", "grouped attention", "gqa", "head sharing"),
         "Record the numbers of query heads and KV heads, the checkpoint conversion or training budget, and whether quality was compared at matched inference cost."),
        ("2405.04434#latent-kv", ("multi head latent attention", "latent attention caches", "latent attention", "latent kv", "mla", "low rank attention"),
         "Identify the cached representation and ranks. At matched model size, do reported memory figures include all resident attention state and do speed measurements include decoding?"),
        ("2104.09864#rotary-position", ("rotary position", "rope scaling", "position embeddings", "position embedding", "position interpolation", "positional encoding"),
         "Identify the positional transformation, training and evaluation context lengths, and whether extrapolated lengths have task-level quality measurements."),
        ("2401.18079#pre-rope-key-quantization", ("rope aware quantization", "rotary aware quantization", "pre rope quantization"),
         "Locate the tensor being quantized and whether quantization occurs before or after the rotary transform. Is the reported speed for weights, KV state or both?"),
        ("1911.02150#multi-query-attention", ("multi query attention", "attention heads", "multi query", "key value heads", "kv heads"),
         "Locate which heads share keys and values. Does the paper compare decode bandwidth and model quality at matched sequence length and batch size?"),
        ("1901.02860#segment-recurrence", ("recurrent memory", "segment recurrence", "long context transformers", "memory transformer"),
         "Check how state crosses segment boundaries, which earlier positions remain accessible and whether distant-token retrieval is evaluated."),
    ],
    "注意力内核": [
        ("2205.14135#tiled-exact-attention", ("flashattention", "flash attention", "exact attention", "io aware", "attention kernel"),
         "Find the tiling or memory-access change. Are outputs checked against dense attention, and which GPU, sequence length, precision and phase generated the speedup?"),
        ("2501.01005#blocksparse-kv-layout", ("block sparse", "block sparsity", "sparse attention", "paged attention", "flashinfer"),
         "Identify the granularity of stored and read KV blocks. Check preprocessing, index construction and whether decoding time includes indirection."),
        ("2406.19707#predicted-kv-prefetch", ("kv cache offload", "kv cache offloading", "kv prefetch", "hierarchical kv cache management"),
         "Identify which cache entries move between memory tiers and how they are selected. Did timed decoding include transfers and scheduling, and was quality measured at the same resident budget?"),
        ("2412.05496#flex-mask-compiler", ("flexattention", "flex attention", "attention compiler", "attention compilation", "attention masks", "programmable attention"),
         "Check the mask or score transformation the compiler accepts. Which layouts, dynamic shapes and measurements include compilation or mask construction?"),
        ("2407.08608#async-tiled-attention", ("tensor core", "asynchronous", "attention on gpu", "attention kernels"),
         "Locate the GPU instructions or overlap assumptions and supported precision. Determine whether results are kernel-only or measured within model inference."),
        ("2311.01282#decoding-softmax", ("decoding attention", "flash decoding", "decode attention", "attention decoding"),
         "Check how the kernel partitions and merges KV reductions and which batch, cache lengths, device and end-to-end decode latency are reported."),
    ],
    "在线服务调度": [
        ("2401.09670#dist-pd", ("disaggregated", "disaggregation", "disaggregating", "prefill decode", "decoding disaggregation"),
         "Locate the prefill/decode placement and KV-transfer path. Does reported goodput include transfer under stated bandwidth and per-phase latency limits?"),
        ("2403.02310#sarathi-stallfree", ("chunked prefill", "chunked prefills", "prefill chunking", "prefill chunk", "prefill scheduling", "hybrid batching", "continuous batching"),
         "Check chunk size, arriving request lengths and how the scheduler accounts for decode stalls. Are TTFT and time per output token reported together under load?"),
        ("2407.00023#prefix-aware-routing", ("prefix aware", "prefix caching", "prefix sharing", "cache aware scheduling", "prefix cache"),
         "Locate the routing or scheduling rule, prefix reuse distribution and queueing measurements. Can cache gains be separated from changed traffic placement?"),
        ("2306.06000#s3-length-admission", ("output length", "length prediction", "length aware", "length predictor"),
         "Identify what is known about output length at admission. Check the length-error distribution and whether overestimation and underestimation alter tail latency."),
        ("2504.08784#slos-token-budget", ("slo aware", "slo constrained", "service level", "latency aware scheduling", "tail latency"),
         "Identify the latency objective and the admission or batching policy. Which request distribution, offered load and resource cap are shared by all comparisons?"),
    ],
    "投机解码": [
        ("2211.17192#leviathan-sampling", ("speculative sampling", "lossless speculative", "exact speculative", "speculative decoding"),
         "Read the acceptance and correction rules. Is the target sampling distribution preserved, and are end-to-end timings reported at matched temperature and batch size?"),
        ("2406.16858#eagle2-tree", ("draft tree", "draft trees", "tree based speculative", "eagle", "tree attention", "tree verification", "token tree"),
         "Identify how the draft tree is constructed and bounded. Does the verification cost include rejected branches at the reported batch size?"),
        ("2404.16710#layerskip-self", ("self speculative", "early exit", "layer skipping", "draft free"),
         "Check whether draft and verifier share layers or require additional training. Which model, exit depth and acceptance rate support the reported speed?"),
        ("2311.08252#rest", ("retrieval based speculative", "retrieval augmented speculative", "retrieval speculative", "retrieval based draft", "retrieval based decoding"),
         "Identify the draft retrieval corpus and lookup cost. Does end-to-end speed include retrieval and target verification, and how does acceptance change across domains?"),
    ],
    "KV缓存与复用": [
        ("2406.10774#query-aware-kv-pages", ("query aware", "query dependent", "kv retrieval", "cache retrieval", "kv selection", "page selection"),
         "Locate the unit selected per query. Are distant retrieval quality and whole-request P99 measured on the same mixed-length arrivals under a fixed total memory cap?"),
        ("2402.02750#asymmetric-quantization", ("kv cache quantization", "quantized kv", "quantization of kv", "low bit kv", "key value cache quantization"),
         "Check whether keys, values, scales and high-precision residuals all count toward memory. Are quality and timed decode measured on the same model and lengths?"),
        ("2312.07104#radix-prefix-reuse", ("prefix cache", "prefix caching", "prefix sharing", "shared prefix", "prefix reuse"),
         "Locate the cache reuse and invalidation rule. What prefix-hit rate, shared-token lengths, arrival pattern and memory cap were held fixed?"),
        ("2306.14048#heavy-hitter-eviction", ("cache eviction", "kv eviction", "heavy hitter", "token eviction", "kv cache pruning"),
         "Check which tokens are evicted, when the importance score is computed and whether retrieval depth and prompt length are independently varied at a fixed budget."),
        ("2309.17453#rolling-cache", ("attention sink", "streamingllm", "sliding window", "streaming inference"),
         "Record the retained initial and recent context, resident memory and position handling. Is quality tested on information outside that window?"),
    ],
}


def landing_page(row):
    arxiv_id = row.get("arxiv_id")
    if not arxiv_id and row["paper_id"].startswith("arxiv:"):
        arxiv_id = row["paper_id"].split(":", 1)[1]
    if arxiv_id:
        return "https://arxiv.org/abs/" + arxiv_id
    doi = _identifier(row.get("doi"))
    return doi if doi and doi.startswith("https://doi.org/") else row.get("version_url")


def reviewed_seed(library, method_id):
    paper_id, slug = method_id.split("#")
    record = library.records.get(paper_id, {})
    for method in record.get("methods", []):
        if method["id"] != slug:
            continue
        for local_id in method["evidence_ids"]:
            witness = library.witnesses.get(f"{paper_id}#evidence:{local_id}", {})
            if witness.get("verification") == "verified" and witness.get("source_url"):
                return {"method_id": method_id, "name": method["name"], "paper_title": library.catalog[paper_id]["title"],
                        "witness_id": witness["id"], "source_url": witness["source_url"], "locator": witness["locator"],
                        "version": witness["version"], "document_sha256": witness["sha256"]}
    return None


def published_links(library):
    """Keep one reviewed link per seed, preferring a cross-branch method comparison."""
    choices = defaultdict(list)
    for record in library.records.values():
        for edge in record["relationships"]:
            if edge["kind"] not in {"BUILDS_ON", "MODIFIES", "USES_MECHANISM"}:
                continue
            subject, target = edge["subject"], edge["object"]
            methods = [subject] if edge["kind"] == "USES_MECHANISM" else [subject, target]
            paper_ids = [mid.split("#")[0] for mid in methods]
            sources = {}
            for ref in edge["evidence"]:
                wid = f"{ref['paper_id']}#evidence:{ref['id']}"
                w = library.witnesses.get(wid)
                if w and w["verification"] == "verified" and w.get("source_url"):
                    sources.setdefault(w["paper_id"], {"witness_id": wid, "source_url": w["source_url"]})
            if not set(paper_ids) <= sources.keys():
                continue
            branches = {library.catalog[pid]["branch"] for pid in paper_ids}
            link = {k: edge[k] for k in ("subject", "kind", "object", "scope")}
            link["paper_sources"] = [sources[p] for p in dict.fromkeys(paper_ids)]
            key = (len(branches) < 2, len(methods) < 2, subject, target, edge["kind"])
            for method in methods:
                choices[method].append((key, link))
    return {k: min(options, key=lambda option: option[0])[1] for k, options in choices.items()}


def make_queue(base, pack, per_branch):
    unknown = base.catalog.keys() - pack.catalog.keys()
    if unknown:
        raise ValueError(f"The candidate pack omits {len(unknown)} papers from the base pack")
    base_counts = Counter(p.get("branch") or "unassigned" for p in base.catalog.values())
    reviewed_counts = Counter(pack.catalog[pid].get("branch") or "unassigned" for pid in pack.records)
    pack_counts = Counter(p.get("branch") or "unassigned" for p in pack.catalog.values())
    base_titles = {_title_key(p["title"]) for p in base.catalog.values()}
    new_ids = [pid for pid in sorted(pack.catalog.keys() - base.catalog.keys() - pack.records.keys())
               if _title_key(pack.catalog[pid]["title"]) not in base_titles]
    links = published_links(pack)
    cited = {(c["citing_id"], c["cited_id"]): c for c in pack.citations}
    grouped = defaultdict(list)
    unavailable_seeds = []
    for branch, questions in READING_QUESTIONS.items():
        for short_id, phrases, question in questions:
            method_id = "arxiv:" + short_id
            seed = reviewed_seed(pack, method_id)
            if not seed:
                unavailable_seeds.append(method_id)
                continue
            seed["existing_reviewed_assertion"] = links.get(method_id)
            seed_pid = method_id.split("#")[0]
            for paper_id in new_ids:
                row = pack.catalog[paper_id]
                if row.get("branch") != branch or not landing_page(row):
                    continue
                title = " " + _title_key(row["title"]) + " "
                if re.search(r"\b(?:survey|surveys|tutorial|systematic review)\b", title):
                    continue
                matched = [phrase for phrase in phrases if " " + phrase + " " in title]
                if not matched:
                    continue
                link = cited.get((paper_id, seed_pid)) or cited.get((seed_pid, paper_id))
                basis = {"matched_title_phrases": matched}
                if link:
                    basis["published_paper_citation"] = {k: link[k] for k in
                        ("citing_id", "cited_id", "source", "source_url", "retrieved_at")}
                best_phrase = max(matched, key=lambda phrase: len(phrase.split()))
                reason = (f"The candidate title names '{best_phrase}'. Compare it with the operation documented in "
                          f"'{seed['paper_title']}'. This branch has {reviewed_counts[branch]} reviewed papers.")
                if link:
                    reason += " The local citation record also provides a paper-level link for the comparison."
                entry = {"why_read_next": reason, "paper_id": paper_id, "title": row["title"], "branch": branch, "paper_url": landing_page(row),
                         "metadata_url": row.get("source_url") or row.get("source"), "review_status": "catalog_only",
                         "seed": seed, "selection_basis": basis, "condition_to_check_in_original": question}
                # Prefer a direct citation and a specific title overlap. Keep tie-breaking stable on replay.
                specificity = max(len(p.split()) for p in matched)
                prefix = " " + _title_key(row["title"].split(":", 1)[0]) + " "
                names_operation = any(" " + phrase + " " in prefix for phrase in matched)
                inference_in_title = bool(re.search(r"\b(?:inference|serving|latency|throughput|memory|capacity|gpu|cache)\b", title))
                training_focus = not inference_in_title and any(word in title for word in
                                                                 (" training ", " parameterization ", " learning dynamics "))
                sort_key = (-bool(link), method_id not in links, -specificity, training_focus, not names_operation,
                            not inference_in_title, -len(matched),
                            paper_id, method_id)
                grouped[branch].append((sort_key, entry))
    branch_order = sorted(grouped, key=lambda b: (reviewed_counts[b], b))
    slots = defaultdict(list)
    for branch in branch_order:
        used_methods, used_papers = set(), set()
        for _, entry in sorted(grouped[branch], key=lambda item: item[0]):
            seed_id = entry["seed"]["method_id"]
            if seed_id in used_methods or entry["paper_id"] in used_papers:
                continue
            used_methods.add(seed_id)
            used_papers.add(entry["paper_id"])
            slots[branch].append(entry)
            if len(slots[branch]) == per_branch:
                break
    queue = []
    for rank_within_branch in range(per_branch):
        for branch in branch_order:
            if rank_within_branch < len(slots[branch]):
                queue.append({"rank": len(queue) + 1, **slots[branch][rank_within_branch]})
    return {
        "base_version": base.manifest["version"], "pack_version": pack.manifest["version"],
        "pack_cutoff": pack.cutoff, "base_manifest_sha256": file_hash(base.directory / "manifest.json"),
        "pack_manifest_sha256": file_hash(pack.directory / "manifest.json"),
        "catalog_sha256": pack.manifest["files"]["papers.jsonl"]["sha256"],
        "scope": "Candidates are new catalog-only entries. Each selection is a question for original reading. A cited seed passage supports only the seed method.",
        "ordering": "Round-robin by reviewed branch coverage, then direct paper citation, an existing reviewed seed assertion, longest matching title phrase, inference before training-only focus, operation named in the main title, an inference or resource signal in the title, number of matches and stable paper ID. Each branch uses distinct candidates and seed methods.",
        "branch_counts": {b: {"base": base_counts[b], "pack": pack_counts[b], "reviewed": reviewed_counts[b],
                              "queued": len(slots[b])} for b in sorted(pack_counts)},
        "unavailable_seed_method_ids": unavailable_seeds, "queue": queue,
    }


def render_markdown(report):
    lines = ["# Original-reading queue", "",
             f"Candidate pack `{report['pack_version']}`, compared with base `{report['base_version']}`. "
             f"The catalog cutoff is {report['pack_cutoff']}.",
             "", report["scope"], "", report["ordering"], ""]
    for entry in report["queue"]:
        seed = entry["seed"]
        lines += [f"## {entry['rank']}. {entry['title']}", "",
                  f"{entry['branch']} · {entry['review_status']} · [Candidate original](<{entry['paper_url']}>) · "
                  f"[OpenAlex metadata](<{entry['metadata_url']}>)", "", entry["why_read_next"], "",
                  f"Compare with `{seed['method_id']}`. [Verified seed passage, {seed['version']}](<{seed['source_url']}>)"]
        citation = entry["selection_basis"].get("published_paper_citation")
        if citation:
            lines += ["", f"OpenAlex records `{citation['citing_id']}` → `{citation['cited_id']}`. "
                      f"[Citation source](<{citation['source_url']}>)"]
        lines += ["", entry["condition_to_check_in_original"], ""]
    return chr(10).join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, help="Also write a human-readable queue")
    parser.add_argument("--per-branch", type=int, default=3)
    args = parser.parse_args()
    destinations = [f.resolve() for f in (args.output, args.markdown) if f]
    if len(set(destinations)) != len(destinations):
        parser.error("Use separate JSON and Markdown destinations")
    if any(dest == p.resolve() or (p.is_dir() and dest.is_relative_to(p.resolve()))
           for dest in destinations for p in (args.pack, args.base)):
        parser.error("Keep the output outside the release packs")
    if args.per_branch < 1:
        parser.error("--per-branch must be positive")
    with open_release(args.base) as (base_dir, base_manifest), open_release(args.pack) as (pack_dir, pack_manifest):
        result = make_queue(Library(base_dir, base_manifest, None), Library(pack_dir, pack_manifest, None), args.per_branch)
    write_json(args.output, result)
    if args.markdown:
        atomic_write(args.markdown, render_markdown(result).encode("utf-8"))
    print(f"{len(result['queue'])} catalog-only reading priorities saved to {args.output}")


if __name__ == "__main__":
    main()
