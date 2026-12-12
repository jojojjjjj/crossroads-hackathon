# Relate in Crossroads

The demonstration uses the cross-disciplinary **0.3.2** release at commit `cdbe52d` and Relate CLI 1.1.0. The [manifest](evidence/relate/manifest.json) binds the extracted graph to SHA-256 `6159ad7fd4a426073682a82c28ce13e8f96ed20ab98f6ea2167903036b649df3`. This is a local embedded Relate graph.

## What the film shows

The English city presents the catalog and reviewed ledger from the release. Its [CityData constructor](../explorer/city_data.py#L27) loads PaperCatalog and opens the ledger. The [server's graph view](../explorer/server.py#L218) calls read_graph when the graph is available. Crossroads also uses [query_graph](../research-transfer/scripts/graph.py#L59) to invoke Relate with read-only Cypher for [exploration queries](../research-transfer/scripts/explore_graph.py#L47).

The recorded terminal runs a separate, purpose-written [Cypher query](evidence/relate/command.sh) directly on the same release. A script submits each line to a real shell. The [asciicast](evidence/relate/query.cast) preserves the timestamped terminal output, including prompts, query and table. No UI click is claimed to submit this query. The [diagram](evidence/relate/diagram.svg) is an explanatory rendering of one row.

| On screen | Evidence | Scope |
|---|---|---|
| Crossroads 0.3.2 | Manifest and [edge counts](evidence/relate/schema.json) | 10,080 catalog papers, 268 reviewed papers, 441 methods, 1,415 findings and 8,105 source locators. Zero reviewed cross-paper method relationships. |
| MEMORIZE and a theoretical finding share a passage | [SOCIAL-0001](evidence/relate/SOCIAL-0001.json), [graph subset](graph-data.json) | The paper DESCRIBES the method and REPORTS the finding. Both have SUPPORTED_BY links to the very same Evidence node, LOCATED_IN a pinned JATS document. No direct method-to-finding edge. |
| Lower predicted recall raises review intensity | [Enhancing human learning via spaced repetition optimization](https://pmc.ncbi.nlm.nih.gov/articles/PMC6410796/), Theorem 3 and Eq. 9, JATS `/article[1]/body[1]/sec[5]/sec[1]/p[1]` | The authors' single-item model with quadratic running loss. The proof supplement is outside this record. No claim of optimality under the terminal penalty or demonstrated benefit for standing. |
| Timing standing reminders | [BIOMED-0011](evidence/relate/BIOMED-0011.json), [SMArT Work](https://pmc.ncbi.nlm.nih.gov/articles/PMC6174726/), Methods, Secondary outcomes, activPAL validity criteria | The workplace paper supplies the context and prolonged sitting definition. The timing policy is a proposed transfer. A matched prompt budget is a proposed experimental control. |

## Reproduction

From `demo-video/evidence/relate`, run `sh replay.sh` with Relate CLI 1.1.0 and Python 3 on PATH. This regenerates graph receipts including machine-dependent timings and the SVG. It preserves the original cast. The graph is extracted locally from the repository release. The ontology call returned null, so schema discovery established the labels and property names.

For a second terminal recording on macOS use `CAST=replay.cast python3 record.py`. The captured command can also be executed directly with `sh command.sh`.

The [verification script](evidence/relate/verify.py) compares the recorded query and all five table rows with the separate detailed Cypher results. It matches document hashes, anchors, locators and verified status against [the independent case checks](evidence/case/checked.json) for seven unique SOCIAL-0001 locations and 31 BIOMED-0011 locations. These checks establish provenance, not scientific validity of a transfer.
