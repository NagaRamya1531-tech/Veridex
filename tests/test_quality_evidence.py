"""Public metrics and trace schema cannot silently leak or inflate evidence."""

import json
from copy import deepcopy
from uuid import uuid4

import pytest

from scripts.quality_evidence import MANIFEST, PHASES, verify_manifest, verify_trace


def test_frozen_evidence_and_quota():
    data = json.loads(MANIFEST.read_text())
    verify_manifest(data)
    for group, field, value in [
        ("openai", "cases", 25),
        ("hosted", "exact_correct", 11),
        ("limits", "calls_per_day", 999),
        ("groq_frozen", "model", "unexpected"),
    ]:
        changed = deepcopy(data)
        changed[group][field] = value
        with pytest.raises(ValueError):
            verify_manifest(changed)


def fixture():
    trace = str(uuid4())
    phases = [
        {
            "event": "cloud_query_phase",
            "trace_id": trace,
            "phase": phase,
            "duration_ms": 1.0,
            "snapshot_reads": 5,
            "documents": 11,
            "points": 21,
            "ok": True,
        }
        for phase in sorted(PHASES)
    ]
    request = {
        "event": "request_finished",
        "trace_id": trace,
        "duration_ms": 3.0,
        "method": "POST",
        "status": 200,
    }
    return trace, [request, *phases]


def test_trace_correlation_accepts_only_expected_fields_and_scope():
    trace, rows = fixture()
    assert verify_trace(trace, rows)["passed"]
    assert verify_trace(trace, rows)["documents"] == 11


@pytest.mark.parametrize(
    "field,value",
    [
        ("question", "synthetic text"),
        ("actor", "private actor"),
        ("trace_id", str(uuid4())),
        ("ok", False),
        ("phase", "unknown"),
        ("duration_ms", float("nan")),
        ("documents", -1),
        ("points", True),
    ],
)
def test_trace_rejects_unexpected_or_invalid_fields(field, value):
    trace, rows = fixture()
    rows[1][field] = value
    with pytest.raises(ValueError):
        verify_trace(trace, rows)


def test_trace_requires_request_and_all_phases():
    trace, rows = fixture()
    with pytest.raises(ValueError):
        verify_trace(trace, rows[:-1])
    with pytest.raises(ValueError):
        verify_trace(trace, rows[1:])
    with pytest.raises(ValueError):
        verify_trace(trace, rows + [rows[0]])


def test_hosted_capture_correlates_independent_preview_without_provider():
    import httpx

    from scripts.showcase_trace_smoke import run

    trace, preview_trace = str(uuid4()), str(uuid4())
    doc, chunk = str(uuid4()), str(uuid4())
    source = f"{doc}.{chunk}"
    requests = []

    def respond(request):
        requests.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(
                200,
                headers={"x-trace-id": trace, "cache-control": "no-store"},
                json={"status": "retrieval_only", "sources": [{"id": source}]},
            )
        return httpx.Response(
            200,
            headers={"x-trace-id": preview_trace, "cache-control": "no-store"},
            json={"id": source, "text": "Synthetic fixture"},
        )

    with httpx.Client(
        base_url="https://example.invalid", transport=httpx.MockTransport(respond)
    ) as http:
        report = run(http)
    assert report["trace_id"] == trace and report["provider_calls"] == 0
    assert requests == [
        ("POST", "/v1/showcase/query"),
        ("GET", "/v1/showcase/sources/" + source),
    ]
