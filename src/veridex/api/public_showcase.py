"""Public read-only access to the exact operator-reviewed synthetic snapshot."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from veridex import context
from veridex.chunking.contracts import ChunkSet
from veridex.indexing import _require_fresh_reads
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry

from . import cloud_query, workspace


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=512)


class EvidenceSearch(Search):
    ranking: Literal["bm25", "hybrid"] = "bm25"


class Generate(Search):
    synthetic_only: Literal[True]

    @field_validator("synthetic_only", mode="before")
    @classmethod
    def explicit_consent(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Explicit synthetic-only consent required.")
        return value


class Document(BaseModel):
    title: str
    version: int
    passages: int


class Overview(BaseModel):
    documents: list[Document]
    passage_count: int
    ai_available: bool = False


def read(
    registry: Registry,
    actor: UUID,
    corpus: UUID,
    expected: str,
    trace_id: UUID,
    target: tuple[UUID, UUID] | None = None,
) -> Overview | workspace.Preview:
    """Read through RLS; recheck full approved scope and principal on release."""
    if not registry.production:
        raise Problem(404, "target_unavailable")
    meter = cloud_query.Meter(trace_id)
    with registry.pool.connection() as db, registry.transaction(db, actor):
        _require_fresh_reads(db)
        initial = cloud_query.snapshot(db, corpus, meter)
        cloud_query.require_scope(initial, expected)
        result: Overview | workspace.Preview
        if target is None:
            result = Overview(
                documents=sorted(
                    [
                        Document(title=p.title, version=p.ordinal, passages=p.count)
                        for p in initial
                    ],
                    key=lambda item: item.title,
                ),
                passage_count=sum(p.count for p in initial),
            )
        else:
            document, chunk = target
            p = next((item for item in initial if item.document == document), None)
            if p is None:
                raise Problem(404, "target_unavailable")
            source = ChunkSet.model_validate_json(p.payload)
            if (
                source.document_id != p.document
                or source.corpus_id != corpus
                or source.version_id != p.version
                or source.publication_id != p.publication
                or source.blocking_errors
                or len(source.chunks) != p.count
            ):
                raise Problem(404, "target_unavailable")
            item = context.passages(source).get(str(chunk))
            if item is None:
                raise Problem(404, "target_unavailable")
            result = workspace.Preview(
                **workspace.describe(item, p.title, p.ordinal).model_dump(),
                text=item.text,
            )
        cloud_query.Fresh(db, corpus, initial, meter).check()
        meter.check()
        return result
