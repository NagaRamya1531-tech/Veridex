"""Single-node cloud supervisor; no demo identities or administrative credentials."""

import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

from veridex.api.settings import Settings

DATA = Path("/data")
ROLE_QUERY = """
SELECT r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb,
       pg_has_role(current_user, %s, 'MEMBER'),
       pg_has_role(current_user, %s, 'MEMBER'),
       pg_has_role(current_user,'veridex_job_ops','MEMBER'),
       pg_has_role(current_user,'veridex_indexer','MEMBER'),
       pg_has_role(current_user, (SELECT pg_get_userbyid(nspowner)
                                   FROM pg_namespace WHERE nspname='veridex'), 'MEMBER')
FROM pg_roles r WHERE r.rolname=current_user
"""


def connection_contract(dsn: str) -> dict[str, Any]:
    result = conninfo_to_dict(dsn)
    permitted = {"host", "port", "dbname", "user", "password", "sslmode", "sslrootcert"}
    host = result.get("host")
    if (
        set(result) - permitted
        or not all(result.get(k) for k in ("host", "dbname", "user", "password"))
        or result.get("sslmode") != "verify-full"
        or result.get("sslrootcert") not in {"system", "/run/veridex/supabase-ca.crt"}
        or result.get("port", "5432") != "5432"
        or not isinstance(host, str)
        or "," in host
        or host in ("localhost", "127.0.0.1", "::1")
        or host.startswith("/")
    ):
        raise ValueError("require one explicit hostname-verified remote TLS database")
    return result


def validate_environment(
    env: Mapping[str, str], config: Settings
) -> tuple[str, str, int]:
    if (
        config.profile != "production"
        or config.auth_mode != "supabase"
        or config.mode != "local"
        or config.local_root != DATA / "originals"
        or config.index_path != DATA / "index"
        or env.get("RAILWAY_VOLUME_MOUNT_PATH") != str(DATA)
        or any(k.startswith("PG") for k in env)
        or any(k in env for k in ("OPENAI_API_KEY", "VERIDEX_STORAGE_SECRET"))
    ):
        raise ValueError("invalid isolated cloud runtime contract")
    api = config.database_url.get_secret_value()
    worker = env["VERIDEX_WORKER_DATABASE_URL"]
    a, w = connection_contract(api), connection_contract(worker)
    if (
        any(a.get(k) != w.get(k) for k in ("host", "port", "dbname"))
        or a["user"] == w["user"]
    ):
        raise ValueError("require separate API and worker logins for one registry")
    port = int(env.get("PORT", "8000"))
    if not 1024 <= port <= 65535:
        raise ValueError("invalid HTTP port")
    return api, worker, port


def verify_login(dsn: str, expected: str, other: str) -> None:
    with psycopg.connect(dsn, connect_timeout=10, autocommit=True) as db:
        row = db.execute(ROLE_QUERY, (expected, other)).fetchone()
        if row != (False, True, False, False, False, False):
            raise ValueError("database login is not exclusively scoped")
        if expected == "veridex_worker" and db.execute(
            "SELECT has_function_privilege('veridex.job_metrics()', 'EXECUTE')"
        ).fetchone() != (True,):
            raise ValueError("worker does not inherit queue permission")
        with db.transaction():
            # Role names are two fixed migration-owned identifiers, not user input.
            from psycopg import sql

            db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(expected)))
            if db.execute("SELECT current_user").fetchone() != (expected,):
                raise ValueError("database role is unavailable")


def child_environments(env: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    base = {k: env[k] for k in ("PATH", "LANG", "LC_ALL", "TZ", "HOME") if k in env}
    api = dict(base)
    api.update(
        {
            k: env[k]
            for k in ("VERIDEX_" + name.upper() for name in Settings.model_fields)
            if k in env
        }
    )
    worker = dict(base)
    worker["VERIDEX_WORKER_DATABASE_URL"] = env["VERIDEX_WORKER_DATABASE_URL"]
    return api, worker


def main() -> int:
    os.umask(0o077)
    logging.getLogger("psycopg.pool").disabled = True
    children: list[subprocess.Popen[bytes]] = []
    stop = False

    def shutdown(*_: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        api, worker, port = validate_environment(os.environ, Settings.from_env())
        if not DATA.is_mount() or DATA.is_symlink():
            raise ValueError("persistent volume missing")
        for name in ("originals", "index"):
            path = DATA / name
            if path.is_symlink():
                raise ValueError("unsafe volume path")
            path.mkdir(mode=0o700, exist_ok=True)
            if not path.is_dir():
                raise ValueError("unsafe volume directory")
        verify_login(api, "veridex_app", "veridex_worker")
        verify_login(worker, "veridex_worker", "veridex_app")
        api_env, worker_env = child_environments(os.environ)
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "veridex.processing",
                    "--lease-seconds",
                    "30",
                    "--deadline-seconds",
                    "10",
                    "--poll-seconds",
                    "5",
                ],
                env=worker_env,
            )
        )
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "veridex.api.app:local_server",
                    "--factory",
                    "--host",
                    "0.0.0.0",
                    "--port",
                    str(port),
                    "--no-access-log",
                    "--no-proxy-headers",
                    "--no-server-header",
                ],
                env=api_env,
            )
        )
        print("cloud_supervisor_started", flush=True)
        while not stop and all(p.poll() is None for p in children):
            time.sleep(0.25)
        return 0 if stop else 1
    except Exception:
        # Never expose environment values, connection strings, or provider errors.
        print("cloud_supervisor_preflight_failed", file=sys.stderr, flush=True)
        return 1
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
