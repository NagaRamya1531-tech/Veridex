# ADR 0003 · Ingestion registry and quarantine

Accepted for M2 after local and managed development verification.

Use FastAPI and PostgreSQL with a private object store. PostgreSQL owns
business identity and permissions. Files live in storage under application
UUIDs. Document versions and file assets are insert-only for the API role.
Storage skips overwrite. Repeated delivery with the same idempotency key
returns the same receipt. An explicitly new key represents a new business
operation, so identical files may belong to separate documents or revisions.
Cross-document byte deduplication would add shared-object retention and
authorization coupling before there is a measured need.

A single database transaction cannot include the object store. Put the
reservation in PostgreSQL first. A session advisory lock serializes retries
and retirement for an actor, operation and key. The connection remains
checked out during object I/O with no open SQL transaction. This costs a pool
slot and requires direct or session-pooled PostgreSQL. Use a transaction
advisory lock to allocate revision order when distinct requests target
the same document. Commit registration and the result together. Recovery
retries the same key and verifies the stored bytes before finalization.
Retirement persists a tombstone before deletion and never reuses its key.
A write completing after lost connectivity can leave a retired-key object.
Rerun retirement for that known key after the transfer has stopped.

Use structural admission checks and keep every accepted asset in quarantine.
A separate safety review or scanner is needed before release. The API serves
metadata without issuing private-object links. No application credential can
mark a file clear in this milestone.

The specification includes a job ID in the upload response. M2 returns
document, version, and asset IDs, plus quarantine status and a response trace
header. M3 can add the job ID when it persists a durable processing job. Its
handoff should carry corpus, version, asset, SHA-256, a contract version, and
a trace ID. Preserve the authoritative specification and frozen M1 release.
