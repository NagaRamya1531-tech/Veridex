# Veridex — Enterprise Document Intelligence & Retrieval Platform

**Status:** Proposed specification v0.1 | **Scope:** conventional enterprise RAG first | **Environment:** MacBook M3, 8 GB RAM, 256 GB SSD; managed cloud data services; OpenAI inference. This is a portfolio application inspired by the supplied Applied AI Engineer job description, not a Universal Orlando system or a claim of production experience.

## 1. Product requirements (PRD)

### Problem
Finance, Legal and Project Management employees spend time locating, interpreting and comparing information distributed across PDFs, scans, spreadsheets, presentations and Word documents. Keyword search misses paraphrases; extraction can corrupt tables; stale or unapproved versions can mislead; confidential documents require access controls; generic LLM answers may be unsupported. Without labeled benchmarks, changes cannot be assessed reliably.

### Solution
Build a persistent, access-controlled, version-aware enterprise knowledge base with custom ingestion, extraction, indexing, hybrid retrieval, reranking, grounded generation, citation validation and repeatable evaluation. Employees can ask questions without uploading documents each time. Authorized users can upload and manage additional documents. Structured financial calculations use verified inputs and deterministic code rather than generated arithmetic.

### Business setting and users
Meridian Resorts & Entertainment is fictional. Project Horizon is the first synthetic project. Finance analysts search budgets and invoices; Legal staff search contractual terms and amendments; project managers search status, schedules and risks. Administrators manage documents, jobs, permissions and failures; engineers evaluate quality and performance. Public-company records remain in separate logical corpora from Meridian records.

### Core user journeys
- Ask a business question → authenticate → retrieve authorized current evidence → answer with clickable source references or report insufficient evidence.
- Upload a file → validate → store → register → enqueue → process → verify → publish → show status.
- Upload a revision → retain old version → build new index entries → publish only after validation and explicit approval rules → support historical queries where authorized.
- Reprocess a failed page or element → rebuild dependent chunks → verify and publish; retain failure details.
- Compare two approved versions or calculate a budget balance from validated evidence; show provenance for each input.
- Run a versioned benchmark → compare configurations → inspect failures → decide whether an improvement should ship.

Example: the existing synthetic Horizon Q3 report has an approved budget of $5,000,000, actual expenditure of $3,200,000, remaining budget of $1,800,000 and 64% utilization. These are fictional fixture values. A later budget revision must not silently change the meaning of the historical Q3 report.

## 2. Software requirements (SRS)

| ID | Requirement | Acceptance evidence |
|---|---|---|
| FR-01 | Persistent knowledge base and optional uploads | Query a previously indexed document in a new session |
| FR-02 | PDF, scanned PDF, XLSX, PPTX, DOCX | At least one verified fixture per format |
| FR-03 | Text, layout and table extraction | Compare against labeled source elements; preserve units, headers and coordinates where available |
| FR-04 | Metadata and source provenance | Project, period, department, approval, version and exact supported source locator survive indexing |
| FR-05 | Version lifecycle and incremental indexing | Repeated unchanged input does not duplicate entries; new approved version becomes current after verification |
| FR-06 | Targeted reprocessing | Failed page/element can be retried; affected dependent chunks rebuilt; full-document fallback documented |
| FR-07 | Dense and lexical retrieval | Independently test each retriever and their fusion |
| FR-08 | Reranking and context selection | Compare against non-reranked baseline; enforce token budget |
| FR-09 | Grounded responses and citations | Reject invalid evidence IDs; expose insufficient/conflicting evidence; source access rechecked |
| FR-10 | Authentication and document authorization | Negative tests across roles, corpora and revoked grants; fail closed |
| FR-11 | Durable asynchronous processing | Retry recoverable failures, cap retries, isolate terminal failures, recover abandoned jobs |
| FR-12 | Evaluation and experimentation | Versioned dataset, configurations, raw outputs and metrics reproducible |
| FR-13 | Application UI and API | Search/chat, source preview, upload, document status, version management |
| FR-14 | Structured financial analysis | Deterministic validated calculation with source inputs, currency and period |
| FR-15 | Operational support | Correlation IDs, safe logs, health endpoints, recovery instructions |

P0: FR-01 through FR-12 and basic FR-13/15. P1: richer UI, structured analysis, comparisons, feedback and administration. P2: external connectors and advanced RAG after baseline. Security and testability begin with the first feature, not at the end.

### Non-functional requirements and initial targets
- Supported valid document processing success >=95%; report format-specific failures and sample counts.
- Business evidence Recall@10 >=90%, answer correctness >=85%, citation support >=95%; report separate answerability and authorization slices. These are proposed targets, not achieved metrics.
- Zero unauthorized disclosures in defined security tests; passing tests is not proof of absolute security.
- Standard query p95 <=5 seconds as an exploratory target; report sample count, concurrency, corpus size, model, cold/warm state and failures.
- Idempotent jobs, durable status, bounded retries, recovery and consistent active-version selection.
- Typed code, dependency lockfile, meaningful tests, migration history and documented tradeoffs.
- No secrets or confidential user data in source control, prompts, telemetry or fixtures. Public/synthetic data only for external model calls, subject to source terms.

## 3. High-level architecture (HLD)

```mermaid
flowchart TD
  U[Employee or administrator] --> UI[React and TypeScript]
  UI --> API[FastAPI]
  AUTH[Supabase Auth] --> API
  API --> VALID[Validate and quarantine uploads]
  VALID --> STORE[Private Supabase Storage]
  VALID --> REG[PostgreSQL document registry]
  REG --> JOB[Durable Supabase queue or transactional outbox]
  JOB --> WORK[Python worker]
  STORE --> WORK
  WORK --> PARSE[Native parsing or OCR and layout]
  PARSE --> NORM[Canonical elements and validation]
  NORM --> CHUNK[Structure-aware chunking]
  CHUNK --> EMB[OpenAI embedding API]
  EMB --> QD[Qdrant dense and sparse indexes]
  CHUNK --> QD
  QD --> PUB[Verify staged index and publish active revision]
  PUB --> REG
  API --> POLICY[Authorization and query routing]
  REG --> POLICY
  POLICY --> SEARCH[Dense and BM25 candidate retrieval]
  QD --> SEARCH
  SEARCH --> RRF[RRF and authorization recheck]
  RRF --> RERANK[Cross-encoder when enabled]
  RERANK --> CTX[Evidence assembly and token budget]
  CTX --> GEN[OpenAI generation API]
  GEN --> CHECK[Schema, citations, grounding and numeric validation]
  CHECK --> API
  POLICY --> SQL[Authorized deterministic structured queries]
  SQL --> CHECK
  BENCH[Versioned benchmark and regression suite] --> EVAL[Evaluation runner and approved judge]
  PARSE --> EVAL
  SEARCH --> EVAL
  CHECK --> EVAL
```

### Technology decisions
| Layer | Initial selection |
|---|---|
| Development | Native Python 3.11, uv, VS Code, Git; React/TypeScript later |
| Backend | FastAPI, Pydantic, explicit provider interfaces |
| Persistent records, identity and files | Supabase PostgreSQL, Auth, private Storage |
| Queue | Supabase Queues if available; PostgreSQL-backed durable jobs/outbox otherwise |
| Parsing | pypdf, Docling selectively, Tesseract, OpenCV when needed, openpyxl, python-pptx, python-docx |
| Search | Qdrant Cloud, dense + BM25-compatible sparse retrieval; verify supported feature/API version |
| Embeddings | OpenAI text-embedding-3-small candidate, model/version recorded |
| Ranking | Custom RRF; lightweight cross-encoder run selectively after baseline |
| Generation and judge | OpenAI APIs, exact models selected after pricing/quality checks; independent rubrics and human calibration |
| Evaluation | Deterministic metrics first, RAGAS and MLflow when justified |
| Quality and delivery | pytest, Ruff, mypy, GitHub Actions; Docker later; OpenTelemetry and structured logs |

No RunPod, AWS, GCP, Redis, RabbitMQ, OpenSearch or Kubernetes initially. Local API/worker execution is a development environment, not a continuously available production service. Cloud application hosting is deliberately undecided. Free plan limits, pricing, dependencies and provider capabilities must be checked before provisioning. Initial API spending allowance $5–$20 is a planning budget, not a forecast or hard cap. Avoid running Docling, cross-encoder, monitoring and other memory-heavy processes concurrently on 8 GB; use small batches and measure memory. No GPU or paid resource provisioning without explicit approval.

## 4. Component design and contracts

### Ingestion and reliability
Authenticate and authorize uploads; validate size, MIME/signature, supported format and integrity; quarantine until safety checks pass. Treat parser input as untrusted, bound decompression/page counts and execution time. Stream file hashing and storage; use opaque object keys. Distinguish logical document ID, immutable version ID, content SHA-256, job ID and pipeline revision. Duplicate bytes need not imply duplicate business records. Use durable jobs with leases/visibility, bounded backoff, dead-letter state and idempotent completion. A database transaction should register the document and durable work/outbox together; storage and remote indexes are separate systems and need reconciliation. Do not acknowledge work until durable output/status is committed. No silent partial extraction success.

### Canonical document contract
A document includes schema_version, corpus_id, document_id, version_id, content_hash, parser_version, business metadata and elements. An element includes stable element_id, type (heading, paragraph, table, image caption, etc.), text or structured content, hierarchy, provenance, extraction method and optional confidence. Source locators are typed: PDF page and optional bbox; XLSX sheet/range; PPTX slide/shape; DOCX heading/paragraph or stable element anchor (page numbers are not guaranteed). Preserve raw and normalized values, units, formulas and cached-value limitations. Do not recalculate arbitrary spreadsheet formulas implicitly. Preserve source references across transformations.

### Indexing
Generate deterministic chunk IDs from corpus/document/version, source anchors and pipeline revision. Use section-aware token-bounded chunks, table header preservation and optional parent IDs. Stage dense and sparse entries with consistent IDs; verify counts, embedding dimensions and provenance before changing the authoritative active publication pointer. Search must exclude inactive/stale or unauthorized versions; recheck authoritative records before downstream use. Retain historical versions per policy. Changing embedding models requires a compatible index rebuild. Track parser, chunker, model, index and prompt revisions. Treat search indexes as derived, recoverable data.

### Query and generation
Authenticate; derive allowed scope from trusted identity, not user-supplied filters. Route exact identifier and structured requests appropriately; preserve dates, IDs and constraints during rewriting. Run authorized dense and lexical searches, deduplicate and fuse by RRF (initial experimental k=60, not a universal default). Recheck permission and active revision before reranking, context expansion and external inference. Benchmark candidate limits (e.g. 20–30 each, rerank 20, context 5) rather than hardcode them as quality guarantees. Context includes evidence IDs and exact provenance; retain required exceptions and table headers. Treat retrieved text as untrusted data, never instructions. Use structured generation output with answer/status, atomic claims, evidence IDs and limitations. Backend resolves actual links; validates evidence IDs and source access; semantic claim support is separate and imperfect. Abstain on missing evidence; disclose unresolved conflicts. Financial calculations use validated structured values and Decimal/SQL. Do not expose unvalidated high-risk claims via streaming.

### Suggested database entities
corpora, documents, document_versions, document_acl, processing_jobs, extraction_artifacts, index_publications, conversations/messages, evaluation_runs. Keep migrations in Git. Private bucket and row-level policies; service role credentials server-side only; never trust frontend filters. Use unique constraints for logical/version/job identity, and indexes for status, corpus, project and version. Model artifacts can use private Storage. Qdrant payloads contain derived access and provenance data; PostgreSQL is authoritative.

### Suggested API contracts (to refine in component design)
POST /v1/documents (202 with document/version/job IDs); GET /v1/documents/{id}; GET /v1/jobs/{id}; POST /v1/documents/{id}/versions; POST /v1/documents/{id}/reprocess; POST /v1/query; GET /v1/sources/{id}; GET /healthz and /readyz. Validate payloads and enforce scope on every route. Return stable error codes and trace IDs. Signed source URLs short-lived and issued only after authorization. No endpoint is implemented yet.

## 5. Dataset specification

Start with 20 files, not the full corpus. Targets below are not yet acquired/generated.

| Category | Real | Synthetic | Total |
|---|---:|---:|---:|
| Financial reports (PDF) | 3 | 1 | 4 |
| Legal contracts (PDF) | 5 | 1 | 6 |
| Budget spreadsheets (XLSX) | 2 | 1 | 3 |
| Project presentations (PPTX) | 0 | 2 | 2 |
| Scanned documents (PDF) | 0 | 2 | 2 |
| Company policy (DOCX) | 0 | 1 | 1 |
| Revised versions (PDF/XLSX) | 0 | 2 | 2 |
| Total | 10 | 10 | 20 |

Public sources: [SEC EDGAR](https://www.sec.gov/edgar/search/), [CUAD](https://github.com/The-Atticus-Project/cuad), and suitable public spreadsheets after privacy/license review. [DocLayNet](https://github.com/DS4SD/DocLayNet) is a separate extraction benchmark, not counted in the 20. Verify terms and attribution per file before redistribution or external API use; if spreadsheet rights cannot be established, revise the mix explicitly rather than using questionable data. The existing Meridian Horizon Q3 PDF is the first synthetic fixture; its actual bytes must be supplied to the repo and validated before registration. Keep raw files out of Git unless small and explicitly redistributable. Use manifests, acquisition scripts and reproducible generators.

Synthetic files should derive from one versioned source-of-truth business dataset (project IDs, vendors, approved budgets, payments, reporting periods and change history). Scans should be rasterized versions with known ground truth, varied quality and explicit provenance. Preserve public and fictional corpora separately. Manifest fields: asset ID, logical ID, version, corpus, format, source URI or generator version/seed, license, checksum, size, status, project, period, approval, access group, expected locators. Record unknown metadata as unknown, not guessed.

Scale progressively: 20 documents / 30 questions; 50 / 75; 250 / 200; 1,000+ stress fixtures only after measuring actual storage and capacity. Full target 100 public and 150 synthetic files plus 100 separate layout benchmark pages. Initial 200-question target mix: direct 40, legal 30, table 30, multi-document 25, numerical 20, version 15, scanned 15, unanswerable 15, authorization 10. Label expected answer and source anchors, accepted variants, answerability, role, corpus, question type and required calculations. Use source spans rather than chunk IDs as ground truth so chunking experiments remain comparable. Split development/test by project or document family where feasible; freeze held-out tests; separately track regressions.

## 6. Evaluation and production operations

Measure extraction CER/WER, table cell/header/row structure and coverage; retrieval Recall@K, Precision@K, Hit Rate, MRR, NDCG; final context evidence coverage and redundancy; generation correctness, faithfulness, completeness, abstention and citation support. Test ANN recall versus exact neighbors separately from business retrieval recall. Record latency percentiles, throughput, token usage, cost assumptions, failure counts and authorization negatives. Use deterministic comparisons for numbers/dates/IDs and human-reviewed rubrics; calibrate LLM judges, do not equate judge scores with truth. Never fabricate benchmark results. Compare dense baseline, hybrid, reranker, chunking and context strategies using versioned configs; report tradeoffs and failures by format/domain. Record raw outputs securely, avoid sensitive logs, and use release gates and regression tests.

Operational design: timeouts, bounded retries, fail-closed permissions, circuit breaker/approved retrieval-only fallback, queue backlog and stuck-job recovery, index reconciliation, backups and restore exercises. Correlate ingestion jobs and query traces without logging full confidential contents. Keep deployment and availability claims proportional to demonstrated tests. A free-tier single-node development environment is not highly available. Future deployment requires isolated environments, secrets, TLS, health probes, security review, load tests and rollback compatibility for schema/model/index changes.

## 7. Repository and engineering workflow

Suggested structure (create only needed files):

```text
veridex/
  src/veridex/       # config, domain, ingestion, extraction, indexing, retrieval, generation, evaluation
  tests/             # unit, integration, security, evaluation as needed
  docs/              # ADRs, architecture, runbooks, specifications
  datasets/          # manifests, fixtures, benchmarks; raw files ignored by default
  scripts/
  apps/web/          # later
  migrations/        # later
  .github/workflows/
  pyproject.toml
  uv.lock
  .env.example
  .gitignore
  README.md
```

Use Python 3.11, uv, src layout, Ruff, mypy and pytest; keep early dependencies minimal. Typed public interfaces, Pydantic at data boundaries, structured errors, environment configuration, no import-time network or model downloads. Test behavior and failures; do not chase meaningless coverage. Use feature branches, small conventional commits, PR reviews and ADRs. Never overwrite existing user work or push/merge without authorization. Learn → design → implement manually → test → evaluate → document. AI coding assistance should explain tradeoffs and leave the learner able to reproduce the core logic.

## 8. Milestones and quality gates

| Milestone | Deliverable / learning focus | Exit evidence |
|---|---|---|
| M0 | Engineering foundation: Git, Python, uv, typing, tests | Reproducible install and passing lint/type/test checks |
| M1 | Dataset engineering | Validated manifest, fixture provenance, initial benchmark design |
| M2 | Ingestion | Secure storage and registry, idempotent upload tests |
| M3 | Async processing | Durable queue, retries, lease recovery and failure tests |
| M4 | Extraction | Format fixtures, source locators and extraction quality checks |
| M5 | Normalization/versioning | Validated schema and version publication tests |
| M6 | Chunking | Token bounds, tables, source mapping and comparison baseline |
| M7 | Embeddings | Provider interface, batch/retry, vector compatibility |
| M8 | Indexing | Qdrant integration, idempotency, filters and consistency |
| M9 | Hybrid retrieval | Dense/BM25 baselines, RRF and retrieval metrics |
| M10 | Reranking/context | Measured comparison, deduplication, evidence coverage |
| M11 | Generation/citations | Structured answers, abstention, valid sources and numeric tests |
| M12 | Evaluation | Repeatable benchmark, raw outputs, regression suite |
| M13 | Enterprise UI | Role-based query/upload/status/source flows |
| M14 | Production readiness | Container build, CI, deployment design, load/security/restore tests |
| M15 | Advanced RAG | Optional corrective, adaptive, graph and agentic experiments after baseline |

Deliver a vertical slice early (one PDF to cited answer) using interfaces and fixtures, then extend formats and reliability; milestone order is a learning plan, not a reason to delay integration until the end. Do not introduce agents, graph databases or multimodal RAG before evidence justifies them. For each ticket: problem, acceptance criteria, concept lesson, design, implementation, tests, measured results, limitations and next step.

## 9. Definition of done and current state

Final deliverable is a working, documented, tested, deployable enterprise-style application with reproducible benchmarks, actual security controls and recovery procedures. Public hosting and high availability are separate decisions. The project is currently at specification stage; no code, accounts, benchmark results or cloud resources are assumed to exist. Only one synthetic report has previously been created in the chat; remaining corpus work is pending. The architecture, quantities and quality objectives are proposed decisions and may be revised through documented experiments or user approval. Do not reuse third-party framework source without verified licensing. Use external repositories for learning, not unsupported claims.
