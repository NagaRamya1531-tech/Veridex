# Veridex — Enterprise Document Intelligence & Adaptive RAG

**Find the right evidence, from the right document version, with the right permissions.**

Veridex is an independent AI engineering portfolio project for **Finance, Legal, and Project Management**. It turns diverse enterprise documents into a version-aware, access-controlled evidence workspace with grounded answers, source citations, deterministic financial calculations, and reproducible retrieval experiments.

[![Quality](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml/badge.svg)](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml)

**[Open the live Veridex showcase](https://workspace-showcase.up.railway.app/showcase)** — no account or API key required.

**Verified synthetic portfolio runtime:** [M30 evidence reader and live acceptance](docs/milestones/M30.md) · [M29 release and limitations](docs/milestones/M29.md) · [Five-minute reviewer walkthrough](docs/DEMO_GUIDE.md#hiring-manager-walkthrough--final-live-release) · [Engineering case study](docs/PORTFOLIO_CASE_STUDY.md). Hosting and Groq are free/trial-dependent; no commercial SLA.

[Problem & solution](#problem--solution) · [Demo](#interactive-demo) · [Architecture](#architecture) · [Benchmarks](#verified-benchmarks) · [Engineering documentation](#engineering-documentation)

## At a glance

| Measured result | Scope |
|---|---|
| **Live public demo** | 11 reviewed synthetic documents / 21 current indexed passages; 10/10 hosted direct-answer/conflict/abstention cases and verified citations (M25) |
| **Live trace correlation** | Quality & traces view, 10 measured processing phases and one request completion verified on real HTTPS; no query text retained (M28) |
| **6 / 6 processing stages** | Real authenticated synthetic email + PDF attachment; independent review, private answer, read-only grant transition and restart (M27) |
| **12 / 12 + 5 / 5** | Groq Free frozen synthetic qualification + actual hosted source-selection/fallback checks (M26); not a general accuracy guarantee |
| **24 / 24 cases passed** | Frozen synthetic OpenAI RAG qualification; citation support, abstention and correctness 1.00 (M19) |
| **2.49–2.89 s** | Three public HTTPS retrieval samples, established client; not a latency SLA (M25) |
| **95.24% Recall@10** | BM25, 14 answerable held-out Meridian questions (M12) |
| **218 tests passed, zero skipped** | PostgreSQL-enabled cumulative Mac host gate (M16) |
| **348.62 ms p95** | 30 authorized requests within a 40-request warm local rehearsal at concurrency 4 (M16) |
| **0 restricted assets returned** | M12 static held-out denial cases; separate live RLS tests |
| **120 / 112 reproducible rows** | M12 / M15 deterministic evaluation replay, excluding timing |

These measurements span local, offline, bounded live-provider and hosted synthetic checks; none are production SLAs or general LLM answer accuracy. See the full benchmark tables and limitations below.

## Problem & solution

Enterprise teams rarely work with a single clean, current document. They need to reconcile PDFs, spreadsheets, presentations, contracts and revised reports. A conventional document chatbot may return relevant text yet still answer from a superseded version, mix financial periods, lose table context, cite inaccessible evidence or invent a value when evidence is incomplete.

**Example:** A finance analyst asks for the Q3 remaining budget and utilization after an October budget revision. The system must distinguish periods and approved versions, preserve the original operands, verify the caller's access, and return an auditable calculation rather than an unsupported estimate.

| Engineering problem | What Veridex implements |
|---|---|
| Fragmented, inconsistent source formats | Source-aware extraction (including OCR), canonical validation, stable source anchors and structure-aware chunks |
| Conflicting and superseded documents | Immutable originals, quarantined uploads, explicit approval, fenced publication and current-version pointers |
| Relevant retrieval but insufficient answer evidence | Lexical and hybrid retrieval experiments, reranking, bounded context packing, citation and clause validation, retrieval-only fallback or abstention |
| Financial values that need exact reconciliation | Deterministic Decimal arithmetic with verified project, period, currency and source operands |
| Unauthorized or stale citations | PostgreSQL row-level security, scoped access and fresh authorization before source preview |
| Failures during processing or deployment | Durable jobs, bounded retries, recovery and restoration drills, readiness checks and Docker smoke tests |
| Unclear RAG quality and cost trade-offs | Frozen benchmark questions, reproducible artifacts, baseline comparisons, corrective and adaptive retrieval experiments |

The serving path deliberately retains a conventional BM25-based approach. Advanced routing is evaluated separately rather than promoted just because it is more complex.

<a id="interactive-portfolio-demo--m16-under-verification"></a>
<a id="interactive-portfolio-demo--m16"></a>

## Interactive demo

**[Launch the public document assistant](https://workspace-showcase.up.railway.app/showcase).** No sign-in required. Ask a supported question and receive the direct answer, conflict or insufficient-evidence result with clickable citations. Switch to Search evidence to browse ranked passages. For example, ask “What is the approved amount for CR-017?” (USD 500,000); “When is LANTERN-905 inspection scheduled?” (November 23, 2026); or “What is the invoice total for INV-072?” (conflicting evidence). Open a citation to inspect the actual source excerpt and version on desktop or mobile. These are source-derived results from the hosted synthetic corpus, not hardcoded answer strings.

The read-only showcase is isolated from the authenticated workspace: no uploads,
write grants, private inbox access or paid provider requests. The hosted app
runs on Railway with a managed Supabase PostgreSQL registry and persistent
Qdrant index, on a single free/trial instance. See [M25 live answer/release evidence](docs/milestones/M25.md), [M24 UI evidence](docs/milestones/M24.md) and [M23 security evidence](docs/milestones/M23.md).
Public exact answers use bounded extraction and deterministic arithmetic; evidence search uses BM25. **AI research** uses explicit consent and the free-tier Groq model to select original reviewed source lines; private data and uploads are outside its scope. Request/token limits persist after restart. See [M26 live qualification and hosted gates](docs/milestones/M26.md). The separate M19 live
OpenAI RAG qualification is reported in [its milestone evidence](docs/milestones/M19.md).

![Veridex owner dashboard with twelve visible documents after a verified browser test](docs/images/m16/overview.png)

The local React workspace lets reviewers explore synthetic enterprise records, search or ask supported demo questions, inspect citations and version history, switch scoped demo identities, process approved uploads, compare retrieval experiments and view system health.

**Try a five-minute scenario:**

1. Select **Analyst · reader** and open **Ask Veridex**.
2. Ask for the Q3 remaining budget: **USD 1,800,000** and **64.00% utilization** on the synthetic Horizon report. Open the cited evidence.
3. Inspect the CTR-044 contract's current and superseded versions; compare conflicting invoice records or ask an unsupported question.
4. Switch to **Restricted outsider** to see access controls in action.
5. Switch to **Owner** to upload a synthetic document, review the normalized candidate and explicitly approve it.
6. Compare baseline and advanced retrieval traces and the actual evaluation metrics.

[Five-minute walkthrough](docs/DEMO_GUIDE.md) · [Mobile screenshot](docs/images/m16/mobile.png) · [Technical case study](docs/PORTFOLIO_CASE_STUDY.md)

The screenshot comes from [a real Chromium test run](https://github.com/NagaRamya1531-tech/Veridex/actions/runs/50666511086). Demo identities are local simulated roles; anyone with local access can select owner. Use synthetic files only, and never forward the demo port.

### Quick start

On macOS or Linux, install Python 3.11, uv, Node 22 with npm, PostgreSQL server tools and Tesseract English. Prepare the [checksum-verified tokenizer](docs/chunking.md) once.

```bash
git clone https://github.com/NagaRamya1531-tech/Veridex.git
cd Veridex
make demo
```

Open [http://127.0.0.1:8765/demo](http://127.0.0.1:8765/demo). Leave the launcher terminal open. The demo uses a private local PostgreSQL cluster and embedded Qdrant; no paid API or external identity provider is needed.

```bash
# In a second terminal from the same repository
make demo-status
make demo-stop
```

The normal release login is separate and fails closed when identity is disabled. See the [release guide](docs/release.md) for the Docker rehearsal. Optional local Gemma inference requires the already-installed pinned model and local runner; it is not downloaded automatically.

## Architecture

### Document lifecycle

```mermaid
flowchart LR
    Upload["Authenticated upload"] --> API["FastAPI registry"]
    API --> Originals[("Private quarantine")]
    API --> Jobs[("PostgreSQL durable jobs")]
    Originals --> Extract["Extraction / OCR"]
    Jobs --> Extract
    Extract --> Normalize["Canonical validation"]
    Normalize --> Candidate[("Immutable candidate")]
    Approval["Exact artifact approval"] --> Publish["Fenced publication"]
    Candidate --> Publish
    Publish --> History[("Current pointer / version history")]
    History --> Chunk["Structure-aware chunks"]
    Chunk --> Embed["Offline embedding artifacts"]
    Embed --> Qdrant[("Verified index publication")]
```

### Serving and evidence validation

```mermaid
flowchart LR
    Query["React workspace / query"] --> Scope["Authorized current versions"]
    Scope --> BM25["Lexical candidates"]
    BM25 --> Rank["Word and adjacent pair ranking"]
    Rank --> Pack["Complete source groups"]
    Pack --> Validate["Clause validation / Decimal arithmetic"]
    Validate --> Recheck["Fresh evidence authorization"]
    Recheck --> Cite["Cited answer / source preview"]
    Recheck --> Abstain["Withhold unsupported claims"]
```

The local model can propose a supported clause; it cannot authorize evidence. The experiment lab uses frozen benchmark artifacts and bounded routing policies independently of the serving path.

| Layer | Technologies |
|---|---|
| Frontend | React, TypeScript, Vite, Playwright |
| API and processing | Python 3.11, FastAPI, Pydantic, uv, Tesseract OCR |
| Data and security | PostgreSQL, row-level security, local private storage, optional Supabase adapter |
| Index and retrieval | Qdrant, BM25, LSA, reciprocal rank fusion, lexical reranking, tiktoken |
| Generation and validation | Local Gemma 2B experiment, exact clause validation, Decimal financial calculations |
| Quality and deployment | pytest, Ruff, mypy, Docker Compose, GitHub Actions, dependency and secret scanning |

[Full architecture and interview notes](docs/ARCHITECTURE.md) · [Authoritative specification](VERIDEX_SPEC.md)

## Verified benchmarks

### 1. Retrieval quality vs. answer quality (M12)

The frozen release has **20 files and 30 reviewed questions**. The following quality scores cover 14 answerable held-out Meridian questions; p95 is measured across all 20 held-out queries per configuration, using a prepared local index. All four configurations used the same source units.

| Retrieval configuration | Recall@10 ↑ | Gold context coverage ↑ | Exact answers ↑ | Offline p95 (ms) ↓ |
|---|---:|---:|---:|---:|
| Signed hash cosine | 92.86% | **48.81%** | 2/14 | 0.634 |
| BM25 | **95.24%** | 42.86% | 2/14 | **0.285** |
| Hybrid | 94.05% | 42.86% | 2/14 | 0.636 |
| Hybrid + lexical rerank | 94.05% | 32.14% | 2/14 | 0.795 |

**Engineering finding:** High retrieval recall did not translate into high answer accuracy. Only two exact answers were produced per configuration, and both cited the verified financial operands. The 85% correctness target was missed. All three insufficient-evidence questions and all three access-denial questions withheld answers per configuration; this was retrieval-only behavior, not proof of general explicit abstention accuracy. Zero restricted assets surfaced in that static evaluation.

[Method and results](docs/milestones/M12.md) · [Raw 120-row benchmark](docs/milestones/evidence/M12-v1.json)

### 2. Corrective and adaptive retrieval (M15)

The controlled experiment uses 14 held-out questions, including eight with gold evidence, six approved files and 18 source units. At 512 tokens (up to three units):

| Policy | Recall@3 ↑ | MRR@3 ↑ | Gold coverage ↑ | Total searches ↓ | Offline p95 (ms) |
|---|---:|---:|---:|---:|---:|
| Hybrid | 81.3% | **0.792** | **56.25%** | 14 | 1.265 |
| Rerank | **93.8%** | 0.771 | **56.25%** | 14 | 0.496 |
| Corrective retry | 37.5% | 0.292 | 25.00% | 25 | 0.986 |
| Adaptive routing | 37.5% | 0.292 | 25.00% | 14 | 0.481 |

At the larger 1,024-token budget, hybrid coverage reached 68.75%, vs. 37.50% for both advanced policies. Corrective retrieval consumed extra searches without improving coverage over adaptive routing.

**Decision:** Keep the conventional serving baseline. The advanced strategies remain offline experiments within the demo's evaluation lab. The results are evidence of trade-offs, not an improvement claim; no model generation runs in M15.

[Full experiment, including both budgets](docs/milestones/M15.md) · [Raw 112-row replay](docs/milestones/evidence/M15-v1.json)

### 3. Document fidelity, reliability and security

| Measurement | Verified result | Evidence |
|---|---:|---|
| Complete extractions | 17/20 (3 partial) | [M4](docs/milestones/M4.md) |
| Emitted element locators preserved | 144/144 | [M5](docs/milestones/M5.md) |
| Emitted table cells preserved | 116/116 | [M5](docs/milestones/M5.md) |
| Eligible chunk reconstruction runs | 114/114 | [M6](docs/milestones/M6.md) |
| Offline embedding replay | 6/6 exact runs, 60 fake vectors | [M7](docs/milestones/M7.md) |
| PostgreSQL-enabled test suite | 218 passed, zero skipped | [M16](docs/milestones/M16.md) |
| M12 / M15 reproducible rows | 120 / 112, excluding timing | [M16](docs/milestones/M16.md) |
| Local load rehearsal | 40 requests, concurrency 4; 30 allows, 10 expected denials, zero failures | [M16](docs/milestones/M16.md) |
| Authorized request p95 | 348.62 ms | [M16](docs/milestones/M16.md) |
| Registry restore and authorization verification | 0.992 s | [M16](docs/milestones/M16.md) |

The fidelity measures cover emitted elements and cells across six verified Meridian files, not ground-truth extraction completeness. The load and recovery figures cover a small synthetic local workload, not sustained throughput or cross-host disaster recovery. Offline benchmark timings exclude preparation and are not comparable to full API or LLM latency.

Local Gemma 2B also selected the supported USD 900,000 contract clause in a standalone check. A single successful local model example is not a quality estimate.

<a id="verification"></a>

## Reproducibility & verification

```bash
uv sync --locked --group dataset --group embeddings
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src
uv run --locked --group dataset --group embeddings pytest
```

Configure a disposable database and restricted role connections as described in the [worker guide](docs/workers.md). For the full cumulative gate, prepare the verified local raw release, tokenizer, PostgreSQL tools, Chromium and Docker as described in the [release guide](docs/release.md), stop the demo and run:

```bash
make gate-M28
```

M25 extends the cumulative M24 owner and CI gates with direct-answer, conflict, abstention and citation checks, plus real PDF-backed desktop/mobile browser validation. Inherited tests include a cloud image and replay of previously accepted M19 evidence (no new provider calls). Focused reruns overlap the main test suite and are not added to its count. M26 adds the Groq serving boundary, persistent quota, responsive consent and independent source-selection tests. Hosted checks and operational evidence are documented in [M25](docs/milestones/M25.md) and [M26](docs/milestones/M26.md).

[Final host evidence](docs/milestones/M16.md) · [Verified final main Quality run](https://github.com/NagaRamya1531-tech/Veridex/actions/runs/52007313904)

## Known limitations & next steps

- Improve context selection and supported answer coverage on fresh, independently reviewed questions; preserve abstention behavior.
- Address partial extraction, including the annotated shaded-table gap. Existing locator fidelity checks do not score missing source elements.
- M7 artifacts use fake vectors and M15 uses offline LSA; M19 qualifies real OpenAI embedding/generation only on a small frozen synthetic benchmark, not the public serving path.
- Test the advanced retrieval policies on new held-out evidence before considering serving integration.
- Managed identity, bounded remote inference and public synthetic hosting have been verified. Commercial-scale load, permanent free uptime, high availability and cross-host disaster recovery are not established. The shared public demo can sleep or rate-limit visitors.

## Engineering documentation

- [Roadmap](docs/ROADMAP.md) · [Dataset and provenance](datasets/README.md) · [Specification](VERIDEX_SPEC.md)
- [Ingestion](docs/ingestion.md) · [Durable workers](docs/workers.md) · [Extraction](docs/extraction.md) · [Normalization](docs/normalization.md) · [Chunking](docs/chunking.md) · [Embeddings](docs/embeddings.md)
- [M5 publication ADR](docs/adr/0006-canonical-artifacts-and-publication.md) · [M6 chunking ADR](docs/adr/0007-structure-aware-chunk-sets.md) · [M7 embedding ADR](docs/adr/0008-private-embedding-artifacts.md) · [M15 bounded retrieval ADR](docs/adr/0016-bounded-retrieval.md)
- [Demo guide](docs/DEMO_GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Case study](docs/PORTFOLIO_CASE_STUDY.md) · [Release and rollback](docs/release.md)
