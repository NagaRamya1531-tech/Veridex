import os
import time
from contextlib import closing
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient
from qdrant_client import models as m

from veridex.chunking.contracts import stable_bytes
from veridex.embeddings.contracts import EmbeddingConfiguration
from veridex.embeddings.engine import Usage, build_embeddings, digest
from veridex.embeddings.provider import FakeProvider
from veridex.indexing import Build, collection, frequencies

from . import test_embeddings

encoder = test_embeddings.encoder
source = test_embeddings.source


def make_build(source, encoder):
    config = EmbeddingConfiguration()
    raw = stable_bytes(source)
    data, packed = build_embeddings(
        raw,
        digest(raw),
        config,
        encoder,
        FakeProvider(),
        deadline=time.monotonic() + 30,
        authorize=lambda *_: True,
        usage=Usage(),
    )
    body = stable_bytes(data)
    return Build.load(
        body.decode(),
        packed,
        digest(body + packed),
        raw.decode(),
        stable_bytes(config).decode(),
    )


def test_disk_replay_and_restore(tmp_path, source, encoder):
    build = make_build(source, encoder)
    name = collection(build.manifest.id)
    assert frequencies("Budget BUDGET").values == [2.0]
    with closing(QdrantClient(path=str(tmp_path))) as client:
        build.stage(client, authorize=lambda: None)
        expected = build.verify(client)
    with closing(QdrantClient(path=str(tmp_path))) as client:
        assert build.verify(client) == expected
        build.stage(client, authorize=lambda: None)
        assert build.verify(client) == expected
        point = build.point(0)
        assert "text" not in point.payload
        client.delete(name, [point.id])
        with pytest.raises(ValueError, match="count"):
            build.verify(client)
        client.upsert(name, [point])
        client.set_payload(name, {"version_id": str(uuid4())}, [point.id])
        with pytest.raises(ValueError, match="readback"):
            build.verify(client)
        point.vector["dense"][0] += 1
        client.upsert(name, [point])
        with pytest.raises(ValueError, match="readback"):
            build.verify(client)
        client.delete_collection(name)
        build.stage(client, authorize=lambda: None)
        assert build.verify(client) == expected


@pytest.mark.parametrize("fault", ["dimensions", "profile", "sparse"])
def test_incompatible_collection(tmp_path, source, encoder, fault):
    build = make_build(source, encoder)
    name = collection(build.manifest.id)
    with closing(QdrantClient(path=str(tmp_path))) as client:
        client.create_collection(
            name,
            {
                "dense": m.VectorParams(
                    size=3072 if fault == "dimensions" else 1536,
                    distance=m.Distance.DOT,
                )
            },
            sparse_vectors_config={}
            if fault == "sparse"
            else {"tf": m.SparseVectorParams()},
            metadata={
                "profile": "other"
                if fault == "profile"
                else build.manifest.configuration_sha256,
                "revision": "m8-v1",
            },
        )
        with pytest.raises(ValueError, match="incompatible"):
            build.stage(client, authorize=lambda: None)
        assert client.count(name).count == 0


def check_publication(admin, app, actor, first, second_job, previous, tmp_path):
    """Continue the real two-version pipeline in test_canonical_pipeline."""
    import psycopg

    from veridex import context, indexing, retrieval
    from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
    from veridex.indexing import authorized_ids, publish, reconcile

    doc = first.document_id
    second = admin.execute(
        "SELECT id FROM veridex.embedding_sets WHERE job_id=%s", (second_job,)
    ).fetchone()[0]
    with (
        closing(QdrantClient(path=str(tmp_path / "index"))) as client,
        psycopg.connect(
            os.environ["VERIDEX_TEST_ADMIN_DSN"], autocommit=True
        ) as operator,
        app.connection() as reader,
    ):
        operator.execute("SET ROLE veridex_indexer")
        with pytest.raises(PermissionError):
            publish(operator, client, first.id, previous=None)
        admin.execute(
            """INSERT INTO veridex.local_index_grants (embedding_id,sha256)
                      SELECT id,sha256 FROM veridex.embedding_sets WHERE id IN (%s,%s)""",
            (first.id, second),
        )
        with reader.transaction():
            reader.execute("SET LOCAL ROLE veridex_app")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader.execute("SELECT * FROM veridex.index_source(%s)", (first.id,))
        # A granted index cannot enter the hosted publisher until the source
        # is independently admitted as synthetic.
        assert all(
            key != first.id
            for key, _ in operator.execute(
                "SELECT * FROM veridex.cloud_index_targets()"
            ).fetchall()
        )
        admin.execute(
            """INSERT INTO veridex.cloud_synthetic_assets(asset_id,sha256,provenance)
               SELECT id,sha256,'controlled fixture' FROM veridex.file_assets WHERE id=%s""",
            (first.asset_id,),
        )
        assert (first.id, None) in operator.execute(
            "SELECT * FROM veridex.cloud_index_targets()"
        ).fetchall()
        expected = {c.chunk_id for c in first.chunks}

        def visible(who=actor):
            return set(authorized_ids(reader, client, who, doc))

        checksum = publish(operator, client, first.id, previous=None)
        assert publish(operator, client, first.id, previous=None) == checksum
        assert visible() == expected and not visible(uuid4())

        def query(who=actor, corpus=first.corpus_id, mode="hybrid"):
            return retrieval.search(reader, client, who, corpus, "Project", mode)

        assert not query(uuid4()) and not query(corpus=uuid4())
        assert query() and query(mode="dense")
        assert {h.key for h in query()} <= {str(i) for i in expected}
        tokenizer = load_tokenizer(VOCAB_PATH)

        def evidence(who=actor, corpus=first.corpus_id):
            return context.assemble(
                reader,
                client,
                who,
                corpus,
                "Project",
                tokenizer,
                budget=32000,
                limit=100,
                rerank=True,
            ).items

        assert evidence() and all(
            item.anchor.version == first.version_id for item in evidence()
        )
        assert not evidence(uuid4()) and not evidence(corpus=uuid4())
        from .workspace_browser import check_workspace

        check_workspace(admin, actor, first, client, tokenizer, tmp_path)
        with operator.transaction(force_rollback=True):
            publish(operator, client, second, previous=first.id)
            with pytest.raises(psycopg.errors.LockNotAvailable):
                admin.execute(
                    "SELECT 1 FROM veridex.local_index_grants WHERE embedding_id=%s FOR NO KEY UPDATE NOWAIT",
                    (second,),
                )
            with pytest.raises(RuntimeError, match="idle connection"):
                reconcile(operator, client)
            assert client.collection_exists(collection(first.id))
        assert visible() == expected and client.collection_exists(collection(second))
        reconcile(operator, client)
        assert not client.collection_exists(collection(second))
        assert visible() == expected
        client.delete_collection(collection(first.id))
        assert publish(operator, client, first.id, previous=first.id) == checksum
        assert visible() == expected

        def switch(publication):
            admin.execute(
                "UPDATE veridex.current_canonical_publications SET publication_id=%s WHERE document_id=%s",
                (publication, doc),
            )

        switch(previous)
        assert not evidence()
        assert not query()
        assert not visible()
        with pytest.raises(PermissionError):
            publish(operator, client, first.id, previous=first.id)
        switch(first.publication_id)
        other = uuid4()
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)",
            (first.corpus_id, other),
        )
        assert not visible(other)
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, other)
        )
        assert visible(other) == expected
        assert evidence(other)
        from veridex import generation

        def respond():
            return generation.query(
                reader,
                client,
                other,
                first.corpus_id,
                "Project",
                tokenizer,
                budget=32000,
                limit=100,
            )

        assert respond().sources
        reads = 0
        assemble = context.assemble

        def revoke_before_release(*args, **kwargs):
            nonlocal reads
            reads += 1
            if reads == 3:
                admin.execute(
                    "DELETE FROM veridex.document_grants WHERE actor_id=%s", (other,)
                )
            return assemble(*args, **kwargs)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(context, "assemble", revoke_before_release)
            assert respond() == generation.MISSING
        assert reads == 3 and not visible(other)
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, other)
        )
        for phase in ("order", "pack"):
            original = getattr(context, phase)

            def revoke_context(*args, **kwargs):
                result = original(*args, **kwargs)
                admin.execute(
                    "DELETE FROM veridex.document_grants WHERE actor_id=%s", (other,)
                )
                return result

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(context, phase, revoke_context)
                assert not evidence(other)
            assert not visible(other)
            admin.execute(
                "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, other)
            )
        original_rank = retrieval.rank

        def revoke_after_rank(*args, **kwargs):
            result = original_rank(*args, **kwargs)
            assert result
            admin.execute(
                "DELETE FROM veridex.document_grants WHERE actor_id=%s", (other,)
            )
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(retrieval, "rank", revoke_after_rank)
            assert not query(other)
        assert not visible(other)
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, other)
        )
        scroll = client.scroll

        def revoked(*args, **kwargs):
            result = scroll(*args, **kwargs)
            admin.execute(
                "DELETE FROM veridex.document_grants WHERE actor_id=%s", (other,)
            )
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(client, "scroll", revoked)
            assert not visible(other)
        revoke = "UPDATE veridex.local_index_grants SET revoked_at=now() WHERE embedding_id=%s"
        restore = "UPDATE veridex.local_index_grants SET revoked_at=NULL WHERE embedding_id=%s"
        upsert = client.upsert

        def revoke_after_write(*args, **kwargs):
            result = upsert(*args, **kwargs)
            admin.execute(revoke, (second,))
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(indexing, "BATCH_SIZE", 1)
            patch.setattr(client, "upsert", revoke_after_write)
            patch.setattr(
                Build, "verify", lambda *_: pytest.fail("verified revoked build")
            )
            with pytest.raises(PermissionError):
                publish(operator, client, second, previous=first.id)
        assert client.count(collection(second)).count == 1
        assert visible() == expected
        admin.execute(restore, (second,))

        # Commit revocation on another connection after the last Python check.
        load = indexing._load
        loads = 0

        def revoke_before_swap(db, key):
            nonlocal loads
            build = load(db, key)
            loads += 1
            if loads == 2:
                admin.execute(revoke, (second,))
            return build

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(indexing, "_load", revoke_before_swap)
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege, match="inactive index input"
            ):
                publish(operator, client, second, previous=first.id)
        assert visible() == expected
        admin.execute(restore, (second,))
        verify = Build.verify

        def revoke_stage(build, client):
            result = verify(build, client)
            admin.execute(
                "UPDATE veridex.local_index_grants SET revoked_at=now() WHERE embedding_id=%s",
                (second,),
            )
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Build, "verify", revoke_stage)
            with pytest.raises(PermissionError):
                publish(operator, client, second, previous=first.id)
        assert visible() == expected
        admin.execute(
            "UPDATE veridex.local_index_grants SET revoked_at=now() WHERE embedding_id=%s",
            (first.id,),
        )
        assert not visible()
        reconcile(operator, client)
        assert not client.get_collections().collections
        assert not operator.execute(
            "SELECT * FROM veridex.index_publications WHERE document_id=%s", (doc,)
        ).fetchall()


def test_interrupted_batch_replays_after_reopen(tmp_path, source, encoder, monkeypatch):
    source.chunks.extend(
        source.chunks[0].model_copy(update={"ordinal": i, "id": uuid4()})
        for i in range(len(source.chunks), 33)
    )
    build = make_build(source, encoder)
    name = collection(build.manifest.id)
    with closing(QdrantClient(path=str(tmp_path))) as client:
        upsert = client.upsert

        def interrupted(*args, **kwargs):
            upsert(*args, **kwargs)
            raise ConnectionError("lost acknowledgement")

        monkeypatch.setattr(client, "upsert", interrupted)
        with pytest.raises(ConnectionError):
            build.stage(client, authorize=lambda: None)
    with closing(QdrantClient(path=str(tmp_path))) as client:
        assert client.count(name).count == 32
        with pytest.raises(ValueError, match="count"):
            build.verify(client)
        build.stage(client, authorize=lambda: None)
        build.verify(client)
        assert client.count(name).count == 33


def test_revocation_stops_before_next_batch(tmp_path, source, encoder, monkeypatch):
    source.chunks.extend(
        source.chunks[0].model_copy(update={"ordinal": i, "id": uuid4()})
        for i in range(len(source.chunks), 33)
    )
    build = make_build(source, encoder)
    with closing(QdrantClient(path=str(tmp_path))) as client:
        name = collection(build.manifest.id)
        point = Build.point

        def guarded_point(self, i):
            assert i < 32
            return point(self, i)

        def authorize():
            if client.count(name).count:
                raise PermissionError("revoked")

        monkeypatch.setattr(Build, "point", guarded_point)
        with pytest.raises(PermissionError, match="revoked"):
            build.stage(client, authorize=authorize)
        assert client.count(name).count == 32
