import json

from veridex.api.intent import interpret
from veridex.api.showcase_groq import make_body
from veridex.context import Passage

DOC = "Contract CTR-728 | Project PRJ-983 | Approved"


def test_dynamic_alias_and_premise():
    q = "Does our supplier agreement specify 72 calendar days of notice?"
    plan = interpret(q, (DOC,))
    assert plan.entity_hints == ("CTR-728",)
    assert plan.proposed_days == ("72",)
    assert interpret(q, ()).entity_hints == ()
    assert interpret(q, (DOC, DOC.replace("728", "125"))).entity_hints == ()
    assert interpret(q + " CTR-404", (DOC,)).entity_hints == ("CTR-404",)


def test_opaque_identifiers():
    plan = interpret(
        "For Project Horizon, how much is unspent and what fraction was used?", (DOC,)
    )
    assert plan.fields == ("remaining", "utilization")
    assert plan.entity_hints == ("PRJ-983",)
    assert not interpret("Give 1.5 days notice", ()).proposed_days


def test_request_preserves_hard_constraints():
    q = "Who supplies CTR-728 and what notice applies in 2027-Q4?"
    body, _ = make_body(q, (Passage("key", "title", DOC),))
    sent = json.loads(body["messages"][1]["content"])
    assert sent["question"] == q
    assert sent["constraints"]["references"] == ["CTR-728"]
    assert sent["constraints"]["periods"] == ["2027-Q4"]
    assert sent["advisory_intent"]["fields"] == ["supplier", "notice"]


def test_do_not_replace_unknown_records_or_truncate_premises():
    for ref in ("CTR-9", "CTR-1234567", "ctr 1", "CTR–19"):
        assert not interpret(
            "What notice applies to supplier agreement " + ref + "?", (DOC,)
        ).entity_hints
    assert not interpret(
        "supplier agreement", (DOC, "Heading\nContract CTR-777 | Approved")
    ).entity_hints
    for value in ("1,500", "1/2", "30–60", "30 to 60", "30 - 60", "-6"):
        assert not interpret("require " + value + " days notice", ()).proposed_days
    assert interpret(
        "Does CTR-044 say 60 calendar days notice?", (DOC,)
    ).proposed_days == ("60",)
