import json
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg import Connection, Error, OperationalError
from psycopg.errors import QueryCanceled
from psycopg_pool import ConnectionPool, PoolTimeout

logger = logging.getLogger("veridex.worker")
Outcome = Literal[
    "verified",
    "temporary_failure",
    "deadline_exceeded",
    "permanent_failure",
    "clearance_denied",
    "partial_extraction",
    "unsupported_extraction",
]


@dataclass(frozen=True)
class Claim:
    job_id: UUID
    token: UUID
    attempt: int
    trace: UUID


class Queue:
    def __init__(
        self, pool: ConnectionPool[Connection[Any]], worker_id: UUID | None = None
    ):
        self.pool = pool
        self.worker_id = worker_id or uuid4()

    def maintain(self) -> None:
        with self.pool.connection() as db:
            db.execute("SELECT veridex.maintain_jobs()")

    def claim(self, lease_seconds: int) -> Claim | None:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT * FROM veridex.claim_job(%s,%s)",
                (self.worker_id, lease_seconds),
            ).fetchone()
            return Claim(*row) if row else None

    def verify_registration(self, claim: Claim, deadline_seconds: float) -> bool:
        """Check exact identities, recorded digest, clearance and scope in PostgreSQL."""
        with self.pool.connection(timeout=deadline_seconds) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(max(1, int(deadline_seconds * 1000))),),
            )
            row = db.execute(
                "SELECT veridex.job_dispatch(%s,%s,%s)",
                (claim.job_id, self.worker_id, claim.token),
            ).fetchone()
            return bool(row and row[0])

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        return "verified", None

    def finish(self, claim: Claim, outcome: Outcome, delay_ms: int = 0) -> str:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT veridex.finish_job(%s,%s,%s,%s,%s)",
                (claim.job_id, self.worker_id, claim.token, outcome, delay_ms),
            ).fetchone()
            assert row is not None
            return str(row[0])

    def metrics(self) -> dict[str, Any]:
        with self.pool.connection() as db:
            row = db.execute("SELECT * FROM veridex.job_metrics()").fetchone()
            assert row is not None
            return dict(
                zip(
                    (
                        "queue_depth",
                        "oldest_eligible_seconds",
                        "dead_letters",
                        "expired_leases",
                    ),
                    row,
                    strict=True,
                )
            )


def retry_delay_ms(attempt: int, jitter: Callable[[], float] = random.random) -> int:
    cap = min(60_000, 1000 * 2 ** max(0, min(attempt - 1, 6)))
    return int(cap * (0.5 + jitter() * 0.5))


def log(event: str, **fields: Any) -> None:
    logger.info(json.dumps({"event": event, **fields}))


def run(
    queue: Queue,
    stop: Event,
    *,
    lease_seconds: int = 30,
    deadline_seconds: float = 5,
    poll_seconds: float = 0.25,
    handler: Callable[[Claim, float], Outcome] | None = None,
) -> None:
    if not 0 < deadline_seconds < lease_seconds <= 300 or not 0 < poll_seconds <= 5:
        raise ValueError("invalid worker timing")
    log("worker_started", worker_id=str(queue.worker_id))
    idle_wait = poll_seconds
    next_metrics = 0.0
    try:
        while not stop.is_set():
            try:
                now = time.monotonic()
                if now >= next_metrics:
                    log("queue_metrics", **queue.metrics())
                    next_metrics = now + 30
                queue.maintain()
                if stop.is_set():
                    break
                claim = queue.claim(lease_seconds)
                if claim is None:
                    stop.wait(idle_wait)
                    idle_wait = min(5.0, idle_wait * 2)
                    continue
                idle_wait = poll_seconds
                log(
                    "job_claimed",
                    job_id=str(claim.job_id),
                    trace_id=str(claim.trace),
                    attempt=claim.attempt,
                    status="running",
                )
                start = time.monotonic()
                outcome: Outcome
                committed = None
                try:
                    if not queue.verify_registration(claim, deadline_seconds):
                        outcome = "clearance_denied"
                    elif handler is None:
                        remaining = deadline_seconds - (time.monotonic() - start)
                        if remaining <= 0:
                            outcome = "deadline_exceeded"
                        else:
                            outcome, committed = queue.process(claim, remaining)
                    else:
                        remaining = deadline_seconds - (time.monotonic() - start)
                        outcome = (
                            handler(claim, remaining)
                            if remaining > 0
                            else "deadline_exceeded"
                        )
                except QueryCanceled:
                    outcome = "deadline_exceeded"
                except (OperationalError, PoolTimeout):
                    outcome = "temporary_failure"
                except Exception:
                    outcome = "permanent_failure"
                elapsed = time.monotonic() - start
                if (
                    committed is None
                    and elapsed > deadline_seconds
                    and outcome == "verified"
                ):
                    outcome = "deadline_exceeded"
                result = committed or queue.finish(
                    claim, outcome, retry_delay_ms(claim.attempt)
                )
                log(
                    "job_finished",
                    job_id=str(claim.job_id),
                    trace_id=str(claim.trace),
                    duration_ms=round(elapsed * 1000),
                    attempt=claim.attempt,
                    retries=max(0, claim.attempt - 1),
                    outcome=outcome,
                    status=result,
                )
            except (Error, PoolTimeout):
                log("queue_unavailable")
                stop.wait(idle_wait)
                idle_wait = min(5.0, idle_wait * 2)
    finally:
        log("worker_stopped", worker_id=str(queue.worker_id))
