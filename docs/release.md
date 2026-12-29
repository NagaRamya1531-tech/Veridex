# Local release rehearsal

Use a trusted development host with Python 3.11, uv 0.12.19, matching
PostgreSQL server and client tools on PATH, Tesseract English, Node 22,
Chromium for the locked Playwright version, Docker Compose v2+ with
BuildKit, curl and free loopback port 8000. While the temporary upstream
Pillow source pin is in use, install a C compiler, pkg-config, JPEG and
zlib development headers, and the TIFF, FreeType, LCMS and WebP libraries
required by the image tooling (see the Quality workflow for Ubuntu).
On macOS use the corresponding Homebrew packages and Command Line Tools.
The lock selects a pinned upstream security fix, not a released wheel. Prepare the verified release
files under datasets/raw/v0.1.0 and the checksum-verified tokenizer as in
the Quality workflow. Install Chromium with
`apps/web/node_modules/.bin/playwright install chromium` after
`npm --prefix apps/web ci`. Run `make gate-M14` from the repository root.
Audit services receive dependency metadata only. The secret check runs
offline against tracked and nonignored working files. Investigate any
changed finding locally with detect-secrets scan --no-verify. Review each
path, type and fingerprint before updating the aggregate. Never paste
candidate values into CI. The scan does not inspect history or ignored files.

## Start and verify

1. The gate builds the locked UI before packaging. For manual use run
   `npm --prefix apps/web run build`, then
   `docker compose -p veridexlocal up --build --wait`. Keep that project
   separate from the gate's random, disposable project. Stop the manual
   project with `docker compose -p veridexlocal down` to retain volumes.
2. Verify the UI and /healthz return 200, /readyz returns 200 and
   /v1/workspace returns 401 at http://127.0.0.1:8000. Disabled identity
   deliberately rejects every login. Readiness checks the app role, schema
   through retry_job, local directory and configured collection listing.
   It cannot certify actual evidence, identity provider health or worker progress.
3. The smoke script stops the disposable database, requires 200 live and
   503 ready, restarts it and requires recovery. Its exit trap removes
   only that project's volumes. Trace events contain generated ID, bounded
   method, status and elapsed milliseconds to response headers. Keep access
   logging off. Restrict operator log access and investigate 503s by trace ID.
   For backlog or expired leases follow [worker recovery](workers.md).

## Change and recovery

1. Drain uploads and workers, stop publication, record image IDs, migration
   head, tokenizer checksum, embedding profile and active publication IDs.
   Take a custom-format pg_dump and protected roles backup, snapshot originals
   and immutable artifacts with checksums and retain the stopped index volume.
   Keep backups encrypted outside Git. Verify restores before accepting writes.
2. On empty volumes the database image applies 001–009 in order with
   ON_ERROR_STOP. A failed initialization can leave a partial volume.
   Quarantine it. Never rerun initial SQL over existing roles. Test future
   forward-only migrations on an isolated restored clone first. Deploy
   compatible readers before switching publication. Reject incompatible
   dimensions, tokenizer or model revisions and rebuild in a separate index.
3. On failure freeze writes. Restore matching roles in an isolated cluster,
   create a fresh database from template0 and use
   `pg_restore --single-transaction --exit-on-error -d restored registry.dump`.
   Restore matching artifact bytes, verify hashes, rebuild missing collections
   from authorized embeddings and reconcile counts and publication checksums.
   Reapply subsequent revocations before opening access. Compare authorized
   sources and outsider denials. Switch back to the matching previous image,
   registry and volumes only after probes and checks pass. Preserve failed
   state for review. Account for any post-snapshot writes before resuming.
4. The automated drill restores the registry within one disposable cluster,
   reusing roles and the local index. M8 separately exercises collection loss
   and rebuild. Cross-host and originals recovery remain unverified.

## Release decision

Require the full gate and reviewed CI evidence. Hosted Quality runs synthetic
checks without the untracked corpus. Keep the full corpus gate on the
controlled host. Pin reviewed image digests before promotion. Current base
image tags can move. At the M14 rehearsal no worker daemon, managed login, TLS ingress, remote
inference or production service was deployed. M21 subsequently qualified an
authenticated synthetic-only staging deployment with managed TLS, a durable
worker, persistent index and actual rollback. See [M21](milestones/M21.md).
M22 verified the established-session sequential 5-second target (3.55 s p95),
exact evidence parity, denied access, phase telemetry, and persistent restart.
Fresh proxy connections and concurrent p95 remain above 5 seconds. See
[M22](milestones/M22.md). M23 verified the scoped public synthetic release; see the [live release checks and kill switch](milestones/M23.md). M25 verified bounded source-derived answers (10/10 hosted cases), inherited parity and access checks, and desktop/mobile evidence flows; see [M25](milestones/M25.md). M26 verified separately enabled, consent-bound Groq Free source selection, retained snapshot/ACLs, and persistent quota on restart; see [M26](milestones/M26.md). M27 verified real Supabase sign-in, reviewed synthetic email/attachment publication, private structured answers, independent reader grants and retained public quota/publication after restart; see [M27](milestones/M27.md). M28 verified frozen evaluation provenance, session-only live traces, actual operator correlation, full hosted regression and persistent quota; see [M28](milestones/M28.md). Before any separately approved
deployment isolate environments, rotate managed secrets, review TLS and
egress, test worker capacity and recovery objectives and repeat load with
representative traffic. No availability guarantee follows from this rehearsal.


## Final synthetic portfolio release (M29)

The [M29 release report](milestones/M29.md) records the verified application
commit, exact owner/CI evidence, rollback deployment, restored live version,
real smoke and trace verification, cost observations and production limits.
The live service is pinned to the tested runtime; documentation commits do
not automatically redeploy. Any runtime or configuration change requires
fresh candidate gates and a separately scoped deployment. Do not treat trial
billing, readiness or frozen small-sample metrics as a service guarantee.
Use the [reviewer walkthrough](DEMO_GUIDE.md#hiring-manager-walkthrough--final-live-release)
to reproduce the public experience without private credentials.


## M30 evidence-reader release

See [M30](milestones/M30.md) for the exact pinned runtime, owner/CI and hosted
acceptance, previously rehearsed rollback, quota recovery and real citation
round-trip. Use `make gate-M30` for cumulative owner qualification. The
public service continues to be a bounded synthetic showcase, not a commercial
availability promise. The non-inference hosted checks and one real model
request were repeated on the exact reviewed code after quota recovery.

## M36 release procedure

1. Check the cumulative owner prerequisites above, plus the original
   [M19 evidence](milestones/M20.md) and the independently completed
   [M31 review](milestones/M31.md). Run `make gate-M36` on a clean commit.
   Check Quality on that SHA and verify the independent review.
2. Confirm the existing Railway trial, health path and persistent mount.
   Record the last healthy deployment and source revision. Pin only the
   reviewed GitHub SHA. Do not alter grants, volumes, limits or credentials.
3. Check readiness, [M30 hosted cases](milestones/M30.md), desktop and
   mobile navigation, citation excerpts and trace correlation. Test the
   private workspace with the existing synthetic owner, reader and outsider.
   Keep tokens outside logs. Budget only a single consented free model probe.
4. For rollback, redeploy the prior healthy build, verify readiness and
   evidence, then restore the qualified build and confirm the source pin.
   Retain the prior good revision if a mandatory live check fails.
5. Record results on the PR, verify the merged tree and main Quality.
   The pin prevents unrelated pushes from deploying automatically.

### M58 post-deployment and recovery check

Retain the successful Railway deployment ID and commit before promotion.
After the new image is healthy, dispatch the read-only check from main
with `gh workflow run verify-release.yml --ref main -f revision="$APPROVED_SHA"`.
Watch the resulting run to completion. The local equivalent is
`uv run --locked python -m veridex.release58 "$APPROVED_SHA"`. Neither
command deploys code. Follow with authenticated role and consent probes.

If readback fails, hold the rollout. Check the serving pin, migration
compatibility and logs. When rollback is authorized, restore the prior
compatible pin, preserve persistent storage and run the same check with
the prior SHA. For pre-M58 images verify the pin through Railway and use
the existing health, source and authorization probes. Escalate incompatible
state for reviewed recovery. Never reverse migrations automatically.
