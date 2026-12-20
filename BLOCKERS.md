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
