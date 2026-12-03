# M3 processing worker

FastAPI is the producer. It returns after register-and-enqueue commits.
An independently running Python process is the consumer. PostgreSQL keeps
a blocked or pending job visible across both process restarts. Work done
by request threads or coroutines would only last as long as their process
unless its state is persisted.

## Local setup

1. Use a disposable UTF-8 PostgreSQL database. Apply the migrations in
   filename order as an administrative role.
2. Assign a dedicated login membership in `veridex_worker`. Keep the login
   unprivileged and separate from the API and migration logins. Set
   `VERIDEX_WORKER_DATABASE_URL` in a private environment. The CLI uses one
   pool slot. Keep the existing `VERIDEX_DATABASE_URL` for the API only.
3. Create a controlled test asset in a local corpus using the existing
   ingestion path. Record a trusted, development-only approval under
   `veridex.development_clearances`, using its exact asset ID and recorded
   SHA-256, stage `verify_registration`, scope `local_metadata`, and an
   approval reference. The API and worker roles cannot write this table.
   Use this clearance only for local metadata verification.
4. Run the worker and query `GET /v1/jobs/{id}` as the authorized actor.

```sh
uv sync --locked --group dataset
uv run --locked python -m veridex.processing \
  --lease-seconds 30 --deadline-seconds 5 --poll-seconds 0.25
```

The reference handler verifies the asset/version/document chain, stored
hash metadata, positive byte size, and eligibility. It does not read
original bytes or send them to a provider. Quarantine stays in force.

## Recovery and observability

- `blocked` means a new job has no valid development grant. A worker's
  bounded maintenance pass moves a cleared job to `queued` and rejects
  mismatched, revoked, or out-of-scope approvals.
- A claim increments attempts, assigns a worker UUID and token, and stores
  a lease end using database time. Row locks are held only within the claim
  transaction. Concurrent workers skip locked rows.
- A temporary failure schedules `queued` with capped exponential delay and
  jitter. Permanent failures and exhaustion become `dead_letter`. Expired
  leases are recovered on polling, and an expired final attempt becomes
  terminal. Keep terminal jobs as evidence. There is no automatic requeue
  for dead letters.
- SIGTERM or SIGINT stops new claims and lets the bounded verification
  finish. A hard kill relies on lease expiry. A replay with a current
  terminal token returns the durable result. A stale token cannot update
  it. If a process dies after execution but before completion, another
  worker can execute the handler again.
- Worker JSON logs include lifecycle, job duration, outcome, attempts,
  retries, and periodic due depth, oldest due age, expired leases, and
  dead letters. Queue age is measured from the earliest eligible execution
  time. Logs omit content, credentials, tokens, and provider diagnostics.

Eligibility is checked at claim, dispatch, and completion. Revocation
before a later check blocks that transition; it cannot cancel operations
that already began. The M3 handler performs only a bounded database
metadata check, and the final transaction checks eligibility again.
Production processing still requires a safety scanner, isolated readers,
and a separately designed cancellation and side-effect strategy.

## Managed development verification

Obtain authorization before applying
[`002_processing_jobs.sql`](../migrations/002_processing_jobs.sql) to
`veridex-dev`. It adds two private tables, claim indexes, RLS policies,
and five guarded worker operations. It creates two non-login roles.
The dedicated worker login gets membership in `veridex_worker`
and a one-connection pool. `veridex_job_ops` owns the guarded functions
and is granted only the database rights those functions need. Verify that
the API role can read jobs under document RLS, the worker cannot write
clearance or grants, and neither browser role can execute worker functions.

The verified test used one separate local-mode corpus in the existing
managed PostgreSQL database, one controlled synthetic fixture kept in
local storage, one uploader grant as needed, and one explicit
metadata-only clearance. Run the local API and worker against the
authorized database with hostname-verified TLS. Allow up to four API
connections at its default limit, one worker connection, and one short-lived
administrative connection for migration and verification. Test upload
registration and replay, blocked-to-succeeded verification, a denied
status request, and restricted SQL privileges. The fixture bytes stayed on
the machine. The dedicated worker DSN is saved locally as
`VERIDEX_WORKER_DATABASE_URL` in a Git-ignored environment file. No PGMQ activation, bucket change, external file processing,
new project, or managed Horizon changes are needed. The existing managed
assets are ineligible for this handler.

See the [M3 evidence report](milestones/M3.md) for the verified job lifecycle,
security checks, and resource use.
