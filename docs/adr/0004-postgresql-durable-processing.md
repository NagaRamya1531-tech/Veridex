# ADR 0004 · PostgreSQL durable processing

Accepted for local M3. Managed rollout requires separate authorization.

Use `veridex.processing_jobs` as both the durable queue and the status
registry. Update the upload receipt with the new job ID in the same
transaction as the version, asset, and job. This extends the M2 receipt
without requiring changes to existing receipts or clearing quarantine.
Jobs start blocked. A controlled development approval can release an
eligible local metadata job.

Use a short `FOR UPDATE SKIP LOCKED` claim transaction, a database-clock
lease, and a fresh claim token per attempt. End the claim transaction
before dispatch. A crashed worker leaves a recoverable row. An expired
claim cannot complete the old attempt, and an acknowledged terminal
outcome can be replayed with the original claim token. Execution is
at least once. A later handler with visible side effects must also protect
those effects with idempotent writes. Terminal jobs remain inspectable.

PGMQ can persist PostgreSQL messages and handle visibility timeouts.
Veridex would still need a durable authorization-aware job record and
state reconciliation. The existing hosted project lists the extension as
available but uninstalled. An outbox with a relay and a separate queue
would support downstream systems, with another retry and duplicate
delivery boundary. Keep the single database table until measured scale
or integration needs justify those alternatives.

The worker receives only execute privileges on narrowly scoped database
functions. These run as a dedicated non-login owner without RLS bypass
and use a fixed search path with schema-qualified relations. The worker
cannot modify grants, record clearances, read object contents, or write
arbitrary job state. The API receives column-level insert and read access
with its existing document visibility policy. Treat worker logins as
trusted service identities because they can claim service-wide eligible
jobs. The normal role cannot approve additional work.
