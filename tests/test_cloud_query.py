"""The hosted batch path uses the real Qdrant implementation, not fake hits."""

import json
from contextlib import nullcontext
from dataclasses import astuple, replace
from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient

from veridex.api import cloud_query, workspace
from veridex.chunking.contracts import stable_bytes
from veridex.indexing import _ids_digest, collection
from veridex.ingestion.contracts import Problem

from . import test_embeddings
from .test_indexing import make_build

source = test_embeddings.source
encoder = test_embeddings.encoder


@pytest.fixture
def loaded(source, encoder):
    build = make_build(source, encoder)
    index = QdrantClient(":memory:")
    try:
        build.stage(index, authorize=lambda: None)
        payload = stable_bytes(source).decode()
        p = cloud_query.Publication(
            source.document_id,
            build.manifest.id,
            len(source.chunks),
            _ids_digest(c.id for c in source.chunks),
            build.verify(index),
            source.publication_id,
            source.version_id,
            "Private synthetic display title",
            1,
            payload,
            sha256(payload.encode()).hexdigest(),
        )
        yield index, p
    finally:
        index.close()


def mocked(p, corpus):
    db = Mock()
    db.execute.return_value.fetchone.side_effect = [("read committed",), (corpus,)]
    db.execute.return_value.fetchall.return_value = [astuple(p)]
    registry = Mock()
    registry.pool.connection.return_value = nullcontext(db)
    registry.transaction.return_value = nullcontext()
    return db, registry


def test_verified_query_and_bounded_telemetry(loaded, source, encoder, caplog):
    index, p = loaded
    db, registry = mocked(p, source.corpus_id)
    q = workspace.Question(
        corpus_id=source.corpus_id, question="Horizon budget", mode="search"
    )
    trace = uuid4()
    with caplog.at_level("INFO", logger="veridex.api"):
        result = cloud_query.query(registry, uuid4(), q, index, encoder, trace)
    assert result.status == "retrieval_only"
    assert result.sources and result.sources[0].title == p.title
    assert all(item.id.startswith(str(p.document)) for item in result.sources)
    events = [json.loads(row.message) for row in caplog.records]
    assert {event["trace_id"] for event in events} == {str(trace)}
    assert events[-1]["phase"] == "total" and events[-1]["ok"] is True
    assert events[-1]["snapshot_reads"] == 5
    assert db.execute.call_count == 7
    assert "Horizon budget" not in caplog.text and p.title not in caplog.text


@pytest.mark.parametrize("phase", [2, 3, 4, 5])
def test_scope_drift_never_releases_source(loaded, source, encoder, phase):
    index, p = loaded
    db, registry = mocked(p, source.corpus_id)
    rows = [astuple(p)]
    db.execute.return_value.fetchall.side_effect = [rows] * (phase - 1) + [[]]
    q = workspace.Question(
        corpus_id=source.corpus_id, question="Horizon budget", mode="search"
    )
    with pytest.raises(Problem) as error:
        cloud_query.query(registry, uuid4(), q, index, encoder, uuid4())
    assert error.value.status == 404


@pytest.mark.parametrize("fault", ["digest", "checksum", "count", "ids", "version"])
def test_invalid_evidence_fails_closed(loaded, source, encoder, fault):
    index, p = loaded
    changes = {
        "digest": dict(digest="0" * 64),
        "checksum": dict(checksum="0" * 64),
        "count": dict(count=p.count + 1),
        "ids": dict(ids_hash="0" * 64),
        "version": dict(version=uuid4()),
    }
    _, registry = mocked(replace(p, **changes[fault]), source.corpus_id)
    q = workspace.Question(
        corpus_id=source.corpus_id, question="Horizon budget", mode="search"
    )
    with pytest.raises(ValueError):
        cloud_query.query(registry, uuid4(), q, index, encoder, uuid4())


def test_tampered_index_fails_closed(loaded, source, encoder):
    index, p = loaded
    index.set_payload(
        collection(p.embedding),
        {"version_id": str(uuid4())},
        [str(source.chunks[0].id)],
    )
    _, registry = mocked(p, source.corpus_id)
    q = workspace.Question(
        corpus_id=source.corpus_id, question="Horizon budget", mode="search"
    )
    with pytest.raises(ValueError, match="coverage"):
        cloud_query.query(registry, uuid4(), q, index, encoder, uuid4())


def test_scope_limits_and_deadline(loaded, source, monkeypatch):
    _, p = loaded
    db, _ = mocked(p, source.corpus_id)
    meter = cloud_query.Meter(uuid4())
    monkeypatch.setattr(cloud_query, "MAX_POINTS", p.count - 1)
    with pytest.raises(ValueError, match="scope"):
        cloud_query.snapshot(db, source.corpus_id, meter)
    monkeypatch.setattr(cloud_query, "QUERY_SECONDS", -1)
    with pytest.raises(Problem) as error:
        meter.check()
    assert error.value.code == "query_deadline_exceeded"


def test_index_sync_failure_telemetry_never_logs_exception(caplog):
    from veridex.cloud_index import IndexPublisher

    publisher = object.__new__(IndexPublisher)
    publisher.stop = Mock()
    publisher.stop.is_set.side_effect = [False, False, False, True]
    publisher.last_success = 12
    publisher.sync = Mock(side_effect=[RuntimeError("private error text"), (2, 2)])
    with caplog.at_level("INFO", logger="veridex.api"):
        publisher.run()
    records = [json.loads(row.message) for row in caplog.records]
    assert records[0]["ok"] is False
    assert records[1]["ok"] is True and records[1]["restore"] is True
    assert records[1]["published"] == 2
    assert publisher.last_success == 0
    assert "private error text" not in caplog.text


@pytest.mark.parametrize(
    "restore,exists,changed,expected",
    [
        (False, True, False, 0),
        (True, True, False, 1),
        (False, False, False, 1),
        (False, True, True, 1),
    ],
)
def test_idle_publisher_does_not_hold_query_lock_for_db_round_trips(
    monkeypatch, restore, exists, changed, expected
):
    from veridex import cloud_index

    key = uuid4()
    previous = uuid4() if changed else key
    db = Mock()
    db.transaction.return_value = nullcontext()
    db.execute.return_value.fetchall.return_value = [(key, previous)]
    monkeypatch.setattr(cloud_index.psycopg, "connect", lambda *a, **k: nullcontext(db))
    publish = Mock()
    monkeypatch.setattr(cloud_index, "publish", publish)
    publisher = object.__new__(cloud_index.IndexPublisher)
    publisher.dsn = "fixture"
    publisher.index = Mock()
    publisher.index.collection_exists.return_value = exists
    publisher.lock = nullcontext()
    publisher.stop = Mock()
    publisher.stop.is_set.return_value = False
    assert publisher.sync(restore=restore) == (1, expected)
    assert db.transaction.call_count == 1 + expected
    assert publish.call_count == expected
    if expected:
        publish.assert_called_once_with(db, publisher.index, key, previous=previous)
