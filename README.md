# Crossroads

Trace a research idea to the paper passage behind it, then design a test in a different field.

Crossroads is a research atlas and a local tool for exploring reviewed methods and evidence. Open a research area in the city, pick a paper, and trace a finding to a versioned source location. In the demo, two selected papers motivate a proposed experiment on timing standing reminders using a principle from flashcard scheduling. The proposed experiment has no participant outcomes.

## Run the atlas

1. Clone this repository.
2. From its root, run `python3 explorer/server.py --port 8741` with Python 3.12.
3. Open [the local research city](http://127.0.0.1:8741/city/). Search for **spaced repetition**, open the MEMORIZE paper, and follow the evidence for Theorem 3.

The atlas and the read-only graph query below require no API key. Original documents linked from evidence records may require internet access.

## How it uses Relate

**Mode:** Single file. The persistent store is `pilot.rl` inside [the cross-disciplinary 0.3.2 release](data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip). A versioned, portable file lets judges and researchers open the same reviewed graph offline without running a database server. Personal research records are stored separately.

A `Paper` can describe a `Method` and report a `Finding`. Both can link to an `Evidence` record containing a source location. Install [Relate CLI 1.1.0](https://github.com/relatedb/relate/releases/tag/v1.1.0) on PATH, then run this read-only query from the repository root:

```sh
graph_dir=$(mktemp -d)
unzip -q data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip pilot.rl -d "$graph_dir"
relate query -d "$graph_dir/pilot.rl" --read-only --mode table --param paper=archive:SOCIAL-0001 '
MATCH (p:Paper {id:$paper})-[:DESCRIBES]->(m:Method)
MATCH (p)-[:REPORTS]->(f:Finding)
MATCH (m)-[:SUPPORTED_BY]->(e:Evidence)<-[:SUPPORTED_BY]-(f)
RETURN m.name AS method, f.kind AS finding, e.locator AS source
ORDER BY source LIMIT 8'
```

The query returns five shared evidence locations within the MEMORIZE paper, including Theorem 3 and equation 9. Library 0.3.2 catalogs 10,080 papers across eight areas. It includes 268 papers with reviewed evidence, 441 methods, 1,415 findings, and 8,105 source locators. This release records zero reviewed cross-paper method links. The separate [inference 0.2.3 library](data-packs/releases/crossroads-inference-0.2.3.zip) includes 63 reviewed method relationships for the inference workflows.

## Run the Skill

With Relate 1.1.0 on PATH, run:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r research-transfer/requirements.txt
.venv/bin/python research-transfer/scripts/verify_stack.py
```

Open this checkout in a fresh local Codex session, invoke `$research-transfer`, and ask how the MEMORIZE paper might inform the timing of standing reminders. Request the cross-disciplinary 0.3.2 library, paper IDs SOCIAL-0001 and BIOMED-0011, a comparison against fixed timing with the same reminder budget, and citations for each proposed adaptation. The Skill uses the host model. A judge using Codex signs in with their own account or supplies their own OpenAI API key. The stopped formal benchmark used OpenAI `gpt-6.2-sol`. Account and model availability vary.

## Demo and evaluation

See the [demo evidence and production notes](demo-video/README.md), [case report](demo-video/evidence/case/report.md), and [benchmark status](demo-video/evaluation.md). The formal benchmark stopped before grading, with 25 of 72 conversations sealed. It provides no performance ranking.

## Tools and AI use

Crossroads uses Relate by Neo4j, Cypher, Python, SQLite, OpenAlex metadata and local web technologies. OpenAI Codex assisted development, literature processing, research proposals, evaluation, and film production. The film uses real product and terminal recordings, React, Remotion, FFmpeg, and an original synthesized score. The recorded question and the saved screening report come from separate Skill runs.
