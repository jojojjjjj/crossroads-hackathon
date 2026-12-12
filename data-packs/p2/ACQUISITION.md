# Continue the P2 acquisition

P2 expands the 102-paper inference library from 0.1.0 to 1,000 catalog papers. OpenAlex supplied bibliographic metadata and directed citations. A branch assignment or a citation can guide the next original-paper reading. Verified method relationships require a separate evidence review.

## Frozen input

The seven numbered snapshots contain 929 distinct OpenAlex Work IDs in batches of 150, 150, 150, 150, 150, 150 and 29. The catalog importer resolved those IDs to 927 papers, including 29 already in 0.1.0. The net addition was 898 papers. The separate seed snapshot maps 99 base papers to OpenAlex. It helps resolve incoming and outgoing citations to the base.

The source plan searches publication dates from 2017-01-01 through 2026-11-21. Acquisition ran on 2026-11-21 from 22:29:02 to 22:33:12 UTC for successful pages. OpenAlex returned 91 pages across 48 of the 62 planned title queries. Its default relevance ordering and 100-result page size are recorded with the public request parameters.

| Acquisition count | Value |
| --- | ---: |
| Result rows returned across pages, including repeated appearances | 6,382 |
| Rows retained in page checkpoints after the initial title and publication-type screen | 3,126 |
| First-stage rows excluded by the subsequent source, relevance or individual title screens | 1,353 |
| Eligible appearances across pages | 1,773 |
| Repeat appearances of an eligible Work ID | 316 |
| Distinct eligible Work IDs | 1,457 |
| Work IDs in frozen numbered snapshots | 929 |
| Other screened Work IDs available in the saved pages | 528 |

The screening rule is `p2-inference-titles-v3`. The first pass checked for authors and restricted publication types to articles and preprints, including proceedings articles. The subsequent pass required an arXiv location or a listed publication DOI prefix, then tested the title for a relevant inference mechanism or deployment/measurement context. The source restriction can miss relevant publications. Individual title exclusions record the reason for removal. Branch labels are provisional catalog metadata. Original-paper claims and reviewed method edges follow the publication workflow.

Batches 001–004 used query order. Batches 005–006 favored the least-filled branch and then papers citing mapped base works. The 29 items in batch 007 each cite two to nine mapped base works. A separate title check selected 11 for evaluation/workloads, ten for attention implementations and eight for architecture. The selection and its individual rationales are in [batch-007-priorities.json](batch-007-priorities.json).

Batch 004 has a documented correction. Two false positives concerned gene-regulatory graph prediction and training dynamics of latent attention. RoFormer and DoPE replaced them. The original compressed snapshot is retained under `superseded/`. The old and new hashes, paper titles and reasons are in [batch-revisions.json](batch-revisions.json). Use the seven current hashes in [acquisition-status.json](acquisition-status.json) for release replay.

## Reuse the checkpoint in an independent workspace

Run from the repository root. Copy the acquisition materials once into a personal build directory. The first command below preserves an existing continuation.

```sh
mkdir -p workspace/p2-next
test -d workspace/p2-next/sources || cp -R data-packs/p2 workspace/p2-next/sources
.venv/bin/python research-transfer/scripts/p2_acquire.py \
  --output workspace/p2-next/sources --checkpoint workspace/p2-next/checkpoint \
  --cached-only --coverage-first --target 959
```

The collector verifies `page-checkpoints.zip` against [page-checkpoints.json](page-checkpoints.json) and restores any missing page files into the supplied checkpoint directory. The archive is 1,489,585 bytes. It carries the 91 successful page receipts, normalized metadata for the 3,126 first-stage hits, and two HTTP failure receipts. The numbered snapshots carry the selected records, including their OpenAlex identifiers, available reference lists, locations, originating query and fetch times. Stored API URLs omit credentials.

`--target` counts cumulative, distinct OpenAlex Work IDs in the numbered snapshots. The example extends 929 to 959 and writes a 30-row batch 008. The canonical paper count depends on identity resolution at import. Running the same command again verifies the frozen snapshots and returns without adding rows. An interrupted run reuses completed pages and snapshots. Temporary run progress belongs to the individual checkpoint directory.

For a live continuation with the same publication cutoff, increase the target and omit `--cached-only`. Use `--export-checkpoints` to update the portable archive after collecting new pages. The final P2 run recorded HTTP 429 for page 1 of q49 and q50 with a server-requested retry time of 2026-11-22 00:00:00 UTC. Fifteen next-page positions had no checkpoint. These comprise q49–q62 page 1 and q45 page 2. Two of those 15 returned 429. The other 13 had no attempted HTTP response. The program honors the recorded retry time globally while continuing through available pages.

```sh
.venv/bin/python research-transfer/scripts/p2_acquire.py \
  --output workspace/p2-next/sources --checkpoint workspace/p2-next/checkpoint \
  --coverage-first --target 1100 --export-checkpoints
.venv/bin/python research-transfer/scripts/p2_import.py \
  --base workspace/p2/base --workspace workspace/p2-next/catalog \
  --acquisition workspace/p2-next/sources
```

Use the repository publication instructions to install 0.1.0 at `workspace/p2/base`, replay the seed metadata and publish the next candidate archive. Keep the input package and the private import workspace separate. To inspect deferred searches, source timestamps, public URLs, row denominators and frozen checksums, open [the acquisition plan](acquisition-plan.json) and [the run status](acquisition-status.json).

The offline continuation was exercised in a fresh local directory with API and socket calls intercepted. It restored 91 pages, retained both failure receipts and all seven frozen hashes, and wrote batch 008. A second invocation was idempotent. A subsequent network-enabled invocation inside the recorded wait window made zero API requests.

Three simulated interruptions covered a missing status manifest, malformed JSON and a manifest missing its final batch receipt. In each case the collector rebuilt all seven receipts from the frozen batches and saved pages without opening a socket. It retained both HTTP failure records. A checksum mismatch in a previously recorded batch stops replay so that its original snapshot can be recovered.
