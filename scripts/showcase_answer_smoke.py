"""Hosted M25 golden questions; read-only and no provider calls."""

import argparse
import json
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx

from veridex.cloud_reliability import origin, source_id

# Expectations are test data, not serving-path answers.
CASES = (
    (
        "What is the approved amount for CR-017?",
        "answered",
        ("500,000",),
        ("CR-017", "500000"),
    ),
    (
        "When was CR-017 approved?",
        "answered",
        ("2026-10-28",),
        ("CR-017", "2026-10-28"),
    ),
    (
        "What is the contract ceiling for CTR-044?",
        "answered",
        ("900,000",),
        ("CTR-044", "900,000"),
    ),
    (
        "Who is the supplier for CTR-044?",
        "answered",
        ("Harborline Ride Systems",),
        ("CTR-044", "Harborline Ride Systems"),
    ),
    (
        "When is LANTERN-905 inspection scheduled?",
        "answered",
        ("November 23, 2026",),
        ("LANTERN-905", "November 23, 2026"),
    ),
    (
        "What did facilities confirm about ZEPHYR-427?",
        "answered",
        ("preparatory work",),
        ("ZEPHYR-427",),
    ),
    (
        "How much did CTR-044 amendment A increase the ceiling?",
        "answered",
        ("50,000", "850,000", "900,000"),
        ("CTR-044", "850,000", "900,000"),
    ),
    (
        "What are the remaining budget and utilization for PRJ-001 in 2026-Q3?",
        "answered",
        ("1800000.00", "64.00%"),
        ("5,000,000", "3,200,000"),
    ),
    (
        "What is the invoice total for INV-072?",
        "conflict",
        ("Conflicting",),
        ("INV-072",),
    ),
    ("What is the approved amount for CR-999?", "insufficient", ("Insufficient",), ()),
)


def run(http: httpx.Client) -> dict[str, object]:
    rows = []
    checked = set()
    for question, status, expected, excerpt in CASES:
        started = monotonic()
        response = http.post("/v1/showcase/answer", json={"question": question})
        response.raise_for_status()
        UUID(response.headers["x-trace-id"])
        if response.headers.get("cache-control") != "no-store":
            raise RuntimeError("Missing no-store")
        result = response.json()
        if result["status"] != status or not all(
            term in result["text"] for term in expected
        ):
            raise RuntimeError(f"Unexpected answer or status: {question}")
        ids = [item["id"] for item in result["sources"]]
        if (
            status == "insufficient"
            and ids
            or status == "answered"
            and not ids
            or status == "conflict"
            and len(ids) < 2
        ):
            raise RuntimeError("Wrong citation count")
        for identifier in ids:
            key = source_id(identifier)
            # Repeat preview only for a new excerpt expectation; avoid hitting
            # the shared 24/minute demo limit.
            if (key, excerpt) in checked:
                continue
            preview = http.get("/v1/showcase/sources/" + key)
            preview.raise_for_status()
            data = preview.json()
            if data["id"] != identifier or not all(
                term in data["text"] for term in excerpt
            ):
                raise RuntimeError("Unexpected cited source")
            checked.add((key, excerpt))
        rows.append(
            {
                "question": question,
                "status": status,
                "sources": len(ids),
                "query_and_preview_ms": round((monotonic() - started) * 1000, 2),
            }
        )
    return {"passed": True, "cases": rows, "provider_calls": 0}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", type=origin, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=30, follow_redirects=False) as http:
        report = run(http)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
