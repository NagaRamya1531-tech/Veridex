# Embedding artifacts

An embedding is a fixed-length numeric vector for one rendered M6 leaf chunk.
An embedding configuration identifies the provider, model, dimensions,
tokenizer, encoding and request bounds. The configuration fingerprint and
exact chunk-set checksum identify the work. The offline fake derives vectors
from a hash of each chunk. It exercises the storage and retry contracts and
has no semantic evaluation role.

The official OpenAI SDK is isolated in the `embeddings` dependency group.
Live execution requires separate approval. M7's offline worker only runs
the fake provider.

## Requests and vector bytes

The engine recounts the exact chunk text with the verified M6 vocabulary.
Batches are bounded by both item count and input tokens. Response indices
align each vector to its chunk even when response order changes. Validate
numeric values before and after packing as little-endian float32. Each
vector has a checksum and byte offset in the private payload.

The SDK adapter reads the original JSON arrays before SDK model conversion.
The engine checks exact numeric types so Boolean values and numeric strings
cannot become coordinates. The SDK adapter uses one attempt per call. The pipeline controls retries,
timeouts and reauthorization, and records local planned tokens separately
from reported and unconfirmed tokens. Its tests use an in-memory HTTP mock.

## Offline PostgreSQL worker

Apply migrations 001–006 to disposable local PostgreSQL, prepare the
checksum-verified M6 vocabulary and use the restricted worker DSN.

```sh
uv run --locked --group dataset python -m veridex.processing \
  --embed-fake-local .veridex/tokenizers/cl100k_base.tiktoken \
  --lease-seconds 90 --deadline-seconds 60
```

A local operator inserts `embed_chunk_set`, a separate
`local_fake_embeddings` clearance at revision `m7-v1`, and a request
bound to the exact chunk set, its checksum and canonical configuration.
The worker rechecks eligibility before each dispatch. The database reads
the current M5 publication through M6 and uses the same publication lock
before committing. It validates the chunk mapping and binary checksums
and commits the artifact and job outcome together. The manifest is
capped at 8 MiB and the binary vector payload at 32 MiB.

The SQL and worker enable only the fake destination. The SDK adapter is
exercised with a mock transport and has no live worker wiring. Live
configuration, external corpus and asset approvals, and spend enforcement
are part of the separate activation boundary.

## Offline evaluation

Run against the disposable PostgreSQL test roles and a freshly migrated
database. This command reconstructs three controlled Meridian publications
and measures the fake pipeline. It uses no credential or network provider.

```sh
uv run --locked --group dataset --group embeddings python scripts/evaluate_embeddings.py
```

Vector repeatability, payload size and worker time measured here describe
the fake. Model evaluation will compare cosine similarity within each
live model on frozen labeled examples after explicit authorization.

## Cumulative M07 gate

Run `make gate-M07` from the repository root with Python 3.11, uv,
Tesseract with English, PostgreSQL server tools (`initdb` and `pg_ctl`)
on PATH, and permission for a non-root user to create shared memory.
Prepare the pinned M6 vocabulary at `.veridex/tokenizers/cl100k_base.tiktoken`
and the [frozen local corpus](../datasets/README.md) first.

The gate installs locked groups, runs Ruff and mypy, checks the manifest
and inspects the raw release, then runs the full pytest suite with no
skips allowed. It creates separate temporary PostgreSQL clusters for
tests and offline evaluation. Each uses a private socket directory,
disables TCP, applies migrations and sets up the CI roles. The runner
overrides test DSNs and stops each cluster after use. Evaluation checks
all three fixtures at both dimensions, finite coordinates and byte-for-byte
reproduction by the worker.
