# M4 local document extraction

The baseline profile is `m4-baseline-v1`. The artifact keeps source
coordinates and content in format-specific structures. It does not
normalize business concepts, index content, or publish a document.

## Setup and execution

Use Python 3.11 and the existing dataset group.

```sh
uv sync --locked --group dataset
tesseract --version
tesseract --list-langs
```

The Mac verification used Tesseract 5.5.2 and English language data.
Linux CI installs the distribution's Tesseract and English packages
for real parser tests. Record versions when comparing across hosts.
The baseline Python formats use pypdf, pdfplumber and its pdfminer
dependency, pypdfium2, Pillow, openpyxl, python-pptx, and python-docx.
They require no network model downloads. All exercised formats passed
their controlled reference tests on macOS arm64.

For worker testing, apply migrations through `003_extraction_artifacts.sql`
to a disposable local UTF-8 PostgreSQL database. Use a restricted worker
login and the existing local API. Register a controlled fixture using the
API. In one local administrative transaction, create an `extract_document`
job with the exact corpus, document, version, asset and SHA-256 and record
the corresponding development clearance. The job uses default pipeline
revision 1, and clearance uses stage `extract_document`, scope
`local_extraction`, configuration `m4-baseline-v1`, and an explicit
approval reference. Bind these values to the outputs of registration.
M3 verification jobs remain separate.

```sh
uv run --locked --group dataset python -m veridex.processing \
  --extract-local .veridex/originals --lease-seconds 150 --deadline-seconds 120

uv run --locked --group dataset python scripts/evaluate_extraction.py \
  --root datasets/raw/v0.1.0
```

The worker starts only on an explicitly local database endpoint in
extraction mode. It verifies local mode and storage rights in SQL before
reading any original. It opens the UUID-keyed file without following
symlinks, verifies the original size and hash, and stages the file.
The parser subprocess uses a limited environment and can be terminated
as a process group. The lease is longer than the bounded attempt, so
this profile does not renew leases. Originals and resulting artifacts
stay private. No public artifact route is added.

## Bounds and quality policy

- 25 MiB source size, 16 MiB serialized result, 200 physical PDF pages,
  24 OCR pages per document, 12 million raster pixels per page, and
  100,000 worksheet cells per workbook. One raster is held at a time.
- The parser limits file writes and applies a 768 MiB address-space
  limit on Linux. On macOS the deadline and input, output, page and
  pixel limits still apply. Measured RSS is recorded separately. Archive
  admission checks run before invoking the Office parsers. Child
  isolation is not a hardened filesystem or network sandbox.
- PDF boxes use displayed-page points, top-left origin, and recorded
  rotation. OCR boxes are converted from pixel coordinates. Native text
  and inferred geometry are separate elements. A complete status
  describes expected unit coverage and detected issues, while evaluated
  table quality is reported independently. Multicolumn order and
  borderless or shaded tables are known limitations.
- Excel records original numeric XML text when available, typed values,
  formula text and existing cached values, formats, explicit currency
  headers, merged ranges and named table ranges. Hidden sheet contents
  and hidden row contents are excluded. Presence and visibility remain
  represented. Formulas are not evaluated.
- PowerPoint keeps slide and shape identities, table cells and groups.
  Word preserves ordered paragraphs and tables, styles, headings and
  merged cell positions. Image-only shapes, charts, embedded objects,
  and advanced Word structures can require future format-specific work.
- Partial extraction records warnings and coverage in offline evaluation.
  A partial worker attempt reaches a terminal failure reason without an
  authoritative artifact. Clean retryable failures use the M3 budget.
  Unsupported input or deterministic resource failures need a new
  configuration. Use a whole-document retry while page-level repair is
  outside M4.

## Optional Docling comparison

The versioned extraction references are separate from M1 questions.
Compare the annotated development table using the baseline evaluation
and the isolated CPU experiment. The latter is app-independent.

```sh
uv venv --python 3.11 .veridex/m4-docling/env
uv pip install --python .veridex/m4-docling/env/bin/python docling==2.156.0
/usr/bin/time -l .veridex/m4-docling/env/bin/python \
  scripts/compare_docling.py .veridex/m4-docling/models
```

Populate the models directory separately with the pinned weights and
their corresponding JSON configurations. Use repository directories
`docling-project--docling-layout-heron` and
`docling-project--docling-models` and preserve file paths. The selected
Heron revision is `8f39ad3c0b4c58e9c2d2c84a38465abf757272d8` and the
TableFormer FAST revision is `2199320848bb9a8a519d22e4b528185a4f9a6f64`.
The model runs use CPU, one thread, a supplied local cache, offline Hub
flags, disabled remote services, and no OCR. Verify the weights against
upstream SHA-256 metadata before running.
[Heron model](https://huggingface.co/docling-project/docling-layout-heron)
· [TableFormer model and terms](https://huggingface.co/docling-project/docling-models)

Use the [milestone report](milestones/M4.md) for measured quality,
latency and memory. The comparison used one development page and does
not establish corpus-wide performance.

## Opt-in aligned PDF grids

Run the private parser with --aligned for PDFs using the existing bounded
subprocess wrapper. The m45-aligned-v1 toolchain entry identifies the
additional view. It accepts a single-word header per column, one text label
and two to twelve aligned numerical columns, with OCR confidence at least
80. It retains text, cell coordinates and inferred header links. It does
not resolve merged cells, rotated text or arbitrary financial layouts.
The database worker still publishes only its original profile.
See [M45](milestones/M45.md) for development results.

## Targeted recovery

The local PDF parser retries transient OCR and geometry exceptions once per
operation within the original sandbox deadline. It spends at most two retries
per document and counts OCR retries against the existing raster limit.
The affected page carries a diagnostic code and outcome. Completed artifacts
retain that metadata. The worker logs retry events with job, trace and page.
A persistent failure stays partial and cannot publish. Blank OCR results,
other file types and terminated processes require full-document recovery.
The next stages rebuild the entire canonical chunk set, including overlaps,
then follow the existing publication checks. See [M46](milestones/M46.md).
