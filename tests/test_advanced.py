import pytest
from tiktoken import Encoding

from veridex.advanced import Snapshot, retrieve
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage
from veridex.retrieval import Mode

SCOPE: Snapshot = {
    "doc": (
        Passage("a", "doc", "CTR-044 termination agreement budget actual"),
        Passage("b", "doc", "CTR-0440 unrelated"),
    )
}


@pytest.fixture(scope="module")
def encoder() -> Encoding:
    return load_tokenizer(VOCAB_PATH)


@pytest.mark.parametrize(
    ("text", "route", "expected"),
    [
        ("CTR-044 termination", "identifier", "bm25"),
        ("Calculate budget", "calculation", "hybrid"),
        ("termination agreement", "hybrid", "hybrid"),
        ("CTR-04", "no_answer", "bm25"),
        ("unavailable forecast", "no_answer", "hybrid"),
    ],
)
def test_routes(encoder: Encoding, text: str, route: str, expected: str) -> None:
    def search(query: str, mode: Mode, scope: Snapshot) -> list[str]:
        assert query.startswith(text) and mode == expected and scope == SCOPE
        if route == "calculation":
            assert "expenditure" in query
        return ["b", "a"]

    result = retrieve(
        text, "adaptive", lambda: SCOPE, search, encoder, limit=2, budget=512
    )
    assert result.route == route and result.attempts == 1
    if route == "identifier":
        assert result.ranked == ("a",)
    if route == "no_answer":
        assert not result.context.items and not result.ranked


def retry_search(query: str, mode: Mode, scope: Snapshot) -> list[str]:
    assert query.startswith("CTR-044 termination 2026-Q3") and scope == SCOPE
    return ["a"] if "agreement" in query else ["b"]


def test_retry(encoder: Encoding) -> None:
    for budget in (1, 512):
        result = retrieve(
            "CTR-044 termination 2026-Q3",
            "corrective",
            lambda: SCOPE,
            retry_search,
            encoder,
            limit=2,
            budget=budget,
        )
        assert result.attempts == 2
        assert bool(result.context.items) == (budget == 512)
        assert result.context.tokens <= budget


@pytest.mark.parametrize("boundary", range(1, 10))
def test_revoke(encoder: Encoding, boundary: int) -> None:
    reads = 0

    def read() -> Snapshot:
        nonlocal reads
        reads += 1
        return SCOPE if reads < boundary else {}

    result = retrieve(
        "CTR-044 termination 2026-Q3",
        "corrective",
        read,
        retry_search,
        encoder,
        limit=2,
        budget=512,
    )
    assert reads == boundary and not result.context.items and not result.ranked


def test_foreign_key(encoder: Encoding) -> None:
    result = retrieve(
        "budget",
        "corrective",
        lambda: SCOPE,
        lambda *_: ["outside"],
        encoder,
        limit=2,
        budget=512,
    )
    assert result.attempts == 1 and not result.context.items and not result.ranked


def test_changed_version_with_same_key(encoder: Encoding) -> None:
    current = dict(SCOPE)

    def replace(query: str, mode: Mode, scope: Snapshot) -> list[str]:
        current["doc"] = (Passage("a", "doc", "replacement budget"),)
        return ["a"]

    result = retrieve(
        "budget", "adaptive", lambda: current, replace, encoder, limit=2, budget=512
    )
    assert result.attempts == 1 and not result.context.items and not result.ranked
