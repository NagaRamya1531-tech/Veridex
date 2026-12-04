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
