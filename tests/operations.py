"""Run only inside the dedicated disposable browser cluster."""

import json
import os
import resource
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

import httpx
import psycopg
from psycopg_pool import ConnectionPool
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex.api import cloud_query
from veridex.api.workspace import Question, preview, query
from veridex.indexing import publish
from veridex.ingestion.registry import Registry
from veridex.recovery60 import copy_verified, quota_drill


def drill(
    url: str,
    body: dict[str, str],
    source: str,
    reader: UUID,
    outsider: UUID,
    index: QdrantClient,
    encoder: Encoding,
    directory: Path,
    originals: Path,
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
        batches = []
        traces: set[str] = set()
        for concurrency in (1, 4, 8):
            start = monotonic()
            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                rows = list(executor.map(sample, range(40)))
            duration = monotonic() - start
            for _, trace, _ in rows:
                if not trace or trace in traces:
                    raise RuntimeError("Trace reuse")
                traces.add(trace)
            times = sorted(t * 1000 for t, _, allowed in rows if allowed)
            summary = dict(
                requests=len(rows),
                allowed=len(times),
                denied=len(rows) - len(times),
                concurrency=concurrency,
                failures=0,
                allowed_p50_ms=round(times[14], 2),
                allowed_p95_ms=round(times[28], 2),
                requests_per_second=round(len(rows) / duration, 2),
            )
            print(json.dumps(summary))
            batches.append(
                dict(
                    summary=summary,
                    elapsed_seconds=duration,
                    samples=[
                        dict(ms=t * 1000, allowed=allowed) for t, _, allowed in rows
                    ],
                )
            )

    start = monotonic()
    admin = os.environ["VERIDEX_TEST_ADMIN_DSN"]
    inventory = "SELECT object_key,sha256,byte_size FROM veridex.file_assets ORDER BY object_key"
    snapshot = directory / "backup-objects"
    with psycopg.connect(admin, autocommit=True) as db:
        records = db.execute(inventory).fetchall()
        copy_verified(originals, snapshot, records)
    quota_drill(directory)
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
    # M22 requires an independent empty derived-index rebuild from the
    # restored registry, never the original Qdrant directory.
    restored_admin = admin.replace("dbname=postgres", "dbname=restored")
    with (
        psycopg.connect(restored_admin, autocommit=True) as restored,
        closing(QdrantClient(path=str(directory / "restored-index"))) as rebuilt,
    ):
        sql = """SELECT document_id,embedding_id,ids_sha256,point_count,checksum
                 FROM veridex.index_publications ORDER BY document_id"""
        recovered = restored.execute(inventory).fetchall()
        if recovered != records:
            raise RuntimeError("Restored inventory mismatch")
        count = copy_verified(snapshot, directory / "recovered-objects", recovered)
        print(json.dumps(dict(restored_originals=count, synthetic_quota_restored=True)))
        before = restored.execute(sql).fetchall()
        if not before:
            raise RuntimeError("No restored publication")
        restored.execute("SET ROLE veridex_indexer")
        for _, embedding, _, _, checksum in before:
            if publish(restored, rebuilt, embedding, previous=embedding) != checksum:
                raise RuntimeError("Restored index checksum drift")
        restored.execute("RESET ROLE")
        if restored.execute(sql).fetchall() != before:
            raise RuntimeError("Restored publication pointer drift")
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
            checked = cloud_query.query(
                registry, reader, request, rebuilt, encoder, uuid4()
            )
            if (
                checked != result
                or cloud_query.query(
                    registry, outsider, request, rebuilt, encoder, uuid4()
                ).sources
            ):
                raise RuntimeError("Independent restore or RLS mismatch")
            doc, chunk = map(UUID, source.split("."))
            with pool.connection() as db, registry.transaction(db, reader):
                if preview(db, doc, chunk).id != source:
                    raise RuntimeError("Restored citation mismatch")
        print(
            json.dumps(
                {
                    "restored_publications": len(before),
                    "restored_points": sum(row[3] for row in before),
                    "independent_index_restore": True,
                }
            )
        )
    seconds = monotonic() - start
    print(json.dumps({"registry_restore_seconds": round(seconds, 3)}))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = dict(
        batches=batches,
        restored_originals=count,
        synthetic_quota_restored=True,
        registry_restore_seconds=seconds,
        restored_publications=len(before),
        restored_points=sum(row[3] for row in before),
        peak_process_mib=rss / (1024**2 if sys.platform == "darwin" else 1024),
    )
    Path(".veridex/m35.json").write_text(json.dumps(report, indent=2) + "\n")
    (directory / "drill.ok").touch()
