# When high recall still leaves users without an answer

A finance analyst needs the Q3 balance even after an October budget revision. The engineering problem is preserving the period, version, access rights and numerical inputs through every transformation.

Veridex keeps immutable originals and source spans, separates publication from extraction, and checks grants again when a citation opens. This costs additional reads. It also gives the analyst a way to inspect a calculation and lets a revoked grant take effect on the next request.

In [M12](milestones/M12.md), BM25 reached 95.24% Recall@10 on 14 answerable Meridian questions. Final context covered 42.86% of gold evidence. Only two questions produced exact answers. Both cited supported operands. This is too small a sample to claim general answer reliability.

[M15](milestones/M15.md) compared four policies on 14 questions including eight with gold evidence. At 512 tokens corrective retrieval used 25 searches against 14 for hybrid. Coverage fell from 56.25% to 25%. Adaptive routing achieved the same lower coverage with 14 searches. The team kept advanced routing offline.

An interview demonstration should distinguish deterministic arithmetic from language generation, and local fake embeddings from measured LSA retrieval. The [M14 load rehearsal](milestones/M14.md) used 40 warm requests at concurrency four. It gives no evidence about sustained commercial throughput, high availability or hosted model latency.
