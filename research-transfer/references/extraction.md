# Extraction and source review

Read the pinned full text supplied by the task. Return its document version and URL exactly as given. The [record schema](record.schema.json) defines field names and enumerations.

## Extract one paper

- Choose one to three methods or variants relevant to the research question. For each, record the phase, bottleneck, operation, affected state, conditions, costs, and quality reference. Identify whether the paper guarantees the same distribution or greedy sequence, measures task quality, or leaves quality unknown.
- Distinguish measurements, simulations, theoretical results, and limitations. Keep each result with its model, hardware, load, baseline, thresholds, units and aggregation. Preserve the paper's definitions of time to first token, inter-token latency, time per output token, throughput, and service-level attainment. Explain missing information in `unknowns`.
- Link each method and finding to evidence. Add a paraphrase and a short verbatim `needle` from the stated HTML or JATS anchor, or the physical PDF page (counted from one). For a table, check its row, column, units, condition labels, and footnotes. Keep the original and parsed text in the local workspace.

### Use a checked offline archive

Use the existing `offline-manifest.jsonl` with the v2 runner and a separate authoring workspace. Each catalog ID is prefixed with `archive:`. The runner pins the archived bytes and the generated index. Supply the same manifest and workspace to the preparation, review and publication commands.

```sh
"$py" "$run" --offline-manifest "$offline_manifest" --workspace "$authoring" \
  build --stage remaining --paper "archive:$archive_id"
"$py" "$run" --offline-manifest "$offline_manifest" --workspace "$authoring" \
  next --stage remaining --paper "archive:$archive_id"
```

The 0.2 assignment includes absolute `original`, `index`, and `read` paths. Archived PDFs use physical pages and retain text layout. When the text is insufficient, `build` renders the required pages directly from the pinned PDF. A `pdf_with_page_images` assignment gives the absolute path, SHA-256, and dimensions for each image in `page_images`, keyed by physical page. Open these images when extracting visual evidence.

For a claim based on a page image, write an evidence item with `source_kind`, `support`, and `pdf_visual`. Set `pdf_visual.page` and `image_sha256` from the assignment. Use `bbox` for the evidence region as `[left, top, right, bottom]` in image pixels, with right and bottom exclusive. Put the observed wording in `transcription` and record any uncertainty in the finding or an unknown item. S2 verifies the image and region and records `visual_review_required`. Use `fact-inspect REVISION` to reopen the exact images for review. The v1 compatibility projection requires text that can be checked against its source index.

For JATS, use the anchors printed in the assigned reading file. Cell coordinates include merged rows and columns when the XML provides them. If a number, its labels, and its scope are printed separately, use the value cell for the observation and give its exact row and column anchors in `table_context.row_evidence` and `table_context.column_evidence`. Use `table_context.table_evidence` for supporting captions, labels, or notes in the same table. Each entry carries `evidence_id` and a literal `span`. Use `unit_evidence` when the unit is printed in an aligned header. Keep the original cell wording and unit, and write any missing scope as an explicit unknown. Use `evidence PAPER_ID ANCHOR` to check the exact passage. Inspect separate figures and supplements before relying on their contents.

## Admit a relationship

| Kind | Evidence required |
| --- | --- |
| `CITES` | For a source-reviewed citation, locate it in context and explain its purpose. OpenAlex imports also provide directed paper citations with their own provider and acquisition date. Both endpoints are papers. |
| `BUILDS_ON` | Locate the later method's explicit reuse of a named component and the earlier method's description of that component. Use method IDs of the form `paper_id#local-method-id`. |
| `MODIFIES` | Identify the baseline, the operation retained and the operation changed. Give evidence from each side and state the scope. Report any measured effect in a finding. |
| `USES_MECHANISM` | Locate a named operation in each paper before linking its methods through a shared mechanism. A common goal, resource, or benchmark alone supports only a search lead. |

Store the relationship in the subject paper. Direct inheritance and modification from later to earlier methods. For an existing mechanism ID, reuse the approved label verbatim, including its language. Conflicting labels for the same ID require review. Hold a relationship out of the graph until its target and evidence are approved. Preserve conflicting conditions and tentative transfer ideas separately from reviewed literature facts.

## Read an extraction and check a claim

Once `submit` validates an item-level extraction, use the same catalog and workspace to search its findings or open the paper. For the browser library, start the local explorer and open [the paper library](http://127.0.0.1:8741/zh/library/).

~~~sh
"$py" explorer/server.py --offline-manifest "$offline_manifest" --review-workspace "$authoring"
~~~

~~~sh
"$py" "$run" --offline-manifest "$offline_manifest" --workspace "$authoring" \
  search --query "method name or finding"
"$py" "$run" --offline-manifest "$offline_manifest" --workspace "$authoring" \
  paper "archive:$archive_id"
~~~

Draft items show `model_extracted` for the model's reading, `double_checked` when a second reader supports the item, or `pending_review` when the evidence still needs checking. A visual claim is available with its locked page and evidence region while its reading awaits a check.

To check a claim, give the second reader the current revision and item ID. Use `fact-inspect REVISION` for the locked page images and receipt fields. Have the reader compare the item against the source, including units and comparison conditions when present. Submit one JSON object per line using `fact-check --file CHECKS.jsonl`.

~~~json
{"revision_id":"<fact_revision_id>","item_id":"<item ID>","draft_sha256":"<from fact-inspect>","dependency_digest":"<from the item>","evidence_digest":"<from the item>","reviewer":"<second reader>","context_id":"<second reader's context>","decision":"supported","note":"Checked the value, unit, comparison group and conditions in the indicated table."}
~~~

Use `disputed` when the source conflicts with the claim and `insufficient` when it cannot settle the claim. Each check belongs to that version of the extraction and its evidence. Use the review and publication commands below for a formal release.

## Review and publication

Run `evidence PAPER_ID LOCATION` to read the source at a recorded location. Check the operation, numbers, baseline, conditions, costs, and relationship direction against that passage. A matching excerpt establishes its location. The reviewer decides whether the passage supports the claim.

Submit one JSON object per line. Replace the placeholders with the identifiers and token returned by `submit` and a note identifying what you checked.

```json
{"paper_id":"<catalog paper ID>","review_token":"<token from submit>","decision":"verified","reviewer":"<reviewer>","note":"Checked the method in section 3 and the baseline and units in table 2."}
```

Use `disputed` for an unresolved claim. Record its location, the conflict, and the evidence needed. Resubmit edited records for a new review. The token binds the record, source bytes, and parsed index. During a formal comparison, use only the sources and accepted facts assigned to that run.

### Conflicting statements in a pinned source

Record an unresolved contradiction confirmed by the independent 0.2 source audit in its `source_conflicts` array. Each entry has `status: unresolved`, an affected `scope`, and two `statements`. A statement carries its `locator`, pinned-source `needle`, checked `statement`, and either a PDF `page` or an HTML or JATS `anchor`.

Run `fact-source-conflict --file CONFLICT.json` with `paper_id`, `version`, `source_sha256`, `review_token`, `scope`, and `statements`. To transcribe a sealed older audit, also supply `confirmation` with the reviewer's verbatim unresolved conclusion and use its exact checked statements. Registration verifies the original review and resolves both excerpts against its locked source.

The label follows the exact version and source fingerprint through catalog and reviewed snapshots. The release projects independently approved items whose necessary support is present. A patch requires write-after approval for changed items and their affected required support. Reconcile a renewed blind slot before projecting its claim.

Use `fact-withdraw --file WITHDRAWAL.json` for an approved revision or item. Include `paper_id`, `entity_type`, `entity_id`, `fact_revision_id`, `reviewer`, and `reason`. For `entity_type: revision`, use the paper ID as `entity_id`. For an item, use its stable item ID. Keep that withdrawal ledger in the workspaces supplied to publication and live review. An unrelated revision cannot restore the withdrawn item or rely on it for support.

In a personal workspace, `next` gives the output path for the extraction. Submitting an explicit paper with a missing file exits with code 2 and prints that path. Submitting the identical record preserves its saved review. Changing the record issues a new token and clears the earlier decision. After an interruption, use `resume` with the same pack, workspace, stage and paper, then `next` to see whether extraction is still needed. A saved submission can proceed directly to review with its current token. [Recovery replay](../../project_spec/p1/recovery/README.md)
