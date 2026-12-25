"""Offline safety checks. Browser and live RLS checks run separately."""

from threading import Event
from unittest.mock import Mock

import httpx
import pytest
from pydantic import SecretStr

from veridex.api.app import create_app, disabled_identity
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Problem


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import demo

    return demo


def test_private_demo(demo):
    for port in (0, 80, 8000, 65536):
        with pytest.raises(ValueError):
            demo.address(port)
    for token in demo.pipeline.ROLES:
        with pytest.raises(Problem):
            disabled_identity(token)
    release = create_app(
        Settings(database_url=SecretStr("unused"), auth_mode="disabled")
    )
    assert not any(route.path.startswith("/v1/demo") for route in release.routes)


@pytest.mark.anyio
async def test_boundary(demo):
    app = demo.application(8765, Mock(), Mock(), Event())
    for client, host, expected in [
        ("127.0.0.1", "127.0.0.1", 200),
        ("192.0.2.1", "127.0.0.1", 403),
        ("127.0.0.1", "0.0.0.0", 403),
    ]:
        transport = httpx.ASGITransport(app=app, client=(client, 34211))
        async with httpx.AsyncClient(
            transport=transport, base_url=f"http://{host}:8765"
        ) as http:
            assert (await http.get("/healthz")).status_code == expected
            assert (
                await http.get("/healthz", headers={"host": "invalid.example"})
            ).status_code == 403
            assert (await http.post("/v1/documents")).status_code == 403
            assert (
                await http.get(
                    "/v1/demo/metrics", headers={"authorization": "Bearer outsider"}
                )
            ).status_code == 403


def test_replay(demo):
    data = demo.benchmarks()
    assert len(data["results"]) == 112
    assert data["summary"]["3/512/corrective"]["coverage"] == 0.25
    assert all(r["question"] and r["calls"] <= 2 for r in data["results"])

    withheld = [
        r
        for r in data["results"]
        if r["policy"] == "adaptive"
        and r["route"] == "no_answer"
        and r["reformulation"].endswith(" budget expenditure actual")
    ]
    assert len(withheld) == 6
    assert {r["id"] for r in withheld} == {
        "remaining",
        "utilization",
        "q3-total",
        "denied-finance",
    }


def test_email_gate_waits_for_committed_index_publication(demo, monkeypatch):
    from uuid import uuid4

    import demo_gate

    from veridex.ingestion.contracts import Receipt

    del demo  # Fixture supplies the scripts import path.
    receipt = Receipt(document_id=uuid4(), version_id=uuid4(), asset_id=uuid4())
    states = iter([("running", False), ("succeeded", False), ("succeeded", True)])
    calls = []

    def transport(request):
        # Polling the search endpoint would race publication and conceal its 404.
        assert request.url.path == "/v1/workspace"
        status, active = next(states)
        calls.append((status, active))
        return httpx.Response(
            200,
            json={
                "documents": [
                    {
                        "id": str(receipt.document_id),
                        "versions": [
                            {
                                "id": str(receipt.version_id),
                                "active": active,
                                "jobs": [
                                    {"stage": "embed_chunk_set", "status": status}
                                ],
                            }
                        ],
                    }
                ]
            },
        )

    monkeypatch.setattr(demo_gate.time, "sleep", lambda _: None)
    with httpx.Client(
        base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(transport)
    ) as owner:
        demo_gate.wait_for_email_version(
            owner, receipt, "embed_chunk_set", require_active=True
        )
    assert calls == [("running", False), ("succeeded", False), ("succeeded", True)]


@pytest.mark.parametrize(
    "failure",
    [
        "unavailable",
        "version_missing",
        "dead_letter",
        "rejected",
        "http_404",
        "timeout",
    ],
)
def test_email_gate_does_not_suppress_lifecycle_failure(demo, monkeypatch, failure):
    from uuid import uuid4

    import demo_gate

    from veridex.ingestion.contracts import Receipt

    del demo
    receipt = Receipt(document_id=uuid4(), version_id=uuid4(), asset_id=uuid4())
    calls = []

    def transport(request):
        assert request.url.path == "/v1/workspace"
        calls.append(request.url.path)
        if failure == "http_404":
            return httpx.Response(404, json={"code": "target_unavailable"})
        status = failure if failure in {"dead_letter", "rejected"} else "succeeded"
        versions = (
            []
            if failure == "version_missing"
            else [
                {
                    "id": str(receipt.version_id),
                    "active": False,
                    "jobs": [{"stage": "embed_chunk_set", "status": status}],
                }
            ]
        )
        return httpx.Response(
            200,
            json={
                "documents": []
                if failure == "unavailable"
                else [{"id": str(receipt.document_id), "versions": versions}]
            },
        )

    monkeypatch.setattr(demo_gate.time, "sleep", lambda _: None)
    if failure == "timeout":
        clock = iter([0.0, 0.1, 46.0])
        monkeypatch.setattr(demo_gate.time, "monotonic", lambda: next(clock))
    expected = (
        httpx.HTTPStatusError
        if failure == "http_404"
        else TimeoutError
        if failure == "timeout"
        else RuntimeError
    )
    with (
        httpx.Client(
            base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(transport)
        ) as owner,
        pytest.raises(expected),
    ):
        demo_gate.wait_for_email_version(
            owner, receipt, "embed_chunk_set", require_active=True
        )
    assert calls == ["/v1/workspace"]


def test_local_demo_chat_has_bounded_deadline_and_no_retry(demo, monkeypatch):
    import demo_gate

    del demo
    calls = []
    body = {"corpus_id": "fixture", "mode": "chat", "question": "contract"}

    def transport(request):
        calls.append(request)
        assert request.url.path == "/v1/demo/ask"
        assert request.extensions["timeout"]["read"] == 20.0
        assert request.extensions["timeout"]["connect"] == 5.0
        if len(calls) in (1, 2):
            return httpx.Response(200, json={"sources": [{"id": "fixture.source"}]})
        if len(calls) == 3:
            return httpx.Response(503)
        raise httpx.ReadTimeout("local gate timed out", request=request)

    with httpx.Client(
        base_url="http://127.0.0.1", transport=httpx.MockTransport(transport)
    ) as client:
        clock = iter([0.0, 6.0])
        with monkeypatch.context() as patch:
            patch.setattr(demo_gate, "time", Mock(monotonic=lambda: next(clock)))
            assert demo_gate.contract_source(client, body) == "fixture.source"
        clock = iter([0.0, 21.0])
        with monkeypatch.context() as patch:
            patch.setattr(demo_gate, "time", Mock(monotonic=lambda: next(clock)))
            with pytest.raises(TimeoutError, match="exceeded deadline"):
                demo_gate.contract_source(client, body)
        with pytest.raises(httpx.HTTPStatusError):
            demo_gate.contract_source(client, body)
        with pytest.raises(httpx.ReadTimeout):
            demo_gate.contract_source(client, body)
    assert len(calls) == 4
