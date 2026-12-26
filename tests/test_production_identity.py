import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from veridex.api.app import Services, create_app, verify_identity
from veridex.api.security import WindowLimiter
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry


def production_settings(**overrides):
    return Settings.model_validate(
        {
            "database_url": "host=/tmp dbname=postgres user=unused",
            "auth_mode": "supabase",
            "profile": "production",
            "supabase_url": "https://example.invalid",
            "publishable_key": "test-only",
            "public_origin": "https://workspace.example.invalid",
            **overrides,
        }
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"auth_mode": "disabled"},
        {"public_origin": None},
        {"public_origin": "http://workspace.example.invalid"},
        {"public_origin": "https://workspace.example.invalid/path"},
        {"public_origin": "https://workspace.example.invalid?query=1"},
        {"public_origin": "https://someone@workspace.example.invalid"},
        {"public_origin": "https://workspace.example.invalid:99999"},
    ],
)
def test_production_profile_fails_closed(overrides):
    with pytest.raises(ValueError):
        production_settings(**overrides)


def user_record(actor):
    return {
        "id": str(actor),
        "is_anonymous": False,
        "role": "authenticated",
        "aud": "authenticated",
        "email_confirmed_at": "2026-12-24T00:00:00Z",
    }


@pytest.mark.parametrize(
    "override",
    [
        {"is_anonymous": True},
        {"is_anonymous": None},
        {"role": "service_role"},
        {"aud": "anon"},
        {"email_confirmed_at": None},
        {"email_confirmed_at": "invalid"},
        {"email_confirmed_at": "2026-12-24T00:00:00"},
    ],
)
def test_strict_identity_denies_unverified_records(override):
    with httpx.Client(
        base_url="https://example.invalid/auth/v1/",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=user_record(uuid4()) | override)
        ),
    ) as client:
        with pytest.raises(Problem, match="invalid_identity"):
            verify_identity(client, "test-token", production=True)


def test_production_identity_checks_every_request():
    actor = uuid4()
    replies = iter([httpx.Response(200, json=user_record(actor)), httpx.Response(401)])
    seen = []

    def handle(request):
        seen.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer test-token"
        return next(replies)

    with httpx.Client(
        base_url="https://example.invalid/auth/v1/",
        transport=httpx.MockTransport(handle),
    ) as client:
        assert verify_identity(client, "test-token", production=True) == actor
        with pytest.raises(Problem, match="invalid_identity"):
            verify_identity(client, "test-token", production=True)
    assert seen == [("GET", "/auth/v1/user")] * 2


def test_limiter_boundaries_and_global_budget():
    now = [0.0]
    limiter = WindowLimiter(2, global_limit=4, max_keys=2, clock=lambda: now[0])
    assert limiter.admit("a") and limiter.admit("a")
    assert not limiter.admit("a")
    assert limiter.admit("b")
    assert not limiter.admit("c")
    assert limiter.admit("b")
    assert not limiter.admit("b")
    now[0] = 60
    assert limiter.admit("c")
    assert limiter.total == 1


def test_limiter_atomic_under_concurrency():
    limiter = WindowLimiter(10, global_limit=100)
    with ThreadPoolExecutor(max_workers=16) as executor:
        assert sum(executor.map(limiter.admit, ["same"] * 100)) == 10


def test_production_refuses_injected_local_services():
    with pytest.raises(ValueError, match="injected"):
        with TestClient(
            create_app(
                production_settings(),
                Services(Mock(), Mock(), lambda _: uuid4(), lambda: None, "local"),
            )
        ):
            pass


def test_bounded_json_precedes_retrieval():
    services = Services(Mock(), Mock(), lambda _: uuid4(), lambda: None, "local")
    with TestClient(
        create_app(Settings(database_url="unused", auth_mode="disabled"), services)
    ) as client:
        headers = {"Authorization": "Bearer test", "Content-Type": "application/json"}
        assert (
            client.post("/v1/query", headers=headers, content=b" " * 8193).status_code
            == 413
        )
        assert (
            client.post("/v1/query", headers=headers, content=b"not json").status_code
            == 422
        )
        assert (
            client.post(
                "/v1/query", headers={"Authorization": "Bearer test"}, content=b"{}"
            ).status_code
            == 415
        )
    assert not services.registry.mock_calls


@pytest.fixture
def database():
    admin_dsn, app_dsn = (
        os.environ.get(f"VERIDEX_TEST_{r}_DSN") for r in ("ADMIN", "APP")
    )
    if not admin_dsn or not app_dsn:
        pytest.skip("disposable PostgreSQL connection strings were not supplied")
    with (
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=1, max_size=3, kwargs={"autocommit": True}
        ) as pool,
    ):
        yield admin, pool, app_dsn


def test_production_principal_revocation_and_database_isolation(database):
    admin, pool, _ = database
    actor, unadmitted, corpus = uuid4(), uuid4(), uuid4()
    admin.execute(
        "INSERT INTO veridex.corpora VALUES (%s,'synthetic identity','local')",
        (corpus,),
    )
    admin.execute(
        "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true),(%s,%s,true)",
        (corpus, actor, corpus, unadmitted),
    )
    admin.execute(
        "INSERT INTO veridex.production_principals VALUES (%s,true)", (actor,)
    )
    registry = Registry(pool, production=True)
    registry.require_access(actor)
    with pytest.raises(Problem, match="identity_not_admitted"):
        registry.require_access(unadmitted)
    with pool.connection() as db, pytest.raises(Problem, match="identity_not_admitted"):
        with registry.transaction(db, actor):
            assert db.execute(
                "SELECT id FROM veridex.corpora WHERE id=%s", (corpus,)
            ).fetchone() == (corpus,)
            admin.execute(
                "UPDATE veridex.production_principals SET enabled=false WHERE actor_id=%s",
                (actor,),
            )
            assert db.execute("SELECT veridex.actor()").fetchone() == (None,)
            assert (
                db.execute(
                    "SELECT id FROM veridex.corpora WHERE id=%s", (corpus,)
                ).fetchone()
                is None
            )
    with pytest.raises(Problem, match="identity_not_admitted"):
        registry.require_access(actor)
    # Existing development mode is unaffected by production admission.
    with pool.connection() as db, Registry(pool).transaction(db, unadmitted):
        assert db.execute(
            "SELECT id FROM veridex.corpora WHERE id=%s", (corpus,)
        ).fetchone() == (corpus,)
        assert db.execute(
            "SELECT has_table_privilege('veridex.production_principals', 'SELECT')"
        ).fetchone() == (False,)
        assert db.execute(
            "SELECT has_table_privilege('veridex.production_principals', 'UPDATE')"
        ).fetchone() == (False,)


def test_production_api_origin_rate_and_revocation(database, monkeypatch, tmp_path):
    admin, _, dsn = database
    actor, corpus = uuid4(), uuid4()
    admin.execute(
        "INSERT INTO veridex.corpora VALUES (%s,'synthetic browser','local')", (corpus,)
    )
    admin.execute(
        "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)", (corpus, actor)
    )
    admin.execute(
        "INSERT INTO veridex.production_principals VALUES (%s,true)", (actor,)
    )
    calls = []

    def auth(request):
        calls.append(request.url.path)
        assert request.url.path == "/auth/v1/user"
        return httpx.Response(200, json=user_record(actor))

    real_client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(auth), **kwargs),
    )
    config = production_settings(
        database_url=dsn,
        local_root=tmp_path,
        requests_per_peer_minute=4,
        requests_per_actor_minute=2,
    )
    with TestClient(create_app(config)) as client:
        # Exercise a single fixed window regardless of the runner's uptime.
        # The assertions still use the real production admission controls.
        monkeypatch.setattr(client.app.state.peer_limits, "clock", lambda: 1.0)
        monkeypatch.setattr(client.app.state.actor_limits, "clock", lambda: 1.0)
        headers = {"Authorization": "Bearer test-token", "Origin": config.public_origin}
        denied = client.get(
            "/v1/workspace", headers=headers | {"Origin": "https://other.invalid"}
        )
        assert denied.status_code == 403
        assert denied.headers["x-frame-options"] == "DENY"
        assert len(calls) == 0
        allowed = client.get("/v1/workspace", headers=headers)
        assert allowed.status_code == 200
        assert allowed.json()["corpora"] == [
            {"id": str(corpus), "name": "synthetic browser", "upload": False}
        ]
        assert allowed.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in allowed.headers["content-security-policy"]
        assert "max-age" in allowed.headers["strict-transport-security"]
        admin.execute(
            "UPDATE veridex.production_principals SET enabled=false WHERE actor_id=%s",
            (actor,),
        )
        assert client.get("/v1/workspace", headers=headers).status_code == 403
        blocked = client.get(
            "/v1/workspace", headers=headers | {"X-Forwarded-For": "10.0.0.2"}
        )
        assert blocked.status_code == 429
        assert blocked.headers["retry-after"] == "60"
        assert (
            client.get(
                "/v1/workspace", headers=headers | {"X-Forwarded-For": "10.0.0.3"}
            ).status_code
            == 429
        )
        assert (
            client.get(
                "/v1/workspace", headers=headers | {"X-Forwarded-For": "10.0.0.4"}
            ).status_code
            == 429
        )
        assert len(calls) == 4


@pytest.mark.anyio
async def test_unstarted_production_never_admits_request():
    app = create_app(production_settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://workspace.example.invalid",
    ) as client:
        result = await client.get(
            "/v1/workspace", headers={"Authorization": "Bearer test"}
        )
        assert result.status_code == 503
        assert result.json()["code"] == "service_not_initialized"
        assert result.headers["cache-control"] == "no-store"
        assert result.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("role", ["veridex_app", "veridex_indexer", "veridex_job_ops"])
def test_nested_actor_policy_roles_have_only_predicate_access(database, role):
    from psycopg import sql

    admin, _, _ = database
    actor, unadmitted = uuid4(), uuid4()
    admin.execute(
        "INSERT INTO veridex.production_principals VALUES (%s,true)", (actor,)
    )
    with admin.transaction():
        admin.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert admin.execute(
                "SELECT has_table_privilege('veridex.production_principals', %s)",
                (privilege,),
            ).fetchone() == (False,)
        # Both development and production actor checks must remain valid under
        # the actual effective role of existing SECURITY DEFINER functions.
        admin.execute(
            "SELECT set_config('veridex.actor', %s, true)", (str(unadmitted),)
        )
        admin.execute("SELECT set_config('veridex.production', 'off', true)")
        assert admin.execute("SELECT veridex.actor()").fetchone() == (unadmitted,)
        admin.execute("SELECT set_config('veridex.production', 'on', true)")
        assert admin.execute("SELECT veridex.actor()").fetchone() == (None,)
        admin.execute("SELECT set_config('veridex.actor', %s, true)", (str(actor),))
        assert admin.execute("SELECT veridex.actor()").fetchone() == (actor,)
    with admin.transaction():
        admin.execute("SET LOCAL ROLE veridex_worker")
        assert admin.execute(
            "SELECT has_function_privilege('veridex.production_actor_enabled()', 'EXECUTE')"
        ).fetchone() == (False,)
