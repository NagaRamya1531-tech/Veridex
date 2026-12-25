"""Publish only externally granted synthetic embeddings, with one index owner."""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, RLock, Thread

import psycopg
from qdrant_client import QdrantClient

from veridex.cloud import connection_contract, verify_login
from veridex.indexing import collection, publish

logger = logging.getLogger("veridex.cloud_index")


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

    def sync(self, *, restore: bool) -> None:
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
                    return
                with self.lock, db.transaction():
                    db.execute("SET LOCAL ROLE veridex_indexer")
                    db.execute("SET LOCAL statement_timeout='10000'")
                    if (
                        restore
                        or key != previous
                        or not self.index.collection_exists(collection(key))
                    ):
                        publish(db, self.index, key, previous=previous)
            self.last_success = time.monotonic()

    def run(self) -> None:
        restore = True
        while not self.stop.is_set():
            try:
                self.sync(restore=restore)
                restore = False
            except Exception:
                self.last_success = 0.0
                restore = True
                # No DSN, source content or provider exception leaves the process.
                logger.warning("cloud_index_sync_failed")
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
