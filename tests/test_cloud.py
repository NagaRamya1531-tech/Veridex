from pathlib import Path

import pytest
from pydantic import SecretStr

from veridex.api.settings import Settings
from veridex.cloud import child_environments, connection_contract, validate_environment

# Mock credentials are not real secrets.
API = "host=db.example.invalid dbname=postgres user=api password=test sslmode=verify-full sslrootcert=system"
WORKER = API.replace("user=api", "user=worker")
INDEXER = API.replace("user=api", "user=indexer")


def config():
    return Settings(
        database_url=SecretStr(API),
        supabase_url="https://db.example.invalid",
        publishable_key=SecretStr("test"),
        public_origin="https://workspace.example.invalid",
        profile="production",
        local_root=Path("/data/originals"),
        index_path=Path("/data/index"),
    )


def env():
    return {
        "RAILWAY_VOLUME_MOUNT_PATH": "/data",
        "VERIDEX_WORKER_DATABASE_URL": WORKER,
        "VERIDEX_INDEX_DATABASE_URL": INDEXER,
        "VERIDEX_DATABASE_URL": API,
        "VERIDEX_PUBLISHABLE_KEY": "test",
        "PORT": "8000",
    }


def test_cloud_configuration():
    assert validate_environment(env(), config()) == (API, WORKER, INDEXER, 8000)
    app, worker = child_environments(env())
    assert "VERIDEX_WORKER_DATABASE_URL" not in app
    assert "VERIDEX_DATABASE_URL" not in worker
    assert "VERIDEX_INDEX_DATABASE_URL" not in worker
    assert app["VERIDEX_INDEX_DATABASE_URL"] == INDEXER
    assert "VERIDEX_PUBLISHABLE_KEY" not in worker


@pytest.mark.parametrize(
    "value",
    [
        API.replace("verify-full", "require"),
        API.replace("sslrootcert=system", ""),
        API.replace("db.example.invalid", "localhost"),
        API + " options='-c role=postgres'",
        API + " hostaddr=127.0.0.1",
        API + " port=6543",
    ],
)
def test_tls_contract(value):
    with pytest.raises(ValueError):
        connection_contract(value)


@pytest.mark.parametrize(
    "update",
    [
        {"VERIDEX_WORKER_DATABASE_URL": API},
        {"VERIDEX_INDEX_DATABASE_URL": WORKER},
        {"RAILWAY_VOLUME_MOUNT_PATH": "/tmp"},
        {"OPENAI_API_KEY": "test"},
        {"PGHOST": "localhost"},
        {"PORT": "80"},
    ],
)
def test_cloud_rejects_unsafe_environment(update):
    with pytest.raises(ValueError):
        validate_environment(env() | update, config())


def test_managed_migrations_preserve_statements_and_scope_owner_grants():
    import runpy

    adapter = runpy.run_path("scripts/cloud_migrations.py")
    for file in sorted(Path("migrations").glob("*.sql")):
        source = file.read_text()
        adapted = adapter["managed_sql"](file)
        roles = adapter["ROLE_GRANTS"].get(file.stem, ())
        assert "WITH INHERIT TRUE" not in source
        if not roles:
            assert adapted == source
            continue
        revokes = "".join(f"REVOKE {role} FROM CURRENT_USER;\n" for role in roles)
        assert adapted.endswith(revokes + "COMMIT;\n")
        for role in roles:
            grant = f"GRANT {role} TO CURRENT_USER;"
            managed = f"GRANT {role} TO CURRENT_USER WITH INHERIT TRUE, SET TRUE;"
            revoke = f"REVOKE {role} FROM CURRENT_USER;"
            assert adapted.count(managed) == 1
            assert adapted.count(revoke) == 1
            if file.stem in adapter["NEEDS_OWNER"]:
                assert adapted.startswith("BEGIN;\n" + managed + "\n")
            source = source.replace(grant + "\n", "").replace(revoke + "\n", "")
            adapted = adapted.replace(managed + "\n", "").replace(revoke + "\n", "")
        assert adapted == source


def test_managed_adapter_rejects_unexpected_role_boundaries(tmp_path):
    import runpy

    adapter = runpy.run_path("scripts/cloud_migrations.py")
    modified = tmp_path / "011_cloud_showcase.sql"
    modified.write_text("BEGIN;\nCOMMIT;\n")
    with pytest.raises(ValueError, match="temporary role boundary"):
        adapter["managed_sql"](modified)


def test_cloud_worker_selects_stage_round_robin():
    from unittest.mock import Mock
    from uuid import uuid4

    from veridex.cloud_worker import CloudQueue
    from veridex.processing.worker import Claim

    cloud = object.__new__(CloudQueue)
    claims = [Claim(uuid4(), uuid4(), 1, uuid4()) for _ in range(2)]
    first, second = Mock(), Mock()
    first.claim.return_value = claims[0]
    second.claim.return_value = claims[1]
    first.process.return_value = ("verified", "succeeded")
    second.process.return_value = ("verified", "succeeded")
    cloud.queues = (first, second)
    cloud.selected, cloud.cursor = {}, 0
    assert cloud.claim(60) == claims[0]
    assert cloud.process(claims[0], 10) == ("verified", "succeeded")
    first.process.assert_called_once_with(claims[0], 10)
    assert cloud.claim(60) == claims[1]
    assert cloud.process(claims[1], 10) == ("verified", "succeeded")
    second.process.assert_called_once_with(claims[1], 10)


def test_cloud_index_rejected_outside_production_contract():
    from fastapi.testclient import TestClient

    from veridex.api.app import create_app

    with pytest.raises(ValueError, match="isolated production"):
        with TestClient(
            create_app(
                config().model_copy(update={"profile": "development"}),
                cloud_index_dsn=INDEXER,
            )
        ):
            pass


@pytest.mark.parametrize("revision", ["b" * 40, "bad", "b" * 41, "b" * 40 + "\n"])
def test_supervisor_passes_only_valid_public_revision_to_api(revision):
    api, worker = child_environments(
        env() | {"RAILWAY_GIT_COMMIT_SHA": revision, "RAILWAY_UNRELATED": "ignored"}
    )
    assert api.get("RAILWAY_GIT_COMMIT_SHA") == (
        revision if len(revision) == 40 else None
    )
    assert "RAILWAY_GIT_COMMIT_SHA" not in worker
    assert "RAILWAY_UNRELATED" not in worker and "RAILWAY_UNRELATED" not in api
