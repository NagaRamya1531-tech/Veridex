# ADR 0006 · Canonical artifacts and publication

Accepted for local M5. PostgreSQL is authoritative for the current canonical
publication. The M2 document version, the M4 extraction and the normalized
artifact retain separate identities.

Use strict Pydantic contracts and generated JSON Schema, plus separate evidence
validation. The contract preserves exact locators, source representations and
toolchain revisions. Format-aware normalization leaves ambiguous values and
source limitations visible. It does not infer business meaning from matching
text or filenames.

Use private bounded PostgreSQL text payloads checksummed over their UTF-8 bytes.
Validating and committing a canonical candidate is one operation. Approving
its checksum and expected predecessor is another. Activation serializes
competing writers by document with a transaction-scoped advisory lock, updates
the pointer and history together, and closes the job under its fencing token.
The current canonical pointer is separate from the later search index pointer.

A private object store becomes worth evaluating if payload growth dominates
database backups, restore time or query resource usage. The operational cost
would include staged object cleanup, digest verification and reconciliation
after failures between object storage and database writes.
