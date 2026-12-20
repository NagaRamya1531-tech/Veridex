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
