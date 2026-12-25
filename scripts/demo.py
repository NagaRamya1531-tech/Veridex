"""Local-only portfolio process. The release entry point never imports this module."""

import argparse
import fcntl
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Any
from uuid import UUID

import demo_pipeline as pipeline
import httpx
import psycopg
import uvicorn
from demo_answers import ask
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from psycopg_pool import ConnectionPool
from pydantic import SecretStr
from qdrant_client import QdrantClient

from veridex.advanced import FINANCE
from veridex.api.app import Services, create_app
from veridex.api.settings import Settings
from veridex.api.workspace import Question, Result
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore

HOST = "127.0.0.1"
ROOT = Path(".veridex/demo")


def address(port: int) -> str:
    if not 1024 <= port <= 65535 or port == 8000:
        raise ValueError("Use an unprivileged port other than 8000")
    return f"http://{HOST}:{port}"


def identify(token: str) -> UUID:
    if token not in pipeline.ROLES:
        raise Problem(401, "invalid_identity")
    return pipeline.ROLES[token]


def benchmarks() -> dict[str, Any]:
    def read(name: str) -> Any:
        return json.loads(Path(f"docs/milestones/evidence/{name}.json").read_text())

    data = read("M15-v1")
    questions = json.loads(Path("datasets/releases/v0.1.0/questions.json").read_text())
    labels = {q["question_id"]: q["text"] for q in questions["questions"]}
    for row in data["results"]:
        row["question"] = labels[row["id"]]
        expansion = ""
        # Abstention replaces the final route with no_answer after search.
        if (
            row["policy"] == "adaptive"
            and row["calls"] > 0
            and FINANCE.search(row["question"])
        ):
            expansion = " budget expenditure actual"
        elif row["calls"] == 2:
            expansion = (
                " financial position budget actual expenditure"
                if FINANCE.search(row["question"])
                else " project status schedule agreement policy"
            )
        row["reformulation"] = row["question"] + expansion if expansion else "None"
    data["bm25"] = read("M09-lsa-v1")["summary"]["bm25"]
    data["evaluation"] = read("M12-v1")["summary"]
    return dict(data)


def application(
    port: int, services: Services, approvals: ConnectionPool, alive: Event
) -> FastAPI:
    origin = address(port)
    app = create_app(
        Settings(database_url=SecretStr("unused"), auth_mode="disabled"), services
    )
    static = app.router.routes.pop() if app.router.routes[-1].path == "" else None  # type: ignore[attr-defined]

    @app.middleware("http")
    async def local(request: Request, call_next: Any) -> Response:
        if (
            not request.client
            or request.client.host != HOST
            or request.scope["server"] != (HOST, port)
            or request.headers.get("host") != f"{HOST}:{port}"
            or request.headers.get("origin", origin) != origin
            or request.headers.get("sec-fetch-site", "none")
            not in ("none", "same-origin")
        ):
            return Response(status_code=403)
        if (
            request.method == "POST"
            and request.url.path.startswith("/v1/documents")
            and request.headers.get("x-demo-synthetic") != "confirmed"
        ):
            return Response(status_code=403)
        response: Response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def actor(request: Request) -> UUID:
        header = request.headers.get("authorization", "")
        return identify(header[7:] if header.startswith("Bearer ") else "")

    @app.get("/demo")
    def page() -> FileResponse:
        return FileResponse("apps/web/dist/index.html")

    @app.get("/v1/demo/metrics")
    def metrics(request: Request) -> dict[str, Any]:
        if actor(request) == pipeline.ROLES["outsider"]:
            raise Problem(403, "restricted")
        return benchmarks()

    @app.get("/v1/demo/status")
    def status(request: Request) -> dict[str, str]:
        actor(request)
        services.ready()
        return {
            "API": "ready",
            "PostgreSQL": "connected",
            "Qdrant": "available",
            "Worker": "running" if alive.is_set() else "stopped",
            "Network": "loopback only",
        }

    @app.post("/v1/demo/approve/{version}")
    def approve(request: Request, version: UUID) -> dict[str, str]:
        user = actor(request)
        with (
            approvals.connection() as admin,
            services.registry.pool.connection() as db,
            services.registry.transaction(db, user),
        ):
            if not db.execute(
                "SELECT 1 FROM veridex.document_versions WHERE id=%s", (version,)
            ).fetchone() or not pipeline.approve(admin, version, user):
                raise Problem(404, "target_unavailable")
        return {"status": "approved"}

    @app.post("/v1/demo/ask")
    def chat(request: Request, q: Question) -> Result:
        return ask(services, actor(request), q)

    if static:
        app.router.routes.append(static)
    return app


@contextmanager
def database(root: Path) -> Iterator[str]:
    data = root / "pg"
    sock = root.resolve()
    if len(str(sock).encode()) > 84 or not all(
        c.isalnum() or c in "/_-." for c in str(sock)
    ):
        raise SystemExit("Use a shorter checkout path without spaces")
    if not data.exists():
        subprocess.run(
            [
                "initdb",
                "-D",
                str(data),
                "-U",
                "postgres",
                "-A",
                "trust",
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    ctl = ["pg_ctl", "-D", str(data), "-w"]
    if (data / "postmaster.pid").exists():
        raise SystemExit(
            "Existing postmaster.pid. Inspect the demo cluster before recovery."
        )
    subprocess.run(
        [
            *ctl,
            "-o",
            f"-k {sock} -h '' -c log_min_error_statement=panic",
            "-l",
            str(root / "postgres.log"),
            "start",
        ],
        check=True,
    )
    try:
        yield f"host={sock} dbname=postgres"
    finally:
        subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


def migrate(admin: psycopg.Connection) -> None:
    if admin.execute("SELECT to_regnamespace('veridex')").fetchone() == (None,):
        with admin.transaction():
            for migration in sorted(Path("migrations").glob("*.sql")):
                admin.execute(
                    migration.read_text()
                    .strip()
                    .removeprefix("BEGIN;")
                    .removesuffix("COMMIT;")
                )
            admin.execute(
                "CREATE ROLE demo_api LOGIN NOINHERIT; GRANT veridex_app TO demo_api; CREATE ROLE demo_worker LOGIN; GRANT veridex_worker TO demo_worker"
            )


def serve(root: Path, port: int) -> None:
    url = address(port)
    stop = root / "stop"
    stop.unlink(missing_ok=True)
    finished = Event()
    alive = Event()

    def shutdown(*_: object) -> None:
        finished.set()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, shutdown)
    with ExitStack() as stack:
        sock = stack.enter_context(socket.socket())
        sock.bind((HOST, port))
        encoder = load_tokenizer(VOCAB_PATH)
        dsn = stack.enter_context(database(root))
        admin = stack.enter_context(
            psycopg.connect(dsn + " user=postgres", autocommit=True)
        )
        migrate(admin)

        def pool(user: str) -> ConnectionPool:
            return stack.enter_context(
                ConnectionPool(
                    dsn + " user=" + user,
                    min_size=0,
                    max_size=3,
                    kwargs={"autocommit": True},
                )
            )

        app, worker = pool("demo_api"), pool("demo_worker")
        index = QdrantClient(path=str(root / "index"))
        stack.callback(index.close)
        pipeline.seed(admin, app, worker, root, index)
        pipeline.seed_email(admin, app, worker, root, index)

        def ready() -> None:
            with app.connection() as db:
                db.execute("SELECT 1")
            index.get_collections()

        services = Services(
            Registry(app),
            LocalStore(root / "originals"),
            identify,
            ready,
            "local",
            index,
            encoder,
        )
        server = uvicorn.Server(
            uvicorn.Config(
                application(port, services, pool("postgres"), alive),
                host=HOST,
                port=port,
                access_log=False,
                proxy_headers=False,
                log_level="warning",
            )
        )

        def work() -> None:
            alive.set()
            try:
                while not finished.wait(1):
                    pipeline.process(admin, worker, root, index)
            finally:
                alive.clear()

        jobs = Thread(target=work)
        http = Thread(target=server.run, kwargs={"sockets": [sock]})
        jobs.start()
        http.start()
        try:
            while http.is_alive() and not finished.wait(0.25) and not stop.exists():
                if not server.started or (root / "url").exists():
                    continue
                httpx.get(
                    url + "/readyz", trust_env=False, timeout=5
                ).raise_for_status()
                (root / "url").write_text(url)
                print(url + "/demo", flush=True)
                if sys.platform == "darwin" and root == ROOT:
                    subprocess.run(["open", url + "/demo"], check=False)
        finally:
            finished.set()
            server.should_exit = True
            http.join()
            jobs.join()
            (root / "url").unlink(missing_ok=True)
        if not server.started:
            raise SystemExit("API startup failed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "status", "reset", "gate"])
    action = parser.parse_args().action
    os.umask(0o077)
    for key in list(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    if action == "gate":
        from demo_gate import gate

        gate()
        return
    if ROOT.is_symlink() or ROOT.parent.is_symlink():
        raise SystemExit("Unsafe demo directory")
    ROOT.parent.mkdir(exist_ok=True)
    with Path(".veridex/demo.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if action == "reset":
                raise SystemExit("Stop demo first")
            if action == "stop":
                (ROOT / "stop").touch()
                fcntl.flock(lock, fcntl.LOCK_EX)
                print("Stopped")
                return
            if not (ROOT / "url").exists():
                raise SystemExit("Demo starting")
            url = (ROOT / "url").read_text()
            if url != address(int(url.split(":")[-1])):
                raise SystemExit("Invalid runtime address")
            httpx.get(url + "/readyz", trust_env=False).raise_for_status()
            print("Ready", url + "/demo")
            return
        if action in ("stop", "status"):
            print("Stopped")
            return
        marker = ROOT / "m16-owned"
        if ROOT.exists() and (not marker.is_file() or marker.read_text() != "M16"):
            raise SystemExit("Unrecognized directory")
        if action == "reset":
            if (ROOT / "pg/postmaster.pid").exists():
                raise SystemExit("Inspect the demo cluster before reset")
            if (
                ROOT.exists()
                and input("Type RESET to remove only local demo data: ") == "RESET"
            ):
                shutil.rmtree(ROOT)
            return
        if not ROOT.exists():
            ROOT.mkdir(mode=0o700)
            marker.write_text("M16")
        (ROOT / "url").unlink(missing_ok=True)
        serve(ROOT, int(os.environ.get("DEMO_PORT", "8765")))


if __name__ == "__main__":
    main()
