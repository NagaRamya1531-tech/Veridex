# Veridex

**Preserve the source, validate the evidence, and publish the approved document version.**

Veridex is a document intelligence project for Finance, Legal, and Project
Management. Its local pipeline takes a quarantined upload through source-aware
extraction and canonical validation. A separate approval controls which version
becomes current.

[![Quality](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml/badge.svg)](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml)

[Architecture](#architecture) · [Quick start](#quick-start) ·
[Verification](#verification) · [Engineering documentation](#engineering-documentation)

## Architecture

```mermaid
flowchart LR
    Upload["Authenticated upload"] --> API["FastAPI registry"]
    API --> Originals[("Private quarantine")]
    API --> Jobs[("PostgreSQL durable jobs")]
    Jobs --> Extract["Local extraction worker"]
    Originals --> Extract
    Extract --> M4[("Immutable extraction")]
    M4 --> Normalize["Local normalization worker"]
    Normalize --> Candidate[("Validated canonical artifact")]
    Candidate --> Publish["Fenced publication transaction"]
    Approval["Exact artifact approval"] --> Publish
    Publish --> History[("Publication history and current pointer")]
    History --> Chunk["Local structure-aware chunk worker"]
    Chunk --> ChunkSets[("Private versioned chunk sets")]
    ChunkSets --> Embed["Local fake embedding worker"]
    Embed --> Embeddings[("Private versioned vector artifacts")]
```

The registry records immutable document versions. The extraction worker preserves
source anchors across PDF, scanned PDF, Excel, PowerPoint, and Word. Canonical
normalization maps that evidence into versioned contracts with stable element
identities. PostgreSQL keeps the active publication and authorized history.

## Quick start

Use Python 3.11 and uv. The format suite also uses Tesseract with English language
data. Use a disposable PostgreSQL instance for integration tests. Prepare
the pinned local vocabulary for chunking tests with the
[chunking setup](docs/chunking.md).

```sh
uv sync --locked --group dataset --group embeddings
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src
uv run --locked --group dataset --group embeddings pytest
```

Configure the disposable database and restricted role connections to enable
PostgreSQL integration tests. The [worker guide](docs/workers.md) covers
connections and roles. The [normalization guide](docs/normalization.md) gives
the local M5 worker command and approval workflow.

## Verification

- M1 validates the frozen 20-file corpus and 30 reviewed benchmark questions.
- M4 recorded 17 complete and 3 partial extractions across the corpus.
- M5 preserved 144/144 emitted element locators and 116/116 emitted table cells
  on six verified Meridian files. The annotated Horizon shaded-table gap was
  already present in M4 and requires better extraction.
- The M5 local suite passed 63 tests against disposable PostgreSQL, including
  publication rollback, concurrent replay, stale-token rejection and authorized
  historical reads.

- M6 development and held-out comparisons reconstructed all 114 eligible
  document/profile runs. The local PostgreSQL suite passed 70 tests.

- The [M7 controller gate](docs/milestones/M7.md) passed 100 tests with
  zero skips and reproduced all six offline artifacts across 60 fake vectors.

M2 and M3 were verified against managed development infrastructure. M4
extraction, M5 publishing, and M6 chunking were verified locally. The
current scope includes private offline embedding artifacts. Live provider
execution, vector indexing, search, and answer generation remain pending.

## Engineering documentation

- [Roadmap](docs/ROADMAP.md) and [authoritative specification](VERIDEX_SPEC.md)
- [Dataset and reproducibility](datasets/README.md)
- [Ingestion](docs/ingestion.md), [durable workers](docs/workers.md),
  [extraction](docs/extraction.md), [normalization](docs/normalization.md), and [chunking](docs/chunking.md)
- [M5 design decision](docs/adr/0006-canonical-artifacts-and-publication.md)
  and [measured milestone evidence](docs/milestones/M5.md)
- [M6 design decision](docs/adr/0007-structure-aware-chunk-sets.md) and [measured evidence](docs/milestones/M6.md)
- [Offline embedding setup](docs/embeddings.md) · [M7 design decision](docs/adr/0008-private-embedding-artifacts.md) · [Measured evidence and live approval scope](docs/milestones/M7.md)
