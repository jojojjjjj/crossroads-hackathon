# Import a bibliography and its directed citations

Use OpenAlex while building a release or expanding a personal collection. The importer reuses Work IDs, DOIs, arXiv aliases, titles, authors, dates, topics and outgoing reference lists. The released library carries its own catalog and citations for offline queries.

## Select works

Run the following from the checkout root with the Skill's Python environment. Set `installed` to an installed release and `personal` to the user's independent workspace. Keep acquired snapshots in the personal or build workspace. The installed `papers.jsonl` lets the importer reconcile incoming works with existing identities and preserve reviewed version pins.

```sh
python research-transfer/scripts/catalog_import.py --workspace "$personal" \
  --catalog "$installed/papers.jsonl" --id 'arxiv:2509.12211' \
  --save-snapshot "$personal/tinyserve-openalex.json"
```

Repeat `--id` for a batch, or use `--topic "KV cache sparse attention" --limit 10`. A topic ID such as `T...` filters the OpenAlex taxonomy. A text phrase runs a bibliographic search. Live selection contacts OpenAlex and can use `OPENALEX_API_KEY` when available. The saved acquisition includes selection, request provenance, retrieval timestamp and work metadata. Distribute a checked snapshot to reproduce a batch offline:

```sh
python research-transfer/scripts/catalog_import.py --workspace "$personal" \
  --catalog "$installed/papers.jsonl" --snapshot data-packs/pilot/openalex-extension.json
```

## Read the import result

- Check `selected_works`, `catalog_additions`, `catalog_total` and `overlay_citations`. Count selected, cataloged papers separately from reference endpoints known only by a Work ID. Use the query's coverage for the number with reviewed method records.
- Stable aliases include OpenAlex IDs, DOIs and arXiv IDs from repository locations. A unique match on normalized title and the first author's surname can join a preprint to a catalog record. Review conflicting catalog identities. The acquisition date identifies when OpenAlex supplied the metadata. A reviewed version, source hash and printed page or HTML anchor identify paper evidence.
- Outgoing `referenced_works` are oriented from citing paper to cited paper. Querying `paper` can also retrieve incoming citations present in the local collection. Missing reference coverage remains unknown. A later complete list can replace an earlier list, including when the newer list is empty.
- For a promising catalog entry, pin its document and perform the [extraction and source review](extraction.md). A method link needs the concrete operation, scope and evidence at both endpoints. Keep the provider and acquisition date on the paper citation and the reviewer, pinned documents and locators on the method relationship.

The maintainer's [three-work acquisition](../../data-packs/pilot/openalex-seed.json) includes StreamingLLM, DuoAttention and LServe. The two reviewed method relationships reuse the [pinned supplement notes](../../data-packs/pilot/r3-supplement/) at publication. [Pilot release verification](../../project_spec/13_local_release.md)

## Expand a release in batches

For the P2 inference catalog, start from the installed 0.1.0 release in an independent workspace. Replay frozen query batches without a key, import the reviewed seed aliases, publish a candidate with `publish-pack` and verify the directed citations and inherited review records. The build guide also describes how to resume acquisition and where to find the next original-reading assignments. [P2 build guide](../../data-packs/p2/README.md)
