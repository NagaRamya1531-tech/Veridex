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
