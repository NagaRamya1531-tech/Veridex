# Veridex dataset v0.1.0

This release contains 20 file records and 30 reviewed question labels. The
[manifest](releases/v0.1.0/manifest.json) pins exact source bytes. The
[questions](releases/v0.1.0/questions.json) pin expected outcomes and source
locations. Real organizations are in the public corpus. Meridian Resorts &
Entertainment is fictional and has its own corpus.

## Reproduce the local corpus

1. From the repository root, run `uv sync --locked --group dataset`.
2. Create `datasets/raw/v0.1.0/public/`. For each public manifest entry,
   review its rights and provenance, then use a browser or an approved HTTP
   client to save the exact `provenance.source` file under the listed `path`
   relative to `datasets/raw/v0.1.0/`. Leave the original bytes intact. EDGAR
   scripted requests must use a declared user agent and follow SEC access
   limits. If a source is unavailable or its bytes differ, record the failure
   and resolve the source in a new release rather than changing the old hash.
3. Put the supplied Horizon PDF at the path shown below. Keep original and
   generated document bytes out of Git.

```sh
uv run --locked --group dataset python scripts/generate_meridian.py \
  --records datasets/sources/meridian/v1/business_records.json \
  --supplied local_inputs/Meridian_Project_Horizon_Q3_2026_Financial_Report.pdf \
  --out datasets/raw/v0.1.0/meridian

uv run --locked --group dataset python -m veridex.datasets validate \
  --manifest datasets/releases/v0.1.0/manifest.json \
  --questions datasets/releases/v0.1.0/questions.json \
  --root datasets/raw/v0.1.0 --release
```

The generator copies the supplied original and creates nine companion files.
Scan pages map one-to-one to source pages. The Horizon scan uses 1.5× PDF
render scale with 0.85 contrast. The contract scan uses 2× and neutral
contrast. The renderer applies no random transforms. The business record
version and the locked tool versions are part of the reproduction contract.

## Record contracts

- **Manifest identity.** `schema_version` describes the record format.
  `dataset_version` identifies this frozen release. The corpus groups related
  records, the logical document groups business revisions, the version names
  a particular business state, and the asset identifies one concrete file.
  A digital PDF and its scan can share a logical version. SHA-256 and byte size
  verify the individual artifact.
- **Provenance and usage.** Public entries have the exact download URL,
  release or filing identifier, acquisition date, credit, privacy review, and
  separate local-use, redistribution, and external-processing decisions.
  Local-use approval is a project handling decision for this review. It
  conveys no general copyright license. Keep redistribution and external use
  on hold when unverified. The supplied original has separate provenance from
  the generated files. Preserve redactions and keep personal details in
  upstream files out of questions and logs.
- **Business state.** Dates, project, approval and access group describe
  the fixture's business context. A draft amendment points back to its
  approved agreement using `amends`. A published revision uses
  `supersedes`. A PDF scan points to the matching version using `scan_of`.
- **Benchmark.** Answerable questions carry an expected answer and exact
  source evidence. Variants can record accepted representations, and
  calculation notes state operations and units. Page, slide and paragraph
  coordinates are one-based. Word paragraph numbers are document-wide.
  Excel locators use A1 ranges with exact sheet names. The public questions
  are development examples and Meridian questions form the held-out split.
  This groups linked projects, versions, and scans together. It also means
  the split spans different domains, so it cannot isolate format effects.
- **Negative cases.** Insufficient-evidence questions describe what is
  missing. Access-denied cases model a viewer and a restricted asset. These
  are benchmark labels. Enforcement belongs to a later milestone.

Omit `--root` and `--release` for offline record and relationship validation
without local files. Supply `--root` to verify bytes, or add `--inspect` to
exercise format readers outside the full release check. The release check
adds exact composition and inspection of page, slide, paragraph and range
bounds. The validator can confirm that a locator exists. A reviewer must
still confirm that its content supports the answer.

## Source notes

- SEC annual reports by Disney, Marriott and Hilton Grand Vacations are
  direct ARS PDF artifacts. Keep local copies and publish only the factual
  question labels and locators in this release. [SEC access guidance](https://www.sec.gov/about/webmaster-frequently-asked-questions)
- CUAD v1 copies are pinned to the same upstream repository revision and
  mapped to the original filings in the manifest. Dataset credit and
  underlying contract rights are separate. Keep the PDFs local.
  [Atticus licenses](https://www.atticusprojectai.org/legal/)
- The HM Treasury PESA 2026 chapter workbooks were verified as XLSX.
  Cite HM Treasury, *Public Expenditure Statistical Analyses 2026*, and the
  chapter when using their aggregate table values. The workbooks remain local.
  [Release](https://www.gov.uk/government/statistics/public-expenditure-statistical-analyses-2026)
  · [Open Government Licence](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)
- DocLayNet is reserved for a future extraction benchmark.
  [Upstream license](https://github.com/DS4SD/DocLayNet/blob/main/LICENSE)
