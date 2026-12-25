"""Reproduce M22 hosted synthetic search parity and load checks.

Run only against the authorized isolated synthetic showcase, using fresh
reader/outsider tokens in environment variables (never CLI arguments or Git).
The baseline file contains the three M21 response source ID lists and elapsed
times. No source text, token, question body or raw error is written to reports.
"""

import argparse
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

QUERIES = {
    "workbook": "CR-017 Approved Amount USD October 28",
    "email": "LANTERN-905 inspection note",
    "contract": "CTR-044 supplier agreement",
}
SLO_MS = 5000.0


def source_id(value: str) -> str:
    doc, chunk = value.split(".")
    return f"{UUID(doc)}.{UUID(chunk)}"


def baseline(path: Path) -> dict[str, tuple[str, ...]]:
    raw = json.loads(path.read_text())
    result = {}
    if not isinstance(raw, list) or len(raw) != len(QUERIES):
        raise ValueError("invalid baseline count")
    for row in raw:
        if (
            row["case"] not in QUERIES
            or row["case"] in result
            or row["code"] != 200
            or not math.isfinite(row["ms"])
            or row["ms"] <= 0
        ):
            raise ValueError("invalid baseline row")
        ids = tuple(source_id(s) for s in row["sources"])
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("invalid baseline evidence")
        result[row["case"]] = ids
    return result


def origin(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("exact HTTPS origin required")
    return value.rstrip("/")


def percentile(values: list[float], p: float) -> float:
    if (
        not values
        or not 0 < p <= 1
        or any(not math.isfinite(v) or v < 0 for v in values)
    ):
        raise ValueError("invalid latency sample")
    return sorted(values)[math.ceil(len(values) * p) - 1]


def run(
    http: httpx.Client,
    corpus: UUID,
    reader: str,
    outsider: str,
    expected: dict[str, tuple[str, ...]],
    restricted: str,
    stale: str,
) -> dict[str, Any]:
    token_headers = {"Authorization": f"Bearer {reader}"}
    outsider_headers = {"Authorization": f"Bearer {outsider}"}

    def sample(label: str, concurrency: int) -> dict[str, Any]:
        start = monotonic()
        response = http.post(
            "/v1/query",
            headers=token_headers,
            json={
                "corpus_id": str(corpus),
                "question": QUERIES[label],
                "mode": "search",
            },
        )
        elapsed = round((monotonic() - start) * 1000, 2)
        if response.status_code != 200:
            raise RuntimeError(f"query failed: {label}, status {response.status_code}")
        result = response.json()
        ids = tuple(source_id(x["id"]) for x in result["sources"])
        if result["status"] != "retrieval_only" or ids != expected[label]:
            raise RuntimeError(f"evidence regression: {label}")
        return {
            "case": label,
            "concurrency": concurrency,
            "ms": elapsed,
            "sources": len(ids),
            "trace_id": str(UUID(response.headers["x-trace-id"])),
        }

    # Warm connection (still included in the sequential evidence).
    rows = [sample(label, 1) for _ in range(4) for label in QUERIES]
    start = monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows.extend(pool.map(lambda label: sample(label, 2), list(QUERIES) * 4))
    throughput = round(12 / (monotonic() - start), 3)
    body = {"corpus_id": str(corpus), "question": QUERIES["email"], "mode": "search"}
    probes = {
        "unauthenticated_query": http.post("/v1/query", json=body),
        "outsider_query": http.post("/v1/query", json=body, headers=outsider_headers),
        "restricted_reader": http.get(
            f"/v1/sources/{restricted}", headers=token_headers
        ),
        "restricted_outsider": http.get(
            f"/v1/sources/{restricted}", headers=outsider_headers
        ),
        "stale_reader": http.get(f"/v1/sources/{stale}", headers=token_headers),
    }
    codes = {name: response.status_code for name, response in probes.items()}
    if codes != {
        "unauthenticated_query": 401,
        "outsider_query": 403,
        "restricted_reader": 404,
        "restricted_outsider": 403,
        "stale_reader": 404,
    }:
        raise RuntimeError(f"authorization regression: {codes}")
    if len({row["trace_id"] for row in rows}) != len(rows):
        raise RuntimeError("trace ID reuse")
    sequential = [row["ms"] for row in rows if row["concurrency"] == 1]
    concurrent = [row["ms"] for row in rows if row["concurrency"] == 2]
    return {
        "requests": len(rows),
        "failures": 0,
        "sequential_p50_ms": percentile(sequential, 0.50),
        "sequential_p95_ms": percentile(sequential, 0.95),
        "concurrent_p95_ms": percentile(concurrent, 0.95),
        "concurrent_requests_per_second": throughput,
        "authorization": codes,
        "rows": rows,
        "passed": percentile(sequential, 0.95) <= SLO_MS,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, type=origin)
    parser.add_argument("--corpus", required=True, type=UUID)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--restricted-source", required=True, type=source_id)
    parser.add_argument("--stale-source", required=True, type=source_id)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        reader = os.environ["VERIDEX_SHOWCASE_READER_TOKEN"]
        outsider = os.environ["VERIDEX_SHOWCASE_OUTSIDER_TOKEN"]
        if not reader or not outsider or reader == outsider:
            raise ValueError("independent real identities required")
        with httpx.Client(
            base_url=args.url, timeout=20, follow_redirects=False
        ) as http:
            report = run(
                http,
                args.corpus,
                reader,
                outsider,
                baseline(args.baseline),
                args.restricted_source,
                args.stale_source,
            )
        args.report.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
        if not report["passed"]:
            raise SystemExit("M22 hosted latency target not met")
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"M22 hosted check failed: {type(exc).__name__}") from None
    except RuntimeError as exc:
        # Runtime errors here are fixed diagnostic labels, not response bodies.
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
