import pytest

from veridex.api.showcase_answers import public_answer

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
