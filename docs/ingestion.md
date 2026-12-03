# Document ingestion

M2 implements bounded upload, registry, and quarantine. Managed integration
was verified on the dedicated development project with one approved Horizon PDF.

## API

Run `uv run --locked uvicorn veridex.api.app:create_app --factory` after
configuration. Use a bearer access token from the configured Supabase project.
Local mode can use the same Auth provider only when authorized to access it.
Offline tests inject a verifier. `auth_mode=disabled` rejects every request
that requires identity.

Upload multipart fields `file`, `corpus_id`, and `metadata` to
`POST /v1/documents`. Supply an `Idempotency-Key` and set `metadata` to a JSON
object with `title` and optional `project`, `period`, and `source_reference`.
The source reference is an uploader assertion, separate from a verified
rights approval. Use `POST /v1/documents/{id}/versions` for a revision and
`GET /v1/documents/{id}` for authorized metadata. A successful response is
`202` with version, document, and asset IDs and `quarantined` status. Correlate
errors with `X-Trace-ID`. No file link is issued.

The defaults are 25 MiB locally, 5 MiB in managed mode, 128 KiB of multipart
overhead, and two simultaneous uploads per API process. The largest M1 asset
is 13,450,308 bytes and the largest Meridian fixture is 289,582 bytes.
Both actual received bytes and file bytes are counted. The API stages uploads
temporarily on disk and runs file inspection in a separate, timed process
with a cleared environment. The Linux inspection process has a 256 MiB
address-space limit. This is a resource bound, not a sandbox or malware scan.

## Local PostgreSQL

Use an empty, disposable UTF-8 cluster. Bind it to a private Unix socket
or use an isolated CI service. With an administrative connection, apply
`migrations/001_ingestion.sql`. Create a non-owner login with `NOINHERIT`,
`NOSUPERUSER`, and `NOBYPASSRLS`, then grant it the `veridex_app` role.
The application uses a direct or session-pool connection. Use a trusted
administrative connection to create corpora and grants. Keep the local object
directory private to the operating account.

To run database tests, set `VERIDEX_TEST_ADMIN_DSN` and
`VERIDEX_TEST_APP_DSN` to connections on the disposable database only, then run
`uv run --locked --group dataset pytest`. The integration tests seed
isolated per-test corpora. Without both test connections, they skip.
GitHub Actions provisions its own disposable PostgreSQL service for CI.

An operator can retry a pending upload using the same file, metadata, actor
and idempotency key. To retire a confirmed stale **local** reservation, run
`uv run --locked python -m veridex.ingestion.reconcile --actor UUID --scope create:CORPUS_UUID --key KEY`.
A revision uses `revision:DOCUMENT_UUID` for its scope. The default minimum
age is 900 seconds. Retirement preserves a tombstone and can be rerun after
a failed deletion. Committed keys are ineligible. Keep tombstones until
an explicit retention and reconciliation policy is in place.

## Managed setup and verification

Apply this setup only to an explicitly authorized development project:

1. Use an existing project or approve creation of a separate development
   project. Confirm its region, plan, quotas, and budget before use.
2. Apply the registry migration through an administrative connection. Keep
   the `veridex` schema outside the Data API. Create one dedicated API login
   and grant it `veridex_app`. Verify role attributes, migration ownership,
   RLS, and the required direct or session connection from the Mac.
3. Create **one private bucket** named `veridex-quarantine`. Set the bucket
   size cap to the agreed managed limit and allow only supported MIME
   types. Give browser roles no object access. Keep application writes
   create-only and verify the bucket remains private.
4. Create or designate two non-anonymous test users, one uploader and one
   denied user. Disable public sign-ups for the test project if appropriate.
   Seed a managed Meridian corpus and minimal memberships. Register
   destination-specific approval for each selected synthetic file by corpus,
   SHA-256, and the exact `HTTPS_PROJECT_ORIGIN/BUCKET` destination. Supply
   evidence of approval independently of the frozen M1 release.
5. Run a local API against the project. Upload one approved Meridian PDF
   initially, confirm the denied test user sees no record, replay the same
   idempotency key, and verify readback and quarantine. Expanding the demo,
   deleting external test data, or publicly deploying the API requires the
   corresponding approval.

| Environment variable | Purpose |
|---|---|
| `VERIDEX_DATABASE_URL` | Private API-login connection string |
| `VERIDEX_MODE` | `local` or `managed` |
| `VERIDEX_LOCAL_ROOT` | Private local originals directory |
| `VERIDEX_SUPABASE_URL` | HTTPS project origin |
| `VERIDEX_PUBLISHABLE_KEY` | Auth API key |
| `VERIDEX_STORAGE_SECRET` | Server-only Storage credential |
| `VERIDEX_BUCKET` | Private quarantine bucket |
| `VERIDEX_AUTH_MODE` | `supabase` by default |
| `VERIDEX_FILE_BYTES`, `VERIDEX_MULTIPART_OVERHEAD`, `VERIDEX_CONCURRENT_UPLOADS` | Intake bounds |
| `VERIDEX_NETWORK_TIMEOUT`, `VERIDEX_PROCESSING_TIMEOUT`, `VERIDEX_RECEIVE_TIMEOUT` | Timeouts in seconds |

Load credentials at launch from a local secret manager or a private,
Git-ignored environment file exposed only to the service account. Use TLS
with hostname verification for managed PostgreSQL. Keep service credentials
out of chat, browser storage, logs, and copied terminal output. The Storage
credential is privileged and must be rotated if exposed.

The initial demo stores one 30,368-byte Horizon PDF and reads it back once
for hash verification, plus small Auth and database requests. All ten
Meridian originals total under 1 MiB; uploading all would create ten asset
records and one readback per asset. Two concurrent local requests can occupy
roughly 100 MiB of temporary disk near the file cap because intake and
inspection temporarily maintain separate copies. Provisioning and billing
depend on the approved project settings. The M2 verification used the existing Free project, one private bucket,
two test users, and one approved object. See the [M2 evidence](milestones/M2.md).
