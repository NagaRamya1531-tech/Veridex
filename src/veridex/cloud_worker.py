"""Remote, synthetic-only worker; an external operator grants every stage."""

import logging
import os
import signal
from pathlib import Path
from threading import Event
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg_pool import ConnectionPool

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.chunking.worker import ChunkQueue
from veridex.cloud import connection_contract, verify_login
from veridex.embeddings.worker import EmbeddingQueue
from veridex.extraction.worker import ExtractionQueue
from veridex.normalization.worker import CanonicalQueue
from veridex.processing.worker import Claim, Outcome, Queue, run


class CloudQueue(Queue):
    """One process, one lease owner, round-robin stage-specific queues."""

    def __init__(self, pool: ConnectionPool, original_root: Path):
        super().__init__(pool)
        extractor = ExtractionQueue(pool, self.worker_id)
        extractor.original_root = original_root.resolve(strict=True)
        canonical = CanonicalQueue(pool, self.worker_id)
        chunker = ChunkQueue(pool, self.worker_id)
        embedder = EmbeddingQueue(pool, self.worker_id)
        chunker.encoder = embedder.encoder = load_tokenizer(VOCAB_PATH)
        self.queues = (
            Queue(pool, self.worker_id),
            extractor,
            canonical,
            chunker,
            embedder,
        )
        self.selected: dict[UUID, Queue] = {}
        self.cursor = 0

    def claim(self, lease_seconds: int) -> Claim | None:
        self.selected.clear()
        for _ in self.queues:
            queue = self.queues[self.cursor]
            self.cursor = (self.cursor + 1) % len(self.queues)
            claim = queue.claim(lease_seconds)
            if claim:
                self.selected[claim.job_id] = queue
                return claim
        return None

    def verify_registration(self, claim: Claim, deadline_seconds: float) -> bool:
        # Do not process an arbitrary remote upload even if someone accidentally
        # grants a development-stage clearance. Both approvals must be active.
        with self.pool.connection(timeout=deadline_seconds) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout',%s,true)",
                (str(max(1, int(deadline_seconds * 1000))),),
            )
            return db.execute(
                "SELECT veridex.cloud_dispatch(%s,%s,%s)",
                (claim.job_id, self.worker_id, claim.token),
            ).fetchone() == (True,)

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        return self.selected[claim.job_id].process(claim, deadline)


def main() -> int:
    # The supervisor passes only the worker DSN, with no provider or admin key.
    dsn = os.environ["VERIDEX_WORKER_DATABASE_URL"]
    connection_contract(dsn)
    verify_login(dsn, "veridex_worker")
    stop = Event()

    def shutdown(*_: object) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("psycopg.pool").disabled = True

    def configure(db: Connection[Any]) -> None:
        db.execute("SET statement_timeout=10000")
        db.execute("SET lock_timeout=5000")

    with ConnectionPool(
        dsn,
        configure=configure,
        min_size=0,
        max_size=1,
        timeout=10,
        kwargs={"autocommit": True, "connect_timeout": 10},
    ) as pool:
        queue = CloudQueue(pool, Path("/data/originals"))
        run(queue, stop, lease_seconds=60, deadline_seconds=30, poll_seconds=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
