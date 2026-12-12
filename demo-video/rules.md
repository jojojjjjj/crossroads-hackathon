# Relate by Neo4j Hackathon submission checks

Reviewed December 11, 2026. The [project plan](../project_spec/application-evaluation/PLAN.md) identifies the [official rules](https://relate.devpost.com/rules). See also the [Devpost checklist](https://relate.devpost.com/).

## Before publication

- The deadline is **December 11, 2026 at 6 PM PST / 9 PM EST** (December 12, 02:00 UTC). Devpost's clock controls. The December 11 rules update prohibits changes to the submission, demo or repository after closing. Judging runs December 12–16. Winners are due December 17.
- **Access unresolved at 8:24 PM EST.** `gh repo view --json visibility,url,repositoryTopics` returned PRIVATE and null topics for [research-crossroads](https://github.com/jojojjjjj/research-crossroads). The rules require a public GitHub repository with topic `relate` through judging and winner announcement. Optional topic `relate-neo4j-hackathon`. No visibility or topic setting was changed here. Review repository history, rights and confidential content before authorizing publication.
- Supply an original video of at most two minutes, accessible without login or payment. The overview asks for one to two minutes. 115 seconds satisfies both. A working demo link is also an option under §4. A local MP4 alone cannot fulfill the access requirement. Check playback and repository access signed out. Preserve availability through judging. No upload or submission performed here.
- Confirm entrant eligibility under §2, list all team members (one to four), and register and submit once on Devpost. §3 requires new work started on or after November 11 despite broader overview wording. Earliest local commit is November 20, which alone does not certify inception. Disclose earlier code, third-party tools, data and significant AI use. Check asset permissions. Use unmodified Relate branding for identification only and avoid implying endorsement.
- Include title, use case, repository, setup, persistent graph, Relate capabilities, AI disclosure, provider/model and judge credential instructions. Judges provide their own keys. Demonstrate key-dependent features. Never include credentials. Judging weights are 30 for Relate and connected context, 25 for functionality, 20 for usefulness, 15 for documentation and reproducibility, 10 for creativity.

## Suggested Devpost copy

### Crossroads — Trace a research idea back to its evidence

When a method looks useful outside its original field, what made it work there? Crossroads lets researchers explore a paper city, inspect the passages behind a claim and design a small test before adopting an idea. The research assistant records conditions and unresolved questions so a reader can challenge the proposal.

### How it works

Crossroads packages a persistent, single-file Relate graph with each library so a researcher can inspect the same evidence locally without deploying a server. Cypher follows a paper to its method, the evidence supporting it and the versioned document containing that evidence. SQLite stores review records. In the cross-disciplinary 0.3.2 release these links stay within each paper. Transfers between fields are proposals to test. The stopped evaluation has no formal scores.

### Try it

From the repository root, run `python3 explorer/server.py --port 8741` with Python 3.9 or newer and visit the [local city](http://127.0.0.1:8741/city/). To inspect the persistent graph separately, put [Relate CLI 1.1.0](https://github.com/relatedb/relate/releases/tag/v1.1.0) on PATH and run in a POSIX shell with unzip installed.

```sh
work=$(mktemp -d)
unzip -q data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip pilot.rl -d "$work"
relate query -d "$work/pilot.rl" --mode envelope <<'CYPHER'
MATCH (p:Paper)-[:DESCRIBES]->(m:Method)-[:SUPPORTED_BY]->(e:Evidence)-[:LOCATED_IN]->(d:Document)
RETURN p.id AS paper, m.id AS method, e.id AS evidence, d.id AS document LIMIT 3;
CYPHER
```

This command returned three rows in the production check, including `archive:AI-0001#double-attention` with `archive:AI-0001#evidence:e-cost`. Row order is unspecified. The local city and direct graph query need no paid AI service.

### AI and third-party tools

OpenAI Codex assisted development, research workflows, evaluation and video production. The research Skill runs in the agent host. For its Python 3.12 environment, jsonschema dependency and pack installation see [Run the Skill](../README.md#run-the-skill). The [evaluation record](../project_spec/application-evaluation/IMPLEMENTATION_PROGRESS.md) identifies OpenAI model `gpt-6.2-sol` for the benchmark. Access to the same model depends on the judge's account. To try the Skill, authenticate your own local Codex client with ChatGPT or enter your own OpenAI key in the client's sign-in screen. For the CLI with a key already stored in your environment, use `printenv OPENAI_API_KEY | codex login --with-api-key` per [OpenAI authentication instructions](https://developers.openai.com/codex/auth/). Open this checkout in a fresh session and invoke `$research-transfer` with a question, specifying library 0.3.2. Keep credentials outside the project.
