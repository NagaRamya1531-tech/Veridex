"""Verify frozen public evidence and sanitized operator trace correlation.

Never accept raw logs, arbitrary attribute fields, private source text or user
identities. This command does not dispatch provider requests.
"""

import argparse
import json
import math
from pathlib import Path
from typing import Any
from uuid import UUID

from veridex.api import showcase_groq

MANIFEST = Path("apps/web/src/quality-data.json")
PHASES = {"snapshot", "index", "rank", "pack", "release", "total"}
PHASE_FIELDS = {
    "event",
    "trace_id",
    "phase",
    "duration_ms",
    "snapshot_reads",
    "documents",
    "points",
    "ok",
}
REQUEST_FIELDS = {"event", "trace_id", "duration_ms", "method", "status"}


def verify_manifest(data: Any) -> None:
    """Cross-check reported figures with the recorded release evidence."""
    expected = {
        "revision": "m28-public-evidence-v1",
        "verified_on": "2026-12-26",
        "openai": {
            "correct": 24,
            "cases": 24,
            "citation_support": 1.0,
            "query_p95_ms": 1587.181,
            "estimated_usd": "0.01153478",
            "source": "M19",
        },
        "groq_frozen": {
            "correct": 12,
            "cases": 12,
            "model": "openai/gpt-oss-120b",
            "source": "M26",
        },
        "hosted": {
            "provider_cases": 5,
            "provider_correct": 5,
            "model_cases": 3,
            "model_request_ms": [5854.27, 5987.83, 7393.82],
            "exact_cases": 10,
            "exact_correct": 10,
            "conflict_cases": 1,
            "abstention_cases": 1,
            "retrieval_checks": 21,
            "private_before_checks": 22,
            "private_after_checks": 22,
            "ingestion_stages": 6,
            "source": "M27",
        },
        "limits": {
            "calls_per_minute": showcase_groq.MINUTE_CALLS,
            "tokens_per_minute": showcase_groq.MAX_RESERVATION,
            "calls_per_day": showcase_groq.DAILY_CALLS,
            "tokens_per_day": showcase_groq.DAILY_TOKENS,
            "public_concurrency": 1,
        },
    }
    if json.dumps(data, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("Public evidence diverged from reviewed release evidence")


def verify_trace(trace_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Require the exact server-generated ID, bounded counts and fixed schemas."""
    if str(UUID(trace_id)) != trace_id or UUID(trace_id).version != 4:
        raise ValueError("Invalid request trace")
    if not 2 <= len(rows) <= 64:
        raise ValueError("Unexpected trace length")
    requests = []
    phases = []
    for row in rows:
        if not isinstance(row, dict) or row.get("trace_id") != trace_id:
            raise ValueError("Unexpected trace")
        ms = row.get("duration_ms")
        if (
            not isinstance(ms, (float, int))
            or isinstance(ms, bool)
            or not math.isfinite(ms)
            or not 0 <= ms <= 120000
        ):
            raise ValueError("Invalid duration")
        if row.get("event") == "request_finished":
            if (
                set(row) != REQUEST_FIELDS
                or row["method"] != "POST"
                or row["status"] != 200
            ):
                raise ValueError("Unexpected request")
            requests.append(row)
        elif row.get("event") == "cloud_query_phase":
            if (
                set(row) != PHASE_FIELDS
                or not isinstance(row["phase"], str)
                or row["phase"] not in PHASES
                or row["ok"] is not True
            ):
                raise ValueError("Unexpected phase")
            if any(
                type(row[k]) is not int or not 0 <= row[k] <= 100000
                for k in ("snapshot_reads", "documents", "points")
            ):
                raise ValueError("Invalid count")
            phases.append(row)
        else:
            raise ValueError("Unexpected event")
    totals = [row for row in phases if row["phase"] == "total"]
    if (
        len(requests) != 1
        or len(totals) != 1
        or {row["phase"] for row in phases} != PHASES
    ):
        raise ValueError("Incomplete trace")
    if (
        totals[0]["duration_ms"] > requests[0]["duration_ms"]
        or totals[0]["documents"] != 11
        or totals[0]["points"] != 21
    ):
        raise ValueError("Unexpected verified scope or time")
    return {
        "trace_id": trace_id,
        "request_ms": requests[0]["duration_ms"],
        "query_ms": totals[0]["duration_ms"],
        "snapshot_reads": totals[0]["snapshot_reads"],
        "documents": totals[0]["documents"],
        "points": totals[0]["points"],
        "phase_events": len(phases),
        "passed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-file", type=Path)
    parser.add_argument("--trace-id")
    args = parser.parse_args()
    verify_manifest(json.loads(MANIFEST.read_text()))
    print("M28 FROZEN PUBLIC EVIDENCE PASSED (no inference)")
    if args.trace_file is not None:
        if not args.trace_id or args.trace_file.stat().st_size > 65536:
            raise SystemExit("Invalid trace input")
        result = verify_trace(args.trace_id, json.loads(args.trace_file.read_text()))
        print(json.dumps(result, indent=2))
    elif args.trace_id:
        raise SystemExit("Trace file required")


if __name__ == "__main__":
    main()
