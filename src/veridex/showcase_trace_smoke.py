"""Capture a real public retrieval trace and validate one source, no inference."""

import argparse
import json
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx

from veridex.cloud_reliability import origin, source_id


def run(http: httpx.Client) -> dict[str, object]:
    started = monotonic()
    response = http.post("/v1/showcase/query", json={"question": "budget"})
    elapsed = round((monotonic() - started) * 1000, 2)
    response.raise_for_status()
    trace = UUID(response.headers["x-trace-id"])
    result = response.json()
    if (
        trace.version != 4
        or response.headers.get("cache-control") != "no-store"
        or result["status"] != "retrieval_only"
        or not result["sources"]
    ):
        raise ValueError("Unexpected retrieval boundary")
    item = result["sources"][0]
    preview = http.get("/v1/showcase/sources/" + source_id(item["id"]))
    preview.raise_for_status()
    if preview.json()["id"] != item["id"] or not preview.json()["text"].strip():
        raise ValueError("Unverified source preview")
    if (
        UUID(preview.headers["x-trace-id"]) == trace
        or preview.headers.get("cache-control") != "no-store"
    ):
        raise ValueError("Unexpected preview trace")
    return {
        "trace_id": str(trace),
        "http_status": response.status_code,
        "query_ms": elapsed,
        "sources": len(result["sources"]),
        "provider_calls": 0,
        "passed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", type=origin, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=30, follow_redirects=False) as http:
        result = run(http)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    print("M28 HOSTED TRACE CAPTURE PASSED (operator log correlation required)")


if __name__ == "__main__":
    main()
