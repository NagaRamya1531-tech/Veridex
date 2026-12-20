import json

import pytest

from veridex.context import Passage, order, pack, passages

from . import test_embeddings

encoder = test_embeddings.encoder
source = test_embeddings.source


def test_stable_ranking():
    a, b, c = [
        Passage(i, i, text)
        for i, text in zip(
            "abc", ["budget new", "New budget", "new budget"], strict=True
        )
    ]
    assert order("new budget", [a, b, a, c], False) == [a, b, c]
    assert order("NEW budget", [a, b, a, c], True) == [b, c, a]
    with pytest.raises(ValueError):
        order(" ", [], True)


def test_anchor_dedup(source, encoder):
    items = passages(source)
    assert len(items) == 4
    assert len(set(p.key for p in items.values())) == 1
    first = next(iter(items.values()))
    assert first.anchor.spans[0].locator.anchor.page == 1
    assert first.anchor.publication == source.publication_id
    last = source.chunks[-1]
    last.evidence[0] = last.evidence[0].model_copy(update={"start": 1})
    assert len({p.key for p in passages(source).values()}) == 2


def test_atomic_budget(encoder):
    row = Passage("a", "x", 'USD | Limit\nTeam | 4000 "🧭"')
    exception = Passage("b", "x", "Except for amendments. <|endoftext|>")
    small = Passage("c", "y", "other")
    groups = {"x": [row, exception], "y": [small]}

    def select(tokens, limit=2):
        return pack(
            [row, row, exception, small], groups, encoder, budget=tokens, limit=limit
        )

    result = select(500)
    assert result.items == (row, exception)
    assert [p["text"] for p in json.loads(result.payload)] == [row.text, exception.text]
    assert result.tokens == len(encoder.encode_ordinary(result.payload))
    assert select(result.tokens) == result
    assert select(result.tokens - 1).items == (small,)
    assert select(500, 1).items == (small,)
    assert select(1).tokens == 0
    with pytest.raises(ValueError):
        select(0)


def test_scope_fences_and_source_integrity(source, encoder, monkeypatch):
    from unittest.mock import MagicMock
    from uuid import uuid4

    from veridex import context
    from veridex.chunking.contracts import stable_bytes
    from veridex.retrieval import Hit

    db = MagicMock()
    cursor = db.execute.return_value
    scope = [(source.document_id, uuid4(), "checksum")]
    monkeypatch.setattr(
        context, "search", lambda *a, **kw: [Hit(str(source.chunks[-1].id), 1)]
    )
    rank = MagicMock(wraps=order)
    select = MagicMock(wraps=pack)
    monkeypatch.setattr(context, "order", rank)
    monkeypatch.setattr(context, "pack", select)

    def run(snapshots, digest=source.digest):
        cursor.fetchone.side_effect = [
            ("read committed",),
            (stable_bytes(source).decode(), digest),
        ]
        cursor.fetchall.side_effect = snapshots
        return context.assemble(
            db,
            MagicMock(),
            uuid4(),
            source.corpus_id,
            "budget",
            encoder,
            budget=512,
            rerank=True,
        )

    assert not run([scope, []]).items
    rank.assert_not_called()
    assert not run([scope, scope, []]).items
    select.assert_not_called()
    assert not run([scope, scope, scope, []]).payload
    assert len(run([scope] * 4).items) == 1
    with pytest.raises(ValueError, match="invalid context source"):
        run([scope], "0" * 64)
