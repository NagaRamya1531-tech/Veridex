# Veridex

[![Quality](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml/badge.svg)](https://github.com/NagaRamya1531-tech/Veridex/actions/workflows/quality.yml)
[Live workspace](https://workspace-showcase.up.railway.app/showcase) · [Run locally](#quick-start) · [Architecture](#architecture) · [Benchmarks](#verified-benchmarks) · [Spec audit](docs/RELEASE_ASSESSMENT.md) · [Interview guide](docs/INTERVIEW.md) · [Release guide](docs/release.md)

**Veridex answers questions about business documents and opens the exact evidence behind each answer.** It tracks revisions and checks access again when a reader opens a citation. If two invoices disagree, the reader sees the conflict. If evidence is missing, Veridex withholds the answer.

Built by Naga Ramya Gurrala as an independent engineering portfolio project. The public demo uses fictional Project Horizon records. No login or API key is required.

![Groq selected a notice period and inspection date. The inspector shows the contract clause.](docs/images/groq.png)

*Live Railway capture at [9866679](https://github.com/NagaRamya1531-tech/Veridex/commit/9866679). The public workspace contains 11 fictional documents and 21 passages.*

[Download the 33-second walkthrough (WebM)](https://raw.githubusercontent.com/NagaRamya1531-tech/Veridex/main/docs/images/walkthrough.webm) · [Text description](docs/milestones/M64.md)

## Try it in a minute

1. Open [Project Horizon](https://workspace-showcase.up.railway.app/showcase) and select **AI research**. Ask “What termination notice does the latest supplier agreement require, and when is the ventilation inspection scheduled?” Review the consent notice and choose **Ask AI**.
2. Open each claim. Check the **30 calendar days** against the supplier agreement and **November 23, 2026** against the inspection email. The server reconstructs claims from source lines selected by Groq. It cannot guarantee the selected lines answer every question.
3. In **Ask a question**, try “What is the invoice total for INV-072?” to inspect a conflict. Ask about the approved amount for CR-999 to see a refusal.

Use fictional questions only. Groq receives eligible questions and evidence after consent. Shared free quotas can run out and the service may sleep. Exact answers use typed extraction and Decimal arithmetic without an external model.

## Engineering results

| Engineering question | Measurement | Scope |
|---|---|---|
| Did better ranking help? | Complete evidence on 83/88 lexical, 77/88 hybrid and 85/88 source-aware hybrid requests. BM25 remains the default. | [Development set](docs/milestones/M40.md) |
| Can the reader generalize? | 14/16 exact answers, 15/16 correct source-anchor sets and 4/4 correct refusals on fresh confirmation. Anchor coverage of 93.75% missed the 95% target. | [Offline reader](docs/milestones/M44.md), separate from Groq |
| What if access changes? | Tests revoked workspace, document and job access between reads. Release checks withheld protected metadata. | [PostgreSQL](docs/milestones/M56.md) |
| What scaled? | 1,000 generated PDFs registered across two tenants, 11 idempotent replays and 20 cross-tenant denials. | [Quarantine only](docs/milestones/M57.md) |
| Can the index be recovered? | 1.688 seconds from backup through verification for two originals, one publication and three points. | [Quiescent local rehearsal](docs/milestones/M60.md) |
| What ran against the hosted service? | Revision check, anonymous access denial, two-source contract reconciliation and refusal. | [Release check](https://github.com/NagaRamya1531-tech/Veridex/actions/runs/52568892324) |

<a id="interactive-portfolio-demo--m16-under-verification"></a>
<a id="interactive-portfolio-demo--m16"></a>

## Interactive demo

The [local walkthrough](docs/DEMO_GUIDE.md) adds role switching, synthetic uploads, approval and revision history. Try the analyst and restricted outsider on the same question. Keep the demo on loopback because its identities are simulated. The hosted private workspace uses Supabase authentication and PostgreSQL row-level security.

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

[Hosted topology and limits](docs/ARCHITECTURE.md) · [Independent AI assessment](docs/milestones/M61.md)

Railway serves a public synthetic workspace and a separate authenticated path. Private requests use Supabase identity, PostgreSQL row-level security and deterministic answers. Public evidence search ranks references and loads excerpts on preview. The following diagrams cover local components and experiments.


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
| Generation and validation | Opt-in public Groq, local Gemma 2B experiment, exact clause validation, Decimal financial calculations |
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

**Retrieval and answer quality diverged.** Only two exact answers were produced per configuration, and both cited the verified financial operands. The 85% correctness target was missed. All three insufficient-evidence questions and all three access-denial questions withheld answers per configuration; this was retrieval-only behavior, not proof of general explicit abstention accuracy. Zero restricted assets surfaced in that static evaluation.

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

**We kept the conventional serving baseline.** The advanced strategies remain offline experiments within the demo's evaluation lab. M15 ran without model generation.

[Full experiment, including both budgets](docs/milestones/M15.md) · [Raw 112-row replay](docs/milestones/evidence/M15-v1.json)

### 3. Document fidelity, reliability and security

| Measurement | Verified result | Evidence |
|---|---:|---|
| Complete extractions | 17/20 (3 partial) | [M4](docs/milestones/M4.md) |
| Emitted element locators preserved | 144/144 | [M5](docs/milestones/M5.md) |
| Emitted table cells preserved | 116/116 | [M5](docs/milestones/M5.md) |
| Eligible chunk reconstruction runs | 114/114 | [M6](docs/milestones/M6.md) |
| Offline embedding replay | 6/6 exact runs, 60 fake vectors | [M7](docs/milestones/M7.md) |
| PostgreSQL-enabled suite | 469 passed without skips | [Owner gate](https://github.com/NagaRamya1531-tech/Veridex/pull/33) |
| Independent index recovery | 1.63 s for dump, restore, rebuild and access checks in the rehearsal | [Recovery drill](docs/milestones/M35.md) |

The older extraction test included three partial results. The later generated corpus is separate and does not resolve those gaps.

## Reproducibility & verification

```bash
uv sync --locked --group dataset --group embeddings
make corpus-M31
make experiment-M32
make experiment-M33
make experiment-M34
```

Run `make prepare-M39` before pytest for the pinned public embedding files. Prepare the [verified tokenizer](docs/chunking.md), Python build dependencies and Tesseract first. Reports are written under `.veridex/`. For the full owner run, follow the [release prerequisites](docs/release.md) and use `make gate-M67`. It also needs the original raw files, the [M49 offline cache](docs/milestones/M49.md) prepared with `uv run --locked --group dataset --group embeddings python scripts/acquire49.py`, private M19 accepted report, independent M31 review record, Chromium, PostgreSQL and Docker. GitHub Quality runs its own isolated checks. Focused reruns overlap the main suite.

BM25 remains the default. The [M39 hybrid option](docs/milestones/M39.md) combines BM25 and static embeddings. Groq requires consent. The [24-case OpenAI qualification](docs/milestones/M19.md) was a separate experiment. The owner gate replays its evidence without purchasing inference.

## Known limitations & next steps

- Improve context selection and supported answer coverage on fresh, independently reviewed questions; preserve abstention behavior.
- The [opt-in grid parser](docs/milestones/M45.md) captured 28/28 cells in native and scanned representations of one development grid. Broader extraction and database publication of that profile remain open.
- M7 artifacts use fake vectors and M15 uses offline LSA; M19 qualifies real OpenAI embedding/generation only on a small frozen synthetic benchmark, not the public serving path.
- Test the advanced retrieval policies on new held-out evidence before considering serving integration.
- Managed identity, bounded remote inference and public synthetic hosting have been verified. Commercial-scale load, permanent free uptime, high availability and cross-host disaster recovery are not established. The shared public demo can sleep or rate-limit visitors.

## Engineering documentation

- [Roadmap](docs/ROADMAP.md) · [Dataset and provenance](datasets/README.md) · [Specification](VERIDEX_SPEC.md)
- [Ingestion](docs/ingestion.md) · [Durable workers](docs/workers.md) · [Extraction](docs/extraction.md) · [Normalization](docs/normalization.md) · [Chunking](docs/chunking.md) · [Embeddings](docs/embeddings.md)
- [M5 publication ADR](docs/adr/0006-canonical-artifacts-and-publication.md) · [M6 chunking ADR](docs/adr/0007-structure-aware-chunk-sets.md) · [M7 embedding ADR](docs/adr/0008-private-embedding-artifacts.md) · [M15 bounded retrieval ADR](docs/adr/0016-bounded-retrieval.md)
- [Demo guide](docs/DEMO_GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Case study](docs/PORTFOLIO_CASE_STUDY.md) · [Release and rollback](docs/release.md)
