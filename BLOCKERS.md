# Mandatory blockers

## M07 · Resolved on the controller host · 2026-12-19

The [sandbox gate](docs/milestones/evidence/M07-sandbox.txt) exited 2.
PostgreSQL 14.18 could not allocate shared memory during `initdb`
because the sandbox denied `shmget`. The [diagnostic suite](docs/milestones/evidence/M07-diagnostic.txt)
skipped 25 PostgreSQL cases and could not establish a pass.

Controller run [M07-05](docs/milestones/evidence/M07-gate.txt) cleared
the mandatory offline gate with the same Makefile commands on the host.
All 100 tests passed with zero skips. All three fixtures replayed exactly
at both dimensions in a separate disposable database. See the
[M07 report](docs/milestones/M7.md) for measurements and limitations.
Live provider evaluation remains outside the approved scope.

Controller M07-06 confirmed 100 passes in 6.34 s and six exact fake-provider
replays. Original gate.log SHA-256
`51d1c7ac1e0d012eebb49fa0550721593262c447399f1207ab34ae39768face1`.

## M08 · Initial sandbox blocker resolved on host · 2026-12-19

[Controller M08-01](docs/milestones/evidence/M08-01-host.txt) cleared the
[initial sandbox failure](docs/milestones/evidence/M08-sandbox.txt).
All 105 tests passed without skips, all six offline comparisons repeated
exactly and the five focused Qdrant tests passed again.

## M08 · Reconciliation rollback resolved on host · 2026-12-19

[Controller M08-02](docs/milestones/evidence/M08-02-host.txt) cleared the
[reconciliation rerun](docs/milestones/evidence/M08-recheck.txt). All 105 tests
passed without skips, followed by six exact offline repeats and five focused tests.

The following M08–M10 entries describe historical sandbox failures.
[Controller M11-02](docs/milestones/evidence/M11-02-host.txt) subsequently
completed these inherited gates with zero skips.

## M08 · Grant revocation regression resolved by M11-02 · 2026-12-19

M08-02 predates the batch eligibility checks and migration 007 grant lock.
[The revised gate](docs/milestones/evidence/M08-fence-sandbox.txt) exited 2
at initdb because the sandbox denied shmget. Host approval failed before
execution. M11-02 subsequently ran the inherited M08 checks with
zero skips, including the two-connection publication assertions, offline
evaluation and focused Qdrant suite. The diagnostic run skipped 25 tests.

## M09 · PostgreSQL cumulative gate resolved by M11-02 · 2026-12-19

[Sandbox log](docs/milestones/evidence/M09-sandbox.txt) records make exit 2.
PostgreSQL initdb failed at shmget (operation denied) before migrations.
The host approval request failed before execution. M11-02 subsequently ran
`make gate-M09` with all database tests and zero skips, including M08 grant
locking and M09 post-ranking revocation, followed by the inherited embedding
evaluation, Qdrant checks and M09 evaluation. Separate diagnostics skipped
25 tests. See [M09](docs/milestones/M9.md).

## M10 · PostgreSQL cumulative gate resolved by M11-02 · 2026-12-19

[make gate-M10](docs/milestones/evidence/M10-sandbox.txt) exited 2.
The sandbox denied shmget during initdb before any migration or database
test ran. Host approval failed before execution. Separate diagnostics
skipped 25 tests. M11-02 subsequently ran the full
`make gate-M10` with zero skips, including migration 008, real revocation
checks and all inherited evaluations. See [M10](docs/milestones/M10.md).

## M11 · Initial sandbox blocker resolved by M11-01

The [first sandbox run](docs/milestones/evidence/M11-sandbox.txt) stopped
at initdb. [Controller M11-01](docs/milestones/evidence/M11-01-host.txt)
subsequently passed the full cumulative gate with 137 tests and zero skips,
including the inherited M08–M10 checks described above and M11 revocation.

## M11 · Section binding resolved by M11-02

[Controller M11-02](docs/milestones/evidence/M11-02-host.txt) supersedes
the [section binding recheck](docs/milestones/evidence/M11-recheck.txt).
All 150 tests passed with zero skips and both local PDFs passed.

## M11 · Financial footer and competing contract resolved by M11-03

[Controller M11-03](docs/milestones/evidence/M11-03-host.txt) supersedes
the [footer recheck](docs/milestones/evidence/M11-tail-sandbox.txt).
The cumulative gate passed 156 tests without skips, including inherited
PostgreSQL checks. All six offline comparisons and both PDF checks passed.

## M11 · M11-04 through M11-08 resolved by M11-09

[Controller M11-09](docs/milestones/evidence/M11-09-host.txt) completed
the cumulative gate with 163 passes and zero skips. It supersedes the
previous initdb failures for that revision. See the [history](docs/milestones/M11.md).

## M11 · Companion evidence resolved by M11-10

[Controller M11-10](docs/milestones/evidence/M11-10-host.txt) supersedes
the [sandbox failure](docs/milestones/evidence/M11-09-recheck.txt).
All 176 tests passed without skips, including database revocation.
All six offline comparisons replayed exactly and both PDF checks passed.

## M11 · Numeric conflict validation · Resolved by M13-01

[Revised gate](docs/milestones/evidence/M11-10-recheck.txt) exited 2.
The sandbox denied PostgreSQL initdb's 56-byte shmget request.
Automatic approval failed before the host retry could start. Separate
diagnostics skipped 25 tests. M11-10 predates the validator changes and
12 additional cases. M13-01 subsequently passed the inherited `make gate-M11`,
including zero skips, PostgreSQL revocation, offline embedding replay,
inherited evaluations and both local PDF checks.

## M12 · Cumulative regression · Resolved by M13-01

[Sandbox make gate-M12](docs/milestones/evidence/M12-sandbox.txt)
exited 2 in regression-M07. PostgreSQL initdb failed at shmget
(size 56, operation not permitted). Automatic approval review rejected
the host retry before execution. The standalone suite skipped 25 cases.
M13-01 subsequently passed the inherited make gate-M12 with
zero skips, all inherited evaluations and M12 replay. See [M12](docs/milestones/M12.md).

## M13 · Initial sandbox failure resolved by M13-01

[Controller M13-01](docs/milestones/evidence/M13-01-host.txt) supersedes
the [initial sandbox failure](docs/milestones/evidence/M13-sandbox.txt).
The host passed 196 tests without skips, the inherited evaluations, one
Chromium journey and its enclosing PostgreSQL pipeline. This also supplies
the missing cumulative execution evidence for the M11 and M12 entries above.

## M13 · Preview isolation recheck resolved by M14-01

[Controller M14-01](docs/milestones/evidence/M14-01-host.txt) completed the
inherited gate including the preview regression and Chromium. It supersedes
the [sandbox failure](docs/milestones/evidence/M13-preview-recheck.txt).

## M14 · Cumulative verification resolved by M14-06

[Controller M14-05](docs/milestones/evidence/M14-05-host.txt) passed the
inherited gates, security checks, load and registry restore. Like M14-01
through M14-04 it exited 2 at container-M14 with a missing Docker socket.
[Local follow-up](docs/milestones/evidence/M14-sandbox.txt) resolved the
container blocker and verified the migration permission fix and outage drill.
The sandbox cumulative run stopped at PostgreSQL initdb (shmget denied,
56 bytes). Automatic approval rejected the host retry before execution
(“approval request failed”).

[Controller M14-06](docs/milestones/evidence/M14-06-host.txt) completed
`make gate-M14` on the corrected build. The suite passed 198 tests with
zero skips. Security, load, restore and Compose outage checks then passed.
This resolves the local gate blocker. Hosted Quality CI and required
reviews remain pending before merge. See [M14](docs/milestones/M14.md)
for the limits of the local recovery drill.

## M15 · Resolved by M15-02 · 2026-12-20

[Controller M15-01](docs/milestones/evidence/M15-01-host.txt) failed in
regression-M07. PostgreSQL initdb reported “No space left on device”
for a 56-byte shmget request. The host log points to exhausted System V
shared-memory IDs or capacity. It does not establish which limit was hit.

The [sandbox](docs/milestones/evidence/M15-sandbox.txt) instead denied
shmget with “Operation not permitted”. The recheck also exited 2 and
automatic approval rejected the host retry before execution (“approval
request failed”).

[Controller M15-02](docs/milestones/evidence/M15-02-host.txt) completed
`make gate-M15` on the host. PostgreSQL passed 215 tests with zero skips.
All subsequent gates passed through the 17 focused M15 tests and 112-row
replay excluding timing. This closes the local blocker without changing
any gate. The cause of the earlier host exhaustion remains unconfirmed.

## M16 · Resolved on the MacBook host · 2026-12-20

Sandbox IPC restrictions prevented PostgreSQL initialization. The owner ran
`make gate-M16` directly on the host with the full release. The
[host report](docs/milestones/M16.md) records 218 tests with zero skips,
both workspace browser runs, the demo, Compose and the final M15 replay.
This clears the cumulative verification blocker. The sandbox restriction
remains. GitHub Quality checks the PR separately without the full raw corpus.
