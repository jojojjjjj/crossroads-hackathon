---
name: docling
description: Inspect difficult PDF pages in Crossroads D3 using local Docling. Use for parser failures, ambiguous page layout, or table header and cell alignment when comparing a pinned original with Poppler or pypdf output.
license: MIT
compatibility: Requires Python 3.10+ and a Docling environment for conversion.
metadata:
  author: docling-project
  version: "1.0"
  upstream: https://github.com/docling-project/docling/tree/40e490c8d93ef51e4f270feb02c3bb14851f0405/docling/.agents/skills/docling
---

# Docling

This edition adapts the upstream Docling skill for Crossroads.

## Inspect a Crossroads D3 source

Start with the pinned PDF and the physical page numbers from the D3 source
index. Use the local [Python SDK](references/python-sdk.md#standard-pdf-pipeline).
For a born-digital table, run the standard PDF pipeline on the selected pages
with `do_table_structure=True`, `do_ocr=False`, and
`enable_remote_services=False`. Record the Docling version and options used.

Check the conversion status. Use each `TableItem.prov` for the physical page
and bounding box and `TableItem.data.table_cells` for row and column spans.
When extracted text combines multiple printed columns into one cell, rerun
with `pipeline_options.table_structure_options.do_cell_matching = False`.
In the local Docling 2.154.0 smoke test with the PDFium backend, this recovered
the four columns of Table 6 on physical page 17 of arXiv:2512.23049.

Compare the reported spans and values with the original page image, including
headers, units, and footnotes. Keep the output as a diagnostic artifact
alongside its source hash. Verified evidence continues through the project's
D3 source checks.

See [slim packaging](references/slim-packaging.md) for local dependencies.
A separate Python environment keeps this layout comparison independent of the
PDF preflight and frozen evaluation runs. When a `docling-parse` wheel is
unavailable, install the `convert-core`, `format-pdf-pypdfium2`, and
`models-local` extras and pass `backend=PyPdfiumDocumentBackend` to
`PdfFormatOption`. The Intel Mac smoke test used the Torch 2.2.2 wheel with
NumPy 1.x.

## Upstream usage

Docling converts documents — PDF, DOCX, PPTX, XLSX, HTML, Markdown, AsciiDoc,
CSV, images, audio, and XML — into a single unified representation, the
**`DoclingDocument`**, which you can export as **Markdown** (human-readable) or
**JSON** (structured, lossless). The modes below cover other published Docling workflows.

## The fastest thing that works: the CLI

If you just need to read a document's content, run the CLI. It is installed with
the `docling` package and accepts a local path **or** a URL:

```bash
docling report.pdf --to md --output /tmp/        # → /tmp/report.md
docling https://example.com/paper.pdf --to json --output /tmp/
```

Output files are named after the input (`report.pdf` → `report.md`). Default
output directory is the current directory. This handles the majority of
"what's in this file" requests. See **[references/cli.md](references/cli.md)**
for pipelines (standard vs VLM vs native), OCR engines, tables, scanned PDFs,
passwords, and every flag.

## Choosing how to use Docling

| You need to… | Use | Reference |
|---|---|---|
| Read / convert a file once, from the shell | **CLI** (`docling …`) | [references/cli.md](references/cli.md) |
| Convert programmatically, tune the pipeline, batch, ASR, export images/tables | **Python SDK** (`DocumentConverter` + `PipelineOptions`) | [references/python-sdk.md](references/python-sdk.md) |
| Pull specific typed fields out of a document (not the whole doc) | **DocumentExtractor** (structured extraction, beta) | [references/extraction.md](references/extraction.md) |
| Chunk documents for retrieval / feed a RAG index | **Chunking + framework loaders** | [references/rag.md](references/rag.md) |
| Offload conversion to a remote service — low latency, scalable, no local ML deps or GPU | **Service Client** (self-hosted or managed docling-serve) | [references/service-client.md](references/service-client.md) |
| Install only the dependencies you actually use | **docling-slim** extras | [references/slim-packaging.md](references/slim-packaging.md) |

Rules of thumb:

- **Local, one-off, no code** → CLI.
- **Custom pipeline, chunking, structure analysis, embedding in an app** → Python SDK.
- **Many documents, low-latency, no GPU/ML install to manage, scale on demand**
  → Service Client against a `docling-serve` endpoint (self-hosted or the
  managed **Docling for IBM watsonx** service).
- **Minimize install size / avoid pulling torch and OCR engines you don't need**
  → docling-slim with targeted extras.

## Running without installing (uvx)

You can run the CLI without a persistent install:

```bash
uvx --from docling docling report.pdf --to md --output /tmp/
```

## Output conventions

- Always report the conversion status and (for PDFs) the page count.
- If the user does not specify a format, ask whether they want **Markdown** (readable) or **JSON / DoclingDocument** (structured, lossless).
- For tables, prefer `export_to_markdown()` / `export_to_dataframe()` on the table item (Python) — see [references/python-sdk.md](references/python-sdk.md).
- If a converted PDF comes back near-empty, repeated, or full of `�`, the source is likely scanned or complex layout — retry with OCR or `--pipeline vlm` (see [references/cli.md](references/cli.md)).
