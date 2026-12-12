# Compare research routes

Use this workflow after `explore fetch`. The host chooses the comparison, reads the source passages and writes the answer. Use the validator to check that the cited nodes, assertions and locations belong to the material view.

## Work from the current question

1. Keep the user's original entry and state the problem under comparison in one sentence. For a paper, method, finding or other node, start with the nearest question it addresses. With several entries, identify the common problem and keep differences in task visible. Mention a nearby question as an optional branch when pursuing it would change the scope.
2. Read the resolved entries, the content results and the relationship results. Use operation names, synonyms and translations to refine local recall. Check `retrieval` for the searches actually run, their limits and incomplete channels. A content hit can help compare two approaches even when the graph returns no path. Use the current scope and coverage to say how far the comparison reaches.
3. Group work by what it changes, such as the forward model, update rule, regularizer or cost of running the method. Compare the operation, requirements, costs, limitations and counterexamples. Choose papers that show each substantive difference and explain why each represents the route. The evidence determines how many routes and representatives to present. Use counts and scores to navigate results.
4. Check comparable outcomes against the task, data or input, forward operator, model and training, baseline, workload, hardware, budget and metric definition as applicable. If a condition differs or is missing, state the reported result within its own setting and name the difference that limits comparison. For serving workloads also apply the [measurement rules](applicability-and-prior-work.md#serving-measurements).
5. Lead with the user's question and the main distinction. Include only the conditions, costs and open questions that affect it. Label cross-paper grouping and interpretation as this round's analysis. Give each concrete result or relation a pinned source and locator. For a focused follow-up, expand the relevant difference. Carry material gaps into the answer with their impact and a targeted query. Seek the user's approval for any new external search scope when needed.

## Read relationships at their recorded scope

| Material edge | What it supports |
| --- | --- |
| `MODIFIES` / `BUILDS_ON` | Describe the subject's verified modification of or reliance on the object. Carry over the scope, the operation kept or changed and both sides' evidence. Follow `subject` and `object` even when a route is traversed in the other direction. |
| `USES_MECHANISM` | Cite the method's witness for its use of the named mechanism. |
| `SHARED_MECHANISM` | Describe the two methods' use of the same mechanism. Read each usage assertion and how each method performs the operation. |
| `SAME_PAPER_CONTEXT` | Explain which components the same paper describes and cite each component's passage. |
| `CITES` | Report which paper cites which other paper, with the citation's provenance. A catalog-only target gives a reading lead. |
| Content results with no matching edge | Compare their operations using their separate sources. Mark this grouping as analysis and report whether the relationship search was empty, unavailable or truncated. |

Use published verified witnesses for paper facts. Treat catalog entries, citation placeholders and draft hits as leads at their recorded status. A verified published locator and excerpt establish what the release checked. Check the full passage when interpretation depends on more context. Report an unresolved source discrepancy or missing text at the point it limits the answer.

## Record the visible comparison

Write a version 1 `Synthesis` using the `view.id` returned by the material. Keep concise wording in the user's language and reuse IDs for items already displayed in a session.

| Field | Contents |
| --- | --- |
| `schema_version`, `view_id`, `question`, `scope`, `locale` | `1`, the selected view ID, the current question, one sentence setting the scope, and `zh` or `en`. |
| `routes[]` | `id`, `label`, `operation`, `conditions[]`, `costs[]`, `limitations[]`, `representatives[]`, `claim_ids[]`. The last array links the route's explanation to its claims. Cite conditions and costs in those claims. Each representative has `paper_ref`, `reason`, `evidence_ids[]`. |
| `claims[]` | `id`, `text`, `basis`, `refs[]`, `evidence_refs[]`, `status`. Use a claim for each separately checkable statement. `refs[]` contains `{kind,id,view_id}` and `evidence_refs[]` contains `{id,view_id}`. |
| `branches[]` | `id`, `question`, `reason`, `refs[]`. Keep the proposed direction and why it came up. |
| `gaps[]` | `id`, `issue`, `effect`, `next_query`. Use `null` for `next_query` when no follow-up has been identified. |

- Use `paper_report` for an operation, condition, cost or result attributed to a paper. Include a verified witness attached to each cited paper fact node. Use the specific method or finding when available.
- Use `reviewed_relation` for a reviewed modification, inheritance or mechanism relationship. Add `relation` with the material edge's `kind`, `subject`, `object` and `assertion_ids`. Include both endpoint refs in `refs[]` and cite the selected witness for each method endpoint. Include the reviewed Assertion node for each assertion ID in `refs[]` so a later turn can track it. For `USES_MECHANISM`, the method's evidence supports the use of the conceptual endpoint. For `SHARED_MECHANISM`, include both usage assertion IDs.
- Use `analysis` for this turn's grouping or comparison. Cite the separate paper evidence for each part of the comparison. For a claim specifically about recorded citation or same-paper context, include its `relation` binding as well. Use the two method witnesses for same-paper context. Metadata citations may have no source witness.
- Use `supported` for a claim within its established scope. Use `limited` for a bounded comparison, catalog citation or interpretation with a known limitation. Use `unverified` for an open interpretation or hypothesis. Describe unavailable facts as gaps or open analysis. Keep supplied references bound to the selected material view at every status.

Use the unified CLI to check a draft synthesis. Session progress applies the same `explore_routes.validate_synthesis(material, synthesis)` check before it commits.

```sh
python -B research-transfer/scripts/run.py explore check \
  --material MATERIAL.json --synthesis SYNTHESIS.json
```

Successful binding returns `valid: true`, the selected `view_id` and any material `issues`. Invalid input raises `ValueError` in Python or exits nonzero with a diagnostic on the command line. The host checks that each passage supports the wording, the comparison respects its conditions and the answer carries forward coverage gaps. The check reads the two files and works offline.

See the [local replay with real fetched materials](../../project_spec/research-skills/A2_ROUTE_EXAMPLES.md) for examples.
