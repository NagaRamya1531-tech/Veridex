import pytest

from veridex.api.rerank import focus, reorder
from veridex.context import Passage, pack

from . import test_embeddings
from .test_showcase_answers import passage

encoder = test_embeddings.encoder


@pytest.mark.parametrize(
    "query,expected",
    [
        ("workbook C2", "sheet"),
        ("inspection slide", "deck"),
        ("enclosed attachment", "mail"),
        ("Q3 2026", "deck"),
        ("v1", "deck"),
        ("CTR-025 in the workbook", "contract"),
        ("which paragraph", "report"),
        ("what is in the PDF", "contract"),
    ],
)
def test_preference(query, expected):
    types = {
        "deck": {"pptx"},
        "report": {"docx"},
        "contract": {"pdf"},
        "sheet": {"xlsx"},
        "mail": {"eml"},
    }
    hits = [
        Passage(key, key, "CTR-025" if key == "contract" else "common") for key in types
    ]
    ranked = reorder(query, hits, types)
    assert ranked[0].key == expected
    assert sorted(p.key for p in ranked) == sorted(types)


def test_hit_leads_but_entire_group_must_fit(encoder):
    first = passage("Definitions")
    hit = passage("Obligation")
    last = passage("Except on weekends")
    groups = {hit.group: [first, hit, last]}
    ranked = focus("obligation", [hit, first], groups)
    included = pack(ranked, groups, encoder, budget=512, limit=3)
    assert included.items == (hit, first, last)
    assert not pack(ranked, groups, encoder, budget=included.tokens - 1, limit=3).items
    assert not pack(ranked, groups, encoder, budget=512, limit=2).items


def test_no_injection_from_format_metadata():
    only = Passage("x", "approved", "words")
    assert reorder("workbook", [only], {"restricted": {"xlsx"}}) == [only]
