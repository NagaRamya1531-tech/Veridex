import json
import logging
from unittest.mock import Mock
from uuid import UUID

from fastapi.testclient import TestClient

from veridex.api.app import Services, create_app
from veridex.api.settings import Settings


def test_private_trace_and_dependency_failure(caplog):
    services = Services(
        Mock(), Mock(), Mock(), Mock(side_effect=OSError("private-data")), "local"
    )
    with (
        caplog.at_level(logging.INFO, logger="veridex.api"),
        TestClient(
            create_app(Settings(database_url="unused", auth_mode="disabled"), services)
        ) as client,
    ):
        assert client.get("/healthz").status_code == 200
        failed = client.get(
            "/readyz?x=private-data", headers={"Authorization": "Bearer private-data"}
        )
        assert failed.status_code == 503 and "private-data" not in failed.text
        assert (
            client.post("/v1/query", json={"question": "private-data"}).status_code
            == 401
        )
    messages = [r.message for r in caplog.records if r.name == "veridex.api"]
    assert len(messages) == 3 and "private-data" not in str(messages)
    traces = list(map(json.loads, messages))
    assert (
        traces[1]["trace_id"]
        == failed.headers["x-trace-id"]
        == failed.json()["trace_id"]
    )
    assert len({UUID(t["trace_id"]) for t in traces}) == 3
    assert all(t["duration_ms"] >= 0 for t in traces)


def test_database_dependency_diagnostic_is_safe(caplog):
    from psycopg.errors import InsufficientPrivilege

    services = Services(
        Mock(),
        Mock(),
        Mock(),
        Mock(side_effect=InsufficientPrivilege("private database details")),
        "local",
    )
    with (
        caplog.at_level(logging.WARNING, logger="veridex.api"),
        TestClient(
            create_app(Settings(database_url="unused", auth_mode="disabled"), services)
        ) as client,
    ):
        failure = client.get("/readyz")
    assert failure.status_code == 503
    assert failure.json()["code"] == "dependency_unavailable"
    messages = [r.message for r in caplog.records if r.name == "veridex.api"]
    assert len(messages) == 1
    assert json.loads(messages[0]) == {
        "event": "database_dependency_failed",
        "trace_id": failure.json()["trace_id"],
        "sqlstate": "42501",
    }
    assert "private database details" not in messages[0] + failure.text
