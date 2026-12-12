# Start a topic card from a domain

Ask the user for a specific direction only if the initial request is too broad to proceed. Start with the wording they supplied. Put each deployment requirement in its own `--constraint`. No paper or method ID is needed for R1 or R2.

```sh
run=research-transfer/scripts/run.py
py=.venv/bin/python
out=$(mktemp -d)
"$py" "$run" research --domain "$domain" --constraint "$requirement" > "$out/r2.json"
"$py" "$run" r3 --r2 "$out/r2.json" > "$out/r3.json"
```

R2 returns a short ranked list of bottlenecks, operations, reviewed seed methods, source locators, and known or open conditions. Inspect the matched fields, method phrases, terms, result limit and catalog-only leads. The reviewed ranking uses the method's own description and pinned passages. Read the strongest direct matches first and check the stated deployment conditions in R4.

R3 tries seeds in rank order until a reviewed cross-primary-branch route has sources at both ends. When the first seed meets the query coverage threshold, automatic fallback skips lower seeds that matched only a mechanism phrase. The selection trace records each skip. To explore a lower seed, pass its returned ID with `--method` and explain the choice. For each returned route inspect the terminal method, direction and actual operation. Use it to supplement the direct R2 evidence when the operation helps answer the question. A query can start at a successor and walk to its predecessor. Cite the author’s change in the correct direction.

If R2 or R3 returns a coverage gap, report which seeds and branch scope were checked. If the user’s question can benefit from a related method in the same primary branch, retain the original gap and separately run `r3 --r2 R2.json --scope within-branch`. Label the result as within-branch. If neither search supports a route, return the gap. An explicit follow-up using a different formulation is a new query.

## Carry the request into R4–R6

Select a candidate **from the R3 results** and write an external English question JSON. Use the returned seed and candidate IDs. Map every original constraint string in `domain_constraints` to one or more required dimension IDs. A dimension may have several checks, including a proposed measurement for which the answer remains unknown. Set `method_id` on a check when it concerns the seed or another route endpoint. The default is the candidate. Read the relevant pinned witnesses, give their IDs and exact document hashes, and record what their field, units, workload and experiment actually establish. Preserve differences between an operator microbenchmark and request latency. The [protocol examples](../../data-packs/pilot/t5/) show two deployments assessed from the same retrieval.

```sh
"$py" "$run" r4 --question "$protocol" --r3 "$out/r3.json" > "$out/r4.json"
"$py" "$run" r5 --question "$protocol" --r4 "$out/r4.json" > "$out/r5.json"
"$py" "$run" r6 --question "$protocol" --r4 "$out/r4.json" --r5 "$out/r5.json" > "$out/card.md"
```

Give the user the bottleneck, what each paper contributed, both original locations, the supported or conflicting conditions, and the evidence still required. R6 issues a transfer decision for the requested deployment. R5 supplies a separate local prior-work screen with its own cutoff and coverage. If that screen has no question-specific study collection, identify the checked local records and leave joint precedent unresolved. [Assessment and screening](applicability-and-prior-work.md)
