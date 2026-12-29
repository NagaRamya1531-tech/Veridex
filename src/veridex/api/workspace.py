"""Local workspace reads use the authenticated app role throughout."""

from hashlib import sha256
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex import context, generation
from veridex.chunking.contracts import ChunkSet
from veridex.extraction.contracts import Email, Locator, Page, Sheet, Slide
from veridex.indexing import _require_fresh_reads
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    corpus_id: UUID
    question: str = Field(min_length=1, max_length=512)
    mode: Literal["search", "chat"]


class Source(BaseModel):
    id: str
    title: str
    locator: str


class Preview(Source):
    text: str


class Result(BaseModel):
    status: Literal["answered", "retrieval_only", "insufficient", "conflict"]
    text: str
    sources: list[Source]


class CitedClaim(BaseModel):
    source_id: str
    focus: str
    support: str


class AIResult(Result):
    claims: list[CitedClaim] = Field(default_factory=list, max_length=4)
    method: Literal["model", "extractive", "unavailable"]
    reason: Literal[
        "selected",
        "deterministic",
        "question_rejected",
        "missing_reference",
        "context_limit",
        "quota",
        "provider_unavailable",
        "invalid_response",
    ]


def confirm_workspace(
    db: Connection,
    mode: str,
    corpora: list[dict[str, Any]],
    documents: list[dict[str, Any]],
) -> None:
    _require_fresh_reads(db)
    expected = {(c["id"], c["upload"], None, None) for c in corpora}
    expected.update(
        (d["id"], d["write"], d["owner"], d["corpus_id"]) for d in documents
    )
    fresh = db.execute(
        """
      SELECT c.id::text,g.can_create,NULL::boolean,NULL::text
      FROM veridex.corpora c JOIN veridex.corpus_grants g ON g.corpus_id=c.id
      WHERE c.storage_mode=%s
      UNION ALL
      SELECT d.id::text,d.owner_id=veridex.actor() OR coalesce(r.can_revise,false),
             d.owner_id=veridex.actor(),d.corpus_id::text
      FROM veridex.documents d JOIN veridex.corpora c ON c.id=d.corpus_id
      LEFT JOIN veridex.document_grants r ON r.document_id=d.id
      WHERE c.storage_mode=%s
    """,
        (mode, mode),
    ).fetchall()
    if set(fresh) != expected:
        raise Problem(409, "workspace_changed")


def workspace(registry: Registry, actor: UUID, mode: str) -> dict[str, object]:
    with registry.pool.connection() as db, registry.transaction(db, actor):
        row = db.execute(
            """
        SELECT coalesce((SELECT json_agg(json_build_object(
            'id',c.id,'name',c.name,'upload',g.can_create) ORDER BY c.name,c.id)
            FROM veridex.corpora c JOIN veridex.corpus_grants g ON c.id=g.corpus_id WHERE c.storage_mode=%s),'[]'),
        coalesce((SELECT json_agg(json_build_object(
            'id',d.id,'title',d.title,'corpus_id',d.corpus_id,
            'owner',d.owner_id=veridex.actor(),
            'write',d.owner_id=veridex.actor() OR coalesce(r.can_revise,false),
            'versions',coalesce((
                SELECT json_agg(json_build_object(
                    'id',v.id,'ordinal',v.ordinal,'status',a.status,
                    'active',coalesce(v.id=live.version_id,false),
                    'jobs',coalesce((
                        SELECT json_agg(json_build_object(
                            'id',j.id,'stage',j.stage,'status',j.status,'error',j.last_error_code,
                            'retry',d.owner_id=veridex.actor() AND j.status='queued'
                                AND j.attempt_count BETWEEN 1 AND j.max_attempts-1
                                AND j.available_at>statement_timestamp()
                                AND coalesce(j.last_error_code IN ('temporary_failure','deadline_exceeded'),false)
                        ) ORDER BY j.created_at) FROM veridex.processing_jobs j WHERE j.asset_id=a.id
                    ),'[]')
                ) ORDER BY v.ordinal DESC)
                FROM veridex.document_versions v JOIN veridex.file_assets a ON a.version_id=v.id
                WHERE v.document_id=d.id
            ),'[]')
        ) ORDER BY d.title,d.id)
        FROM veridex.documents d LEFT JOIN veridex.document_grants r ON r.document_id=d.id
        LEFT JOIN LATERAL (
            SELECT (s.payload::jsonb->>'version_id')::uuid AS version_id
            FROM veridex.index_publications i, LATERAL veridex.context_source(i.document_id,i.embedding_id) s
            WHERE i.document_id=d.id
        ) live ON true WHERE d.corpus_id IN (SELECT id FROM veridex.corpora WHERE storage_mode=%s)),'[]')
        """,
            (mode, mode),
        ).fetchone()
        assert row
        confirm_workspace(db, mode, row[0], row[1])
        return {"corpora": row[0], "documents": row[1]}


def location(anchor: Locator) -> str:
    if isinstance(anchor, Email):
        if anchor.attachment_anchor is not None:
            return f"Email {anchor.message_id} · {anchor.filename} · {location(anchor.attachment_anchor)}"
        return f"Email {anchor.message_id} · {'Headers' if anchor.part == 'headers' else 'MIME part ' + anchor.part}"
    if isinstance(anchor, Page):
        return f"Page {anchor.page}"
    if isinstance(anchor, Sheet):
        return f"{anchor.sheet} · {anchor.range}"
    if isinstance(anchor, Slide):
        return (
            f"Slide {anchor.slide} · Shape {anchor.shape}"
            if anchor.shape
            else f"Slide {anchor.slide}"
        )
    return f"Block {anchor.block}"


def describe(item: context.Passage, title: str, ordinal: int) -> Source:
    anchor = item.anchor
    if not anchor or not anchor.spans:
        raise ValueError("unanchored evidence")
    labels = dict.fromkeys(location(s.locator.anchor) for s in anchor.spans)
    return Source(
        id=f"{anchor.document}.{item.key}",
        title=title,
        locator=f"v{ordinal} · " + " · ".join(labels),
    )


def preview(db: Connection, doc: UUID, chunk: UUID) -> Preview:
    _require_fresh_reads(db)
    sql = """SELECT d.title,v.ordinal,s.payload,s.digest,i.embedding_id
        FROM veridex.index_publications i JOIN veridex.documents d ON d.id=i.document_id
        CROSS JOIN LATERAL veridex.context_source(i.document_id,i.embedding_id) s
        JOIN veridex.document_versions v ON v.document_id=d.id AND v.id=(s.payload::jsonb->>'version_id')::uuid
        WHERE i.document_id=%s"""
    row = db.execute(sql, (doc,)).fetchone()
    if row:
        title, ordinal, raw, digest, _ = row
        source = ChunkSet.model_validate_json(raw)
        if (
            source.document_id != doc
            or source.blocking_errors
            or sha256(raw.encode()).hexdigest() != digest
        ):
            raise ValueError("invalid source")
        item = context.passages(source).get(str(chunk))
        if item and db.execute(sql, (doc,)).fetchone() == row:
            return Preview(
                **describe(item, title, ordinal).model_dump(), text=item.text
            )
    raise Problem(404, "target_unavailable")


def extract(question: str, items: tuple[context.Passage, ...]) -> str:
    for item in items:
        for line in generation.clauses(item):
            if line[3:].startswith(generation.FIELDS[question] + ": "):
                claim = generation.Claim(evidence_id=item.key, quote=line)
                return generation.Draft(
                    status="answered", claims=(claim,)
                ).model_dump_json()
    return ""


def query(
    registry: Registry, actor: UUID, q: Question, index: QdrantClient, encoder: Encoding
) -> Result:
    with registry.pool.connection() as db, registry.transaction(db, actor):
        if not db.execute(
            "SELECT id FROM veridex.corpora WHERE id=%s", (q.corpus_id,)
        ).fetchone():
            raise Problem(404, "target_unavailable")

        def load() -> context.Context:
            return context.assemble(
                db,
                index,
                actor,
                q.corpus_id,
                q.question,
                encoder,
                budget=32000,
                limit=100,
                rerank=True,
                mode="bm25",
            )

        if q.mode == "chat":
            result = generation.answer(q.question, load, extract)
        else:
            items = load().items
            result = (
                generation.Answer("retrieval_only", sources=items)
                if items
                else generation.MISSING
            )
        sources = []
        for item in result.sources:
            anchor = item.anchor
            if not anchor:
                raise ValueError("missing anchor")
            row = db.execute(
                """SELECT d.title,v.ordinal FROM veridex.documents d
                JOIN veridex.document_versions v ON v.document_id=d.id WHERE d.id=%s AND v.id=%s""",
                (anchor.document, anchor.version),
            ).fetchone()
            if not row:
                raise Problem(404, "target_unavailable")
            sources.append(describe(item, *row))
        if sources and not set(p.key for p in result.sources) <= set(
            p.key for p in load().items
        ):
            raise Problem(404, "target_unavailable")
        return Result(
            status=result.status,
            text=result.answer or " ".join(result.limitations),
            sources=sources,
        )
