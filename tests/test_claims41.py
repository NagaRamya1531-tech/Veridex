import json
from dataclasses import replace

import pytest

from veridex.api import cloud_query, showcase_groq, workspace

from .test_showcase_answers import passage


def evidence():
    a = passage("Phase A\nInspection: March 4.\nSubject to approval.")
    b = passage("Phase B\n\nHandover: April 7.")
    selections = [
        dict(source="E1", first=1, focus=2, last=3),
        dict(source="E2", first=1, focus=3, last=3),
    ]
    answer = showcase_groq.validate(
        json.dumps(dict(status="answered", selections=selections)), {"E1": a, "E2": b}
    )
    return answer, [workspace.describe(p, "Report", 1) for p in (a, b)]


def test_compose_and_verify_sources():
    result, sources = evidence()
    claims = cloud_query.cited_claims(result, sources)
    assert [c.source_id for c in claims] == [s.id for s in sources]
    assert [c.focus for c in claims] == ["Inspection: March 4.", "Handover: April 7."]
    assert "Subject to approval." in claims[0].support
    assert "\n\n" in claims[1].support
    for bad in (
        sources[::-1],
        sources[:1],
        [
            sources[0].model_copy(update={"id": "other." + result.sources[0].key}),
            sources[1],
        ],
    ):
        with pytest.raises(ValueError):
            cloud_query.cited_claims(result, bad)
    with pytest.raises(ValueError):
        cloud_query.cited_claims(
            replace(result, answer=result.answer + " approved"), sources
        )


@pytest.mark.parametrize("focus", [None, "2", False, 0, 1, 4, 2001])
def test_untrusted_focus(focus):
    with pytest.raises(ValueError):
        showcase_groq.validate(
            json.dumps(
                dict(
                    status="answered",
                    selections=[dict(source="E1", first=2, focus=focus, last=3)],
                )
            ),
            {"E1": passage("header\nanswer\nconditions")},
        )


def test_conflict_and_blank_focal_text():
    result, sources = evidence()
    assert (
        len(cloud_query.cited_claims(replace(result, status="conflict"), sources)) == 2
    )
    with pytest.raises(ValueError):
        showcase_groq.validate(
            json.dumps(
                dict(
                    status="answered",
                    selections=[dict(source="E1", first=1, focus=2, last=3)],
                )
            ),
            {"E1": passage("header\n\nconditions")},
        )
