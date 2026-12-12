# Assess a route and generate a local research topic card

Use the same release and personal workspace for R3 through R6. Save the JSON from each stage. The release includes the pilot question `streamingllm-lserve-fixed-memory`; a question JSON path is also accepted. [Reproducible commands](../../README.md#check-deployment-conditions-and-prior-work)

## R4 · Compare deployment conditions

Run `r4 --question QUESTION --r3 SAVED_R3_JSON`. Read both sides of each published relationship and compare the question's conditions with the actual field, units, model, budget, workload and experiment. Missing or differently scoped measurements leave a check unknown. A conflicting observation requires comparable conditions. Separate papers, samples or experiments can support individual checks while leaving joint applicability open.

For example, DuoAttention reports quality at a 50% KV budget. LServe evaluates long-context accuracy with 50% streaming heads and a 4,096-token dynamic budget in its typical configuration. To assess fixed total GPU memory, look for the whole-device cap and observed peak. To assess arrival-to-completion P99, look for the request population and both timer boundaries. [DuoAttention, Table 3](https://arxiv.org/html/2410.10819v1#A1.T3) · [LServe, §4.2](https://arxiv.org/html/2502.14866v2#S4.SS2.p1)

## R5 · Screen the local collection

Run `r5 --question QUESTION --r4 SAVED_R4_JSON`. Report the library version, cutoff, catalog size, reviewed coverage, selection limit and remaining unread or unavailable sources. Identify which retrieved works have question-specific readings and which are metadata leads. Name the closest controls and give their original locators. Bound any conclusion about prior work to the local material and its cutoff.

Check whether each cited result comes from the same experiment, budget, requests and outcome definition. In the pilot, TinyServe's request P99 and task accuracy appear in separate tests. A joint precedent would need support for all required conditions on a common request population. If the user wants broader coverage, acquire more material in their workspace and publish reviewed evidence before repeating the local assessment. [TinyServe, §4.4](https://arxiv.org/html/2509.12211v1#S4.SS4) · [TinyServe, Table 4](https://arxiv.org/html/2509.12211v1#S4.T4) · [Library expansion](openalex.md)

## Generate the R6 topic card

Run `r6 --question QUESTION --r4 SAVED_R4_JSON --r5 SAVED_R5_JSON`. The default output is an English Markdown card. Use `--format json` for structured provenance. A host-authored `--brief PATH` can express the findings in the reader's language. Supply the current question ID, sections, and evidence references drawn from the current card JSON. Bind the brief to the current assessment and screening fingerprints when preserving a specific reading.

Lead with the strongest comparable experiment. Give the route with both endpoint citations, distinguish reported measurements from unverified deployment conditions, and state which proposed comparison could resolve the question. If a joint precedent is confirmed, narrow the remaining research question to its uncovered dimensions. Preserve limitations arising from a missing full paper, separate benchmarks, or a catalog-only entry. The [earlier pilot card](../../project_spec/12_topic_card.md) records an archived run with its original coverage.

### Serving measurements

Name the baseline, the change being tested, the workload controls, the measured outcome and its boundary. For a serving comparison, match the offered requests and their completion work when that work affects the outcome. Keep future request information hidden from a policy that would not know it at runtime. Under overload, apply the same stopping and unfinished-request rules across policies and report failures alongside latency.

For a cross-request prefix-cache replay, record client-visible time to first token from client submission to receipt of the first nonempty generated token, including queueing. Report this separately from skipped prefill tokens and server-side prefill time. Count requests that fail or time out before the first token under the same rule in every arm.

## Prepare another question

The [pilot protocol](../../data-packs/pilot/r4-r5/fixed-memory.json) illustrates method IDs, explicit dimensions, individually testable checks and observations bound to source evidence. Adapt the question and expected conditions, giving each record its actual field, units, scope and experiment. Dates and terms guide the local screening. Origin URLs and hashes travel with published evidence. Source validation and additions to the checked readings belong to publication.
