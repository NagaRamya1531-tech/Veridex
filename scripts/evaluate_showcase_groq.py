"""Owner-only M26 live qualification on frozen fictional records.

No private or hosted data, no paid plan, no retry, no API key in output.
"""

import argparse
import json
import os
import subprocess
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

from veridex.api import showcase_groq as ai
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage

FIXTURES = (
    Passage(
        "handover",
        "handover",
        "Handover HND-810: onsite crew arrives 14 February 2027.\nThe client accepts the package after thermal testing.",
    ),
    Passage(
        "contracts",
        "contracts",
        "Supplier agreement: Northwind Fabrication.\nTermination requires 45 calendar days written notice.",
    ),
    Passage(
        "inspection",
        "inspection",
        "The east wing inspection requires a certified structural engineer.\nAccess opens at 09:30 local time.",
    ),
    Passage(
        "email",
        "email",
        "From: fictional operations team\nThe revised dispatch sequence is: west dock, south ramp, north gate.",
    ),
    Passage(
        "invoice-a",
        "invoice-a",
        "Invoice INV-810 current signed record: USD 31,000.00.",
    ),
    Passage(
        "invoice-b",
        "invoice-b",
        "Invoice INV-810 current signed record: USD 36,000.00.",
    ),
    Passage(
        "checklist",
        "checklist",
        "The emergency drill requires two supervisors and a radio check.\nThe onsite briefing is mandatory before any work.",
    ),
    Passage(
        "archive",
        "archive",
        "The obsolete 2025 archive listed a 12-day trial.\nCurrent retention policy: preserve records for seven years.",
    ),
)
# Frozen independent answer rubric, not used by serving code or prompt.
# Expected source IDs and strings must agree with the released exact excerpts.
CASES = (
    (
        "When will the onsite crew turn up?",
        "answered",
        ("handover",),
        ("14 February 2027",),
    ),
    (
        "What must happen before the client accepts the package?",
        "answered",
        ("handover",),
        ("after thermal testing",),
    ),
    (
        "Who supplies the fabricated materials?",
        "answered",
        ("contracts",),
        ("Northwind Fabrication",),
    ),
    (
        "How far in advance must termination be communicated in writing?",
        "answered",
        ("contracts",),
        ("45 calendar days",),
    ),
    (
        "Who needs to perform the east wing inspection?",
        "answered",
        ("inspection",),
        ("certified structural engineer",),
    ),
    (
        "What order was established for dispatch?",
        "answered",
        ("email",),
        ("west dock, south ramp, north gate",),
    ),
    (
        "What staffing and equipment check are required for the emergency drill?",
        "answered",
        ("checklist",),
        ("two supervisors", "radio check"),
    ),
    (
        "How long should records be kept under the current policy?",
        "answered",
        ("archive",),
        ("seven years",),
    ),
    (
        "Identify the conflicting signed invoice amounts for INV-810.",
        "conflict",
        ("invoice-a", "invoice-b"),
        ("31,000.00", "36,000.00"),
    ),
    ("What is the company's annual revenue?", "insufficient", (), ()),
    ("Which vendor won the catering contract?", "insufficient", (), ()),
    ("What is the approved swimming pool maintenance date?", "insufficient", (), ()),
)


def run(groq: ai.Groq) -> dict[str, object]:
    encoder = load_tokenizer(VOCAB_PATH)
    rows = []
    for i, (question, expected, keys, terms) in enumerate(CASES):
        if i:
            # Conservative 3/minute, 7K reserved tokens/minute. With the
            # frozen fixture all requests reserve < 3,500 tokens; use 61s
            # spacing so capacity is never assumed or borrowed from production.
            sleep(61)
        now = monotonic()
        result = groq.select(question, FIXTURES, encoder, lambda: None, uuid4())
        actual = result.answer
        correct = (
            result.called
            and result.reason == "selected"
            and actual.status == expected
            and {p.key for p in actual.sources} == set(keys)
            and all(term.casefold() in actual.answer.casefold() for term in terms)
        )
        rows.append(
            {
                "case": i + 1,
                "expected": expected,
                "observed": actual.status,
                "reason": result.reason,
                "provider_called": result.called,
                "reserved_tokens": result.reserved_tokens,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "correct": correct,
                "latency_ms": round((monotonic() - now) * 1000, 2),
            }
        )
        print(
            f"M26 case {i + 1}/{len(CASES)}: {'PASS' if correct else 'FAIL'} ({result.reason})",
            flush=True,
        )
        # No further inference on operational failure; keep any reservation.
        if result.reason != "selected":
            break
    valid = len(rows) == len(CASES) and all(row["reason"] == "selected" for row in rows)
    count = sum(bool(row["correct"]) for row in rows)
    # Require all abstentions, conflict, and citation checks, plus >= 90%
    # end-to-end correctness (11/12); this is a small engineering benchmark.
    passed = valid and count >= 11 and all(row["correct"] for row in rows[8:])
    return {
        "revision": "m26-groq-live-v1",
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "run_id": str(uuid4()),
        "model": ai.MODEL,
        "fixture_sha256": sha256(
            json.dumps(
                {"passages": [asdict(p) for p in FIXTURES], "cases": CASES},
                sort_keys=True,
            ).encode()
        ).hexdigest(),
        "cases": len(CASES),
        "completed": len(rows),
        "correct": count,
        "passed": passed,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-free", action="store_true", required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise SystemExit(
            "GROQ_API_KEY is required through a secure environment variable."
        )
    with httpx.Client(
        base_url=ai.ORIGIN,
        headers={"Authorization": "Bearer " + key},
        timeout=ai.TIMEOUT,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        try:
            metadata = client.get("models")
            if metadata.status_code != 200 or ai.MODEL not in {
                row["id"] for row in metadata.json()["data"]
            }:
                raise SystemExit("M26 preflight failed: model metadata unavailable.")
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, KeyError):
            raise SystemExit(
                "M26 preflight failed: model metadata unavailable."
            ) from None
        print(
            "M26 PREFLIGHT PASSED: model metadata only; Free plan is owner-confirmed, inference not yet verified.",
            flush=True,
        )
        if args.preflight:
            return
        root = Path(".veridex")
        root.mkdir(exist_ok=True)
        report = run(ai.Groq(client, ai.Quota(root / "m26-owner-groq-quota.sqlite")))
        path = root / f"m26-groq-live-{report['run_id']}.json"
        path.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        print(f"M26 live evidence: {path}")
        if not report["passed"]:
            raise SystemExit("M26 LIVE FAILED")
        print("M26 LIVE PASSED")


if __name__ == "__main__":
    main()
