"""Run from the M07 isolated cluster only."""

import hashlib
import json
import math
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from uuid import uuid4

import psycopg
from psycopg_pool import ConnectionPool

from veridex.api.workspace import workspace
from veridex.corpus31 import _pdf
from veridex.ingestion.contracts import Metadata, Problem, Receipt, Target
from veridex.ingestion.files import inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore


def check(ok: bool) -> None:
    if not ok:
        raise RuntimeError("Scale invariant failed")


def main(root: Path) -> None:
    check(
        (root / "data" / "PG_VERSION").is_file()
        and root.is_absolute()
        and (root / ".s.PGSQL.5432").is_socket()
    )
    for user, role in (("postgres", "ADMIN"), ("m2_api", "APP")):
        check(
            os.environ[f"VERIDEX_TEST_{role}_DSN"]
            == f"host={root} user={user} dbname=postgres"
        )
    check(shutil.disk_usage(root).free >= 512 * 1024**2)
    store = root / "objects"
    store.mkdir()
    actors = [uuid4(), uuid4()]
    corpora = [uuid4(), uuid4()]
    with (
        psycopg.connect(os.environ["VERIDEX_TEST_ADMIN_DSN"], autocommit=True) as admin,
        ConnectionPool(
            os.environ["VERIDEX_TEST_APP_DSN"],
            min_size=1,
            max_size=8,
            kwargs={"autocommit": True},
        ) as pool,
    ):
        check(admin.execute("SELECT count(*) FROM veridex.corpora").fetchone() == (0,))
        for actor, corpus in zip(actors, corpora, strict=True):
            admin.execute(
                "INSERT INTO veridex.corpora VALUES (%s,'Load','local')", (corpus,)
            )
            admin.execute(
                "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true)", (corpus, actor)
            )
        registry = Registry(pool)
        files = [root / f"fixture-{i}.pdf" for i in range(1000)]
        for i, path in enumerate(files):
            _pdf(path, f"Fictional work order {i:04d}. Cost USD {1000 + i}.")
        digests = {hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        check(len(digests) == 1000)

        def submit(i: int) -> tuple[Receipt, float]:
            start = monotonic()
            with files[i].open("rb") as body:
                upload = inspect_upload(body, files[i].name, "application/pdf", 65536)
                receipt = registry.receipt(
                    actors[i % 2],
                    Target(corpus_id=corpora[i % 2]),
                    Metadata(title=f"Work order {i}"),
                    upload,
                    f"stress-{i}",
                    "local",
                    "local",
                    LocalStore(store),
                )
            return receipt, (monotonic() - start) * 1000

        results: list[Receipt] = []
        for count, workers in ((100, 1), (300, 4), (600, 8)):
            offset = len(results)
            start = monotonic()
            with ThreadPoolExecutor(max_workers=workers) as executor:
                batch = list(executor.map(submit, range(offset, offset + count)))
            duration = monotonic() - start
            results.extend(receipt for receipt, _ in batch)
            times = sorted(t for _, t in batch)
            print(
                json.dumps(
                    dict(
                        count=count,
                        workers=workers,
                        p95_ms=round(times[math.ceil(0.95 * count) - 1], 2),
                        per_second=round(count / duration, 2),
                    )
                )
            )
        check(len({r.document_id for r in results}) == 1000)
        check(all(submit(i)[0] == results[i] for i in range(0, 1000, 97)))
        check(
            admin.execute(
                "SELECT count(*),count(DISTINCT asset_id) FROM veridex.processing_jobs"
            ).fetchone()
            == (1000, 1000)
        )
        objects = list(store.iterdir())
        check(
            len(objects) == 1000
            and {hashlib.sha256(p.read_bytes()).hexdigest() for p in objects} == digests
        )

        def read(i: int) -> float:
            start = monotonic()
            who = i % 2
            documents = workspace(registry, actors[who], "local")["documents"]
            check(
                isinstance(documents, list)
                and len(documents) == 500
                and {d["id"] for d in documents}
                == {str(r.document_id) for r in results[who::2]}
            )
            try:
                registry.view(actors[who], results[i + 1].document_id)
            except Problem as e:
                check(e.code == "target_unavailable")
            else:
                raise RuntimeError("Cross-corpus read")
            return (monotonic() - start) * 1000

        with ThreadPoolExecutor(max_workers=4) as executor:
            reads = sorted(executor.map(read, range(20)))
        print(
            json.dumps(
                dict(
                    files=len(objects),
                    bytes=sum(p.stat().st_size for p in objects),
                    denied=20,
                    listing_plus_denial_p95_ms=round(reads[18], 2),
                )
            )
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
