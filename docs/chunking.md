# Structure-aware chunking

The initial tokenizer is tiktoken 0.12.0 with the upstream cl100k_base vocabulary.
Byte-pair encoding (BPE) starts with byte sequences and merges common pairs
according to the vocabulary ranks. Tokens are therefore different from words
or characters. Veridex uses a local copy of the vocabulary and counts the
complete rendered text, including repeated context.

```sh
mkdir -p .veridex/tokenizers
curl -fLo .veridex/tokenizers/cl100k_base.tiktoken \
  https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken
shasum -a 256 .veridex/tokenizers/cl100k_base.tiktoken
```

The expected SHA-256 is
`223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7`.
The loader verifies bytes before constructing the tokenizer and uses no
network-capable loader. The vocabulary remains in the ignored directory.
The tokenizer is MIT-licensed. See the upstream
[license](https://github.com/openai/tiktoken/blob/0.12.0/LICENSE) and
[encoding definition](https://github.com/openai/tiktoken/blob/0.12.0/tiktoken_ext/openai_public.py).

## Prose

The fixed baseline fills token windows and may split mid-sentence. The
recursive baseline favors textual boundaries. The structure-aware strategy
adds heading and container context and groups complete paragraphs where
they fit. Ordinals preserve source traversal. Overlap adds previous text
as explicitly marked evidence and is included in the token count.

## Tables and source maps

Table rows are packed together when they fit. Oversized rows use linked
column groups and oversized cells use ordered character spans. The source
table ID and row number remain stable across all fragments. Known header
cells repeat as context, with their exact anchors. Header relationships
come from M5. Unidentified headers remain unidentified.

A cell span indexes a deterministic JSON projection of the canonical cell
with its values, type, format, unit, merged spans, formula, cache and header
references. The locator is stored alongside the span. An independent
validator re-renders every chunk and checks that all primary spans form
exactly one complete copy of every eligible source element and cell.

## Local worker

Apply migrations 001–005 to disposable local PostgreSQL. Use the restricted
worker login and a verified local vocabulary.

```sh
uv run --locked --group dataset python -m veridex.processing \
  --chunk-local .veridex/tokenizers/cl100k_base.tiktoken \
  --lease-seconds 90 --deadline-seconds 60
```

A local operator creates the job, exact-asset `local_chunking` clearance,
and `chunk_requests` binding in one transaction. Bind the request to the
current M5 publication and its artifact checksum, plus the canonical
serialized configuration and its SHA-256. A profile can be rendered with
`stable_bytes(ChunkingConfig())`. The worker reads the artifact through
guarded operations and commits successful completion and a private set in
one transaction. Publication uses M5's per-document lock so a source
replacement cannot race a chunk-set commit. Historical sets remain
immutable and any downstream use must recheck the current publication.

## Evaluation

Set the disposable local test DSNs described in the worker guide and apply
migrations 001–005. The runner creates controlled local fixture publications.
Use a fresh database for each evaluation split.

```sh
uv run --locked --group dataset python scripts/evaluate_chunking.py --split development
uv run --locked --group dataset python scripts/evaluate_chunking.py --split held_out
```

The default target is 512 tokens with a hard limit of 768, zero prose
overlap, and a soft minimum of 64. See the
[milestone report](milestones/M6.md) for measured tradeoffs.
