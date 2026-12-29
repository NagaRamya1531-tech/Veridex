from dataclasses import replace

import pytest

from veridex.api.showcase_answers import public_answer
from veridex.extraction.contracts import Page

from .test_showcase_answers import passage

Q = "Does the approved contract ceiling for CTR-123 match Amendment A?"


def agreement(value="1,020.25"):
    return passage(
        f"Contract CTR-123 | Project PRJ-234 | Approved\n2. Contract ceiling: USD {value}"
    )


def amendment(value="1,020.25", previous="950"):
    return passage(
        f"CTR-123 amendment A increases the ceiling from USD {previous} to USD {value}.",
        Page(page=1),
    )


@pytest.mark.parametrize(
    "q",
    [
        Q,
        "Compare the ceiling of CTR-123 with Amendment A",
        "Does CTR-123 Amendment A agree with the contract ceiling?",
    ],
)
def test_reconcile(q):
    a, b = agreement(), amendment()
    result = public_answer(q, (b, a))
    assert result.status == "answered" and result.sources == (a, b)
    assert "USD 70.25" in result.answer
    assert all(
        c.quote in p.text and c.evidence_id == p.key
        for c, p in zip(result.claims, result.sources, strict=True)
    )
    assert (
        "USD 50.00"
        in public_answer(q, (agreement("1,000"), amendment("1,000.00"))).answer
    )


def test_disagreement():
    for items in [
        (agreement("990"), amendment()),
        (agreement(), amendment(), amendment(previous="910")),
        (agreement(), amendment(previous="1,200")),
    ]:
        reply = public_answer(Q, items)
        assert reply.status == "conflict" and reply.sources == items
        assert "USD" not in reply.answer


def test_missing_or_wrong_scope():
    a, b = agreement(), amendment()
    for items in [
        (a,),
        (b,),
        (a, passage(b.text)),
        (a, replace(b, anchor=replace(b.anchor, document=a.anchor.document))),
        (a, replace(b, text=b.text.replace("123", "456"))),
    ]:
        assert public_answer(Q, items).status == "insufficient"
    assert public_answer(Q.replace("123", "456"), (a, b)).status == "insufficient"


def test_repeated_pdf_text_layer_is_one_observation():
    a, b = agreement(), amendment()
    layered = replace(
        b, text=f"Contract amendment\n\n{b.text}\nContract amendment\n{b.text}"
    )
    result = public_answer(Q, (a, layered))
    assert result.status == "answered" and result.sources == (a, layered)
    assert result.claims[1].quote == b.text
    different = replace(b, text=b.text + "\n" + amendment(previous="600").text)
    assert public_answer(Q, (a, different)).status == "insufficient"
