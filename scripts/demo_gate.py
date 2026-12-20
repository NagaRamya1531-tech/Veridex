"""One disposable demo cluster at a time. Fail on missing browser or incomplete seed."""

import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkdtemp

import httpx
import psycopg
from demo_pipeline import ROLES


@contextmanager
def running(root: Path) -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from demo import serve,Path; import sys; serve(Path(sys.argv[1]),int(sys.argv[2]))",
            str(root),
            str(port),
        ],
        env={**os.environ, "PYTHONPATH": "scripts"},
    )
    try:
        for _ in range(900):
            if process.poll() is not None:
                raise RuntimeError("demo exited before readiness")
            if (root / "url").exists():
                yield f"http://127.0.0.1:{port}"
                return
            time.sleep(0.2)
        raise TimeoutError("startup")
    finally:
        (root / "stop").touch()
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            (root / "preserve").touch()
            raise
        if code != 0 or (root / "pg/postmaster.pid").exists():
            raise RuntimeError("unclean shutdown")


def gate() -> None:
    root = Path(mkdtemp(prefix="m16-", dir="/tmp"))
    try:
        with running(root) as url:
            with httpx.Client(
                base_url=url,
                trust_env=False,
                headers={"Authorization": "Bearer reader"},
            ) as client:
                workspace = client.get("/v1/workspace").raise_for_status().json()
                assert len(workspace["documents"]) == 10
                body = {
                    "corpus_id": workspace["corpora"][0]["id"],
                    "mode": "chat",
                    "question": "What is the contract ceiling for CTR-044?",
                }
                source = (
                    client.post("/v1/demo/ask", json=body)
                    .raise_for_status()
                    .json()["sources"][0]["id"]
                )
                path = "/v1/sources/" + source
                assert client.get(path).status_code == 200
                with psycopg.connect(
                    f"host={root.resolve()} dbname=postgres user=postgres",
                    autocommit=True,
                ) as db:
                    params = (source.split(".")[0], ROLES["reader"])
                    db.execute(
                        "DELETE FROM veridex.document_grants WHERE document_id=%s AND actor_id=%s",
                        params,
                    )
                    assert client.get(path).status_code == 404
                    db.execute(
                        "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
                        params,
                    )
        with running(root) as url:
            subprocess.run(
                ["npm", "test", "--", "--workers=1", "demo.spec.ts"],
                cwd="apps/web",
                env={
                    **os.environ,
                    "DEMO_URL": url,
                    "DEMO_FILE": str(root / "fixtures/schedule.pdf"),
                },
                check=True,
                timeout=180,
            )

    finally:
        if (
            not (root / "preserve").exists()
            and not (root / "pg/postmaster.pid").exists()
        ):
            shutil.rmtree(root)
