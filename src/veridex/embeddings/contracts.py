import hashlib
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from veridex.chunking.contracts import stable_bytes
from veridex.chunking.tokenizer import VOCAB_SHA256
from veridex.normalization.contracts import Contract, Digest


class EmbeddingConfiguration(Contract):
    revision: Literal["m7-v1"] = "m7-v1"
    provider: Literal["fake", "openai"] = "fake"
    destination: str = Field(default="offline", min_length=1, max_length=256)
    model: Literal["fake-v1", "text-embedding-3-small", "text-embedding-3-large"] = (
        "fake-v1"
    )
    dimensions: Literal[1536, 3072] = 1536
    tokenizer: Literal["cl100k_base"] = "cl100k_base"
    vocabulary_sha256: Digest = VOCAB_SHA256
    encoding: Literal["float32-le-v1"] = "float32-le-v1"
    batch_items: int = Field(default=32, gt=0, le=32)
    batch_tokens: int = Field(default=16384, ge=768, le=16384)
    timeout_seconds: int = Field(default=10, gt=0, le=30)
    max_attempts: int = Field(default=3, gt=0, le=3)

    @model_validator(mode="after")
    def compatible(self) -> "EmbeddingConfiguration":
        if self.provider == "fake":
            valid = self.model == "fake-v1" and self.destination == "offline"
        else:
            valid = self.destination != "offline" and (self.model, self.dimensions) in {
                ("text-embedding-3-small", 1536),
                ("text-embedding-3-large", 3072),
            }
        if not valid or self.vocabulary_sha256 != VOCAB_SHA256:
            raise ValueError("incompatible embedding model, dimensions or destination")
        return self

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(stable_bytes(self)).hexdigest()


class EmbeddingModel(Contract):
    provider: Literal["fake", "openai"]
    requested: str
    observed: str
    model_revision: str | None = None
    dimensions: int = Field(gt=0)
    tokenizer: Literal["cl100k_base"] = "cl100k_base"


class EmbeddedChunk(Contract):
    chunk_id: UUID
    ordinal: int = Field(ge=0)
    input_sha256: Digest
    input_tokens: int = Field(gt=0, le=768)
    dimensions: int = Field(gt=0)
    offset: int = Field(ge=0)
    vector_sha256: Digest


class EmbeddingSet(Contract):
    schema_version: Literal[1] = 1
    id: UUID
    corpus_id: UUID
    document_id: UUID
    version_id: UUID
    asset_id: UUID
    publication_id: UUID
    chunk_set_id: UUID
    chunk_set_sha256: Digest
    configuration_sha256: Digest
    model: EmbeddingModel
    chunks: list[EmbeddedChunk] = Field(min_length=1)
    vector_payload_sha256: Digest


class EmbeddingEvaluation(Contract):
    schema_version: Literal[1] = 1
    fixture_revision: str
    provider: Literal["fake", "openai"]
    profile_fingerprints: list[Digest]
    vectors: int = Field(ge=0)
    valid_vectors: int = Field(ge=0)
    repeat_matches: int = Field(ge=0)
    repeat_total: int = Field(ge=0)
    labeled_pairs: int = Field(ge=0)
    correctly_ordered_pairs: int | None = Field(default=None, ge=0)
    request_ms: list[float]
    retries: int = Field(ge=0)
    failures: int = Field(ge=0)
    reported_tokens: int = Field(ge=0)
    unconfirmed_tokens: int = Field(ge=0)
    estimated_usd: str
    limitations: list[str]
