from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient

from veridex.api.app import Services, create_app
from veridex.api.settings import Settings
from veridex.api.workspace import extract
from veridex.generation import answer

from .test_generation import LINE, QUESTION, TEXT, context


def test_chat_exact_clause_and_abstention():
    result = answer(QUESTION, lambda: context(TEXT), extract)
    assert result.answer == LINE and result.sources[0].key == "0"
    assert (
        answer("Who approved it?", lambda: context(TEXT), extract).status
        == "insufficient"
    )


def test_workspace_authentication_and_missing_index():
    registry = Mock()
    app = create_app(
        Settings(database_url="unused", auth_mode="disabled"),
        Services(registry, Mock(), lambda _: uuid4(), lambda: None, "local"),
    )
    with TestClient(app) as http:
        request = {
            "corpus_id": str(uuid4()),
            "mode": "chat",
            "question": "sensitive prompt",
        }
        assert http.get("/v1/workspace").status_code == 401
        assert http.get(f"/v1/sources/{uuid4()}.{uuid4()}").status_code == 401
        assert http.post("/v1/query", json=request).status_code == 401
        headers = {"Authorization": "Bearer test"}
        for extra in [
            {"actor": str(uuid4())},
            {"question": " "},
            {"question": "a" * 513},
            {"mode": "write"},
        ]:
            error = http.post("/v1/query", headers=headers, json=request | extra)
            assert error.status_code == 422 and "sensitive prompt" not in error.text
        unavailable = http.post("/v1/query", headers=headers, json=request)
        assert (
            unavailable.status_code == 503
            and unavailable.json()["code"] == "index_unavailable"
        )
        assert unavailable.headers["cache-control"] == "no-store"
        assert not registry.mock_calls


def test_preview_rejects_repeatable_read_before_loading_source() -> None:
    db = Mock()
    db.execute.return_value.fetchone.return_value = ("repeatable read",)
    registry = Mock()
    registry.pool.connection.return_value = nullcontext(db)
    registry.transaction.return_value = nullcontext()
    app = create_app(
        Settings(database_url="unused", auth_mode="disabled"),
        Services(registry, Mock(), lambda _: uuid4(), lambda: None, "local"),
    )
    with TestClient(app) as http:
        response = http.get(
            f"/v1/sources/{uuid4()}.{uuid4()}",
            headers={"Authorization": "Bearer test"},
        )
    assert response.status_code == 503
    assert response.json()["code"] == "dependency_unavailable"
    db.execute.assert_called_once_with("SHOW transaction_isolation")
