"""Verify the already accepted M19 owner evidence without new paid inference."""

import math
from dataclasses import fields
from decimal import Decimal
from typing import Any

from veridex.provider_fixtures import DOCUMENTS
from veridex.provider_rag import (
    CHAT_MODEL,
    EMBED_MODEL,
    RUN_RESERVATION,
    Row,
    benchmark_digest,
    metrics,
    passed,
    validate_selection,
)

ACCEPTED_COMMIT = "da54efd07fc82c13ddefe8c82a93cb9d43ac4747"
ACCEPTED_RUN = "143674c5-61ef-4126-bc74-a380bac5bade"
ESTIMATED = Decimal("0.01153478")
CUMULATIVE = Decimal("2.8672")
# Requalify any relevant source/dependency change with explicit budget approval.
PROTECTED = (
    "src/veridex/provider_rag.py",
    "src/veridex/provider_fixtures.py",
    "src/veridex/provider_budget.py",
    "src/veridex/embeddings",
    "src/veridex/context.py",
    "src/veridex/retrieval.py",
    "src/veridex/indexing.py",
    "src/veridex/chunking",
    "src/veridex/normalization/contracts.py",
    "scripts/evaluate_provider.py",
    "pyproject.toml",
    "uv.lock",
)


def verify_report(data: Any) -> dict[str, float | int | bool]:
    expected = {
        "revision": "m19-live-v1",
        "commit": ACCEPTED_COMMIT,
        "run_id": ACCEPTED_RUN,
        "fixture_sha256": benchmark_digest(),
        "provider": "openai",
        "embedding_model": EMBED_MODEL,
        "generation_model": CHAT_MODEL,
        "estimated_usd": str(ESTIMATED),
        "reserved_usd": str(RUN_RESERVATION),
        "cumulative_reserved_usd": str(CUMULATIVE),
        "passed": True,
    }
    if not isinstance(data, dict) or any(
        type(data.get(key)) is not type(value) or data[key] != value
        for key, value in expected.items()
    ):
        raise ValueError("accepted live report identity mismatch")
    if set(data) != set(expected) | {"rows", "metrics"} or not isinstance(
        data["rows"], list
    ):
        raise ValueError("invalid live report structure")
    lookup = {p.key: p for p in DOCUMENTS}
    names = {f.name for f in fields(Row)}
    results = []
    total = Decimal(0)
    for raw in data["rows"]:
        if not isinstance(raw, dict) or set(raw) != names:
            raise ValueError("invalid live row structure")
        for field in ("key", "expected_status", "status", "raw", "cost_usd"):
            if type(raw[field]) is not str:
                raise ValueError("invalid live row scalar")
        for field in ("expected", "selected", "bm25", "dense", "hybrid", "context_ids"):
            values = raw[field]
            if (
                not isinstance(values, list)
                or any(type(v) is not str or v not in lookup for v in values)
                or len(values) != len(set(values))
            ):
                raise ValueError("invalid live row evidence IDs")
        for field in ("bm25", "dense", "hybrid"):
            if len(raw[field]) > 10:
                raise ValueError("invalid live ranking length")
        if not 1 <= len(raw["context_ids"]) <= 6 or not set(raw["context_ids"]) <= set(
            raw["hybrid"]
        ):
            raise ValueError("invalid context evidence")
        if (
            type(raw["elapsed_ms"]) not in (int, float)
            or not math.isfinite(raw["elapsed_ms"])
            or raw["elapsed_ms"] < 0
        ):
            raise ValueError("invalid live timing")
        cost = Decimal(raw["cost_usd"])
        if not cost.is_finite() or cost < 0:
            raise ValueError("invalid live usage estimate")
        total += cost
        selected = validate_selection(
            raw["raw"], tuple(lookup[k] for k in raw["context_ids"])
        )
        if (
            selected.status != raw["status"]
            or [c.evidence_id for c in selected.claims] != raw["selected"]
        ):
            raise ValueError("live row citation replay mismatch")
        results.append(
            Row(
                raw["key"],
                raw["expected_status"],
                raw["status"],
                tuple(raw["expected"]),
                tuple(raw["selected"]),
                tuple(raw["bm25"]),
                tuple(raw["dense"]),
                tuple(raw["hybrid"]),
                tuple(raw["context_ids"]),
                raw["raw"],
                raw["elapsed_ms"],
                raw["cost_usd"],
            )
        )
    result = metrics(results)
    if (
        total > ESTIMATED
        or ESTIMATED > RUN_RESERVATION
        or not passed(result)
        or result != data["metrics"]
        or result
        != {
            "cases": 24,
            "bm25_recall_at_10": 1.0,
            "dense_recall_at_10": 1.0,
            "hybrid_recall_at_10": 1.0,
            "context_recall_at_6": 1.0,
            "correctness": 1.0,
            "answerable_correctness": 1.0,
            "citation_support": 1.0,
            "abstention": 1.0,
            "conflict_correctness": 1.0,
            "invalid_responses": 0,
            "query_p95_ms": 1587.181,
        }
    ):
        raise ValueError("accepted live metrics did not replay")
    return result
