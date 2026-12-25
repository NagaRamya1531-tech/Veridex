"""Contract-only artificial report; this test cannot qualify a live provider."""

import copy
import json
from dataclasses import asdict

import pytest

from veridex.provider_evidence import (
    ACCEPTED_COMMIT,
    ACCEPTED_RUN,
    CUMULATIVE,
    ESTIMATED,
    verify_report,
)
from veridex.provider_fixtures import CASES, DOCUMENTS
from veridex.provider_rag import (
    CHAT_MODEL,
    EMBED_MODEL,
    RUN_RESERVATION,
    Row,
    benchmark_digest,
    metrics,
)


def artificial_report():
    lookup = {p.key: p.text for p in DOCUMENTS}
    rows = []
    for case in CASES:
        keys = case.evidence or (DOCUMENTS[0].key,)
        raw = json.dumps(
            {
                "status": case.status,
                "claims": [
                    {"evidence_id": key, "quote": lookup[key]} for key in case.evidence
                ],
            }
        )
        rows.append(
            Row(
                case.key,
                case.status,
                case.status,
                case.evidence,
                case.evidence,
                keys,
                keys,
                keys,
                keys,
                raw,
                1587.181,
                "0.00001",
            )
        )
    return json.loads(
        json.dumps(
            {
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
                "metrics": metrics(rows),
                "rows": [asdict(r) for r in rows],
            }
        )
    )


def test_replay_contract_checks_every_row_and_summary():
    assert verify_report(artificial_report())["correctness"] == 1.0
    original = artificial_report()
    for key, value in (
        ("commit", "other"),
        ("passed", False),
        ("estimated_usd", "0"),
        ("fixture_sha256", "other"),
        ("rows", []),
        ("metrics", {}),
    ):
        altered = original | {key: value}
        with pytest.raises(ValueError):
            verify_report(altered)
    altered = copy.deepcopy(original)
    altered["rows"][0]["raw"] = '{"status":"insufficient","claims":[]}'
    with pytest.raises(ValueError):
        verify_report(altered)
    altered = copy.deepcopy(original)
    altered["rows"][0]["context_ids"] = ["S99"]
    with pytest.raises(ValueError):
        verify_report(altered)
