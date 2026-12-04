import hashlib
import time
from uuid import uuid5

from veridex.processing.worker import Claim, Outcome, Queue

from .mapping import normalize, serialize, validate_evidence


class CanonicalQueue(Queue):
    def claim(self, lease_seconds: int) -> Claim | None:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT * FROM veridex.canonical_claim(%s,%s)",
                (self.worker_id, lease_seconds),
            ).fetchone()
        return Claim(*row) if row else None

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        started = time.monotonic()
        keys = (claim.job_id, self.worker_id, claim.token)
        with self.pool.connection(timeout=deadline) as db:
            row = db.execute(
                "SELECT * FROM veridex.canonical_input(%s,%s,%s)", keys
            ).fetchone()
        if row is None:
            return "clearance_denied", None
        stage, extraction, checksum, body = row
        params: tuple[object, ...]
        if stage == "normalize_document":
            document = normalize(body.encode(), extraction, checksum)
            validate_evidence(document)
            version = document.version
            if (
                version.completeness != "complete"
                or version.covered != version.expected
                or any(warning.blocking for warning in version.warnings)
            ):
                return "permanent_failure", None
            payload = serialize(document)
            if len(payload) > 32 * 1024 * 1024:
                return "permanent_failure", None
            sql = "SELECT veridex.commit_canonical(%s,%s,%s,%s,%s,%s)"
            params = (
                *keys,
                uuid5(extraction, "m5-v1"),
                hashlib.sha256(payload).hexdigest(),
                payload.decode(),
            )
        else:
            sql = "SELECT veridex.activate_canonical(%s,%s,%s)"
            params = keys
        remaining = deadline - (time.monotonic() - started)
        if remaining <= 0:
            return "deadline_exceeded", None
        with self.pool.connection(timeout=remaining) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout',%s,true)",
                (str(max(1, int(remaining * 1000))),),
            )
            result = db.execute(sql, params).fetchone()
        assert result is not None
        if result[0] == "invalid":
            return "permanent_failure", None
        return "verified", str(result[0])
