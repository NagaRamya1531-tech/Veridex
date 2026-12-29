from unittest.mock import Mock
from uuid import uuid4

import pytest

from veridex.api import cloud_query, financial, workspace
from veridex.api.showcase_answers import public_answer

from . import test_cloud_query
from .test_cloud_query import mocked
from .test_generation import REPORT
from .test_showcase_answers import passage


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("For Horizon Q3 2026, what if we spend another $99.70?", "USD 0.00 remaining"),
        (
            "Can we afford another USD 99.71 for PRJ-001 in 2026-Q3?",
            "USD 0.01 shortfall",
        ),
        (
            "Can we afford another $2 million expense for Project Horizon Q3 2026?",
            "USD 1,999,900.30 shortfall",
        ),
        ("What percentage remains for Horizon Q3 2026?", "99.70%"),
        ("Have we spent more than half for PRJ-001 in 2026-Q3?", "No."),
    ],
)
def test_operations(question, expected):
    item = passage(REPORT)
    result = public_answer(question, (item,))
    assert expected in result.answer
    assert result.sources == (item,)
    assert all(c.quote in item.text for c in result.claims)
    assert "USD 100.00 approved" in result.answer


@pytest.mark.parametrize(
    "cost",
    [
        "$-1",
        "€40",
        "$1.001",
        "$01",
        "$0",
        "$5,00",
        "$2 and $3",
        "$50 per week",
        "$50 for PRJ-002",
    ],
)
def test_reject(cost):
    assert (
        public_answer(
            f"For Horizon Q3 2026, what if we spend {cost}?", (passage(REPORT),)
        ).status
        == "insufficient"
    )


def test_requires_reconciliation():
    q = "What percentage remains for Horizon Q3 2026?"
    assert (
        public_answer(
            q, (passage(REPORT), passage(REPORT.replace("99.70", "80.00")))
        ).status
        == "conflict"
    )
    for scope in ("Horizon Q3", "Horizon Q3 2025", "PRJ-002 Q3 2026"):
        assert (
            public_answer(
                q.replace("Horizon Q3 2026", scope), (passage(REPORT),)
            ).status
            == "insufficient"
        )


@pytest.mark.parametrize(
    "question",
    [
        "How much money would remain for Horizon Q3 2026 after another $200,000 purchase?",
        "For PRJ-001 Q3 2026, what percentage remains after paying $20?",
        "What percentage remains for Horizon Q3 2025?",
        "Have we spent more than half for PRJ-002 Q3 2026?",
        "Can we afford another $50 for Horizon Q3 2026?",
        "Does the approved contract ceiling for CTR-123 match Amendment A?",
        "Does the approved contract ceiling for CTR-044 match Amendment B?",
        "Is the CTR-044 ceiling consistent with Amendment A?",
        "Compare the contract ceilings for CTR-044 and CTR-045",
    ],
)
def test_model_cannot_substitute_a_quote_for_math(loaded, source, encoder, question):
    index, p = loaded
    _, registry = mocked(p, source.corpus_id)
    registry.production = True
    provider = Mock()
    result = cloud_query.query(
        registry,
        uuid4(),
        workspace.Question(
            corpus_id=source.corpus_id, mode="search", question=question
        ),
        index,
        encoder,
        uuid4(),
        public_answer=True,
        groq=provider,
        pinned_scope=cloud_query.scope_sha256((p,)),
    )
    assert result.status == "insufficient"
    provider.select.assert_not_called()


def test_nonfinancial_conditional():
    assert not financial.requires_calculation("What if the contract is cancelled?")


loaded = test_cloud_query.loaded
source = test_cloud_query.source
encoder = test_cloud_query.encoder
