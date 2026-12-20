"""Run only inside the dedicated disposable browser cluster."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx
import psycopg
from psycopg_pool import ConnectionPool
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex.api.workspace import Question, query
from veridex.ingestion.registry import Registry


def drill(
    url: str,
    body: dict[str, str],
    source: str,
    reader: UUID,
    outsider: UUID,
    index: QdrantClient,
    encoder: Encoding,
    directory: Path,
) -> None:
    with httpx.Client(base_url=url, trust_env=False, timeout=10) as http:

        def sample(i: int) -> tuple[float, str, bool]:
            start = monotonic()
            allowed = i % 4 != 3
            label = "reader" if allowed else "outsider"
            response = http.post(
                "/v1/query", json=body, headers={"Authorization": "Bearer " + label}
            )
            elapsed = monotonic() - start
            response.raise_for_status()
            ids = [item["id"] for item in response.json()["sources"]]
            if (allowed and source not in ids) or (not allowed and ids):
                raise RuntimeError("Unexpected load authorization result")
            return elapsed, response.headers["x-trace-id"], allowed

        sample(0)
        start = monotonic()
        with ThreadPoolExecutor(max_workers=4) as executor:
            rows = list(executor.map(sample, range(40)))
        duration = monotonic() - start
        if len({row[1] for row in rows}) != 40:
            raise RuntimeError("Trace reuse")
        times = sorted(t for t, _, allowed in rows if allowed)
        print(
            json.dumps(
                dict(
                    requests=40,
                    allowed=30,
                    denied=10,
                    concurrency=4,
                    failures=0,
                    allowed_p50_ms=round(times[14] * 1000, 2),
                    allowed_p95_ms=round(times[28] * 1000, 2),
                    requests_per_second=round(40 / duration, 2),
                )
            )
        )
    start = monotonic()
    admin = os.environ["VERIDEX_TEST_ADMIN_DSN"]
    backup = directory / "registry.dump"
    subprocess.run(["pg_dump", "-Fc", "-f", str(backup), admin], check=True, timeout=60)
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute("CREATE DATABASE restored TEMPLATE template0")
    subprocess.run(
        [
            "pg_restore",
            "--single-transaction",
            "--exit-on-error",
            "-d",
            admin.replace("dbname=postgres", "dbname=restored"),
            str(backup),
        ],
        check=True,
        timeout=60,
    )
    with ConnectionPool(
        os.environ["VERIDEX_TEST_APP_DSN"].replace(
            "dbname=postgres", "dbname=restored"
        ),
        min_size=0,
        max_size=1,
        kwargs={"autocommit": True},
    ) as pool:
        registry = Registry(pool)
        request = Question.model_validate(body)
        result = query(registry, reader, request, index, encoder)
        if (
            source not in {item.id for item in result.sources}
            or query(registry, outsider, request, index, encoder).sources
        ):
            raise RuntimeError("Restored source or RLS mismatch")
    print(json.dumps({"registry_restore_seconds": round(monotonic() - start, 3)}))
    (directory / "drill.ok").touch()
