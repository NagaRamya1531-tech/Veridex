"""Publish only externally granted synthetic embeddings, with one index owner."""

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, RLock, Thread

import psycopg
from qdrant_client import QdrantClient

from veridex.cloud import connection_contract, verify_login
from veridex.indexing import collection, publish

logger = logging.getLogger("veridex.api")


class IndexPublisher:
    def __init__(self, dsn: str, index: QdrantClient):
        connection_contract(dsn)
        verify_login(dsn, "veridex_indexer")
        self.dsn = dsn
        self.index = index
        self.lock = RLock()
        self.stop = Event()
        self.last_success = 0.0
        self.thread = Thread(target=self.run, daemon=True, name="index-publisher")

    def sync(self, *, restore: bool) -> tuple[int, int]:
        published = 0
        with psycopg.connect(self.dsn, autocommit=True, connect_timeout=10) as db:
            with db.transaction():
                db.execute("SET LOCAL ROLE veridex_indexer")
                db.execute("SET LOCAL statement_timeout='10000'")
                rows = db.execute(
                    "SELECT * FROM veridex.cloud_index_targets()"
                ).fetchall()
                if len(rows) > 100:
                    raise ValueError("showcase index capacity exceeded")
            for key, previous in rows:
                if self.stop.is_set():
                    return len(rows), published
                with self.lock:
                    # Skip idle database round trips while holding the query
                    # lock. Changed/missing targets still use the exact same
                    # fenced publication transaction under the same lock.
                    if (
                        not restore
                        and key == previous
                        and self.index.collection_exists(collection(key))
                    ):
                        continue
                    with db.transaction():
                        db.execute("SET LOCAL ROLE veridex_indexer")
                        db.execute("SET LOCAL statement_timeout='10000'")
                        publish(db, self.index, key, previous=previous)
                        published += 1
            self.last_success = time.monotonic()
            return len(rows), published

    def run(self) -> None:
        restore = True
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                targets, published = self.sync(restore=restore)
                if not self.stop.is_set() and (restore or published):
                    logger.info(
                        json.dumps(
                            {
                                "event": "cloud_index_sync",
                                "ok": True,
                                "restore": restore,
                                "targets": targets,
                                "published": published,
                                "duration_ms": round(
                                    (time.monotonic() - started) * 1000, 2
                                ),
                            }
                        )
                    )
                restore = False
            except Exception:
                self.last_success = 0.0
                restore = True
                # No DSN, source content or provider exception leaves the process.
                logger.warning(
                    json.dumps(
                        {
                            "event": "cloud_index_sync",
                            "ok": False,
                            "duration_ms": round(
                                (time.monotonic() - started) * 1000, 2
                            ),
                        }
                    )
                )
            self.stop.wait(5)

    def ready(self) -> bool:
        return (
            self.thread.is_alive()
            and self.last_success > 0
            and time.monotonic() - self.last_success < 60
        )

    @contextmanager
    def active(self) -> Iterator["IndexPublisher"]:
        self.thread.start()
        try:
            yield self
        finally:
            self.stop.set()
            # Supervisor bounds shutdown and kills the process if necessary.
            # Never close the embedded index while the writer still owns it.
            self.thread.join()
