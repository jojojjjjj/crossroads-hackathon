# Crossroads

**Tagline**
Trace a research idea to the passage behind it, then design a test in a different field.

**Repository**
https://github.com/jojojjjjj/crossroads-hackathon

## Why we built it

A researcher looking for a better way to time standing reminders might never search the literature on flashcards. Yet both problems ask when a prompt is most useful. Crossroads helps a researcher examine an idea outside its home field while keeping the assumptions and the original evidence in view.

## What it does

Explore eight research areas as a city. Open a building to inspect a paper, follow a finding to its original passage, or ask the Research Transfer Skill to organize a proposed adaptation and the conditions it would need to satisfy.

In the demo, we selected two papers in advance. A memory model schedules more frequent review as predicted recall falls. Could workplace reminders similarly target moments when an unprompted break seems unlikely? Our proposal compares fixed and adaptive timing with the same number of reminders. A meeting could prevent a break even when the reminder arrives. The two papers motivate the question. Testing it remains future work.

## How we use Relate by Neo4j

The cross-disciplinary library ships with a persistent Relate graph in a single file, `pilot.rl`. The Skill uses read-only Cypher to retrieve evidence. A paper describes a method and reports a finding. Both can point to the same evidence record, which carries an original source location and links to a versioned document. A separate terminal query in our film shows this for MEMORIZE, Theorem 3 and equation 9. The city also uses the paper index and a SQLite review ledger.

## What we checked

Library 0.3.2 contains 10,080 catalog entries and 268 papers with reviewed evidence. This snapshot has no reviewed cross-paper method links. We checked the two selected original documents and kept the transfer as a proposal. A separate formal benchmark stopped before grading. Of 72 planned research conversations, 25 were sealed. There is no performance ranking.

## How to try it

1. Clone the [project](https://github.com/jojojjjjj/crossroads-hackathon). From the repository root with Python 3.12, run `python3 explorer/server.py --port 8741`. Visit http://127.0.0.1:8741/city/ and search for “spaced repetition”. Open the paper, select Evidence and follow the Theorem 3 passage.
2. Install [Relate CLI 1.1.0](https://github.com/relatedb/relate/releases/tag/v1.1.0) on PATH. To inspect the persistent database locally, run these commands in a POSIX shell from the repository root.

```sh
work=$(mktemp -d)
unzip -q data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip pilot.rl -d "$work"
relate query -d "$work/pilot.rl" --read-only --mode table --param paper=archive:SOCIAL-0001 '
MATCH (p:Paper {id:$paper})-[:DESCRIBES]->(m:Method)
MATCH (p)-[:REPORTS]->(f:Finding)
MATCH (m)-[:SUPPORTED_BY]->(e:Evidence)<-[:SUPPORTED_BY]-(f)
RETURN m.name AS method, f.kind AS finding, e.locator AS source
ORDER BY source LIMIT 8'
```

3. The city and graph query need no AI key. For the agent workflow follow [Run the Skill](https://github.com/jojojjjjj/crossroads-hackathon#run-the-skill). Sign in to OpenAI Codex locally using your own account, or supply your own OpenAI API key through `codex login --with-api-key` on standard input. The Skill uses the host model. The [benchmark](evidence/eval/inputs/freeze.json) used OpenAI `gpt-6.2-sol`, whose availability depends on the account. In a fresh session ask:

> $research-transfer Can flashcard scheduling help time standing reminders? Compare with fixed timing at the same prompt budget. Use cross-disciplinary 0.3.2, SOCIAL-0001 and BIOMED-0011. Check original locations, explain limitations and prepare a screening report.

## Tools and AI disclosure

The project uses Relate by Neo4j, Python, SQLite, local web technologies and OpenAI Codex. Codex assisted development, literature processing, research proposals, evaluation and production of the film, including its graphics, editing and original synthesized music. We captured the working product using Chrome, Playwright and a terminal, composed the film with React and Remotion, and encoded it with FFmpeg. The film identifies illustrative diagrams and separates the proposed transfer from the benchmark. The filmed prompt and saved report come from separate Skill runs.
