"""Only public Supabase auth configuration can reach the browser."""

from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from veridex.api import browser_auth
from veridex.api.app import Services
from veridex.api.security import CSP
from veridex.api.settings import Settings

from .test_production_identity import production_settings
from .test_public_showcase import fixture_app

ORIGIN = "https://abcdefghijklmnopqrst.supabase.co"
# A noncredential shape fixture; construct it without a live key.
KEY = "sb_publishable_" + "x" * 24


def configured(**overrides):
    return production_settings(
        **{"supabase_url": ORIGIN, "publishable_key": KEY} | overrides
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"profile": "development"},
        {"supabase_url": "https://abcdefghijklmnopqrst.supabase.co.evil.invalid"},
        {"supabase_url": "https://custom.invalid"},
        {"supabase_url": ORIGIN + ":443"},
        {"publishable_key": "sb_secret_" + "x" * 24},
        {"publishable_key": "some.jwt.token"},
        {"publishable_key": "sb_publishable_" + "short"},
        {"publishable_key": KEY + "\n"},
    ],
)
def test_unapproved_origin_or_key_not_disclosed(overrides):
    config = configured(**overrides)
    assert browser_auth.configuration(config) is None
    assert browser_auth.login_csp(config, "/") == CSP


def test_disabled_and_root_only_csp():
    assert (
        browser_auth.configuration(
            Settings(database_url="unused", auth_mode="disabled")
        )
        is None
    )
    config = configured(supabase_url=ORIGIN + "/")
    assert browser_auth.configuration(config).model_dump() == {
        "origin": ORIGIN,
        "publishable_key": KEY,
    }
    csp = browser_auth.login_csp(config, "/")
    assert csp == CSP.replace("connect-src 'self';", f"connect-src 'self' {ORIGIN};", 1)
    for path in ("/showcase", "/v1/auth/browser", "/v1/query", "/assets/index.js"):
        assert browser_auth.login_csp(config, path) == CSP


def test_config_endpoint_no_store_origin_and_no_identity_bypass():
    config = configured()
    identity = Mock(return_value=uuid4())
    registry = Mock()
    deps = Services(registry, Mock(), identity, lambda: None, "local")
    app = fixture_app(config, deps)
    client = TestClient(app)
    response = client.get("/v1/auth/browser")
    assert response.status_code == 200
    assert response.json() == {"origin": ORIGIN, "publishable_key": KEY}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-security-policy"] == CSP
    assert (
        client.get(
            "/v1/auth/browser", headers={"Origin": "https://other.invalid"}
        ).status_code
        == 403
    )
    assert client.get("/v1/workspace").status_code == 401
    assert client.get("/").headers["content-security-policy"] == browser_auth.login_csp(
        config, "/"
    )
    identity.assert_not_called()
    registry.require_access.assert_not_called()
    denied = TestClient(
        fixture_app(configured(publishable_key="sb_secret_" + "x" * 24), deps)
    ).get("/v1/auth/browser")
    assert denied.status_code == 404
    assert "sb_secret_" not in denied.text
