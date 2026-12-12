# Build the P2 inference candidate

The [0.2.0 inference library](../releases/crossroads-inference-0.2.0.zip) adds 17 original-source reviews to this frozen catalog candidate. Its [0.2.1 patch](../releases/crossroads-inference-0.2.1.zip) adds two original passages for grouped-query attention kernels. The [0.2.2 patch](../releases/crossroads-inference-0.2.2.zip) adds four original-source reviews. [Four-paper comparison](../../project_spec/p2/next-batch.md#022-发布验收) · [P2 acceptance](../../project_spec/p2/closeout.md) · [Patch acceptance](../../project_spec/p2/gqa-patch.md)

Use Python 3.12 and Relate CLI 1.1.0 from the [repository setup](../../README.md#run-the-skill). The candidate starts with the immutable 0.1.0 release. A catalog-only paper has bibliographic metadata, its selection reason and dated OpenAlex citations. The 0.1.0 review receipts retain the original document versions, passages and fingerprints.

## Rebuild offline

Run `sh data-packs/p2/rebuild.sh` from the checkout root to rebuild, audit and regenerate the reading queue. The script prints its private build directory. To resume in that directory, pass it as the first argument. The individual commands below show how to stop after one batch and continue.

```sh
mkdir -p workspace/p2
p2work=$(mktemp -d workspace/p2/rebuild.XXXXXX)
echo "$p2work"
py=.venv/bin/python
scripts=research-transfer/scripts
src=data-packs/p2
base=data-packs/releases/crossroads-inference-0.1.0.zip
candidate="$p2work/crossroads-inference-0.2.0-rc.1.zip"
relate_bin=${RELATE_BIN:-$(command -v relate || echo workspace/tools/relate)}

"$py" "$scripts/run.py" install-pack "$base" --destination "$p2work/base"
"$py" "$scripts/p2_import.py" --base "$p2work/base" --workspace "$p2work/catalog" --through 1
"$py" "$scripts/p2_import.py" --base "$p2work/base" --workspace "$p2work/catalog" > "$p2work/batches.json"
"$py" "$scripts/catalog_import.py" --catalog "$p2work/base/papers.jsonl" \
  --workspace "$p2work/catalog" --snapshot "$src/seed-aliases.json.gz"
"$py" "$scripts/run.py" --pack "$p2work/base" --workspace "$p2work/catalog" --relate "$relate_bin" \
  publish-pack --version 0.2.0-rc.1 --cutoff 2026-11-21 --output "$candidate"
"$py" "$scripts/verify_p2_pack.py" --base "$base" --pack "$candidate" --relate "$relate_bin" \
  --snapshots "$src"/snapshots/batch-*.json.gz "$src/seed-aliases.json.gz" --output "$p2work/audit.json"
"$py" "$scripts/p2_reading_queue.py" --base "$base" --pack "$candidate" \
  --output "$p2work/reading-queue.json" --markdown "$p2work/reading-queue.md"
```

Each numbered snapshot includes its search pages, redacted request URLs, retrieval dates, selection rules and Work IDs. The importer checks each compressed snapshot against the acquisition manifest. It commits the batch receipt, reconciled identities and outgoing lists in one SQLite transaction. A rerun skips a committed batch with matching fingerprints. If a snapshot was withdrawn, replay the current manifest into a fresh workspace. Keep the previous workspace for its original receipts. The [revision log](batch-revisions.json) records the withdrawn snapshot and its replacement.

The seed snapshot resolves identifiers for already reviewed papers and can be imported again. To collect or resume the seed lookup separately, run `"$py" "$scripts/p2_seed_aliases.py" --catalog "$p2work/base/papers.jsonl" --checkpoint workspace/p2/acquisition/seeds --output "$p2work/new-seed-aliases.json.gz"`. Each saved successful response survives an interrupted lookup. Use a new checkpoint directory to refresh all observations on a later date. The snapshot lists unmatched seed papers under `unlinked`.

For batch 008 and the saved OpenAlex page checkpoints, follow the [acquisition and resume instructions](ACQUISITION.md). The exact snapshot and base fingerprints for the candidate are in its [import receipts](import-report.json) and [release audit](pack-audit.json).

## Interpret the result

Selected Work IDs, merged paper identities, citation-only external endpoints, reviewed papers and reviewed method assertions have separate counts. A reference in OpenAlex gives the direction *citing paper → cited paper*. Promote a candidate to a reviewed method only after checking the pinned documents at both endpoints. The reading queue names a seed, the reason to read the candidate and the condition to check. ZIP fingerprints identify individual builds. New publication timestamps change the archive checksum on replay. The audit compares the underlying records and graph against the frozen inputs.
