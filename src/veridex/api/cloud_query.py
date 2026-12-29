"""Bounded hosted BM25 retrieval with fresh, batched authoritative reads.

The single embedded index owner holds its publication lock for this entire
request. No cross-request cache, new SQL privilege, or paid provider is used.
The original retrieval/context algorithms remain the reference implementation.
"""

import json
import logging
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from typing import Literal
from uuid import UUID

from psycopg import Connection
from qdrant_client import QdrantClient, models
from tiktoken import Encoding

from veridex import context, generation, retrieval
from veridex.chunking.contracts import ChunkSet
from veridex.indexing import _ids_digest, _require_fresh_reads, collection
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry

from . import (
    financial,
    private_answers,
    rerank,
    semantic,
    showcase_answers,
    showcase_groq,
    workspace,
)

logger = logging.getLogger("veridex.api")
MAX_DOCUMENTS = 100
MAX_POINTS = 512
MAX_SOURCE_BYTES = 8 * 1024**2
QUERY_SECONDS = 10.0

# The bounded indexer-owned function enforces its existing RLS and the same
# index_source liveness predicate exactly once per eligible publication. These
# app-role joins additionally demand visibility of the authoritative metadata.
# No app role receives raw embedding, grant or chunk-table access.
SCOPE_SQL = """
    SELECT s.document_id,s.embedding_id,s.point_count,s.ids_sha256,s.checksum,
           s.publication_id,s.version_id,d.title,v.ordinal,s.payload,s.digest
    FROM veridex.batch_context_scope(%s) s
    LEFT JOIN veridex.documents d ON d.id=s.document_id
    LEFT JOIN veridex.document_versions v ON v.id=s.version_id AND v.document_id=d.id
    ORDER BY s.document_id
"""


@dataclass(frozen=True)
class Publication:
    document: UUID
    embedding: UUID
    count: int
    ids_hash: str
    checksum: str
    publication: UUID
    version: UUID
    title: str
    ordinal: int
    payload: str
    digest: str


def scope_sha256(publications: tuple[Publication, ...]) -> str:
    """Pin exact current metadata and source bytes, not a mutable corpus name."""
    rows = [
        [
            str(p.document),
            str(p.embedding),
            p.count,
            p.ids_hash,
            p.checksum,
            str(p.publication),
            str(p.version),
            p.title,
            p.ordinal,
            p.digest,
        ]
        for p in sorted(publications, key=lambda item: item.document)
    ]
    return sha256(
        json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def require_scope(publications: tuple[Publication, ...], expected: str) -> None:
    if (
        not publications
        or scope_sha256(publications) != expected
        or any(sha256(p.payload.encode()).hexdigest() != p.digest for p in publications)
    ):
        raise Problem(404, "target_unavailable")


Phase = Literal["snapshot", "index", "rank", "pack", "release", "total"]


class Meter:
    """Only server-generated correlation ID, fixed phase and bounded counts."""

    def __init__(self, trace_id: UUID, deadline: float | None = None) -> None:
        self.trace_id = trace_id
        self.started = monotonic()
        self.deadline = deadline
        self.reads = 0
        self.documents = 0
        self.points = 0

    def check(self) -> None:
        if monotonic() - self.started > (
            QUERY_SECONDS if self.deadline is None else self.deadline
        ):
            raise Problem(503, "query_deadline_exceeded")

    def emit(self, phase: Phase, started: float, *, ok: bool = True) -> None:
        logger.info(
            json.dumps(
                {
                    "event": "cloud_query_phase",
                    "trace_id": str(self.trace_id),
                    "phase": phase,
                    "duration_ms": round((monotonic() - started) * 1000, 2),
                    "snapshot_reads": self.reads,
                    "documents": self.documents,
                    "points": self.points,
                    "ok": ok,
                }
            )
        )


def snapshot(db: Connection, corpus: UUID, meter: Meter) -> tuple[Publication, ...]:
    meter.check()
    start = monotonic()
    rows = db.execute(SCOPE_SQL, (corpus,)).fetchall()
    meter.reads += 1
    if len(rows) > MAX_DOCUMENTS or any(None in row for row in rows):
        raise ValueError("incomplete or oversized cloud scope")
    result = tuple(Publication(*row) for row in rows)
    if (
        len({p.document for p in result}) != len(result)
        or len({p.embedding for p in result}) != len(result)
        or any(p.count < 1 or p.ordinal < 1 for p in result)
        or sum(p.count for p in result) > MAX_POINTS
        or sum(len(p.payload.encode()) for p in result) > MAX_SOURCE_BYTES
    ):
        raise ValueError("invalid cloud scope")
    meter.documents = len(result)
    meter.points = sum(p.count for p in result)
    meter.emit("snapshot", start)
    meter.check()
    return result


def verified_points(
    client: QdrantClient, corpus: UUID, p: Publication, source: ChunkSet
) -> list[retrieval.Candidate]:
    name = collection(p.embedding)
    meta = client.get_collection(name).config.metadata
    if not meta or meta.get("revision") != "m8-v1" or not meta.get("profile"):
        raise ValueError("unknown index")
    filters = {
        "embedding_id": p.embedding,
        "document_id": p.document,
        "corpus_id": corpus,
        "publication_id": p.publication,
        "version_id": p.version,
    }
    rows, more = client.scroll(
        name,
        scroll_filter=models.Filter(
            must=[
                models.FieldCondition(key=k, match=models.MatchValue(value=str(v)))
                for k, v in filters.items()
            ]
        ),
        limit=p.count,
        with_payload=True,
        with_vectors=True,
    )
    ids = [UUID(str(row.id)) for row in rows]
    if (
        more is not None
        or len(ids) != p.count
        or len(set(ids)) != p.count
        or set(ids) != {chunk.id for chunk in source.chunks}
        or _ids_digest(ids) != p.ids_hash
        or client.count(name, exact=True).count != p.count
    ):
        raise ValueError("index/source coverage mismatch")
    checksum = sha256()
    candidates = []
    for row in sorted(rows, key=lambda item: (item.payload or {}).get("ordinal", -1)):
        checksum.update(
            json.dumps(
                row.model_dump(mode="json", include={"id", "vector", "payload"}),
                sort_keys=True,
                allow_nan=False,
            ).encode()
        )
        if not isinstance(row.vector, dict):
            raise ValueError("missing vectors")
        dense, terms = row.vector["dense"], row.vector["tf"]
        if not isinstance(dense, list) or not isinstance(terms, models.SparseVector):
            raise ValueError("invalid point")
        coords = []
        for v in dense:
            if not isinstance(v, float):
                raise ValueError("invalid coordinate")
            coords.append(v)
        candidates.append(retrieval.Candidate(str(row.id), coords, terms))
    if checksum.hexdigest() != p.checksum:
        raise ValueError("index checksum mismatch")
    return candidates


def assemble(
    client: QdrantClient,
    q: workspace.Question,
    encoder: Encoding,
    initial: tuple[Publication, ...],
    fresh: "Fresh",
    meter: Meter,
    *,
    complete_scope: bool = False,
    hybrid: bool = False,
) -> context.Context:
    groups: dict[str, list[context.Passage]] = {}
    lookup: dict[str, context.Passage] = {}
    candidates: list[retrieval.Candidate] = []
    start = monotonic()
    for p in initial:
        meter.check()
        source = ChunkSet.model_validate_json(p.payload)
        if (
            sha256(p.payload.encode()).hexdigest() != p.digest
            or source.document_id != p.document
            or source.corpus_id != q.corpus_id
            or source.version_id != p.version
            or source.publication_id != p.publication
            or source.blocking_errors
            or len(source.chunks) != p.count
        ):
            raise ValueError("invalid context source")
        candidates.extend(verified_points(client, q.corpus_id, p, source))
        items = context.passages(source)
        if lookup.keys() & items.keys() or str(source.id) in groups:
            raise ValueError("ambiguous chunk")
        lookup.update(items)
        groups[str(source.id)] = list(
            {item.key: item for item in items.values()}.values()
        )
    meter.emit("index", start)
    fresh.check()
    start = monotonic()
    if hybrid:
        hits = semantic.rank(
            candidates,
            {k: item.text for k, item in lookup.items()},
            q.question,
            "hybrid",
        )
    else:
        hits = retrieval.rank(candidates, q.question, (), "bm25", depth=20, limit=20)
    meter.emit("rank", start)
    fresh.check()
    start = monotonic()
    ranked = context.order(q.question, [lookup[h.key] for h in hits], not hybrid)
    if hybrid:
        ranked = rerank.focus(q.question, ranked, groups)
    if complete_scope:
        # The bounded authorized scope may contain a competing record with no
        # matching keywords. Keep ranking, then admit every verified group.
        ranked = list({item.key: item for item in [*ranked, *lookup.values()]}.values())
    result = context.pack(ranked, groups, encoder, budget=32000, limit=100)
    if complete_scope and {item.key for item in result.items} != {
        item.key for item in lookup.values()
    }:
        # Withhold rather than resolving a fact from a truncated conflict set.
        result = context.Context((), "", 0)
    meter.emit("pack", start)
    fresh.check()
    return result


@dataclass(frozen=True)
class Fresh:
    db: Connection
    corpus: UUID
    initial: tuple[Publication, ...]
    meter: Meter

    def check(self) -> None:
        if snapshot(self.db, self.corpus, self.meter) != self.initial:
            raise Problem(404, "target_unavailable")


def cited_claims(
    answer: generation.Answer, sources: list[workspace.Source]
) -> list[workspace.CitedClaim]:
    if answer.status == "insufficient":
        if answer.sources or answer.claims or sources or answer.answer:
            raise ValueError("unexpected abstention evidence")
        return []
    if not answer.claims or answer.status not in ("answered", "conflict"):
        raise ValueError("missing grounded claims")
    output = []
    for claim, passage, source in zip(
        answer.claims, answer.sources, sources, strict=True
    ):
        lines = passage.text.splitlines()
        if (
            not isinstance(claim, showcase_groq.SelectedClaim)
            or claim.evidence_id != passage.key
            or not passage.anchor
            or source.id != f"{passage.anchor.document}.{passage.key}"
            or not 1 <= claim.first <= claim.focus <= claim.last <= len(lines)
            or claim.quote != lines[claim.focus - 1]
        ):
            raise ValueError("unverified claim")
        excerpt = "\n".join(lines[claim.first - 1 : claim.last])
        output.append(
            workspace.CitedClaim(
                source_id=source.id, focus=claim.quote, support=excerpt
            )
        )
    if answer.answer != "\n\n".join(c.support for c in output):
        raise ValueError("unverified composition")
    return output


def query(
    registry: Registry,
    actor: UUID,
    q: workspace.Question,
    index: QdrantClient,
    encoder: Encoding,
    trace_id: UUID,
    *,
    pinned_scope: str | None = None,
    public_answer: bool = False,
    hybrid: bool = False,
    groq: showcase_groq.Groq | None = None,
) -> workspace.Result:
    """Caller must hold the single index owner's lock for the full request."""
    meter = Meter(trace_id, 22.0 if groq is not None else None)
    ok = False
    try:
        with registry.pool.connection() as db, registry.transaction(db, actor):
            _require_fresh_reads(db)
            if not db.execute(
                "SELECT id FROM veridex.corpora WHERE id=%s", (q.corpus_id,)
            ).fetchone():
                raise Problem(404, "target_unavailable")
            initial = snapshot(db, q.corpus_id, meter)
            if hybrid and (pinned_scope is None or public_answer or groq is not None):
                raise Problem(404, "target_unavailable")
            if (public_answer or groq is not None) and pinned_scope is None:
                raise Problem(404, "target_unavailable")
            if groq is not None and not public_answer:
                raise Problem(404, "target_unavailable")
            if pinned_scope is not None:
                if q.mode != "search" or not registry.production:
                    raise Problem(404, "target_unavailable")
                require_scope(initial, pinned_scope)
            fresh = Fresh(db, q.corpus_id, initial, meter)
            loaded = assemble(
                index,
                q,
                encoder,
                initial,
                fresh,
                meter,
                hybrid=hybrid,
                complete_scope=public_answer or q.mode == "chat",
            )

            def load() -> context.Context:
                # The lock prevents index writes during this request; reuse
                # only checked immutable points, never an authorization decision.
                fresh.check()
                return loaded

            outcome: showcase_groq.Outcome | None = None
            if public_answer:
                result = showcase_answers.public_answer(q.question, load().items)
                if groq is not None:
                    if (
                        result.status
                        in {
                            "answered",
                            "conflict",
                        }
                        or financial.requires_calculation(q.question)
                        or showcase_answers.requires_reconciliation(q.question)
                    ):
                        outcome = showcase_groq.Outcome(result, "deterministic")
                    else:
                        # The complete pinned scope was verified above; never
                        # dispatch partial evidence or any private query.
                        outcome = groq.select(
                            q.question, load().items, encoder, fresh.check, trace_id
                        )
                    result = outcome.answer
            elif q.mode == "chat":
                result = private_answers.answer(q.question, load().items)
                if result.status == "insufficient":
                    result = generation.answer(q.question, load, workspace.extract)
            else:
                result = (
                    generation.Answer("retrieval_only", sources=loaded.items)
                    if loaded.items
                    else generation.MISSING
                )
            by_document = {p.document: p for p in initial}
            sources = []
            for item in result.sources:
                anchor = item.anchor
                if not anchor:
                    raise ValueError("missing anchor")
                p = by_document[anchor.document]
                if p.version != anchor.version or p.publication != anchor.publication:
                    raise ValueError("source scope mismatch")
                sources.append(workspace.describe(item, p.title, p.ordinal))
            start = monotonic()
            fresh.check()
            meter.emit("release", start)
            meter.check()
            response: workspace.Result = workspace.Result(
                status=result.status,
                text=result.answer or " ".join(result.limitations),
                sources=sources,
            )
            if outcome is not None:
                response = workspace.AIResult(
                    **response.model_dump(),
                    method=(
                        "model"
                        if outcome.reason == "selected"
                        else "extractive"
                        if outcome.reason == "deterministic"
                        else "unavailable"
                    ),
                    reason=outcome.reason,
                    claims=cited_claims(result, sources)
                    if outcome.reason == "selected"
                    else [],
                )
        ok = True
        return response
    finally:
        meter.emit("total", meter.started, ok=ok)
