# ADR 0007 · Structure-aware chunk sets

Accepted for local M6. Treat chunk sets as immutable derivatives of one
exact current M5 publication and one hashed configuration. Source positions
and primary, context, and overlap roles let a validator reconstruct the
original canonical representation independently of the splitting strategy.

Use tiktoken 0.12.0 and a digest-pinned local cl100k_base vocabulary. Count
the final string, including context, against a hard 768-token maximum.
Select a 512-token target and zero prose overlap from the development sweep.
A soft minimum of 64 tokens flags short chunks for review and can yield to
structural boundaries. Use source-backed table context across all strategies.
Never synthesize a missing upstream header.

Use a private PostgreSQL artifact and complete the job in its commit
transaction. Reuse M5's per-document publication lock to fence a source
replacement. Consecutive configurations may have independent jobs, while
each publication and configuration has a unique request and artifact.
A downstream reader must verify current publication and authorization
again. Storage limits and observed performance are in the milestone report.
