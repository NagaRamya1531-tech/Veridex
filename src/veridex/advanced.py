"""Offline retrieval policies over trusted, version-bound source units."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from tiktoken import Encoding

from veridex.context import Context, Passage, order, pack
from veridex.retrieval import Mode

Policy = Literal["hybrid", "rerank", "corrective", "adaptive"]
Snapshot = dict[str, tuple[Passage, ...]]
Search = Callable[[str, Mode, Snapshot], list[str]]
ID = re.compile(r"\b[a-z]+-\d+\b", re.I)
FINANCE = re.compile(r"\b(calculate|sum|share|utilization|remaining)\b", re.I)
EMPTY = Context((), "", 0)


@dataclass(frozen=True)
class Trial:
    route: str
    attempts: int
    ranked: tuple[str, ...]
    context: Context


def terms(text: str) -> set[str]:
    return set(re.findall(r"\w{4,}", text.casefold())) - {
        "what",
        "when",
        "which",
        "does",
        "from",
        "with",
        "have",
        "that",
        "this",
        "before",
    }


def retrieve(
    text: str,
    policy: Policy,
    read: Callable[[], Snapshot],
    search: Search,
    encoder: Encoding,
    *,
    limit: int,
    budget: int,
) -> Trial:
    """Search must use only the supplied snapshot, including its fitted model."""
    if not text.strip() or policy not in ("hybrid", "rerank", "corrective", "adaptive"):
        raise ValueError("invalid experiment")
    scope = dict(read())
    index = {p.key: p for group in scope.values() for p in group}
    if len(index) != sum(map(len, scope.values())) or any(
        p.group != k for k, group in scope.items() for p in group
    ):
        raise ValueError("invalid scope")
    attempts = 0

    def denied() -> Trial:
        return Trial("no_answer", attempts, (), EMPTY)

    if not index:
        return denied()
    ids = set(ID.findall(text.casefold()))
    route = "hybrid"
    query = text
    mode: Mode = "hybrid"
    if policy == "adaptive":
        if FINANCE.search(text):
            route = "calculation"
            query += " budget expenditure actual"
        elif ids:
            route = "identifier"
            mode = "bm25"
    for step in range(2):
        if read() != scope:
            return denied()
        attempts += 1
        keys = search(query, mode, scope)
        if read() != scope or not set(keys) <= index.keys() or len(keys) > 10:
            return denied()
        candidates = [index[k] for k in keys]
        if policy in ("adaptive", "corrective") and ids:
            candidates = [
                p for p in candidates if ids <= set(ID.findall(p.text.casefold()))
            ]
        ranked = order(query, candidates, policy != "hybrid")
        if read() != scope:
            return denied()
        ctx = pack(ranked, scope, encoder, budget=budget, limit=limit)
        if read() != scope:
            return denied()
        if policy in ("hybrid", "rerank"):
            break
        words = terms(text)
        overlap = words & terms(" ".join(p.text for p in ctx.items))
        if (
            ctx.items
            and (overlap or (ids and candidates))
            and len(overlap) * 2 >= len(words)
        ):
            break
        if step or policy == "adaptive":
            return denied()
        query = text + (
            " financial position budget actual expenditure"
            if FINANCE.search(text)
            else " project status schedule agreement policy"
        )
    return Trial(route, attempts, tuple(p.key for p in ranked), ctx)
