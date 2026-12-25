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


def test_query_discards_evidence_if_publication_scope_changes(monkeypatch):
    from veridex import context as retrieval_context
    from veridex.chunking.contracts import EvidenceSpan
    from veridex.extraction.contracts import Email
    from veridex.normalization.contracts import SourceLocator

    corpus, doc, version, key, actor = (uuid4() for _ in range(5))
    anchor = retrieval_context.Anchor(
        corpus,
        doc,
        version,
        uuid4(),
        uuid4(),
        (
            EvidenceSpan(
                element_id=uuid4(),
                locator=SourceLocator(
                    extraction_id=uuid4(),
                    element_index=0,
                    anchor=Email(
                        message_id="<notice@example.invalid>",
                        thread_id="<notice@example.invalid>",
                        part="1",
                    ),
                ),
                field="text",
                start=0,
                end=22,
            ),
        ),
    )
    evidence = retrieval_context.Context(
        (
            retrieval_context.Passage(
                str(key), "mail", "Synthetic email evidence", anchor
            ),
        ),
        "",
        0,
    )
    empty = retrieval_context.Context((), "", 0)
    db = Mock()
    db.execute.return_value.fetchone.side_effect = [
        (corpus,),
        ("Synthetic mail", 1),
        (corpus,),
        ("Synthetic mail", 1),
    ]
    registry = Mock()
    registry.pool.connection.return_value = nullcontext(db)
    registry.transaction.return_value = nullcontext()
    fake_load = Mock(side_effect=[evidence, empty, evidence, evidence])
    monkeypatch.setattr(retrieval_context, "assemble", fake_load)
    app = create_app(
        Settings(database_url="unused", auth_mode="disabled"),
        Services(
            registry, Mock(), lambda _: actor, lambda: None, "local", Mock(), Mock()
        ),
    )
    with TestClient(app) as http:
        request = {
            "corpus_id": str(corpus),
            "mode": "search",
            "question": "Synthetic email",
        }
        headers = {"Authorization": "Bearer test"}
        failure = http.post("/v1/query", json=request, headers=headers)
        assert (
            failure.status_code == 404
            and failure.json()["code"] == "target_unavailable"
        )
        assert (
            "Synthetic email evidence" not in failure.text
            and str(key) not in failure.text
        )
        success = http.post("/v1/query", json=request, headers=headers)
        assert success.status_code == 200
        assert success.json()["sources"][0]["id"] == f"{doc}.{key}"
    assert fake_load.call_count == 4
