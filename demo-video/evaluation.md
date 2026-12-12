# Formal study v1 • execution status

The study stopped on December 11, 2026 at 8:17 p.m. Eastern, before evidence checks or grading began. Each sealed conversation ended and its record was locked. Whether it met the research criteria remains unknown. The nine pilot conversations are excluded.

## What the chart measures

Each square in [the aggregate chart](evidence/eval/status.svg) represents one planned conversation. Each workflow had two independent runs for each of 12 questions. Counts use the final state of each scheduled run, counting recovered infrastructure retries once. There are no formal quality scores, completion rates or winners.

| Workflow | Sealed | Interrupted | Never started | Planned |
| --- | ---: | ---: | ---: | ---: |
| A · Codex with live web | 10 | 1 | 13 | 24 |
| B · Plain text search over the same library | 9 | 1 | 14 | 24 |
| C · Crossroads with the Skill and Relate | 6 | 4 | 14 | 24 |
| Total | 25 | 6 | 41 | 72 |

B and C shared library 0.3.2 and the source cache. B used SQLite FTS5/BM25 with relationship facts rendered as text. C used the released workflow and Relate 1.1.0. Both had to record a library gap before going online. The audit counted 33 successful Relate queries in final attempts across the six sealed C records. This measures tool activity only. The release has zero reviewed cross-paper method relationships.

## Matched example for the film

[Task T05](evidence/eval/case.svg) asks how to remove occasional spikes from a measured height profile while preserving small, real steps. The screen text paraphrases the original prompt. Each workflow had both conversations sealed. All six lack evidence review and scores.

The frozen protocol would select a transfer task near the median paired score difference. This is impossible without grades. For an illustration of execution only, take the lowest task ID with both repeats sealed in all arms. The eligible IDs are T05, T07 and T12. No private answer, reviewer key or score informed selection.

## Reproduction and scope

- [Published stop report and ledger](evidence/eval/inputs/freeze.json). Both main and codex/application-evaluation pointed to this revision at inspection.
- [Original tasks](evidence/eval/inputs/tasks.json). Their SHA-256 matches the [freeze](evidence/eval/inputs/freeze.json). The later English translation was not the runtime input.
- [Scoring plan, sections 9–13](evaluation.md). Each planned quality score combines five weighted 0–4 ratings into a total out of 100. The intended average gives each task equal weight after averaging valid repeats. No such aggregation is possible here.
- [Local status ledger](evidence/eval/inputs/run-status.json) and [original questions](evidence/eval/inputs/tasks.json). The script verifies the full grid, hashes, arm counts, review states and the total number audited against the public data. Only public repository files were used.

From demo-video, use Python 3.9+ with the standard library.

```sh
python3 evidence/eval/build.py
python3 evidence/eval/build.py --check
```

The first command regenerates evaluation.json and both SVGs offline. The second verifies them without writing and checks the adjacent benchmark files when available. The generator deliberately stops on a changed source revision. To refresh, inspect the new public report, update the pinned files and digests, revise the analysis and screen text if reviews exist, then rebuild and render. Never infer a quality score from a run state.
