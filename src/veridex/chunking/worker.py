import hashlib
import time

from tiktoken import Encoding

from veridex.normalization.contracts import PublicationManifest
from veridex.processing.worker import Claim, Outcome, Queue

from .contracts import ChunkingConfig, stable_bytes
from .engine import MAX_ARTIFACT, build


class ChunkQueue(Queue):
    encoder: Encoding

    def claim(self, lease_seconds: int) -> Claim | None:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT * FROM veridex.claim_chunk(%s,%s)",
                (self.worker_id, lease_seconds),
            ).fetchone()
        return Claim(*row) if row else None

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        started = time.monotonic()
        keys = (claim.job_id, self.worker_id, claim.token)
        with self.pool.connection(timeout=deadline) as db:
            row = db.execute(
                "SELECT * FROM veridex.chunk_input(%s,%s,%s)", keys
            ).fetchone()
        if row is None:
            return "clearance_denied", None
        (
            publication,
            artifact,
            checksum,
            previous,
            approval,
            settings,
            source,
            doc,
            version,
        ) = row
        manifest = PublicationManifest(
            publication_id=publication,
            artifact_id=artifact,
            artifact_sha256=checksum,
            document_id=doc,
            version_id=version,
            previous_publication=previous,
            approval_id=approval,
        )
        config = ChunkingConfig.model_validate_json(settings)
        if stable_bytes(config).decode() != settings:
            return "permanent_failure", None
        try:
            result = build(
                source.encode(),
                manifest,
                config,
                self.encoder,
                expires_at=started + deadline,
            )
        except TimeoutError:
            return "deadline_exceeded", None
        if result.blocking_errors:
            return "permanent_failure", None
        body = stable_bytes(result)
        if len(body) > MAX_ARTIFACT:
            return "permanent_failure", None
        remaining = deadline - (time.monotonic() - started)
        if remaining <= 0:
            return "deadline_exceeded", None
        with self.pool.connection(timeout=remaining) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout',%s,true)",
                (str(max(1, int(remaining * 1000))),),
            )
            outcome = db.execute(
                "SELECT veridex.commit_chunks(%s,%s,%s,%s,%s,%s)",
                (*keys, result.id, hashlib.sha256(body).hexdigest(), body.decode()),
            ).fetchone()
        assert outcome is not None
        if outcome[0] == "invalid":
            return "permanent_failure", None
        return "verified", str(outcome[0])
