# When high recall still leaves users without an answer

A finance analyst needs the Q3 balance even after an October budget revision. The engineering problem is preserving the period, version, access rights and numerical inputs through every transformation.

Veridex keeps immutable originals and source spans, separates publication from extraction, and checks grants again when a citation opens. This costs additional reads. It also gives the analyst a way to inspect a calculation and lets a revoked grant take effect on the next request.

In [M12](milestones/M12.md), BM25 reached 95.24% Recall@10 on 14 answerable Meridian questions. Final context covered 42.86% of gold evidence. Only two questions produced exact answers. Both cited supported operands. This is too small a sample to claim general answer reliability.

[M15](milestones/M15.md) compared four policies on 14 questions including eight with gold evidence. At 512 tokens corrective retrieval used 25 searches against 14 for hybrid. Coverage fell from 56.25% to 25%. Adaptive routing achieved the same lower coverage with 14 searches. The team kept advanced routing offline.

An interview demonstration should distinguish deterministic arithmetic from language generation, and local fake embeddings from measured LSA retrieval. The [M14 load rehearsal](milestones/M14.md) used 40 warm requests at concurrency four. It gives no evidence about sustained commercial throughput, high availability or hosted model latency.


## Taking the prototype to a live portfolio release

[Try the public showcase](https://workspace-showcase.up.railway.app/showcase):
inspect the revision-specific workbook, email attachment, or current contract.
[M18](milestones/M18.md) implemented bounded MIME and attachment ingestion;
[M19](milestones/M19.md) separately tested real OpenAI RAG across 24 frozen
synthetic cases with supported citations, conflict handling and abstention.
[M20](milestones/M20.md) closed production identity admission and revocation
boundaries; [M21](milestones/M21.md) deployed the supervised non-root worker
and persistent index with managed PostgreSQL and rehearsed rollback.
[M22](milestones/M22.md) batched authoritative reads without relaxing fresh
authorization checks, verified a 3.55-second established-session p95 and
documented the slower fresh/concurrent measurements.

[M23](milestones/M23.md) made the project accessible to recruiters without
giving them credentials or spending provider quota. The public actor has
only the reviewed document grants, and its exact source snapshot is pinned.
The real hosted smoke and browser gates exercised the evidence workflow,
not just a page load. The design deliberately favors a constrained,
read-only, synthetic retrieval app over an unrestricted hosted chatbot.
[M25](milestones/M25.md) adds the missing direct-answer experience while retaining
that boundary: eight direct answers, one detected conflict, one abstention and
independent source previews passed all ten hosted cases. A separate BM25 mode
remains available. The bounded source-derived baseline costs no inference
quota; it cannot generalize to arbitrary questions. [M26](milestones/M26.md) separately qualified opt-in Groq Free evidence selection: 12/12 frozen synthetic cases and 5/5 hosted cases, including three actual model selections. Hosted model-case HTTP latency was 5.77–6.12 seconds; evaluator mean was 486 ms, a different measurement. The source inspector, permission checks, rate reservation and persistent restart were verified. This is portfolio evidence, not an enterprise SLA.

[M27](milestones/M27.md) demonstrates the full authenticated vertical slice: real password sign-in, owner-only synthetic email upload, quarantine and six reviewed processing stages, a cited local PDF inspection date, a read-only document grant transition, public isolation and persistent restart. The initial deployed candidate failed the private answer gate and was rolled back; a corrected exact candidate passed the full owner, CI and hosted gates. Private answers intentionally remain local and bounded, and no private uploads are sent to the external provider.

[M28](milestones/M28.md) adds a distinct Quality & traces workbench: small historical evaluations remain clearly labeled while the most recent actual browser request exposes only status, elapsed time, citation count and its server correlation ID. A live budget search correlated all ten sanitized processing phases; desktop/mobile, public/private regression, provider checks and durable quota restart passed. This is a reproducible evidence trail, not an uptime or commercial accuracy claim.


## Engineering decisions and tradeoffs

| Decision | Evidence and consequence |
| --- | --- |
| Evidence before generation | M12 exposed the gap between Recall@10 and final-context coverage. M15 showed more searches could reduce coverage. Retain an inspectable conservative baseline instead of claiming an improvement that the experiments did not show. |
| Deterministic financial answers before AI | Decimal-safe computations and known source fields remove model arithmetic risk; unsupported cases abstain. Separately qualify provider selection over reviewed evidence, never treat an LLM output as authority. |
| Publication and access are separate | Quarantine originals, check processing contracts and source hashes, publish only explicitly reviewed versions; re-evaluate grants at query and preview. Stronger authority checks cost reads and latency but prevent stale or forbidden evidence release. |
| Durable, bounded operations | Worker leases, fenced jobs, idempotent registration, scoped credentials, provider quota and strict per-request limits. The free-tier demo favors isolation over throughput and availability. |
| Release evidence over success badges | Exact-runtime owner/CI, real database/browser and hosted integration checks, restart, public/private access probes, rollback/roll-forward, sanitized traces. M29 restores the previous known-good revision then the accepted release with 18/18 and 20/20 smoke checks. |

The [M29 release report](milestones/M29.md) and its machine-readable synthetic
summary are the final decision record. Explain the distinction between a
verified deployed portfolio application and a commercial production system:
no enterprise SLA, high availability, general model-accuracy claim or live
mailbox connection. This is an end-to-end engineering demonstration with
known limitations rather than a promise made from test coverage alone.
