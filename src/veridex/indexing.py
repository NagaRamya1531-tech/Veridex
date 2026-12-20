"""Single-writer local index. PostgreSQL owns visibility, Qdrant owns no ACLs."""

import json
import math
import re
import struct
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid5

import psycopg
from qdrant_client import QdrantClient
from qdrant_client import models as m

from veridex.chunking.contracts import ChunkSet, stable_bytes
from veridex.embeddings.contracts import EmbeddingConfiguration, EmbeddingSet
from veridex.embeddings.engine import digest

BATCH_SIZE = 32


def collection(key: UUID) -> str:
    return f"veridex_m8_{key.hex}"


def _ids_digest(ids: Iterable[UUID]) -> str:
    return digest(b"".join(item.bytes for item in sorted(ids)))


def frequencies(text: str) -> m.SparseVector:
    terms = Counter(
        int.from_bytes(sha256(word.encode()).digest()[:4], "big")
        for word in re.findall(r"\w+|[^\w\s]", text.casefold())
    )
    indices = sorted(terms)
    return m.SparseVector(indices=indices, values=[float(terms[i]) for i in indices])


@dataclass(frozen=True)
class Build:
    manifest: EmbeddingSet
    source: ChunkSet
    vectors: bytes

    @classmethod
    def load(
        cls, body: str, packed: bytes, checksum: str, payload: str, configuration: str
    ) -> "Build":
        config = EmbeddingConfiguration.model_validate_json(configuration)
        data = EmbeddingSet.model_validate_json(body)
        source = ChunkSet.model_validate_json(payload)
        if (
            digest(body.encode() + packed) != checksum
            or digest(packed) != data.vector_payload_sha256
            or digest(payload.encode()) != data.chunk_set_sha256
            or data.chunk_set_id != source.id
            or data.id
            != uuid5(source.id, f"{data.chunk_set_sha256}:{config.fingerprint}")
            or config.fingerprint != data.configuration_sha256
            or config.provider != "fake"
            or data.model.provider != config.provider
            or data.model.observed != config.model
            or data.model.requested != config.model
            or data.model.model_revision is not None
            or data.model.dimensions != config.dimensions
            or source.blocking_errors
            or len(source.chunks) != len(data.chunks)
            or len({c.id for c in source.chunks}) != len(data.chunks)
            or len(packed) != 4 * config.dimensions * len(data.chunks)
            or any(
                getattr(source, k) != getattr(data, k)
                for k in (
                    "document_id",
                    "version_id",
                    "publication_id",
                    "corpus_id",
                    "asset_id",
                )
            )
        ):
            raise ValueError("incompatible index source")
        return cls(data, source, packed)

    def point(self, i: int) -> m.PointStruct:
        data = self.manifest
        chunk = self.source.chunks[i]
        record = data.chunks[i]
        size = data.model.dimensions
        raw = self.vectors[i * size * 4 : (i + 1) * size * 4]
        values = list(struct.unpack(f"<{size}f", raw))
        if (
            chunk.id != record.chunk_id
            or record.ordinal != i
            or chunk.ordinal != i
            or record.offset != i * size * 4
            or record.dimensions != size
            or digest(raw) != record.vector_sha256
            or digest(chunk.text.encode()) != record.input_sha256
            or record.input_tokens != chunk.tokens
            or not all(map(math.isfinite, values))
            or not any(values)
        ):
            raise ValueError("invalid vector alignment")
        return m.PointStruct(
            id=str(chunk.id),
            vector={"dense": values, "tf": frequencies(chunk.text)},
            payload={
                "embedding_id": str(data.id),
                "corpus_id": str(data.corpus_id),
                "document_id": str(data.document_id),
                "version_id": str(data.version_id),
                "publication_id": str(data.publication_id),
                "chunk_sha256": digest(stable_bytes(chunk)),
                "source_sha256": data.chunk_set_sha256,
                "ordinal": i,
            },
        )

    def stage(self, client: QdrantClient, *, authorize: Callable[[], None]) -> None:
        name = collection(self.manifest.id)
        dense = {
            "dense": m.VectorParams(
                size=self.manifest.model.dimensions, distance=m.Distance.DOT
            )
        }
        sparse = {"tf": m.SparseVectorParams()}
        metadata = {"profile": self.manifest.configuration_sha256, "revision": "m8-v1"}
        if not client.collection_exists(name):
            client.create_collection(
                name, dense, sparse_vectors_config=sparse, metadata=metadata
            )
        config = client.get_collection(name).config
        if (
            config.metadata != metadata
            or config.params.vectors != dense
            or config.params.sparse_vectors != sparse
        ):
            raise ValueError("incompatible Qdrant collection")
        for start in range(0, len(self.source.chunks), BATCH_SIZE):
            authorize()
            client.upsert(
                name,
                [
                    self.point(i)
                    for i in range(
                        start, min(start + BATCH_SIZE, len(self.source.chunks))
                    )
                ],
                wait=True,
            )

    def verify(self, client: QdrantClient) -> str:
        name = collection(self.manifest.id)
        if client.count(name, exact=True).count != len(self.source.chunks):
            raise ValueError("index count mismatch")
        checksum = sha256()
        for i, chunk in enumerate(self.source.chunks):
            rows = client.retrieve(
                name, [str(chunk.id)], with_vectors=True, with_payload=True
            )
            expected = self.point(i)
            if (
                len(rows) != 1
                or rows[0].id != expected.id
                or rows[0].payload != expected.payload
                or rows[0].vector != expected.vector
            ):
                raise ValueError("index readback mismatch")
            checksum.update(
                json.dumps(
                    expected.model_dump(mode="json"), sort_keys=True, allow_nan=False
                ).encode()
            )
        return checksum.hexdigest()


def _load(db: psycopg.Connection, key: UUID) -> Build:
    row = db.execute("SELECT * FROM veridex.index_source(%s)", (key,)).fetchone()
    if row is None:
        raise PermissionError("inactive index input")
    build = Build.load(*row[4:])
    data = build.manifest
    if (
        data.document_id,
        data.corpus_id,
        data.version_id,
        data.publication_id,
        data.id,
    ) != (*row[:4], key):
        raise ValueError("publication identity mismatch")
    return build


def _require_fresh_reads(db: psycopg.Connection) -> None:
    if db.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
        raise PermissionError("fresh ACL snapshot required")


def publish(
    db: psycopg.Connection, client: QdrantClient, key: UUID, *, previous: UUID | None
) -> str:
    """Compare-and-swap under the canonical publication lock."""
    with db.transaction():
        _require_fresh_reads(db)
        db.execute("SELECT pg_advisory_xact_lock(8008)")
        build = _load(db, key)
        doc = build.manifest.document_id
        current = db.execute(
            "SELECT embedding_id,checksum FROM veridex.index_publications WHERE document_id=%s",
            (doc,),
        ).fetchone()
        if (current[0] if current else None) not in (previous, key):
            raise ValueError("publication changed")
        source_checksum = digest(stable_bytes(build.manifest) + build.vectors)

        def check_batch() -> None:
            if db.execute(
                "SELECT EXISTS (SELECT 1 FROM veridex.index_source(%s) WHERE checksum=%s)",
                (key, source_checksum),
            ).fetchone() != (True,):
                raise PermissionError("inactive index input")

        build.stage(client, authorize=check_batch)
        check_batch()
        checksum = build.verify(client)
        if current and current[0] == key and checksum != current[1]:
            raise ValueError("restore checksum mismatch")
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,49315))", (str(doc),)
        )
        if _load(db, key) != build:
            raise ValueError("index source changed")
        db.execute(
            """INSERT INTO veridex.index_publications VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(document_id) DO UPDATE SET embedding_id=excluded.embedding_id,
            ids_sha256=excluded.ids_sha256,point_count=excluded.point_count,checksum=excluded.checksum""",
            (
                doc,
                key,
                _ids_digest(c.id for c in build.source.chunks),
                len(build.source.chunks),
                checksum,
            ),
        )
        return checksum


def reconcile(db: psycopg.Connection, client: QdrantClient) -> None:
    """Commit pointer removals before collecting abandoned builds."""
    if db.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise RuntimeError("reconciliation requires an idle connection")
    with db.transaction():
        _require_fresh_reads(db)
        db.execute("SELECT pg_advisory_xact_lock(8008)")
        db.execute("""DELETE FROM veridex.index_publications i WHERE NOT EXISTS
                   (SELECT 1 FROM veridex.index_source(i.embedding_id) s WHERE s.document_id=i.document_id)""")
    # A publisher may have committed between transactions. Lock and reread.
    with db.transaction():
        _require_fresh_reads(db)
        db.execute("SELECT pg_advisory_xact_lock(8008)")
        keep = {
            collection(row[0])
            for row in db.execute("SELECT embedding_id FROM veridex.index_publications")
        }
        for item in client.get_collections().collections:
            if (
                re.fullmatch(r"veridex_m8_[0-9a-f]{32}", item.name)
                and item.name not in keep
            ):
                client.delete_collection(item.name)


def authorized_ids(
    db: psycopg.Connection, client: QdrantClient, actor: UUID, doc: UUID
) -> list[UUID]:
    """App connection, trusted actor, fresh READ COMMITTED snapshots."""
    with db.transaction():
        db.execute("SET LOCAL ROLE veridex_app")
        _require_fresh_reads(db)
        db.execute("SELECT set_config('veridex.actor',%s,true)", (str(actor),))
        sql = """SELECT i.embedding_id,d.corpus_id,p.publication_id,i.point_count,i.ids_sha256,a.version_id
               FROM veridex.index_publications i JOIN veridex.documents d ON d.id=i.document_id
               JOIN veridex.current_canonical_publications p ON p.document_id=d.id
               JOIN veridex.canonical_publications cp ON cp.id=p.publication_id
               JOIN veridex.canonical_artifacts a ON a.id=cp.artifact_id
               WHERE d.id=%s"""
        scope = db.execute(sql, (doc,)).fetchone()
        if not scope:
            return []
        key, corpus, publication, count, ids_hash, version = scope
        filters = {
            "embedding_id": key,
            "document_id": doc,
            "corpus_id": corpus,
            "publication_id": publication,
            "version_id": version,
        }
        rows, more = client.scroll(
            collection(key),
            scroll_filter=m.Filter(
                must=[
                    m.FieldCondition(key=k, match=m.MatchValue(value=str(v)))
                    for k, v in filters.items()
                ]
            ),
            limit=count,
            with_payload=False,
            with_vectors=False,
        )
        if (
            more is not None
            or len(rows) != count
            or db.execute(sql, (doc,)).fetchone() != scope
        ):
            return []
        ids = [UUID(str(row.id)) for row in rows]
        return ids if _ids_digest(ids) == ids_hash else []
