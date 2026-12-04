"""Run the M3 worker with a dedicated, least-privilege PostgreSQL login."""

import argparse
import logging
import os
import signal
from pathlib import Path
from threading import Event

from psycopg_pool import ConnectionPool

from .worker import Queue, run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lease-seconds", type=int, default=30)
    parser.add_argument("--deadline-seconds", type=float, default=5)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--canonical-local", action="store_true")
    modes.add_argument("--chunk-local", type=Path, metavar="VOCABULARY")
    modes.add_argument("--embed-fake-local", type=Path, metavar="VOCABULARY")
    modes.add_argument("--extract-local", type=Path, metavar="ORIGINAL_ROOT")
    parser.add_argument("--poll-seconds", type=float, default=0.25)
    args = parser.parse_args()
    dsn = os.environ.get("VERIDEX_WORKER_DATABASE_URL")
    if not dsn:
        parser.error("VERIDEX_WORKER_DATABASE_URL is required")
    if (
        not 0 < args.deadline_seconds < args.lease_seconds <= 300
        or not 0 < args.poll_seconds <= 5
    ):
        parser.error("require 0 < deadline < lease <= 300 and 0 < poll <= 5 seconds")
    queue_type: type[Queue] = Queue
    if args.extract_local:
        from veridex.extraction.worker import ExtractionQueue, local_database

        if not local_database(dsn):
            parser.error("extraction requires a local PostgreSQL endpoint")
        queue_type = ExtractionQueue
    if args.canonical_local:
        from veridex.extraction.worker import local_database
        from veridex.normalization.worker import CanonicalQueue

        if not local_database(dsn):
            parser.error("normalization requires a local PostgreSQL endpoint")
        queue_type = CanonicalQueue
    if args.chunk_local:
        from veridex.chunking.tokenizer import load_tokenizer
        from veridex.chunking.worker import ChunkQueue
        from veridex.extraction.worker import local_database

        if not local_database(dsn) or any(
            os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE")
        ):
            parser.error("chunking requires an explicit local PostgreSQL endpoint")
        encoder = load_tokenizer(args.chunk_local)
        queue_type = ChunkQueue
    if args.embed_fake_local:
        from veridex.chunking.tokenizer import load_tokenizer
        from veridex.embeddings.worker import EmbeddingQueue
        from veridex.extraction.worker import local_database

        if not local_database(dsn) or any(
            os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE")
        ):
            parser.error(
                "offline embeddings require an explicit local PostgreSQL endpoint"
            )
        embedding_encoder = load_tokenizer(args.embed_fake_local)
        queue_type = EmbeddingQueue
    stop = Event()

    def stop_worker(*_: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, stop_worker)
    signal.signal(signal.SIGTERM, stop_worker)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # The worker emits its own safe error codes. Driver diagnostics may include DSN details.
    logging.getLogger("psycopg.pool").disabled = True
    with ConnectionPool(
        dsn,
        min_size=0,
        max_size=1,
        timeout=args.deadline_seconds,
        kwargs={
            "autocommit": True,
            "connect_timeout": max(1, int(args.deadline_seconds)),
            "options": f"-c statement_timeout={int(args.deadline_seconds * 1000)}",
        },
    ) as pool:
        queue = queue_type(pool)
        if args.extract_local and isinstance(queue, ExtractionQueue):
            queue.original_root = args.extract_local.resolve(strict=True)
        if args.chunk_local and isinstance(queue, ChunkQueue):
            queue.encoder = encoder
        if args.embed_fake_local and isinstance(queue, EmbeddingQueue):
            queue.encoder = embedding_encoder
        run(
            queue,
            stop,
            lease_seconds=args.lease_seconds,
            deadline_seconds=args.deadline_seconds,
            poll_seconds=args.poll_seconds,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
