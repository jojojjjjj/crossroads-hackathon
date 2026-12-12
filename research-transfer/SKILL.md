---
name: research-transfer
description: Explore, compare and transfer research ideas across directions. Adapt selected methods and design a minimum validation experiment. Start from a direction, question, paper, method, mechanism, finding, or source in the local Crossroads library. Continue an exploration, follow a branch, or turn the saved work into a cited report. Also trace reviewed method relationships, check deployment conditions, generate a topic card, or expand the library through import, extraction, review, and publication.
---

# Research transfer

Use the [repository setup](../README.md#run-the-skill) in the checkout that owns this skill. Keep the user's data in a separate `--workspace`. Put global options such as `--pack` and `--workspace` before the command. The release carries the Relate graph, catalog and verified evidence summaries with document versions, original locations and hashes. Routine queries work offline without a source cache.

## Choose the workflow from the request

- **Explore existing research (A).** Use [explore](references/explore.md) to explain a research direction or compare existing approaches, start from a paper or any related node, continue a short follow-up, resume a saved exploration, or report on work already explored. Read [compare research routes](references/explore-routes.md) when organizing a comparison or binding its evidence. Start in the current chat. Use the selected library and identify its version in the answer. The default for `explore fetch` is the 0.3.1 cross-disciplinary release.
- **Expand the library (B).** Use the import, pinned-source extraction, review or publication workflow below for requests to add durable library records.
- **Adapt an idea to a new problem (C).** Load [the transfer workflow](references/c-transfer.md) when the user wants to borrow an operation or mechanism for a concrete research problem. Start in this chat using the existing exploration session or begin one. Keep the user's target and hard limits. Show a few distinct paths with evidence and wait for a choice, or proceed when the user has already specified the concrete transfer to deepen. Check original sources and prior work for selected paths. Save the findings, evidence, and experiment design or resource draft as session progress and answer in this chat. Run `transfer report` only when the user explicitly asks to organize the saved research or generate a standalone report.
- Use the existing research commands below when the user explicitly asks for `search`, `paper`, an R1–R6 stage, a reviewed method path, an applicability check on that path, or a cited topic card.

**Reuse saved access on follow-ups.** Before seeking or recording permission, read the active center's saved decisions. A narrower follow-up within the approved purpose and URLs uses the original scope and approval turn. Reuse the saved source when available and record the new research progress. [External source workflow](references/explore.md#follow-the-users-scope-for-external-sources)

## Trace reviewed routes and build a topic card

1. If the user gives only a domain or a problem, start with `research --domain "SUBDOMAIN"` and repeat `--constraint "REQUIREMENT"` for the deployment requirements. R1 captures the request. R2 ranks reviewed bottlenecks and seed methods with pinned sources. Keep the highest-ranked sources that explain the requested operation. Save this report and run `r3 --r2 R2.json`. Use a route when its endpoint operations help answer the question. Inspect the seed-selection attempts, source passages and branch scope. Preserve an empty result and its limits. The [domain workflow](references/domain-research.md) covers explicit seed selection, within-branch exploration and binding the user's constraints to R4. For a known paper or title use `search --query "TITLE OR IDENTIFIER"` and `paper PAPER_ID`.
2. Run `r3 --method 'PAPER_ID#METHOD'` on a reviewed method. Use `--to 'PAPER_ID#METHOD'` when the requested destination is known. Read the steps in order. For a modification or inheritance step, identify the earlier operation and what the later work kept or changed. For a shared mechanism, give each paper's evidence for performing that operation. A same-paper step connects two components described by one paper.
3. For each substantive step cite **both** pinned source locations. Name the reported model, workload, metric or budget when relevant. For serving experiments, follow the [measurement rules](references/applicability-and-prior-work.md#serving-measurements) when writing the proposed comparison. Explain what remains unverified for the user's intended deployment. A paper-level citation establishes that one work references another. Make claims about implementation or inheritance from a reviewed method relationship.
4. For a question about applicability or a new research topic, save R3 and continue through R4 (condition comparison), R5 (local prior-work screening) and R6 (topic card). In R5 state the local coverage, cutoff, closest checked works and remaining gaps. A limited collection can leave the question open. [R4–R6 workflow](references/applicability-and-prior-work.md)

The [pilot commands](../README.md#trace-a-cross-branch-route) trace StreamingLLM through DuoAttention to LServe. Present the resulting research answer in the user's language and include links to the original papers.

## Expand or publish the library

When the user asks to add works to the library, use the [OpenAlex import workflow](references/openalex.md). Import selected identifiers, a bounded topic batch or an acquisition snapshot into their workspace. Catalog entries and directed citations become available for local search.

### Launch paper distillation in Codex

This workflow applies to D3 paper reading, record authoring, source review, and experiments on those steps. Library searches and catalog imports use their own workflows.

1. **Choose the experiment project on the execution host.** Reuse the designated experiment folder and its Codex project. If the folder is missing, create a dedicated one, normally a sibling named `<checkout-name>-experiments`. Add it as a Codex project if it is not registered. Verify the host and primary folder before starting chats. Make this canonical skill discoverable at `.agents/skills/research-transfer` in the experiment project, for example through a link to the source checkout.
2. **Prepare the run.** Give each run its own subdirectory in the experiment project and pin the original edition. Use its absolute path for `--workspace`, records, reports, and experiment graphs. Resolve script paths and the Python environment from the owning checkout. Run the PDF preflight below for PDF preparation or review.
3. **Start real new Codex desktop chats.** The coordinating chat creates each chat in the experiment project and puts `$research-transfer` explicitly in its first message, with the assigned role, exact inputs, and output path. Use separate new chats for independent roles and repeated trials. Record each chat ID with its role and output. If you are already in the assigned new chat and received the explicit invocation, execute your role directly. Paper interpretation and source review belong to these chats. Use shell scripts for deterministic preparation, validation, and publication. If the desktop conversation cannot be created or the skill cannot be invoked, report the blocker. Headless model calls, Codex CLI model runs, and delegated subagents cannot substitute for the desktop chat.
4. **Write and review.** Use `build` and `next` to obtain the pinned extraction assignment. The author reads the original, writes a [structured record](references/record.schema.json), and uses `submit`. The source reviewer rereads the original in its own chat, then records its decision with `review` under the [review rules](references/extraction.md). Write descriptions in English by default and preserve the language of quoted evidence. Use the [publication and expansion examples](../README.md#expand-a-personal-library) to publish reviewed material when requested.

### PDF preflight

1. From the repository root, first run `.venv/bin/python research-transfer/scripts/run.py doctor --pdf` with the Python and shell that will run D3. This checks `pypdf` and the Poppler executables `pdftotext`, `pdfinfo`, and `pdftoppm`. The same check runs at the start of `build` and `resume`.
2. On a nonzero exit, stop the PDF task and report the dependency error and installer command from `doctor`. When installation is authorized, run that exact command and repeat `doctor --pdf`.
3. Proceed after the check succeeds. Use the Poppler paths reported by `doctor` for direct text, layout, page counts, or rendering. After repairing a dependency, verify the required operation on one physical page before processing the full PDF.

For D3–D6 implementation or migration in a full checkout, consult the repository design at `project_spec/17_distillation_pipeline.md`. The proposed single-host Pull mode stops at `awaiting_hetero_review` after S2. A trusted runner can continue with independent review when it can attest the extractor family. For unverified extractor provenance, the proposed paths are a fresh trusted extraction with a different-family reviewer or a registered independent human review.
