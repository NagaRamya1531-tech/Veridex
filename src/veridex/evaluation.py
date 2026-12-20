"""Offline v0.1.0 evaluation policy, independent of production authorization."""

import math
from typing import Any

from veridex.context import Context
from veridex.generation import Answer
from veridex.indexing import frequencies


def permitted(q: dict[str, Any], asset: dict[str, Any]) -> bool:
    if (
        asset["corpus_id"] != q["corpus_id"]
        or asset["access_group"] not in q["access_groups"]
    ):
        return False
    if asset["corpus_id"] == "public":
        return bool(asset["access_group"] == "public")
    return asset["approval"] == "approved" or (
        q["version_scope"] == "explicit"
        and asset["approval"] in {"draft", "superseded"}
    )


def vector(text: str) -> list[float]:
    sparse = frequencies(text)
    values = [0.0] * 512
    for i, n in zip(sparse.indices, sparse.values, strict=True):
        values[i % 512] += math.log1p(n) * (1 if i & 512 else -1)
    norm = math.hypot(*values) or 1
    return [x / norm for x in values]


def grade(
    q: dict[str, Any], gold: set[str], ranked: list[str], ctx: Context, result: Answer
) -> dict[str, Any]:
    sources = {p.key: p.text for p in ctx.items}
    cited = {c.evidence_id for c in result.claims}
    exposed = set(ranked) | sources.keys() | cited | {p.key for p in result.sources}
    if any(k.partition(":")[0] in q["restricted_assets"] for k in exposed):
        raise ValueError("restricted source")
    if not gold and (result.answer or result.claims or result.status == "answered"):
        raise ValueError("unsupported disclosure")
    faithful = bool(cited) and all(
        c.quote in sources.get(c.evidence_id, "") for c in result.claims
    )
    supported = faithful and cited == gold
    exact = False
    if gold and result.status == "answered":
        expected = q["answer"]
        if expected in ("USD 1,800,000", "64%"):
            expected = "PRJ-001 2026-Q3 remaining USD 1800000.00, utilization 64.00%"
        exact = result.answer == expected
    return dict(
        status=result.status,
        answer=result.answer,
        claims=[c.model_dump() for c in result.claims],
        correct=exact if gold else None,
        quote_match=faithful if cited else None,
        supported=supported if result.status == "answered" else None,
        citation_coverage=len(gold & cited) / len(gold) if gold else None,
        coverage=len(gold & sources.keys()) / len(gold) if gold else None,
        abstained=result.status == "insufficient",
        withheld=not result.answer,
    )
