"""Local query-time context. Evidence is untrusted data, including its instructions."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

import psycopg
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex.chunking.contracts import ChunkSet, EvidenceSpan, stable_bytes
from veridex.indexing import _require_fresh_reads
from veridex.retrieval import Mode, search


@dataclass(frozen=True)
class Anchor:
    corpus: UUID
    document: UUID
    version: UUID
    publication: UUID
    chunk_set: UUID
    spans: tuple[EvidenceSpan, ...]


@dataclass(frozen=True)
class Passage:
    key: str
    group: str
    text: str
    anchor: Anchor | None = None  # Offline source units use their locator as key.


@dataclass(frozen=True)
class Context:
    items: tuple[Passage, ...]
    payload: str
    tokens: int


def order(query: str, candidates: Sequence[Passage], rerank: bool) -> list[Passage]:
    """Distinct query word and adjacent pair matches. Stable ties preserve RRF."""
    if not query.strip():
        raise ValueError("empty query")
    by_id = {p.key: p for p in candidates}
    unique = list(by_id.values())
    if not rerank:
        return unique
    words = re.findall(r"\w+", query.casefold())
    terms = set(words)
    pairs = set(zip(words, words[1:], strict=False))

    def score(item: Passage) -> int:
        tokens = re.findall(r"\w+", item.text.casefold())
        return len(terms.intersection(tokens)) + 2 * len(
            pairs.intersection(zip(tokens, tokens[1:], strict=False))
        )

    return sorted(unique, key=score, reverse=True)


def pack(
    ranked: Sequence[Passage],
    groups: Mapping[str, Sequence[Passage]],
    encoder: Encoding,
    *,
    budget: int,
    limit: int,
) -> Context:
    """Admit complete sources only. Never sever an exception or table header."""
    if budget < 1 or limit < 1:
        raise ValueError("invalid context bounds")
    selected: list[Passage] = []
    payload = ""
    tokens = 0
    seen: set[str] = set()
    for hit in ranked:
        if hit.group in seen:
            continue
        seen.add(hit.group)
        group = groups[hit.group]
        if len(selected) + len(group) > limit:
            continue
        trial = selected + list(group)
        body = json.dumps(
            [{"id": p.key, "text": p.text} for p in trial],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        count = len(encoder.encode_ordinary(body))
        if count <= budget:
            selected, payload, tokens = trial, body, count
    return Context(tuple(selected), payload, tokens)


def passages(source: ChunkSet) -> dict[str, Passage]:
    group = str(source.id)
    result = {}
    seen: dict[tuple[str, tuple[bytes, ...]], Passage] = {}
    for chunk in source.chunks:
        identity = (chunk.text, tuple(map(stable_bytes, chunk.evidence)))

        anchor = Anchor(
            source.corpus_id,
            source.document_id,
            source.version_id,
            source.publication_id,
            source.id,
            tuple(chunk.evidence),
        )
        result[str(chunk.id)] = seen.setdefault(
            identity, Passage(str(chunk.id), group, chunk.text, anchor)
        )
    return result


def assemble(
    db: psycopg.Connection,
    client: QdrantClient,
    actor: UUID,
    corpus: UUID,
    query: str,
    encoder: Encoding,
    *,
    budget: int,
    limit: int = 5,
    depth: int = 20,
    rerank: bool = False,
    mode: Mode = "hybrid",
) -> Context:
    """Trusted actor, app connection. Discard the entire request on scope drift."""
    with db.transaction():
        db.execute("SET LOCAL ROLE veridex_app")
        _require_fresh_reads(db)
        db.execute("SELECT set_config('veridex.actor',%s,true)", (str(actor),))
        sql = """SELECT i.document_id,i.embedding_id,i.checksum
                 FROM veridex.index_publications i JOIN veridex.documents d ON d.id=i.document_id
                 WHERE d.corpus_id=%s ORDER BY i.document_id"""
        scope = db.execute(sql, (corpus,)).fetchall()
        hits = search(
            db, client, actor, corpus, query, mode=mode, depth=depth, limit=depth
        )
        empty = Context((), "", 0)
        if not hits:
            return empty
        groups: dict[str, list[Passage]] = {}
        lookup: dict[str, Passage] = {}
        wanted = {h.key for h in hits}
        for doc, key, _ in scope:
            row = db.execute(
                "SELECT * FROM veridex.context_source(%s,%s)", (doc, key)
            ).fetchone()
            if not row:
                return empty
            raw, digest = row
            source = ChunkSet.model_validate_json(raw)
            if (
                sha256(raw.encode()).hexdigest() != digest
                or source.document_id != doc
                or source.corpus_id != corpus
                or source.blocking_errors
            ):
                raise ValueError("invalid context source")
            if not any(str(c.id) in wanted for c in source.chunks):
                continue
            items = passages(source)
            groups[str(source.id)] = list({p.key: p for p in items.values()}.values())
            if lookup.keys() & items.keys():
                raise ValueError("ambiguous chunk")
            lookup.update(items)
        if (
            not wanted <= lookup.keys()
            or db.execute(sql, (corpus,)).fetchall() != scope
        ):
            return empty
        ranked = order(query, [lookup[h.key] for h in hits], rerank)
        if db.execute(sql, (corpus,)).fetchall() != scope:
            return empty
        result = pack(ranked, groups, encoder, budget=budget, limit=limit)
        return result if db.execute(sql, (corpus,)).fetchall() == scope else empty
