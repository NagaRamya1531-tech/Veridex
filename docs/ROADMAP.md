# Veridex roadmap

Milestones follow [the project specification](../VERIDEX_SPEC.md).
Each milestone requires explicit authorization before implementation.

| Milestone | Scope | Exit evidence |
|---|---|---|
| M0 | Engineering foundation (delivered) | Locked install, lint, typing, and smoke tests |
| M1 | Dataset engineering (release v0.1.0) | Validated manifest, fixture provenance, and benchmark design |
| M2 | Ingestion (local and managed development verified) | Secure storage and registry with idempotency tests |
| M3 | Async processing (local and managed development verified) | Durable jobs, retry tests, and lease recovery |
| M4 | Extraction (local development verified) | Format fixtures, source locators, and extraction quality checks |
| M5 | Normalization and versioning · local | [Canonical schema, fenced publication, and measured evidence](milestones/M5.md) |
| M6 | Structure-aware chunking · local | [Private chunk sets and measured comparison](milestones/M6.md) |
| M7 | Embeddings · offline | [Controller host passed 100 tests with zero skips and 6/6 exact mock comparisons.](milestones/M7.md) |
| M8 | Local indexing | [M08-02 passed 105 tests including reconciliation. Grant revocation changes await the cumulative host gate.](milestones/M8.md) |
| M9 | Hybrid retrieval · UNMET | [Offline baselines measured. PostgreSQL revocation and cumulative host gate pending.](milestones/M9.md) |
| M10 | Reranking and context · UNMET | [Offline comparison and budget checks complete. PostgreSQL host gate pending.](milestones/M10.md) |
| M11 | Generation and citations | Structured answers, abstention, source validation, and numeric tests |
| M12 | Evaluation | Repeatable benchmark, recorded outputs, and regression suite |
| M13 | Enterprise UI | Role-based query, upload, status, and source flows |
| M14 | Production readiness | Container build, CI, deployment design, and load, security, and restore tests |
| M15 | Advanced RAG | Optional experiments measured against the conventional baseline |

Exercise one PDF-to-cited-answer vertical slice as soon as the relevant
contracts can support it. Use measured results and documented tradeoffs to
decide which capabilities to expand.
