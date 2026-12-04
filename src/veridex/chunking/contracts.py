import hashlib
import json
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field, model_validator

from veridex.normalization.contracts import Contract, Digest, SourceLocator

from .tokenizer import VOCAB_SHA256


def stable_bytes(value: Contract) -> bytes:
    return json.dumps(
        value.model_dump(mode="json"),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


class ChunkingConfig(Contract):
    revision: Literal["m6-v1"] = "m6-v1"
    tokenizer: Literal["cl100k_base"] = "cl100k_base"
    tokenizer_version: Literal["0.12.0"] = "0.12.0"
    vocabulary_sha256: Digest = VOCAB_SHA256
    strategy: Literal["fixed", "recursive", "structure"] = "structure"
    target: Literal[256, 384, 512] = 512
    maximum: Literal[768] = 768
    overlap: Literal[0, 32, 64] = 0
    minimum: Literal[64] = 64

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(stable_bytes(self)).hexdigest()


class EvidenceSpan(Contract):
    element_id: UUID
    locator: SourceLocator
    role: Literal["primary", "overlap", "context"] = "primary"
    field: Literal["text", "cell", "structure"]
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    row: int | None = Field(default=None, gt=0)
    column: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def coordinates(self) -> "EvidenceSpan":
        if (
            self.end < self.start
            or (self.row is None) != (self.column is None)
            or (self.field == "cell") != (self.row is not None)
        ):
            raise ValueError("invalid evidence span")
        return self


class Chunk(Contract):
    id: UUID
    ordinal: int = Field(ge=0)
    kind: Literal["prose", "table"]
    parent_id: UUID | None
    text: str = Field(min_length=1)
    tokens: int = Field(gt=0, le=768)
    evidence: list[EvidenceSpan] = Field(min_length=1)


class ChunkParent(Contract):
    id: UUID
    parent_id: UUID | None
    title: str | None
    evidence: SourceLocator
    element_id: UUID


class ChunkSet(Contract):
    schema_version: Literal[1] = 1
    id: UUID
    corpus_id: UUID
    document_id: UUID
    version_id: UUID
    asset_id: UUID
    publication_id: UUID
    artifact_id: UUID
    artifact_sha256: Digest
    config: ChunkingConfig
    parents: list[ChunkParent]
    chunks: list[Chunk]
    blocking_errors: list[str] = Field(default_factory=list)

    @property
    def digest(self) -> str:
        return hashlib.sha256(stable_bytes(self)).hexdigest()


def chunk_id(set_id: UUID, kind: str, evidence: list[EvidenceSpan]) -> UUID:
    digest = hashlib.sha256()
    for span in evidence:
        digest.update(stable_bytes(span))
        digest.update(b"\n")
    return uuid5(set_id, f"{kind}:{digest.hexdigest()}")
