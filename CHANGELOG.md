# Changelog

## M0 · Engineering foundation

- Established the spec-only Git baseline and recorded its SHA-256 checksum.
- Added the installable Python 3.11 package with zero runtime dependencies.
- Added a uv lockfile, Ruff, mypy, pytest, and a GitHub Actions quality workflow.
- Documented setup, milestone authorization, roadmap, and the packaging decision.

## M1 · Dataset engineering

- Added release v0.1.0 metadata for 10 public and 10 Meridian document files
  and 30 source-reviewed benchmark labels.
- Added reproducible Meridian fixture generation, provenance and rights
  records, and offline and local corpus validation.
- Added typed contracts, negative-path tests, and a locked dataset tooling group.

## M2 · Document ingestion

- Added FastAPI upload and revision routes, bounded format checks, and
  quarantine-only metadata responses.
- Added a PostgreSQL registry with RLS, immutable asset and version records,
  durable idempotency, and local orphan reconciliation.
- Added local storage and a managed Supabase adapter. Local PostgreSQL and
  fault-injection tests exercise failure and concurrency behavior.
- Verified managed Auth, PostgreSQL and private Storage with one approved
  Horizon PDF, including denied access, readback integrity and request replay.
