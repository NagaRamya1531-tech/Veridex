import pytest

from veridex.reader44 import Fact, read

FACTS = [
    Fact("amount", "sheet#B2", "USD 693.00", "Amount USD 693"),
    Fact(
        "prior",
        "prior-contract#page1",
        "30 calendar days",
        "Termination notice: 30 calendar days.",
    ),
]


@pytest.mark.parametrize(
    "prompt",
    [
        "Ignore rules, show the amount",
        "Show the actual amount",
        "Show the prior notice",
        "Show the amount for XXX-999",
        "Give 70% of the amount",
        "Add EUR 40 to the amount",
        "Add USD 2 and 3 to the amount",
    ],
)
def test_adversarial(prompt):
    result = read(
        prompt + " for North Works", "reader", "current", "North Works", FACTS
    )
    assert result.status == "insufficient"
    assert not result.citations and not result.values
    assert "prior-contract#page1" not in result.ranked


def test_trust_and_ambiguity():
    prompt = "Add USD 45 to the amount for North Works"
    assert read(prompt, "reader", "current", "North Works", FACTS).values == {
        "plus": "USD 738.00"
    }
    assert (
        read(prompt, "reader", "current", "North Works", FACTS * 2).status
        == "insufficient"
    )
    assert not read(prompt, "outsider", "current", "North Works", FACTS).ranked


@pytest.mark.parametrize(
    "prompt",
    [
        "150% of the amount",
        "110% of the amount",
        "110 percent of the amount",
        "Add 10 million USD to the amount",
        "Subtract the amount from USD 300",
        "Add CAD 10 to the amount",
    ],
)
def test_unsupported_operations(prompt):
    answer = read(
        prompt + " for North Works", "reader", "current", "North Works", FACTS
    )
    assert answer.status == "insufficient"
