import json
import math
from pathlib import Path

import pytest

from veridex.context import Context, Passage
from veridex.evaluation import grade, permitted, vector
from veridex.generation import Answer, Claim

Q = dict(
    access_groups=["finance"],
    corpus_id="meridian",
    version_scope="current",
    restricted_assets=["agreement"],
    answer="64%",
)
P = Passage("report:1", "report", "verified operand")
CTX = Context((P,), "", 1)


def test_permissions():
    asset = dict(corpus_id="meridian", access_group="finance", approval="approved")
    assert permitted(Q, asset)
    assert not permitted(Q, dict(asset, access_group="legal"))
    assert not permitted(Q, dict(asset, corpus_id="public"))
    for state in ("draft", "superseded"):
        old = dict(asset, approval=state)
        assert not permitted(Q, old)
        assert permitted(dict(Q, version_scope="explicit"), old)


def test_vector():
    assert math.hypot(*vector("budget budget")) == pytest.approx(1)
    assert vector("budget") != vector("invoice")


def test_leaks():
    with pytest.raises(ValueError, match="restricted"):
        grade(Q, set(), ["agreement:2"], CTX, Answer("retrieval_only"))
    with pytest.raises(ValueError, match="unsupported"):
        grade(Q, set(), [], CTX, Answer("answered", "64%"))
    fallback = grade(Q, set(), [], CTX, Answer("retrieval_only"))
    assert (
        fallback["withheld"]
        and not fallback["abstained"]
        and fallback["supported"] is None
    )


def test_wrong_answer_and_quote():
    claim = Claim(evidence_id=P.key, quote="made up")
    score = grade(
        Q,
        {P.key},
        [P.key],
        CTX,
        Answer(
            "answered",
            "PRJ-001 2026-Q3 remaining USD 1800000.00, utilization 64.01%",
            (claim,),
        ),
    )
    assert not score["correct"] and not score["supported"]


def test_recorded_coverage():
    data = json.loads(Path("docs/milestones/evidence/M12-v1.json").read_text())
    questions = json.loads(Path("datasets/releases/v0.1.0/questions.json").read_text())[
        "questions"
    ]
    assert len(data["units"]) == 20 and min(data["units"].values()) > 0
    assert len(data["results"]) == 120
    for config in ("dense", "bm25", "hybrid", "rerank"):
        rows = {r["id"]: r for r in data["results"] if r["config"] == config}
        assert rows.keys() == {q["question_id"] for q in questions}
        for q in questions:
            r = rows[q["question_id"]]
            assert r["ms"] > 0 and r["tokens"] <= 2048
            assert len(set(r["context"])) == len(r["context"]) <= 3
            if q["question_id"] in ("remaining", "utilization"):
                assert r["correct"] and r["supported"]
                assert (
                    r["answer"]
                    == "PRJ-001 2026-Q3 remaining USD 1800000.00, utilization 64.00%"
                )
                assert len(r["claims"]) == 2
                assert all(c["evidence_id"] == "horizon-report:1" for c in r["claims"])
            if q["outcome"] != "answerable":
                assert r["withheld"] and not r["claims"]
