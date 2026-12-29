import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .contracts import Metadata, Mode, ObjectStore, Problem, Receipt, Target, Upload


class Registry:
    def __init__(
        self, pool: ConnectionPool[Connection[Any]], *, production: bool = False
    ) -> None:
        self.pool = pool
        self.production = production

    def _require_principal(self, db: Connection[Any], actor: UUID) -> None:
        if self.production and db.execute("SELECT veridex.actor()").fetchone() != (
            actor,
        ):
            raise Problem(403, "identity_not_admitted")

    def require_access(self, actor: UUID) -> None:
        if self.production:
            with self.pool.connection() as db, self.transaction(db, actor):
                pass

    @contextmanager
    def transaction(self, db: Connection[Any], actor: UUID) -> Iterator[None]:
        with db.transaction():
            if self.production:
                # Pipeline independent transaction setup commands, preserving
                # server-side order. Do not read any owned data before both
                # isolation and principal checks succeed.
                with db.pipeline():
                    db.execute("SET LOCAL ROLE veridex_app")
                    db.execute(
                        "SELECT set_config('veridex.actor',%s,true),"
                        "set_config('veridex.production','on',true)",
                        (str(actor),),
                    )
                    isolation = db.execute("SHOW transaction_isolation")
                    admission = db.execute("SELECT veridex.actor()")
                if isolation.fetchone() != ("read committed",):
                    raise Problem(503, "identity_isolation_unavailable")
                if admission.fetchone() != (actor,):
                    raise Problem(403, "identity_not_admitted")
            else:
                db.execute("SET LOCAL ROLE veridex_app")
                db.execute(
                    "SELECT set_config('veridex.actor', %s, true)", (str(actor),)
                )
            yield
            # Check again at publication/response time in the same transaction.
            self._require_principal(db, actor)

    @contextmanager
    def request_lock(
        self, db: Connection[Any], actor: UUID, scope: str, key: str
    ) -> Iterator[None]:
        token = json.dumps([str(actor), scope, key], separators=(",", ":"))
        locked = db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (token,)
        ).fetchone()
        if not locked or not locked[0]:
            raise Problem(409, "request_in_progress")
        try:
            yield
        finally:
            try:
                db.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (token,)
                )
            except Exception:
                # Never return a connection with an uncertain lock state to the pool.
                db.close()
                raise

    def receipt(
        self,
        actor: UUID,
        target: Target,
        metadata: Metadata,
        upload: Upload,
        key: str,
        mode: Mode,
        destination: str,
        storage: ObjectStore,
        trace_id: UUID | None = None,
    ) -> Receipt:
        scope = (
            f"revision:{target.document_id}"
            if target.document_id
            else f"create:{target.corpus_id}"
        )
        request = {
            "target": target.model_dump(mode="json"),
            "metadata": metadata.model_dump(mode="json"),
            "sha256": upload.sha256,
            "size": upload.size,
            "name": upload.name,
            "media_type": upload.media_type,
            "mode": mode,
            "destination": destination,
        }
        fingerprint = hashlib.sha256(
            json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with self.pool.connection() as db, self.request_lock(db, actor, scope, key):
            with self.transaction(db, actor):
                self.authorize(db, actor, target, mode)
                rights = self.rights(db, target, upload, mode, destination)
                db.execute(
                    """INSERT INTO veridex.ingestion_requests
                       (actor_id, scope, key, fingerprint, object_key, destination)
                       VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (actor, scope, key, fingerprint, uuid4(), destination),
                )
                row = db.execute(
                    """SELECT fingerprint, object_key, state, result
                       FROM veridex.ingestion_requests WHERE actor_id=%s AND scope=%s AND key=%s""",
                    (actor, scope, key),
                ).fetchone()
                assert row is not None
                previous, object_key, state, result = row
                if previous != fingerprint:
                    raise Problem(409, "idempotency_key_conflict")
                if state == "committed":
                    return Receipt.model_validate(result)
                if state == "retired":
                    raise Problem(409, "request_retired")
                db.execute(
                    """UPDATE veridex.ingestion_requests SET updated_at=now()
                       WHERE actor_id=%s AND scope=%s AND key=%s""",
                    (actor, scope, key),
                )
            storage.create(object_key, upload)
            storage.verify(object_key, upload)
            with self.transaction(db, actor):
                self.authorize(db, actor, target, mode)
                rights = self.rights(db, target, upload, mode, destination)
                receipt = self.register(
                    db, actor, target, metadata, upload, object_key, rights
                )
                job = db.execute(
                    """INSERT INTO veridex.processing_jobs
                       (corpus_id, document_id, version_id, asset_id, sha256, trace_id)
                       VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (
                        target.corpus_id,
                        receipt.document_id,
                        receipt.version_id,
                        receipt.asset_id,
                        upload.sha256,
                        trace_id or uuid4(),
                    ),
                ).fetchone()
                assert job is not None
                receipt.job_id = job[0]
                db.execute(
                    """UPDATE veridex.ingestion_requests SET state='committed', result=%s,
                       updated_at=now() WHERE actor_id=%s AND scope=%s AND key=%s""",
                    (Jsonb(receipt.model_dump(mode="json")), actor, scope, key),
                )
            return receipt

    def authorize(
        self, db: Connection[Any], actor: UUID, target: Target, mode: Mode
    ) -> None:
        grant = db.execute(
            """SELECT c.storage_mode, g.can_create FROM veridex.corpora c
               JOIN veridex.corpus_grants g ON g.corpus_id=c.id
               WHERE c.id=%s AND g.actor_id=%s""",
            (target.corpus_id, actor),
        ).fetchone()
        if (
            not grant
            or grant[0] != mode
            or (target.document_id is None and not grant[1])
        ):
            raise Problem(404 if target.document_id else 403, "target_unavailable")
        if target.document_id:
            allowed = db.execute(
                """SELECT 1 FROM veridex.documents d WHERE d.id=%s AND d.corpus_id=%s
                   AND (d.owner_id=%s OR EXISTS (SELECT 1 FROM veridex.document_grants g
                        WHERE g.document_id=d.id AND g.actor_id=%s AND g.can_revise))""",
                (target.document_id, target.corpus_id, actor, actor),
            ).fetchone()
            if not allowed:
                raise Problem(404, "target_unavailable")

    def rights(
        self,
        db: Connection[Any],
        target: Target,
        upload: Upload,
        mode: Mode,
        destination: str,
    ) -> dict[str, str]:
        if mode == "local":
            return {"storage": "local", "external_processing": "unverified"}
        approved = db.execute(
            """SELECT evidence FROM veridex.upload_approvals
               WHERE corpus_id=%s AND sha256=%s AND destination=%s""",
            (target.corpus_id, upload.sha256, destination),
        ).fetchone()
        if not approved:
            raise Problem(403, "external_storage_not_approved")
        return {
            "storage": destination,
            "approval_evidence": str(approved[0]),
            "external_processing": "unverified",
        }

    def register(
        self,
        db: Connection[Any],
        actor: UUID,
        target: Target,
        metadata: Metadata,
        upload: Upload,
        object_key: UUID,
        rights: dict[str, str],
    ) -> Receipt:
        document_id = target.document_id or uuid4()
        if target.document_id:
            db.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))",
                (str(document_id),),
            )
        else:
            db.execute(
                "INSERT INTO veridex.documents (id,corpus_id,owner_id,title) VALUES (%s,%s,%s,%s)",
                (document_id, target.corpus_id, actor, metadata.title),
            )
        previous = db.execute(
            """SELECT id, ordinal FROM veridex.document_versions
               WHERE document_id=%s ORDER BY ordinal DESC LIMIT 1""",
            (document_id,),
        ).fetchone()
        version_id, asset_id = uuid4(), uuid4()
        db.execute(
            """INSERT INTO veridex.document_versions (id, document_id, ordinal, predecessor_id, created_by)
               VALUES (%s,%s,%s,%s,%s)""",
            (
                version_id,
                document_id,
                previous[1] + 1 if previous else 1,
                previous[0] if previous else None,
                actor,
            ),
        )
        db.execute(
            """INSERT INTO veridex.file_assets
               (id,version_id,object_key,sha256,byte_size,media_type,display_name,metadata,rights)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                asset_id,
                version_id,
                object_key,
                upload.sha256,
                upload.size,
                upload.media_type,
                upload.name,
                Jsonb(metadata.model_dump()),
                Jsonb(rights),
            ),
        )
        return Receipt(
            document_id=document_id, version_id=version_id, asset_id=asset_id
        )

    @staticmethod
    def confirm_metadata(db: Connection[Any], document: UUID) -> None:
        if db.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
            raise Problem(503, "identity_isolation_unavailable")
        if (
            db.execute(
                "SELECT 1 FROM veridex.documents WHERE id=%s", (document,)
            ).fetchone()
            is None
        ):
            raise Problem(404, "target_unavailable")

    def view(self, actor: UUID, document_id: UUID) -> dict[str, Any]:
        with self.pool.connection() as db, self.transaction(db, actor):
            row = db.execute(
                """SELECT d.title, d.corpus_id, v.id, a.id, a.status FROM veridex.documents d
                   JOIN veridex.document_versions v ON v.document_id=d.id
                   JOIN veridex.file_assets a ON a.version_id=v.id
                   WHERE d.id=%s ORDER BY v.ordinal DESC LIMIT 1""",
                (document_id,),
            ).fetchone()
            if not row:
                raise Problem(404, "target_unavailable")
            self.confirm_metadata(db, document_id)
            return dict(
                zip(
                    ("title", "corpus_id", "version_id", "asset_id", "status"),
                    row,
                    strict=True,
                )
            )

    def job_status(self, actor: UUID, job_id: UUID) -> dict[str, Any]:
        with self.pool.connection() as db, self.transaction(db, actor):
            row = db.execute(
                """SELECT id, document_id, version_id, asset_id, stage, status,
                          attempt_count, max_attempts, available_at, last_error_code,
                          created_at, completed_at
                   FROM veridex.processing_jobs WHERE id=%s""",
                (job_id,),
            ).fetchone()
            if not row:
                raise Problem(404, "target_unavailable")
            self.confirm_metadata(db, row[1])
            return dict(
                zip(
                    (
                        "id",
                        "document_id",
                        "version_id",
                        "asset_id",
                        "stage",
                        "status",
                        "attempt_count",
                        "max_attempts",
                        "available_at",
                        "last_error_code",
                        "created_at",
                        "completed_at",
                    ),
                    row,
                    strict=True,
                )
            )

    def retire(
        self,
        actor: UUID,
        scope: str,
        key: str,
        storage: ObjectStore,
        age_seconds: int,
        destination: str = "local",
    ) -> bool:
        """Retire an old uncommitted reservation, then remove only its never-reused key."""
        with self.pool.connection() as db, self.request_lock(db, actor, scope, key):
            with self.transaction(db, actor):
                row = db.execute(
                    """UPDATE veridex.ingestion_requests SET state='retired'
                       WHERE actor_id=%s AND scope=%s AND key=%s AND destination=%s
                         AND (state='retired' OR (state='pending'
                         AND updated_at < now() - make_interval(secs => %s)))
                       RETURNING object_key""",
                    (actor, scope, key, destination, age_seconds),
                ).fetchone()
            if row:
                storage.remove(row[0])
            return row is not None
