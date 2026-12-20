import math
from contextlib import closing
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient

from veridex import retrieval
from veridex.indexing import collection, frequencies
from veridex.retrieval import Candidate, Hit, bm25, dense, rank, rrf

from . import test_indexing

encoder = test_indexing.encoder
source = test_indexing.source
make_build = test_indexing.make_build

ROWS = [
    Candidate("b", [0.0, 1.0], frequencies("notice period")),
    Candidate("a", [1.0, 0.0], frequencies("CTR-044")),
    Candidate("c", [0.0, 1.0], frequencies("notice notice")),
]


def test_dense_exact_and_ties():
    assert dense(ROWS, [1.0, 2.0]) == [Hit("b", 2.0), Hit("c", 2.0), Hit("a", 1.0)]
    for bad in ([0.0, 0.0], [math.nan, 1.0], [1.0]):
        with pytest.raises(ValueError):
            dense(ROWS, bad)


def test_bm25_saturation_and_id():
    assert bm25(ROWS, "CTR-044")[0].key == "a"
    assert bm25(ROWS, "absent") == []
    best, second = bm25(ROWS, "NOTICE notice")
    assert best.key == "c" and second.key == "b"
    assert best.score == pytest.approx(
        math.log(1.6) * 4.4 / (2 + 1.2 * (0.25 + 0.75 * 6 / 7))
    )


def test_fusion():
    x, y, z = Hit("x", 100), Hit("y", 1), Hit("z", 2)
    assert rrf([x, x, y], [z, y]) == [
        Hit("y", 2 / 62),
        Hit("x", 1 / 61),
        Hit("z", 1 / 61),
    ]
    assert rank(ROWS, "notice", [1.0, 0.0], "hybrid")[0].key == "c"
    assert rank(ROWS, "notice", [], "bm25") == bm25(ROWS, "notice")
    with pytest.raises(ValueError):
        rank(ROWS, "abc", [1.0, 0.0], "dense", limit=21)


def test_real_point_readback_and_corruption(source, encoder, monkeypatch):
    build = make_build(source, encoder)
    key = build.manifest.id
    ids = [c.id for c in build.source.chunks]
    with closing(QdrantClient(":memory:")) as client:
        build.stage(client, authorize=lambda: None)
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = ("read committed",)
        db.execute.return_value.fetchall.return_value = [
            (uuid4(), key, len(ids), build.verify(client))
        ]
        monkeypatch.setattr(retrieval, "authorized_ids", lambda *_: ids)

        def run(mode):
            return retrieval.search(
                db, client, uuid4(), uuid4(), source.chunks[0].text, mode
            )

        for mode in ("dense", "bm25", "hybrid"):
            assert run(mode)
        scope = db.execute.return_value.fetchall
        scope.side_effect = [scope.return_value, []]
        assert run("hybrid") == []
        scope.side_effect = None
        client.set_payload(collection(key), {"ordinal": 999}, [str(ids[0])])
        with pytest.raises(ValueError, match="checksum"):
            run("hybrid")
