"""Public showcase configuration, pin integrity and HTTP boundary tests."""

import asyncio
from dataclasses import astuple, replace
from pathlib import Path
from threading import RLock
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from veridex.api import cloud_query, public_showcase, workspace
from veridex.api.app import Services, create_app
from veridex.api.security import WindowLimiter
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Problem

from . import test_cloud_query
from .test_cloud_query import mocked
from .test_production_identity import production_settings

source = test_cloud_query.source
encoder = test_cloud_query.encoder
loaded = test_cloud_query.loaded


def config(actor, corpus, pinned):
    return production_settings(
        index_path=Path("/data/index"),
        showcase_actor=actor,
        showcase_corpus=corpus,
        showcase_scope_sha256=pinned,
    )


def fixture_app(settings, services):
    """Test-only ASGI state. Production startup still requires cloud publisher."""
    app = create_app(settings, cloud_index_dsn="fixture-index")
    app.state.settings = settings
    app.state.services = services
    app.state.request_slots = asyncio.Semaphore(8)
    app.state.upload_slots = asyncio.Semaphore(2)
    app.state.showcase_slots = asyncio.Semaphore(1)
    app.state.showcase_limits = WindowLimiter(24, global_limit=24)
    app.state.peer_limits = WindowLimiter(60, global_limit=60)
    app.state.actor_limits = WindowLimiter(45, global_limit=45)
    return app


@pytest.mark.parametrize(
    "overrides",
    [
        {"showcase_actor": None},
        {"showcase_corpus": None},
        {"showcase_scope_sha256": None},
        {"showcase_actor": "00000000-0000-0000-0000-000000000000"},
        {"showcase_scope_sha256": "bad"},
        {"profile": "development"},
        {"index_path": Path("/tmp/index")},
        {"mode": "managed"},
    ],
)
def test_public_config_requires_complete_cloud_boundary(overrides):
    raw = config(uuid4(), uuid4(), "a" * 64).model_dump()
    with pytest.raises(ValueError):
        Settings.model_validate(raw | overrides)


def test_public_unconfigured_and_invalid_startup():
    settings = Settings(database_url="unused", auth_mode="disabled")
    services = Services(Mock(), Mock(), lambda _: uuid4(), lambda: None, "local")
    with TestClient(create_app(settings, services)) as client:
        assert client.get("/v1/showcase").status_code == 404
    with pytest.raises(ValueError, match="cloud index publisher"):
        with TestClient(create_app(config(uuid4(), uuid4(), "a" * 64))):
            pass


def test_pinned_search_refuses_drift_and_generation(loaded, source, encoder):
    index, p = loaded
    pinned = cloud_query.scope_sha256((p,))
    q = workspace.Question(corpus_id=source.corpus_id, mode="search", question="budget")
    actor = uuid4()

    def run(publication, question=q):
        _, registry = mocked(publication, source.corpus_id)
        registry.production = True
        return cloud_query.query(
            registry, actor, question, index, encoder, uuid4(), pinned_scope=pinned
        )

    assert run(p).sources
    for other in (
        replace(p, title="Other publication"),
        replace(p, ordinal=p.ordinal + 1),
        replace(p, payload=p.payload + " "),
        replace(p, version=uuid4()),
        replace(p, digest="0" * 64),
    ):
        with pytest.raises(Problem, match="target_unavailable"):
            run(other)
    with pytest.raises(Problem, match="target_unavailable"):
        run(p, q.model_copy(update={"mode": "chat"}))
    with pytest.raises(Problem, match="target_unavailable"):
        cloud_query.require_scope((), pinned)
    with pytest.raises(Problem, match="target_unavailable"):
        cloud_query.require_scope((p, replace(p, document=uuid4())), pinned)


def test_public_source_and_overview_freshness(loaded, source):
    _, p = loaded
    pinned = cloud_query.scope_sha256((p,))
    actor = uuid4()
    chunk = source.chunks[0].id

    def read(target=None, drift=False):
        db, registry = mocked(p, source.corpus_id)
        registry.production = True
        db.execute.return_value.fetchall.side_effect = [
            [astuple(p)],
            [] if drift else [astuple(p)],
        ]
        return public_showcase.read(
            registry, actor, source.corpus_id, pinned, uuid4(), target
        )

    overview = read()
    assert isinstance(overview, public_showcase.Overview)
    assert overview.passage_count == p.count
    preview = read((p.document, chunk))
    assert isinstance(preview, workspace.Preview)
    assert preview.text and preview.id == f"{p.document}.{chunk}"
    for target in ((uuid4(), chunk), (p.document, uuid4())):
        with pytest.raises(Problem, match="target_unavailable"):
            read(target)
    for target in (None, (p.document, chunk)):
        with pytest.raises(Problem, match="target_unavailable"):
            read(target, drift=True)


def test_public_http_boundary():
    actor, corpus = uuid4(), uuid4()
    settings = config(actor, corpus, "a" * 64)
    registry = Mock()
    registry.production = True
    services = Services(
        registry,
        Mock(),
        lambda _: actor,
        lambda: None,
        "local",
        Mock(),
        Mock(),
        RLock(),
    )
    app = fixture_app(settings, services)
    client = TestClient(app, raise_server_exceptions=True)
    try:
        assert client.get("/v1/workspace").status_code == 401
        assert (
            client.get(
                "/v1/workspace", headers={"Authorization": "Bearer test"}
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/v1/showcase", headers={"Authorization": "Bearer test"}
            ).status_code
            == 404
        )
        denied = client.get("/v1/showcase", headers={"Origin": "https://other.invalid"})
        assert (
            denied.status_code == 403 and denied.headers["cache-control"] == "no-store"
        )
        assert (
            client.post(
                "/v1/showcase/query", json={"question": "x", "actor": str(actor)}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/v1/showcase/query", json={"question": "x", "corpus_id": str(corpus)}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/v1/showcase/query", json={"question": "x", "mode": "chat"}
            ).status_code
            == 422
        )
        assert (
            client.post("/v1/showcase/query", json={"question": " "}).status_code == 422
        )
        assert (
            client.post("/v1/showcase/query", json={"question": "x" * 513}).status_code
            == 422
        )
        assert client.post("/v1/showcase/query", content=b"{}").status_code == 415
        assert (
            client.post(
                "/v1/showcase/query",
                content=b" " * 8193,
                headers={"Content-Type": "application/json"},
            ).status_code
            == 413
        )
        assert client.post("/v1/documents").status_code == 401
        assert client.post("/v1/showcase/documents").status_code in (404, 405)
        app.state.showcase_slots = asyncio.Semaphore(0)
        assert client.get("/v1/showcase").status_code == 503
        app.state.showcase_slots = asyncio.Semaphore(1)
        app.state.showcase_limits = WindowLimiter(1, global_limit=1)
        assert (
            client.get(
                "/v1/showcase", headers={"Authorization": "Bearer test"}
            ).status_code
            == 404
        )
        limited = client.get("/v1/showcase", headers={"X-Forwarded-For": "1.2.3.4"})
        assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
    finally:
        client.close()
    assert not registry.mock_calls


def test_answer_route_reuses_public_boundary():
    actor, corpus = uuid4(), uuid4()
    settings = config(actor, corpus, "a" * 64)
    registry = Mock()
    registry.production = True
    services = Services(
        registry,
        Mock(),
        lambda _: actor,
        lambda: None,
        "local",
        Mock(),
        Mock(),
        RLock(),
    )
    app = fixture_app(settings, services)
    client = TestClient(app)
    try:
        path = "/v1/showcase/answer"
        for extra in (
            {"actor": str(actor)},
            {"corpus_id": str(corpus)},
            {"mode": "chat"},
        ):
            assert (
                client.post(path, json={"question": "budget", **extra}).status_code
                == 422
            )
        assert client.post(path, json={"question": "x" * 513}).status_code == 422
        assert client.post(path, json={"question": " "}).status_code == 422
        assert (
            client.post(
                path, json={"question": "x"}, headers={"Authorization": "Bearer test"}
            ).status_code
            == 404
        )
        denied = client.post(
            path, json={"question": "x"}, headers={"Origin": "https://other.invalid"}
        )
        assert (
            denied.status_code == 403 and denied.headers["cache-control"] == "no-store"
        )
        assert (
            client.post(
                path, content=b" " * 8193, headers={"Content-Type": "application/json"}
            ).status_code
            == 413
        )
        app.state.showcase_slots = asyncio.Semaphore(0)
        assert client.post(path, json={"question": "x"}).status_code == 503
        app.state.showcase_slots = asyncio.Semaphore(1)
        app.state.showcase_limits = WindowLimiter(1, global_limit=1)
        assert (
            client.get(
                "/v1/showcase", headers={"Authorization": "Bearer test"}
            ).status_code
            == 404
        )
        assert client.post(path, json={"question": "x"}).status_code == 429
    finally:
        client.close()
    assert not registry.mock_calls


def test_groq_settings_reject_unconfirmed_enablement():
    raw = config(uuid4(), uuid4(), "a" * 64).model_dump()
    assert not Settings.model_validate(
        raw | {"showcase_groq_key": "fixture"}
    ).showcase_groq_free_confirmed
    with pytest.raises(ValueError, match="Groq requires"):
        Settings.model_validate(raw | {"showcase_groq_free_confirmed": True})
    enabled = Settings.model_validate(
        raw | {"showcase_groq_free_confirmed": True, "showcase_groq_key": "fixture"}
    )
    assert enabled.showcase_groq_free_confirmed
    assert "fixture" not in repr(enabled.showcase_groq_key)
    with pytest.raises(ValueError, match="Groq requires"):
        Settings.model_validate(
            {
                "database_url": "unused",
                "auth_mode": "disabled",
                "showcase_groq_free_confirmed": True,
                "showcase_groq_key": "fixture",
            }
        )


def test_generate_route_requires_consent_and_exact_public_boundary():
    actor, corpus = uuid4(), uuid4()
    registry = Mock()
    registry.production = True
    provider = Mock()
    services = Services(
        registry,
        Mock(),
        lambda _: actor,
        lambda: None,
        "local",
        Mock(),
        Mock(),
        RLock(),
    )
    path = "/v1/showcase/generate"
    # Exercise the injected isolated ASGI state without starting cloud services.
    app = fixture_app(config(actor, corpus, "a" * 64), services)
    client = TestClient(app)
    try:
        body = {"question": "What notice applies?", "synthetic_only": True}
        assert client.post(path, json=body).status_code == 404
        app.state.services = replace(services, groq=provider)
        for data in (
            {"question": "x"},
            body | {"synthetic_only": False},
            body | {"synthetic_only": 1},
            body | {"synthetic_only": "true"},
            body | {"actor": str(actor)},
            body | {"corpus_id": str(corpus)},
            body | {"mode": "chat"},
        ):
            assert client.post(path, json=data).status_code == 422
        assert (
            client.post(
                path, json=body, headers={"Authorization": "Bearer test"}
            ).status_code
            == 404
        )
        assert (
            client.post(
                path, json=body, headers={"Origin": "https://outside.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                path, content=b" " * 8193, headers={"Content-Type": "application/json"}
            ).status_code
            == 413
        )
    finally:
        client.close()
    assert not registry.mock_calls and not provider.mock_calls


def test_generate_requires_pin_before_dispatch(loaded, source, encoder):
    index, p = loaded
    q = workspace.Question(
        corpus_id=source.corpus_id, mode="search", question="What does the record say?"
    )
    provider = Mock()
    for pin in (None, "0" * 64):
        _, registry = mocked(p, source.corpus_id)
        registry.production = True
        with pytest.raises(Problem, match="target_unavailable"):
            cloud_query.query(
                registry,
                uuid4(),
                q,
                index,
                encoder,
                uuid4(),
                pinned_scope=pin,
                public_answer=True,
                groq=provider,
            )
    assert not provider.mock_calls


@pytest.mark.parametrize("revoke", [False, True])
def test_generate_revalidates_scope_after_provider(loaded, source, encoder, revoke):
    from veridex import generation
    from veridex.api import showcase_groq

    index, p = loaded
    db, registry = mocked(p, source.corpus_id)
    registry.production = True
    q = workspace.Question(
        corpus_id=source.corpus_id, mode="search", question="What does the record say?"
    )
    provider = Mock()

    def select(question, items, tokenizer, fresh, trace):
        assert question == q.question and tokenizer is encoder and items
        fresh()
        if revoke:
            db.execute.return_value.fetchall.return_value = []
        return showcase_groq.Outcome(
            generation.Answer(
                "answered",
                items[0].text.splitlines()[0],
                claims=(
                    showcase_groq.SelectedClaim(
                        first=1,
                        focus=1,
                        last=1,
                        evidence_id=items[0].key,
                        quote=items[0].text.splitlines()[0],
                    ),
                ),
                sources=items[:1],
            ),
            "selected",
            True,
        )

    provider.select.side_effect = select

    def run():
        return cloud_query.query(
            registry,
            uuid4(),
            q,
            index,
            encoder,
            uuid4(),
            pinned_scope=cloud_query.scope_sha256((p,)),
            public_answer=True,
            groq=provider,
        )

    if revoke:
        with pytest.raises(Problem, match="target_unavailable"):
            run()
    else:
        result = run()
        assert isinstance(result, workspace.AIResult)
        assert result.method == "model" and result.status == "answered"
        assert result.claims[0].source_id == result.sources[0].id
        assert result.sources
    provider.select.assert_called_once()
