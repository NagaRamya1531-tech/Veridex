import io
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg_pool import ConnectionPool
from pydantic import SecretStr
from pypdf import PdfWriter

from veridex.api.app import Services, create_app
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Metadata, Receipt, Target
from veridex.ingestion.files import inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore
from veridex.processing.worker import Queue, retry_delay_ms, run


def test_old_ingestion_receipt_is_readable():
    original = dict(document_id=uuid4(), version_id=uuid4(), asset_id=uuid4())
    assert Receipt.model_validate(original).job_id is None


def test_retry_delay_uses_jitter_and_caps():
    assert retry_delay_ms(1, lambda: 0) == 500
    assert retry_delay_ms(2, lambda: 1) == 2000
    assert retry_delay_ms(100, lambda: 1) == 60_000


@pytest.fixture
def setup(tmp_path):
    dsns = [
        os.getenv(f"VERIDEX_TEST_{role}_DSN") for role in ("ADMIN", "APP", "WORKER")
    ]
    if not all(dsns):
        pytest.skip("disposable PostgreSQL configuration is missing")
    admin_dsn, app_dsn, worker_dsn = dsns
    with (
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=0, max_size=2, kwargs={"autocommit": True}
        ) as app_pool,
        ConnectionPool(
            worker_dsn, min_size=0, max_size=4, kwargs={"autocommit": True}
        ) as pool,
    ):
        corpus, actor = uuid4(), uuid4()
        admin.execute(
            "INSERT INTO veridex.corpora VALUES (%s,'test','local')", (corpus,)
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true)", (corpus, actor)
        )
        source = io.BytesIO()
        document = PdfWriter()
        document.add_blank_page(width=72, height=72)
        document.write(source)
        registry = Registry(app_pool)
        storage = LocalStore(tmp_path)

        def submit(key="one"):
            upload = inspect_upload(
                io.BytesIO(source.getvalue()), "fixture.pdf", "application/pdf", 4096
            )
            return registry.receipt(
                actor,
                Target(corpus_id=corpus),
                Metadata(title="Fixture"),
                upload,
                key,
                "local",
                "local",
                storage,
            )

        def clear(receipt, digest=None):
            admin.execute(
                """INSERT INTO veridex.development_clearances
                   (asset_id, sha256, stage, execution_scope, approval_reference)
                   SELECT id, coalesce(%s,sha256),'verify_registration','local_metadata','controlled pytest fixture'
                   FROM veridex.file_assets WHERE id=%s""",
                (digest, receipt.asset_id),
            )

        yield admin, pool, corpus, actor, submit, clear, registry, storage
        admin.execute(
            """UPDATE veridex.processing_jobs SET status='rejected',
               lease_expires_at=NULL, completed_at=clock_timestamp()
               WHERE corpus_id=%s AND status IN ('blocked','queued','running')""",
            (corpus,),
        )


def test_atomic_job_registration_and_storage_recovery(setup):
    admin, _, corpus, _, submit, _, _, store = setup
    admin.execute(
        sql.SQL("""
        ALTER TABLE veridex.processing_jobs ADD CONSTRAINT test_fail_job CHECK (corpus_id <> {}) NOT VALID
    """).format(sql.Literal(corpus))
    )
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            submit()
        assert len(list(store.root.iterdir())) == 1
        assert admin.execute(
            "SELECT count(*) FROM veridex.documents WHERE corpus_id=%s", (corpus,)
        ).fetchone() == (0,)
    finally:
        admin.execute(
            "ALTER TABLE veridex.processing_jobs DROP CONSTRAINT test_fail_job"
        )
    receipt = submit()
    assert receipt == submit()
    assert len(list(store.root.iterdir())) == 1
    assert admin.execute(
        "SELECT id,status,attempt_count FROM veridex.processing_jobs WHERE corpus_id=%s",
        (corpus,),
    ).fetchall() == [(receipt.job_id, "blocked", 0)]


def test_job_status_and_worker_database_permissions(setup):
    admin, pool, corpus, actor, submit, _, registry, storage = setup
    receipt = submit()
    outsider = uuid4()
    services = Services(
        registry,
        storage,
        {"owner": actor, "outsider": outsider}.__getitem__,
        lambda: None,
        "local",
    )
    with TestClient(
        create_app(
            Settings(database_url=SecretStr("unused"), auth_mode="disabled"), services
        )
    ) as api:
        route = f"/v1/jobs/{receipt.job_id}"
        assert api.get(route).status_code == 401
        visible = api.get(route, headers={"Authorization": "Bearer owner"})
        assert visible.status_code == 200
        assert visible.json()["status"] == "blocked"
        assert "claim_token" not in visible.json()
        invisible = api.get(route, headers={"Authorization": "Bearer outsider"})
        absent = api.get(
            f"/v1/jobs/{uuid4()}", headers={"Authorization": "Bearer outsider"}
        )
        assert invisible.status_code == absent.status_code == 404
        assert invisible.json()["code"] == absent.json()["code"]
        # The same bearer and connection pool must observe both revocations.
        headers = {"Authorization": "Bearer outsider"}
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)", (corpus, outsider)
        )
        assert api.get(route, headers=headers).status_code == 404
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
            (receipt.document_id, outsider),
        )
        assert api.get(route, headers=headers).status_code == 200
        admin.execute(
            "DELETE FROM veridex.document_grants WHERE actor_id=%s", (outsider,)
        )
        assert api.get(route, headers=headers).status_code == 404
        admin.execute("DELETE FROM veridex.corpus_grants WHERE actor_id=%s", (actor,))
        assert (
            api.get(route, headers={"Authorization": "Bearer owner"}).status_code == 404
        )
    with pool.connection() as db:
        assert db.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False)
        for query in (
            "SELECT * FROM veridex.file_assets",
            "UPDATE veridex.processing_jobs SET attempt_count=0",
            "UPDATE veridex.development_clearances SET revoked_at=NULL",
            "SELECT * FROM veridex.corpus_grants",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(query)
    assert admin.execute(
        "SELECT count(*) FROM veridex.file_assets WHERE id=%s AND status='quarantined'",
        (receipt.asset_id,),
    ).fetchone() == (1,)


def test_concurrent_claim_duplicate_completion_and_quarantine(setup):
    _, pool, _, _, submit, clear, _, _ = setup
    receipt = submit()
    first, second = Queue(pool), Queue(pool)
    first.maintain()
    assert first.claim(10) is None
    clear(receipt)
    first.maintain()
    with ThreadPoolExecutor() as threads:
        futures = [threads.submit(worker.claim, 10) for worker in (first, second)]
        claims = [
            (queue, future.result(timeout=5))
            for queue, future in zip((first, second), futures, strict=True)
        ]
    claimed = [(queue, claim) for queue, claim in claims if claim is not None]
    assert len(claimed) == 1
    worker, claim = claimed[0]
    assert claim.job_id == receipt.job_id
    assert worker.verify_registration(claim, 3)
    assert worker.finish(claim, "verified") == "succeeded"
    assert worker.finish(claim, "verified") == "succeeded"
    assert first.claim(10) is None


def test_crash_expiry_and_stale_fencing(setup):
    admin, pool, _, _, submit, clear, _, _ = setup
    receipt = submit()
    queue = Queue(pool)
    clear(receipt)
    queue.maintain()
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json
import os
from psycopg_pool import ConnectionPool
from veridex.processing.worker import Queue
with ConnectionPool(os.environ['VERIDEX_TEST_WORKER_DSN'], min_size=0, max_size=1) as pool:
    worker = Queue(pool)
    claim = worker.claim(1)
    print(json.dumps([str(worker.worker_id), str(claim.token), str(claim.trace)]), flush=True)
    os._exit(17)
""",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert process.returncode == 17
    old_id, token, trace = map(UUID, json.loads(process.stdout))
    deadline = time.monotonic() + 6
    while queue.metrics()["expired_leases"] == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert queue.metrics()["expired_leases"] >= 1
    queue.maintain()
    claim = queue.claim(10)
    assert claim is not None and claim.attempt == 2 and claim.token != token
    old = Queue(pool, old_id)
    assert old.finish(type(claim)(claim.job_id, token, 1, trace), "verified") == "stale"
    assert queue.finish(claim, "verified") == "succeeded"
    assert admin.execute(
        "SELECT attempt_count FROM veridex.processing_jobs WHERE id=%s",
        (receipt.job_id,),
    ).fetchone() == (2,)


def test_retry_exhaustion_and_expired_final_attempt(setup):
    admin, pool, _, _, submit, clear, _, _ = setup
    receipt = submit()
    clear(receipt)
    admin.execute(
        "UPDATE veridex.processing_jobs SET max_attempts=2 WHERE id=%s",
        (receipt.job_id,),
    )
    queue = Queue(pool)
    queue.maintain()
    first = queue.claim(10)
    assert first is not None
    assert queue.finish(first, "temporary_failure", 60_000) == "queued"
    assert queue.claim(10) is None
    admin.execute(
        "UPDATE veridex.processing_jobs SET available_at=clock_timestamp() WHERE id=%s",
        (receipt.job_id,),
    )
    final = queue.claim(10)
    assert final is not None and final.attempt == 2
    admin.execute(
        "UPDATE veridex.processing_jobs SET lease_expires_at=clock_timestamp() WHERE id=%s",
        (receipt.job_id,),
    )
    assert queue.finish(final, "verified") == "stale"
    queue.maintain()
    assert admin.execute(
        "SELECT status,last_error_code FROM veridex.processing_jobs WHERE id=%s",
        (receipt.job_id,),
    ).fetchone() == ("dead_letter", "lease_expired")


@pytest.mark.parametrize(
    "condition", ["wrong_hash", "revoked", "permanent", "exhausted", "managed"]
)
def test_clearance_revocation_and_failure_outcomes(setup, condition):
    admin, pool, corpus, _, submit, clear, _, _ = setup
    receipt = submit()
    clear(receipt, "0" * 64 if condition == "wrong_hash" else None)
    queue = Queue(pool)
    if condition == "managed":
        admin.execute(
            "UPDATE veridex.corpora SET storage_mode='managed' WHERE id=%s", (corpus,)
        )
    if condition == "exhausted":
        admin.execute(
            "UPDATE veridex.processing_jobs SET max_attempts=1 WHERE id=%s",
            (receipt.job_id,),
        )
    queue.maintain()
    claim = queue.claim(10)
    if condition in {"wrong_hash", "managed"}:
        assert claim is None
        assert admin.execute(
            "SELECT status FROM veridex.processing_jobs WHERE id=%s", (receipt.job_id,)
        ).fetchone() == ("rejected",)
    else:
        assert claim is not None
        if condition == "revoked":
            admin.execute(
                "UPDATE veridex.development_clearances SET revoked_at=now() WHERE asset_id=%s",
                (receipt.asset_id,),
            )
            assert not queue.verify_registration(claim, 3)
            assert queue.finish(claim, "verified") == "rejected"
        else:
            assert (
                queue.finish(
                    claim,
                    "permanent_failure"
                    if condition == "permanent"
                    else "temporary_failure",
                )
                == "dead_letter"
            )


def test_graceful_stop_finishes_current_job_without_claiming_another(setup):
    admin, pool, _, _, submit, clear, _, _ = setup
    first = submit("first")
    clear(first)
    second = submit("second")
    clear(second)
    stop = Event()

    def handler(claim, remaining):
        assert claim.job_id in {first.job_id, second.job_id} and remaining > 0
        stop.set()
        return "verified"

    run(Queue(pool), stop, handler=handler)
    assert {
        row[0]
        for row in admin.execute(
            "SELECT status FROM veridex.processing_jobs WHERE id IN (%s,%s)",
            (first.job_id, second.job_id),
        )
    } == {"succeeded", "queued"}


def test_legacy_committed_receipt_replays_without_creating_second_job(setup):
    admin, _, corpus, _, submit, _, _, _ = setup
    original = submit()
    admin.execute(
        """UPDATE veridex.ingestion_requests SET result=result-'job_id'
           WHERE result->>'asset_id'=%s""",
        (str(original.asset_id),),
    )
    replay = submit()
    assert replay.asset_id == original.asset_id and replay.job_id is None
    assert admin.execute(
        "SELECT count(*) FROM veridex.processing_jobs WHERE corpus_id=%s", (corpus,)
    ).fetchone() == (1,)


def test_worker_cli_performs_registered_handler_and_stops(setup):
    admin, _, _, _, submit, clear, _, _ = setup
    receipt = submit()
    clear(receipt)
    process = subprocess.Popen(
        [sys.executable, "-m", "veridex.processing", "--poll-seconds", "0.05"],
        env={
            **os.environ,
            "VERIDEX_WORKER_DATABASE_URL": os.environ["VERIDEX_TEST_WORKER_DSN"],
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10
        status = "blocked"
        while status != "succeeded" and time.monotonic() < deadline:
            assert process.poll() is None
            status = admin.execute(
                "SELECT status FROM veridex.processing_jobs WHERE id=%s",
                (receipt.job_id,),
            ).fetchone()[0]
            time.sleep(0.05)
        assert status == "succeeded"
    finally:
        process.terminate()
        _, diagnostics = process.communicate(timeout=6)
    assert process.returncode == 0
    assert '"event": "job_claimed"' in diagnostics
    assert '"event": "job_finished"' in diagnostics
    assert '"event": "worker_stopped"' in diagnostics


def test_workspace_retry_is_owner_only_and_bounded(setup):
    from fastapi.testclient import TestClient

    from veridex.api.app import Services, create_app
    from veridex.api.settings import Settings

    admin, pool, corpus, owner, submit, clear, registry, store = setup
    receipt = submit()
    clear(receipt)
    queue = Queue(pool)
    queue.maintain()
    first = queue.claim(10)
    assert first and queue.finish(first, "temporary_failure", 60000) == "queued"
    reader = uuid4()
    admin.execute(
        "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)", (corpus, reader)
    )
    admin.execute(
        "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
        (receipt.document_id, reader),
    )
    services = Services(
        registry,
        store,
        {"reader": reader, "owner": owner}.__getitem__,
        lambda: None,
        "local",
    )
    path = f"/v1/jobs/{receipt.job_id}/retry"
    with TestClient(
        create_app(Settings(database_url="unused", auth_mode="disabled"), services)
    ) as http:
        assert http.post(path).status_code == 401
        assert (
            http.post(path, headers={"Authorization": "Bearer reader"}).status_code
            == 404
        )
        headers = {"Authorization": "Bearer owner"}
        assert http.get("/v1/workspace", headers=headers).json()["documents"][0][
            "versions"
        ][0]["jobs"][0]["retry"]
        assert http.post(path, headers=headers).status_code == 200
        assert http.post(path, headers=headers).status_code == 409
        second = queue.claim(10)
        assert second and second.attempt == 2
        assert queue.finish(second, "permanent_failure") == "dead_letter"
        assert http.post(path, headers=headers).status_code == 409


def test_cloud_requires_separate_synthetic_asset_admission(setup):
    admin, pool, _, _, submit, clear, _, _ = setup
    receipt = submit()
    clear(receipt)
    queue = Queue(pool)
    queue.maintain()
    claim = queue.claim(60)
    assert claim and claim.job_id == receipt.job_id
    params = (claim.job_id, queue.worker_id, claim.token)
    with pool.connection() as db:
        assert db.execute(
            "SELECT veridex.job_dispatch(%s,%s,%s)", params
        ).fetchone() == (True,)
        assert db.execute(
            "SELECT veridex.cloud_dispatch(%s,%s,%s)", params
        ).fetchone() == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM veridex.cloud_synthetic_assets")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM veridex.cloud_index_targets()")
    admin.execute(
        """INSERT INTO veridex.cloud_synthetic_assets(asset_id,sha256,provenance)
           SELECT id,sha256,'controlled fixture' FROM veridex.file_assets WHERE id=%s""",
        (receipt.asset_id,),
    )
    with pool.connection() as db:
        assert db.execute(
            "SELECT veridex.cloud_dispatch(%s,%s,%s)", params
        ).fetchone() == (True,)
    admin.execute(
        "UPDATE veridex.cloud_synthetic_assets SET revoked_at=clock_timestamp() WHERE asset_id=%s",
        (receipt.asset_id,),
    )
    with pool.connection() as db:
        assert db.execute(
            "SELECT veridex.cloud_dispatch(%s,%s,%s)", params
        ).fetchone() == (False,)
        assert db.execute(
            "SELECT veridex.job_dispatch(%s,%s,%s)", params
        ).fetchone() == (False,)
    assert queue.finish(claim, "verified") == "rejected"
