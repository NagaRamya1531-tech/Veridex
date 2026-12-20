"""Exact local baselines over a single authorized corpus."""

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal
from uuid import UUID

import psycopg
from qdrant_client import QdrantClient, models

from veridex.embeddings.provider import FakeProvider
from veridex.indexing import (
    _require_fresh_reads,
    authorized_ids,
    collection,
    frequencies,
)

Mode = Literal["dense", "bm25", "hybrid"]


@dataclass(frozen=True)
class Candidate:
    key: str
    vector: Sequence[float]
    terms: models.SparseVector


@dataclass(frozen=True)
class Hit:
    key: str
    score: float


def _ordered(scores: dict[str, float]) -> list[Hit]:
    if not all(map(math.isfinite, scores.values())):
        raise ValueError("nonfinite score")
    return sorted(
        (Hit(k, v) for k, v in scores.items()), key=lambda h: (-h.score, h.key)
    )


def dense(rows: Sequence[Candidate], query: Sequence[float]) -> list[Hit]:
    if not query or not any(query) or not all(map(math.isfinite, query)):
        raise ValueError("invalid query vector")
    return _ordered(
        {
            r.key: math.fsum(x * y for x, y in zip(r.vector, query, strict=True))
            for r in rows
        }
    )


def bm25(rows: Sequence[Candidate], text: str) -> list[Hit]:
    """Robertson TF saturation, positive IDF and binary query frequency."""
    terms = set(frequencies(text).indices)
    df = Counter(i for row in rows for i in row.terms.indices if i in terms)
    lengths = [sum(r.terms.values) for r in rows]
    if not df or not sum(lengths):
        return []
    n = len(rows)
    avg = sum(lengths) / n
    scores = {}
    for row, length in zip(rows, lengths, strict=True):
        norm = 1.2 * (0.25 + 0.75 * length / avg)
        score = sum(
            math.log1p((n - df[i] + 0.5) / (df[i] + 0.5)) * tf * 2.2 / (tf + norm)
            for i, tf in zip(row.terms.indices, row.terms.values, strict=True)
            if i in terms
        )
        if score > 0:
            scores[row.key] = score
    return _ordered(scores)


def rrf(*rankings: Sequence[Hit], k: int = 60) -> list[Hit]:
    if k < 1:
        raise ValueError("invalid RRF constant")
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(dict.fromkeys(hit.key for hit in ranking), 1):
            scores[key] = scores.get(key, 0) + 1 / (k + rank)
    return _ordered(scores)


def rank(
    rows: Sequence[Candidate],
    text: str,
    vector: Sequence[float],
    mode: Mode,
    *,
    depth: int = 20,
    limit: int = 10,
) -> list[Hit]:
    if (
        not text.strip()
        or mode not in ("bm25", "dense", "hybrid")
        or not 1 <= limit <= depth
    ):
        raise ValueError("invalid search")
    if len({r.key for r in rows}) != len(rows):
        raise ValueError("duplicate point")
    if mode == "bm25":
        return bm25(rows, text)[:limit]
    neighbors = dense(rows, vector)
    if mode == "dense":
        return neighbors[:limit]
    return rrf(neighbors[:depth], bm25(rows, text)[:depth])[:limit]


def search(
    db: psycopg.Connection,
    client: QdrantClient,
    actor: UUID,
    corpus: UUID,
    text: str,
    mode: Mode = "hybrid",
    *,
    depth: int = 20,
    limit: int = 10,
) -> list[Hit]:
    """Trusted actor only. Return chunk IDs for a later, separately authorized read."""
    with db.transaction():
        db.execute("SET LOCAL ROLE veridex_app")
        _require_fresh_reads(db)
        db.execute("SELECT set_config('veridex.actor',%s,true)", (str(actor),))
        sql = """SELECT i.document_id,i.embedding_id,i.point_count,i.checksum
               FROM veridex.index_publications i JOIN veridex.documents d ON d.id=i.document_id
               WHERE d.corpus_id=%s ORDER BY i.document_id"""
        scope = db.execute(sql, (corpus,)).fetchall()
        rows: list[Candidate] = []
        profiles = set()
        for doc, key, count, checksum in scope:
            ids = authorized_ids(db, client, actor, doc)
            if len(ids) != count:
                return []
            name = collection(key)
            metadata = client.get_collection(name).config.metadata
            if (
                not metadata
                or metadata.get("revision") != "m8-v1"
                or not metadata.get("profile")
            ):
                raise ValueError("unknown index")
            profiles.add(metadata["profile"])
            points = client.retrieve(
                name, [str(i) for i in ids], with_payload=True, with_vectors=True
            )
            if {UUID(str(p.id)) for p in points} != set(ids):
                return []
            actual = sha256()
            for p in sorted(
                points, key=lambda point: (point.payload or {}).get("ordinal", -1)
            ):
                actual.update(
                    json.dumps(
                        p.model_dump(mode="json", include={"id", "vector", "payload"}),
                        sort_keys=True,
                        allow_nan=False,
                    ).encode()
                )
                if not isinstance(p.vector, dict):
                    raise ValueError("missing vectors")
                values = p.vector["dense"]
                tf = p.vector["tf"]
                if not isinstance(tf, models.SparseVector) or not isinstance(
                    values, list
                ):
                    raise ValueError("invalid point")
                coords = []
                for v in values:
                    if not isinstance(v, float):
                        raise ValueError("invalid coordinate")
                    coords.append(v)
                rows.append(Candidate(str(p.id), coords, tf))
            if actual.hexdigest() != checksum:
                raise ValueError("index checksum mismatch")
        if not rows:
            return []
        vector: Sequence[float] = ()
        if mode != "bm25":
            if len(profiles) != 1:
                raise ValueError("mixed embedding profiles")
            # M08 Build.load admits only the M07 fake provider.
            vector = (
                FakeProvider()
                .embed((text,), "fake-v1", len(rows[0].vector), 1)
                .vectors[0][1]
            )
        hits = rank(rows, text, vector, mode, depth=depth, limit=limit)
        return hits if db.execute(sql, (corpus,)).fetchall() == scope else []
