import time

from tiktoken import Encoding

from veridex.chunking.contracts import stable_bytes
from veridex.processing.worker import Claim, Outcome, Queue, log

from .contracts import EmbeddingConfiguration
from .engine import MAX_MANIFEST_BYTES, Usage, build_embeddings, digest
from .provider import FakeProvider, ProviderError


class EmbeddingQueue(Queue):
    encoder: Encoding

    def claim(self, lease_seconds: int) -> Claim | None:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT * FROM veridex.claim_embedding(%s,%s)",
                (self.worker_id, lease_seconds),
            ).fetchone()
        return Claim(*row) if row else None

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        end = time.monotonic() + deadline
        keys = (claim.job_id, self.worker_id, claim.token)
        with self.pool.connection(timeout=deadline) as db:
            row = db.execute(
                "SELECT * FROM veridex.embedding_input(%s,%s,%s)", keys
            ).fetchone()
        if row is None:
            return "clearance_denied", None
        checksum, settings, source = row
        config = EmbeddingConfiguration.model_validate_json(settings)
        if config.provider != "fake" or stable_bytes(config).decode() != settings:
            return "permanent_failure", None

        def authorized(_fingerprint: str, _tokens: int) -> bool:
            with self.pool.connection(timeout=max(0.001, end - time.monotonic())) as db:
                result = db.execute(
                    "SELECT veridex.job_dispatch(%s,%s,%s)", keys
                ).fetchone()
            return bool(result and result[0])

        usage = Usage()
        try:
            manifest, packed = build_embeddings(
                source.encode(),
                checksum,
                config,
                self.encoder,
                FakeProvider(),
                deadline=end,
                authorize=authorized,
                usage=usage,
            )
        except TimeoutError:
            return "deadline_exceeded", None
        except PermissionError:
            return "clearance_denied", None
        except ProviderError as exc:
            return ("temporary_failure" if exc.retryable else "permanent_failure"), None
        except ValueError:
            return "permanent_failure", None
        finally:
            log(
                "embedding_usage",
                job_id=str(claim.job_id),
                provider="fake",
                attempts=usage.attempts,
                planned_tokens=usage.planned_tokens,
                reported_tokens=usage.reported_tokens,
                unconfirmed_tokens=usage.unconfirmed_tokens,
            )
        body = stable_bytes(manifest)
        if len(body) > MAX_MANIFEST_BYTES:
            return "permanent_failure", None
        remaining = end - time.monotonic()
        if remaining <= 0:
            return "deadline_exceeded", None
        with self.pool.connection(timeout=remaining) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout',%s,true)",
                (str(max(1, int(remaining * 1000))),),
            )
            committed = db.execute(
                "SELECT veridex.commit_embeddings(%s,%s,%s,%s,%s,%s,%s)",
                (*keys, manifest.id, digest(body + packed), body.decode(), packed),
            ).fetchone()
        assert committed is not None
        if committed[0] == "invalid":
            return "permanent_failure", None
        return "verified", str(committed[0])
