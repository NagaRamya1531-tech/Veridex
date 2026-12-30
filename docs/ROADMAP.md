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
| M8 | Local indexing | [Inherited checks passed on controller M11-10.](milestones/M8.md) |
| M9 | Hybrid retrieval | [Inherited checks passed on controller M11-10.](milestones/M9.md) |
| M10 | Reranking and context | [Inherited checks passed on controller M11-10.](milestones/M10.md) |
| M11 | Generation and citations | [M16 passed the PostgreSQL suite and 74 focused generation tests after the numeric fixes.](milestones/M16.md) |
| M12 | Evaluation | [M16 matched 120 replay rows excluding timing and passed the cumulative gate.](milestones/M16.md) |
| M13 | Enterprise UI | [M14-01 passed the inherited gate including preview isolation and Chromium.](milestones/M13.md) |
| M14 | Production readiness · Host gate passed | [M14-06 passed cumulative regression, security, load, registry restore and Compose recovery. Cross-host recovery and production deployment unverified.](milestones/M14.md) |
| M15 | Advanced RAG | [M15-02 passed the cumulative host gate with 215 tests, zero skips and 112 matched replay rows. Both experiments reduced coverage. Retain the conventional baseline.](milestones/M15.md) |
| M16 | Interactive portfolio demo | [Host gate passed with 218 tests, zero skips, citation revocation, restart and Chromium coverage.](milestones/M16.md) |
| M17 | Evidence workspace redesign · accepted | [Implementation, host and hosted gate evidence](milestones/M17.md) |
| M18 | Email intelligence · accepted | [Exact-head hosted and owner cumulative gates passed, email/attachment parsing, local export sync and isolation](milestones/M18.md) |
| M19 | Production RAG · accepted | [Exact-head hosted and owner live gates passed on 24 frozen synthetic cases](milestones/M19.md) |
| M20 | Production identity and security · accepted | [Production principal admission, revocation and bounded abuse controls](milestones/M20.md) |
| M21 | Cloud infrastructure · accepted | [Exact-head owner and CI gates, real hosted synthetic processing, TLS, persistent restart and rollback](milestones/M21.md) |
| M22 | Observability and reliability · verified | [Batched verified retrieval, privacy-safe traces, real load and independent restore gates](milestones/M22.md) |
| M23 | Portfolio release · verified | [Scoped public workspace, guided search and release gates](milestones/M23.md) |
| M24 | Evidence workspace redesign · verified | [Live redesign, responsive inspector, owner/CI and hosted verification](milestones/M24.md) |
| M25 | Answer-first public assistant · verified | [10/10 hosted cases, owner/CI, access regression and desktop/mobile verification](milestones/M25.md) |
| M26 | General provider RAG serving · verified | [Exact owner, CI and hosted real Groq evidence-selection, citation, privacy, quota and restart gates](milestones/M26.md) |
| M27 | Authenticated ingestion and research workflow · verified | [Owner/CI, real login, synthetic email publication, citation-backed private answers, grant isolation and persistence](milestones/M27.md) |
| M28 | Evaluation and observability · verified | [Exact owner/CI, live trace correlation, responsive UI, hosted provider, authorization and restart regression](milestones/M28.md) |
| M29 | Final portfolio release · verified runtime | [Exact owner/CI, rollback and roll-forward, live smoke, limitations and reviewer walkthrough](milestones/M29.md) |
| M30 | Evidence-first product experience · verified runtime | [Readable citations, exact source fallback and UI/release gates](milestones/M30.md) |
| M31 | Dataset and extraction engineering · verified | [Grouped original synthetic corpus, extraction benchmark and review gates](milestones/M31.md) |
| M32 | Retrieval and context comparison | [Evidence and limits](milestones/M32.md) |
| M33 | Held-out answer and citation evaluation | [Evidence and limits](milestones/M33.md) |
| M34 | Authorization and evidence release controls | [Evidence and limits](milestones/M34.md) |
| M35 | Local concurrency and recovery | [Evidence and limits](milestones/M35.md) |
| M36 | Portfolio workspace and release | [UI, evidence, rollout and limitations](milestones/M36.md) |
| M37 | Frozen question benchmark | [Development baseline and evaluation contract](milestones/M37.md) |
| M38 | Question understanding | [Scope, provider checks and limits](milestones/M38.md) |
| M39 | Optional public hybrid search | [Paired retrieval results](milestones/M39.md) |
| M40 | Hybrid context selection | [Paired coverage and tradeoffs](milestones/M40.md) |
| M41 | Groq claim composition | [Validated multi-source answers](milestones/M41.md) |
| M42 | Financial scenarios | [Evaluate an additional expense or compare spending against the approved budget](milestones/M42.md) |
| M43 | Contextual follow-ups | [Preview a scoped follow-up before sending a fresh question](milestones/M43.md) |
| M44 | Offline answer qualification | [Compare first-pass accuracy with exposed regression results](milestones/M44.md) |
| M45 | Aligned PDF tables | [Recover native shaded and scanned numeric grids](milestones/M45.md) |
| M46 | Page recovery | [Retry failed PDF operations before rebuilding dependent chunks](milestones/M46.md) |
| M47 | Approved history search | [Search explicitly selected published versions as their approving owner](milestones/M47.md) |
| M48 | Approved revision comparison | [Review added and removed lines and table cells across two approved versions](milestones/M48.md) |
| M49 | Expanded evaluation corpus | [Verify 250 documents and 100 separate layout pages](milestones/M49.md) |
| M50 | Contract reconciliation | [Compare approved ceilings with Amendment A](milestones/M50.md) |
| M51 | One research flow | [Review a question before model submission](milestones/M51.md) |
| M52 | Interactive evidence inspection | [Navigate extracted lines and cells](milestones/M52.md) |
| M53 | Document administration | [Review pending versions and bind approvals to digests](milestones/M53.md) |
| M54 | Investigation history | [Restore a saved question without replaying requests](milestones/M54.md) |
| M55 | Responsive accessibility | [Measure keyboard access, contrast and reflow](milestones/M55.md) |
| M56 | Metadata isolation | [Recheck access before returning workspace metadata](milestones/M56.md) |
| M57 | Concurrent registration benchmark | [Measure registration of 1,000 unique synthetic files](milestones/M57.md) |
| M58 | Release verification | [Check the serving revision and cited answers](milestones/M58.md) |
| M59 | Session monitoring | [Inspect latency, failures and withheld answers](milestones/M59.md) |
| M60 | Recovery rehearsal | [Recover the registry, originals, synthetic quota and index](milestones/M60.md) |
| M61 | Architecture review | [Separate hosted behavior from experiments](milestones/M61.md) |
| M62 | Portfolio evidence | [Connect the live walkthrough to measured results](milestones/M62.md) |
| M63 | Evidence flow and case study | [Trace a question through publication and release](milestones/M63.md) |
| M64 | Recorded Groq walkthrough | [Demonstrate consent and source verification](milestones/M64.md) |
| M65 | Technical interview guide | [Connect design decisions to reproducible demonstrations](milestones/M65.md) |
| M66 | Specification audit and release | [Map functional coverage and outstanding qualification limits](milestones/M66.md) |
| M67 | Public answer baseline | [Scope and evidence](milestones/M67.md) |
| M68 | Structured public intent | [Scope and evidence](milestones/M68.md) |


Exercise one PDF-to-cited-answer vertical slice as soon as the relevant
contracts can support it. Use measured results and documented tradeoffs to
decide which capabilities to expand.
