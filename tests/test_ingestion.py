import hashlib
import io
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool
from pydantic import SecretStr
from pypdf import PdfWriter

from veridex.api.app import Services, create_app, verify_identity
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Metadata, Problem, Target
from veridex.ingestion.files import inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore


@pytest.fixture
def pdf():
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(stream)
    return stream.getvalue()


@pytest.fixture
def database():
    admin_dsn = os.getenv("VERIDEX_TEST_ADMIN_DSN")
    app_dsn = os.getenv("VERIDEX_TEST_APP_DSN")
    if not admin_dsn or not app_dsn:
        pytest.skip("disposable PostgreSQL connection strings were not supplied")
    with (
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=1, max_size=4, kwargs={"autocommit": True}
        ) as pool,
    ):
        corpus, other, actor, outsider = (uuid4() for _ in range(4))
        admin.execute(
            "INSERT INTO veridex.corpora VALUES (%s,'local','local'),(%s,'managed','managed')",
            (corpus, other),
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true),(%s,%s,true)",
            (corpus, actor, other, outsider),
        )
        yield Registry(pool), admin, corpus, other, actor, outsider


def test_received_file_format_and_size(pdf):
    result = inspect_upload(io.BytesIO(pdf), "sample.pdf", "application/pdf", len(pdf))
    assert result.sha256 == hashlib.sha256(pdf).hexdigest()
    for filename, body, limit, code in (
        ("bad.pdf", b"", 100, "empty_file"),
        ("bad.pdf", b"invalid", 100, "signature_mismatch"),
        ("bad.pdf", pdf, len(pdf) - 1, "file_too_large"),
        ("../report.pdf", pdf, len(pdf), "invalid_filename"),
    ):
        with pytest.raises(Problem, match=code):
            inspect_upload(io.BytesIO(body), filename, "application/pdf", limit)


def test_local_storage_is_create_only(tmp_path, pdf):
    store = LocalStore(tmp_path)
    old = inspect_upload(io.BytesIO(pdf), "original.pdf", "application/pdf", len(pdf))
    key = uuid4()
    store.create(key, old)
    store.verify(key, old)
    (tmp_path / str(key)).write_bytes(b"changed")
    store.create(key, old)
    with pytest.raises(Problem, match="stored_integrity_failure"):
        store.verify(key, old)


def test_supabase_identity_fails_closed():
    actor = uuid4()
    responses = iter(
        [
            httpx.Response(200, json={"id": str(actor), "is_anonymous": False}),
            httpx.Response(200, json={"id": str(actor), "is_anonymous": True}),
            httpx.Response(401),
        ]
    )
    with httpx.Client(
        base_url="https://example.invalid/auth/v1/",
        transport=httpx.MockTransport(lambda request: next(responses)),
    ) as client:
        assert verify_identity(client, "token") == actor
        for _ in range(2):
            with pytest.raises(Problem, match="invalid_identity"):
                verify_identity(client, "token")


def test_api_upload_retry_revision_and_rls(database, pdf, tmp_path):
    registry, admin, corpus, _, actor, outsider = database
    services = Services(
        registry,
        LocalStore(tmp_path),
        lambda token: {"owner": actor, "other": outsider}[token],
        lambda: None,
        "local",
    )
    settings = Settings(database_url=SecretStr("unused"), auth_mode="disabled")
    with TestClient(create_app(settings, services)) as client:
        url = "/v1/documents"
        args = {
            "data": {
                "metadata": '{"title":"Sample","source_reference":"local-fixture"}',
                "corpus_id": str(corpus),
            },
            "files": {"file": ("sample.pdf", pdf, "application/pdf")},
        }
        headers = {"Authorization": "Bearer owner", "Idempotency-Key": "one"}
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 200
        assert client.post(url, **args).status_code == 401
        assert (
            client.post(
                url, **args, headers={**headers, "Authorization": "Bearer other"}
            ).status_code
            == 403
        )
        response = client.post(url, **args, headers=headers)
        assert response.status_code == 202, response.text
        assert response.headers["X-Trace-ID"]
        receipt = response.json()
        document = url + "/" + receipt["document_id"]
        assert client.post(url, **args, headers=headers).json() == receipt
        assert (
            client.get(
                document, headers={**headers, "Authorization": "Bearer other"}
            ).status_code
            == 404
        )
        assert client.get(document, headers=headers).status_code == 200
        revised = client.post(document + "/versions", **args, headers=headers)
        assert revised.status_code == 202, revised.text
        assert revised.json()["version_id"] != receipt["version_id"]
        assert len(list(tmp_path.iterdir())) == 2
        assert (
            admin.execute(
                "SELECT metadata->>'source_reference' FROM veridex.file_assets WHERE id=%s",
                (receipt["asset_id"],),
            ).fetchone()[0]
            == "local-fixture"
        )
        assert (
            client.post(
                url,
                data=args["data"],
                files={"file": ("bad.pdf", b"bad", "application/pdf")},
                headers=headers,
            ).status_code
            == 415
        )
        new_args = {
            **args,
            "data": {**args["data"], "metadata": '{"title":"Different"}'},
        }
        assert client.post(url, **new_args, headers=headers).status_code == 409

    # Use the very same physical connection across identities.
    with registry.pool.connection() as db:
        with registry.transaction(db, actor):
            assert (
                db.execute(
                    "SELECT count(*) FROM veridex.documents WHERE id=%s",
                    (receipt["document_id"],),
                ).fetchone()[0]
                == 1
            )
        with registry.transaction(db, outsider):
            assert (
                db.execute(
                    "SELECT count(*) FROM veridex.documents WHERE id=%s",
                    (receipt["document_id"],),
                ).fetchone()[0]
                == 0
            )
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            registry.transaction(db, actor),
        ):
            db.execute("UPDATE veridex.file_assets SET display_name='replacement'")


def test_missing_external_approval_never_calls_storage(database, pdf, tmp_path):
    registry, _, _, other, _, outsider = database
    store = LocalStore(tmp_path)
    upload = inspect_upload(io.BytesIO(pdf), "test.pdf", "application/pdf", len(pdf))
    with pytest.raises(Problem, match="external_storage_not_approved"):
        registry.receipt(
            outsider,
            Target(corpus_id=other),
            Metadata(title="Report"),
            upload,
            "rights",
            "managed",
            "test-bucket",
            store,
        )
    assert list(tmp_path.iterdir()) == []


def test_uncertain_create_retry_and_orphan_retirement(database, pdf, tmp_path):
    registry, admin, corpus, _, actor, _ = database

    class UncertainStore(LocalStore):
        def create(self, key, upload):
            super().create(key, upload)
            raise OSError("simulated timeout after storage write")

    def submit(key, store):
        upload = inspect_upload(
            io.BytesIO(pdf), "test.pdf", "application/pdf", len(pdf)
        )
        return registry.receipt(
            actor,
            Target(corpus_id=corpus),
            Metadata(title="Report"),
            upload,
            key,
            "local",
            "local",
            store,
        )

    with pytest.raises(OSError):
        submit("retry", UncertainStore(tmp_path))
    assert len(list(tmp_path.iterdir())) == 1
    result = submit("retry", LocalStore(tmp_path))
    assert result == submit("retry", LocalStore(tmp_path))
    scope = f"create:{corpus}"
    assert not registry.retire(actor, scope, "retry", LocalStore(tmp_path), 0)

    with pytest.raises(OSError):
        submit("orphan", UncertainStore(tmp_path))
    admin.execute(
        "UPDATE veridex.ingestion_requests SET updated_at=now()-interval '1 hour' WHERE scope=%s",
        (scope,),
    )
    assert registry.retire(actor, scope, "orphan", LocalStore(tmp_path), 60)
    assert len(list(tmp_path.iterdir())) == 1
    with pytest.raises(Problem, match="request_retired"):
        submit("orphan", LocalStore(tmp_path))


def test_concurrent_duplicate_and_cleanup_are_fenced(database, pdf, tmp_path):
    registry, _, corpus, _, actor, _ = database
    entered = Event()
    release = Event()

    class PausedStore(LocalStore):
        def create(self, key, upload):
            entered.set()
            assert release.wait(5)
            super().create(key, upload)

    def submit(storage):
        file = inspect_upload(io.BytesIO(pdf), "test.pdf", "application/pdf", len(pdf))
        return registry.receipt(
            actor,
            Target(corpus_id=corpus),
            Metadata(title="Report"),
            file,
            "race",
            "local",
            "local",
            storage,
        )

    with ThreadPoolExecutor() as threads:
        first = threads.submit(submit, PausedStore(tmp_path))
        assert entered.wait(5)
        try:
            with pytest.raises(Problem, match="request_in_progress"):
                submit(LocalStore(tmp_path))
            with pytest.raises(Problem, match="request_in_progress"):
                registry.retire(
                    actor, f"create:{corpus}", "race", LocalStore(tmp_path), 0
                )
        finally:
            release.set()
        assert first.result(timeout=5) == submit(LocalStore(tmp_path))
    assert len(list(tmp_path.iterdir())) == 1


def test_chunked_body_and_file_limits(tmp_path, pdf):
    services = Services(
        None, LocalStore(tmp_path), lambda token: uuid4(), lambda: None, "local"
    )
    settings = Settings(
        database_url=SecretStr("unused"),
        auth_mode="disabled",
        file_bytes=len(pdf) - 1,
        multipart_overhead=1024,
    )
    headers = {"Authorization": "Bearer mock", "Idempotency-Key": "cap"}
    with TestClient(create_app(settings, services)) as client:
        response = client.post(
            "/v1/documents",
            data={"corpus_id": str(uuid4()), "metadata": '{"title":"Report"}'},
            files={"file": ("file.pdf", pdf, "application/pdf")},
            headers=headers,
        )
        assert response.status_code == 413
        assert response.json()["code"] == "file_too_large"
        boundary = "veridex-test"
        parts = iter(
            [
                (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="file";'
                    ' filename="sample.pdf"\r\n\r\n'
                ).encode(),
                b"x" * 2048,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        response = client.post(
            "/v1/documents",
            content=parts,
            headers={
                **headers,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        assert response.status_code == 413
        assert response.json()["code"] == "request_too_large"


def test_database_finalization_rolls_back_after_object_write(database, pdf, tmp_path):
    registry, admin, corpus, _, actor, _ = database

    class FailingRegistry(Registry):
        def register(self, db, *args):
            super().register(db, *args)
            db.execute("SELECT 1/0")

    def submit(active_registry):
        upload = inspect_upload(
            io.BytesIO(pdf), "test.pdf", "application/pdf", len(pdf)
        )
        return active_registry.receipt(
            actor,
            Target(corpus_id=corpus),
            Metadata(title="Report"),
            upload,
            "db-fail",
            "local",
            "local",
            LocalStore(tmp_path),
        )

    with pytest.raises(psycopg.errors.DivisionByZero):
        submit(FailingRegistry(registry.pool))
    assert (
        admin.execute(
            "SELECT count(*) FROM veridex.documents WHERE corpus_id=%s", (corpus,)
        ).fetchone()[0]
        == 0
    )
    assert len(list(tmp_path.iterdir())) == 1
    assert submit(registry) == submit(registry)
    assert len(list(tmp_path.iterdir())) == 1


def test_office_archive_traversal_is_rejected():
    from zipfile import ZipFile

    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("../outside.xml", "outside")
    data.seek(0)
    with pytest.raises(Problem, match="unsafe_archive_entry"):
        inspect_upload(data, "test.xlsx", "application/octet-stream", 4096)


def test_concurrent_revisions_have_distinct_order(database, pdf, tmp_path):
    registry, admin, corpus, _, actor, _ = database
    storage = LocalStore(tmp_path)

    def submit(key, document_id=None):
        upload = inspect_upload(
            io.BytesIO(pdf), "sample.pdf", "application/pdf", len(pdf)
        )
        return registry.receipt(
            actor,
            Target(corpus_id=corpus, document_id=document_id),
            Metadata(title="Report"),
            upload,
            key,
            "local",
            "local",
            storage,
        )

    original = submit("original")
    with ThreadPoolExecutor() as threads:
        first = threads.submit(submit, "revision-a", original.document_id)
        second = threads.submit(submit, "revision-b", original.document_id)
        ids = {
            first.result(timeout=10).version_id,
            second.result(timeout=10).version_id,
        }
    assert len(ids) == 2
    revisions = admin.execute(
        """SELECT id,ordinal,predecessor_id FROM veridex.document_versions
        WHERE document_id=%s ORDER BY ordinal""",
        (original.document_id,),
    ).fetchall()
    assert [row[1] for row in revisions] == [1, 2, 3]
    assert revisions[1][2] == revisions[0][0]
    assert revisions[2][2] == revisions[1][0]


@pytest.mark.parametrize("endpoint", ["workspace", "document", "job", "downgrade"])
def test_metadata_release_rechecks_grants(
    database, pdf, tmp_path, monkeypatch, endpoint
):
    from veridex.api import workspace

    registry, admin, corpus, other, actor, reader = database
    upload = inspect_upload(io.BytesIO(pdf), "sample.pdf", "application/pdf", len(pdf))
    receipt = registry.receipt(
        actor,
        Target(corpus_id=corpus),
        Metadata(title="Restricted"),
        upload,
        "metadata",
        "local",
        "local",
        LocalStore(tmp_path),
    )
    admin.execute(
        "INSERT INTO veridex.document_grants VALUES (%s,%s,true)",
        (receipt.document_id, reader),
    )
    assert not workspace.workspace(registry, reader, "local")["documents"]
    assert workspace.workspace(registry, reader, "managed")["corpora"][0]["id"] == str(
        other
    )
    admin.execute(
        "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)", (corpus, reader)
    )
    assert workspace.workspace(registry, reader, "local")["documents"][0]["write"]
    if endpoint in ("workspace", "downgrade"):
        confirm = workspace.confirm_workspace

        def revoke(*args):
            if endpoint == "workspace":
                admin.execute(
                    "DELETE FROM veridex.corpus_grants WHERE actor_id=%s AND corpus_id=%s",
                    (reader, corpus),
                )
            else:
                admin.execute(
                    "UPDATE veridex.document_grants SET can_revise=false WHERE actor_id=%s",
                    (reader,),
                )
            confirm(*args)

        monkeypatch.setattr(workspace, "confirm_workspace", revoke)
        with pytest.raises(Problem, match="workspace_changed"):
            workspace.workspace(registry, reader, "local")
    else:
        check = registry.confirm_metadata

        def withdraw(*args):
            admin.execute(
                "DELETE FROM veridex.document_grants WHERE actor_id=%s", (reader,)
            )
            check(*args)

        monkeypatch.setattr(registry, "confirm_metadata", withdraw)
        with pytest.raises(Problem, match="target_unavailable"):
            if endpoint == "job":
                assert receipt.job_id
                registry.job_status(reader, receipt.job_id)
            else:
                registry.view(reader, receipt.document_id)
