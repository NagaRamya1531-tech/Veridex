import hashlib
import math
import random
import struct
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid5

from tiktoken import Encoding

from veridex.chunking.contracts import Chunk, ChunkSet

from .contracts import (
    EmbeddedChunk,
    EmbeddingConfiguration,
    EmbeddingModel,
    EmbeddingSet,
)
from .provider import BatchResult, Provider, ProviderError

MAX_VECTOR_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_SOURCE_BYTES = 64 * 1024 * 1024
RATES = {
    "fake-v1": Decimal(0),
    "text-embedding-3-small": Decimal("0.02"),
    "text-embedding-3-large": Decimal("0.13"),
}
RATE_CARD_DATE = "2026-12-04"


@dataclass
class Usage:
    attempts: int = 0
    planned_tokens: int = 0
    reported_tokens: int = 0
    unconfirmed_tokens: int = 0

    def estimated_cost(self, config: EmbeddingConfiguration) -> Decimal:
        return Decimal(self.reported_tokens) * RATES[config.model] / 1_000_000


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def batches(
    chunks: list[Chunk], config: EmbeddingConfiguration
) -> Iterator[list[Chunk]]:
    pending: list[Chunk] = []
    tokens = 0
    for chunk in chunks:
        if pending and (
            len(pending) == config.batch_items
            or tokens + chunk.tokens > config.batch_tokens
        ):
            yield pending
            pending, tokens = [], 0
        pending.append(chunk)
        tokens += chunk.tokens
    if pending:
        yield pending


def request_fingerprint(chunks: list[Chunk], config: EmbeddingConfiguration) -> str:
    request = hashlib.sha256(config.fingerprint.encode())
    for chunk in chunks:
        request.update(chunk.id.bytes)
        request.update(hashlib.sha256(chunk.text.encode()).digest())
    return request.hexdigest()


def _request(
    batch: list[Chunk],
    config: EmbeddingConfiguration,
    provider: Provider,
    deadline: float,
    authorize: Callable[[str, int], bool],
    usage: Usage,
) -> BatchResult:
    tokens = sum(chunk.tokens for chunk in batch)
    fingerprint = request_fingerprint(batch, config)
    for attempt in range(config.max_attempts):
        if deadline <= time.monotonic():
            raise TimeoutError("embedding deadline exceeded")
        if not authorize(fingerprint, tokens):
            raise PermissionError("embedding dispatch denied")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("embedding deadline exceeded")
        usage.attempts += 1
        usage.planned_tokens += tokens
        try:
            result = provider.embed(
                tuple(chunk.text for chunk in batch),
                config.model,
                config.dimensions,
                min(remaining, config.timeout_seconds),
            )
        except ProviderError as exc:
            usage.unconfirmed_tokens += tokens
            if not exc.retryable or attempt + 1 == config.max_attempts:
                raise
            delay = max(exc.retry_after, 0.1 * (2**attempt) + random.uniform(0, 0.1))
            if time.monotonic() + delay >= deadline:
                raise TimeoutError("retry exceeds embedding deadline") from None
            time.sleep(delay)
        else:
            if type(result.tokens) is not int or result.tokens < 0:
                usage.unconfirmed_tokens += tokens
                raise ValueError("invalid provider usage")
            usage.reported_tokens += result.tokens
            return result
    raise AssertionError("retry policy configured without attempts")


def _vector(values: tuple[float, ...], dimensions: int) -> bytes:
    if len(values) != dimensions or not all(
        type(value) in (float, int) and abs(value) <= 3.4028234663852886e38
        for value in values
    ):
        raise ValueError("invalid provider vector")
    try:
        packed = struct.pack(f"<{dimensions}f", *values)
    except (OverflowError, struct.error):
        raise ValueError("provider vector exceeds float32 range") from None
    if not all(math.isfinite(value) for (value,) in struct.iter_unpack("<f", packed)):
        raise ValueError("non-finite float32 vector")
    return packed


def build_embeddings(
    source: bytes,
    source_digest: str,
    config: EmbeddingConfiguration,
    encoder: Encoding,
    provider: Provider,
    *,
    deadline: float,
    authorize: Callable[[str, int], bool],
    usage: Usage,
) -> tuple[EmbeddingSet, bytes]:
    if len(source) > MAX_SOURCE_BYTES or digest(source) != source_digest:
        raise ValueError("invalid chunk set size or checksum")
    chunk_set = ChunkSet.model_validate_json(source)
    if (
        chunk_set.blocking_errors
        or not chunk_set.chunks
        or chunk_set.config.vocabulary_sha256 != config.vocabulary_sha256
        or encoder.name != config.tokenizer
        or len(chunk_set.chunks) * config.dimensions * 4 > MAX_VECTOR_BYTES
    ):
        raise ValueError("ineligible embedding input")
    seen = set()
    for index, chunk in enumerate(chunk_set.chunks):
        if deadline <= time.monotonic():
            raise TimeoutError("embedding deadline exceeded")
        if (
            chunk.ordinal != index
            or chunk.id in seen
            or not chunk.text.strip()
            or len(encoder.encode_ordinary(chunk.text)) != chunk.tokens
        ):
            raise ValueError("invalid source chunk identity or token count")
        seen.add(chunk.id)

    vectors = bytearray()
    records = []
    for batch in batches(chunk_set.chunks, config):
        result = _request(batch, config, provider, deadline, authorize, usage)
        if any(type(index) is not int for index, _ in result.vectors):
            raise ValueError("invalid provider index")
        by_index = dict(result.vectors)
        if (
            result.model != config.model
            or len(result.vectors) != len(batch)
            or set(by_index) != set(range(len(batch)))
        ):
            raise ValueError("invalid model or provider response alignment")
        for index, chunk in enumerate(batch):
            packed = _vector(by_index[index], config.dimensions)
            records.append(
                EmbeddedChunk(
                    chunk_id=chunk.id,
                    ordinal=chunk.ordinal,
                    input_sha256=digest(chunk.text.encode()),
                    input_tokens=chunk.tokens,
                    dimensions=config.dimensions,
                    offset=len(vectors),
                    vector_sha256=digest(packed),
                )
            )
            vectors.extend(packed)
    payload = bytes(vectors)
    manifest = EmbeddingSet(
        id=uuid5(chunk_set.id, f"{source_digest}:{config.fingerprint}"),
        corpus_id=chunk_set.corpus_id,
        document_id=chunk_set.document_id,
        version_id=chunk_set.version_id,
        asset_id=chunk_set.asset_id,
        publication_id=chunk_set.publication_id,
        chunk_set_id=chunk_set.id,
        chunk_set_sha256=source_digest,
        configuration_sha256=config.fingerprint,
        model=EmbeddingModel(
            provider=config.provider,
            requested=config.model,
            observed=config.model,
            dimensions=config.dimensions,
        ),
        chunks=records,
        vector_payload_sha256=digest(payload),
    )
    return manifest, payload
