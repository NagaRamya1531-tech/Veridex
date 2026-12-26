"""Hosted real-provider acceptance over the public reviewed synthetic corpus."""

import argparse
import json
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import httpx

from veridex.cloud_reliability import origin, source_id

# Independent questions about actual M21 synthetic fixtures, deliberately
# outside M25's fixed question grammar.
CASES = (
    (
        "What termination notice does the latest supplier agreement require?",
        "model",
        "answered",
        ("30 calendar days",),
    ),
    (
        "What action did the facilities team confirm in the ventilation email?",
        "model",
        "answered",
        ("preparatory work",),
    ),
    (
        "What date is the ventilation inspection scheduled for?",
        "model",
        "answered",
        ("November 23, 2026",),
    ),
    ("What is the approved amount for CR-017?", "extractive", "answered", ("500,000",)),
    ("What is the approved amount for CR-999?", "unavailable", "insufficient", ()),
)


def run(http: httpx.Client) -> dict[str, object]:
    head = http.get("/v1/showcase")
    head.raise_for_status()
    assert head.json()["ai_available"] is True
    for bad in (
        {"question": "x"},
        {"question": "x", "synthetic_only": False},
        {"question": "x", "synthetic_only": True, "mode": "chat"},
    ):
        assert http.post("/v1/showcase/generate", json=bad).status_code == 422
    rows = []
    for i, (question, method, status, terms) in enumerate(CASES):
        if 0 < i < 3:
            sleep(61)
        started = monotonic()
        resp = http.post(
            "/v1/showcase/generate", json={"question": question, "synthetic_only": True}
        )
        resp.raise_for_status()
        UUID(resp.headers["x-trace-id"])
        assert resp.headers["cache-control"] == "no-store"
        result = resp.json()
        assert (result["method"], result["status"]) == (method, status), (
            i,
            result["method"],
            result["status"],
            result["reason"],
        )
        assert all(term.casefold() in result["text"].casefold() for term in terms)
        if status == "answered":
            assert result["sources"]
            previews = []
            for s in result["sources"]:
                p = http.get("/v1/showcase/sources/" + source_id(s["id"]))
                p.raise_for_status()
                previews.append(p.json()["text"])
            if method == "model":
                assert all(
                    any(excerpt in p for p in previews)
                    for excerpt in result["text"].split("\n\n")
                )
        else:
            assert not result["sources"]
            assert result["reason"] == "missing_reference"
        rows.append(
            {
                "case": i + 1,
                "method": method,
                "status": status,
                "citations": len(result["sources"]),
                "latency_ms": round((monotonic() - started) * 1000, 2),
            }
        )
    return {"cases": len(rows), "passed": len(rows) == len(CASES), "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    with httpx.Client(
        base_url=origin(args.url), timeout=30, follow_redirects=False
    ) as http:
        report = run(http)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print("M26 HOSTED PROVIDER GATE PASSED")


if __name__ == "__main__":
    main()
