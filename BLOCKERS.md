# Mandatory blockers

## M07 · Resolved on the controller host · 2026-12-19

The [sandbox gate](docs/milestones/evidence/M07-sandbox.txt) exited 2.
PostgreSQL 14.18 could not allocate shared memory during `initdb`
because the sandbox denied `shmget`. This still prevents a sandbox
rerun. The [diagnostic suite](docs/milestones/evidence/M07-diagnostic.txt)
skipped 25 PostgreSQL cases and could not establish a pass.

Controller run [M07-05](docs/milestones/evidence/M07-gate.txt) cleared
the mandatory offline gate with the same Makefile commands on the host.
All 100 tests passed with zero skips. All three fixtures replayed exactly
at both dimensions in a separate disposable database. See the
[M07 report](docs/milestones/M7.md) for measurements and limitations.
Live provider evaluation remains outside the approved scope.

## M08 · Initial sandbox blocker resolved on host · 2026-12-19

[Controller M08-01](docs/milestones/evidence/M08-01-host.txt) cleared the
[initial sandbox failure](docs/milestones/evidence/M08-sandbox.txt).
All 105 tests passed without skips, all six offline comparisons repeated
exactly and the five focused Qdrant tests passed again.

## M08 · Reconciliation rollback resolved on host · 2026-12-19

[Controller M08-02](docs/milestones/evidence/M08-02-host.txt) cleared the
[reconciliation rerun](docs/milestones/evidence/M08-recheck.txt). All 105 tests
passed without skips, followed by six exact offline repeats and five focused tests.

## M08 · Grant revocation regression UNMET · 2026-12-19

M08-02 predates the batch eligibility checks and migration 007 grant lock.
[The revised gate](docs/milestones/evidence/M08-fence-sandbox.txt) exited 2
at initdb because the sandbox denied shmget. Host approval failed before
execution. The controller must run `make gate-M08` on this revision with
zero skips, including the two-connection publication assertions, offline
evaluation and focused Qdrant suite. The diagnostic run skipped 25 tests.

## M09 · PostgreSQL cumulative gate UNMET · 2026-12-19

[Sandbox log](docs/milestones/evidence/M09-sandbox.txt) records make exit 2.
PostgreSQL initdb failed at shmget (operation denied) before migrations.
The host approval request failed before execution. No controller result for
this revision is available here. Required clearance is a host run of
`make gate-M09` with all database tests and zero skips, including M08 grant
locking and M09 post-ranking revocation, followed by the inherited embedding
evaluation, Qdrant checks and M09 evaluation. Separate diagnostics skipped
25 tests. See [M09](docs/milestones/M9.md).

## M10 · PostgreSQL cumulative gate UNMET · 2026-12-19

[make gate-M10](docs/milestones/evidence/M10-sandbox.txt) exited 2.
The sandbox denied shmget during initdb before any migration or database
test ran. Host approval failed before execution. Separate diagnostics
skipped 25 tests. Clearance requires the controller host to run the full
`make gate-M10` with zero skips, including migration 008, real revocation
checks and all inherited evaluations. See [M10](docs/milestones/M10.md).
