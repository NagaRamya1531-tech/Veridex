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

The SDK adapter uses one attempt per call. The pipeline controls retries,
timeouts and reauthorization, and records local planned tokens separately
from reported and unconfirmed tokens. Its tests use an in-memory HTTP mock.
