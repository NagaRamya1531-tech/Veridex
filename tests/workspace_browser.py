"""Exercise the real two-version pipeline with loopback-only test identities."""

import json
import os
import socket
import subprocess
import time
from pathlib import Path
from threading import RLock, Thread
from uuid import uuid4

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from veridex import context, retrieval
from veridex.api import cloud_query, public_showcase, showcase_groq, workspace
from veridex.api.app import Services, create_app
from veridex.api.settings import Settings
from veridex.ingestion.contracts import Problem
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore


def check_workspace(admin, actor, first, index, encoder, tmp_path):
    reader, outsider = uuid4(), uuid4()
    corpus, doc = first.corpus_id, first.document_id
    admin.execute(
        "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false),(%s,%s,false)",
        (corpus, reader, corpus, outsider),
    )
    admin.execute(
        "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, reader)
    )

    def identify(label):
        try:
            return {"editor": actor, "reader": reader, "outsider": outsider}[label]
        except KeyError:
            raise Problem(401, "invalid_identity") from None

    with ConnectionPool(
        os.environ["VERIDEX_TEST_APP_DSN"],
        min_size=0,
        max_size=2,
        kwargs={"autocommit": True},
    ) as pool:
        services = Services(
            Registry(pool),
            LocalStore(tmp_path / "originals"),
            identify,
            lambda: None,
            "local",
            index,
            encoder,
        )
        app = create_app(
            Settings(database_url="unused", auth_mode="disabled"), services
        )
        headers = {"Authorization": "Bearer reader"}
        with TestClient(app) as http:
            body = {"corpus_id": str(corpus), "question": "budget", "mode": "search"}
            assert (
                http.post(
                    "/v1/query", headers=headers, json=body | {"actor": str(actor)}
                ).status_code
                == 422
            )
            answer = http.post("/v1/query", headers=headers, json=body)
            assert (
                answer.status_code == 200
                and answer.headers["cache-control"] == "no-store"
            )
            path = "/v1/sources/" + answer.json()["sources"][0]["id"]
            assert http.get(path, headers=headers).status_code == 200
            admin.execute(
                "DELETE FROM veridex.document_grants WHERE actor_id=%s", (reader,)
            )
            assert http.get(path, headers=headers).status_code == 404
            assert (
                http.post("/v1/query", headers=headers, json=body).json()["sources"]
                == []
            )
            admin.execute(
                "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
                (doc, reader),
            )
        # M22: compare the batched cloud path with the reference path under
        # actual PostgreSQL RLS, including production principal admission.
        admin.execute(
            "INSERT INTO veridex.production_principals VALUES (%s,true),(%s,true)",
            (reader, outsider),
        )
        registry = Registry(pool, production=True)
        request = workspace.Question.model_validate(body)

        def hosted(who=reader):
            return cloud_query.query(registry, who, request, index, encoder, uuid4())

        # Compare every field, including exact payload bytes and digest, with
        # the original app-role RLS query under actual PostgreSQL identities.
        original_scope = """
    SELECT i.document_id,i.embedding_id,i.point_count,i.ids_sha256,i.checksum,
           p.publication_id,a.version_id,d.title,v.ordinal,
           CASE WHEN sum(octet_length(s.payload)) OVER () <= %s
                THEN s.payload END,s.digest
    FROM veridex.index_publications i
    JOIN veridex.documents d ON d.id=i.document_id
    LEFT JOIN veridex.current_canonical_publications p ON p.document_id=d.id
    LEFT JOIN veridex.canonical_publications cp ON cp.id=p.publication_id
    LEFT JOIN veridex.canonical_artifacts a ON a.id=cp.artifact_id
    LEFT JOIN veridex.document_versions v ON v.id=a.version_id AND v.document_id=d.id
    LEFT JOIN LATERAL veridex.context_source(i.document_id,i.embedding_id) s ON true
    WHERE d.corpus_id=%s ORDER BY i.document_id LIMIT %s
"""

        def compare_scope(who):
            with pool.connection() as db, registry.transaction(db, who):
                reference_rows = db.execute(
                    original_scope, (8 * 1024**2, corpus, 101)
                ).fetchall()
                batch_rows = db.execute(cloud_query.SCOPE_SQL, (corpus,)).fetchall()
                assert batch_rows == reference_rows
                return batch_rows

        assert compare_scope(reader)
        assert compare_scope(outsider) == []
        reference = workspace.query(registry, reader, request, index, encoder)
        assert reference.sources and hosted() == reference
        assert hosted(outsider).sources == []
        rank = retrieval.rank

        def revoke_during_rank(*args, **kwargs):
            result = rank(*args, **kwargs)
            admin.execute(
                "DELETE FROM veridex.document_grants WHERE actor_id=%s", (reader,)
            )
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(retrieval, "rank", revoke_during_rank)
            with pytest.raises(Problem, match="target_unavailable"):
                hosted()
        assert hosted().sources == []
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, reader)
        )
        pack = context.pack

        def disable_before_release(*args, **kwargs):
            result = pack(*args, **kwargs)
            admin.execute(
                "UPDATE veridex.production_principals SET enabled=false WHERE actor_id=%s",
                (reader,),
            )
            return result

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(context, "pack", disable_before_release)
            with pytest.raises(Problem, match="target_unavailable"):
                hosted()
        with pytest.raises(Problem, match="identity_not_admitted"):
            hosted()
        admin.execute(
            "UPDATE veridex.production_principals SET enabled=true WHERE actor_id=%s",
            (reader,),
        )
        assert hosted() == reference
        # M23 public scope: dedicated non-login reader, actual RLS and the
        # exact reviewed current publication. No public grant to old versions.
        from .test_public_showcase import config, fixture_app

        public = uuid4()
        admin.execute(
            "INSERT INTO veridex.production_principals VALUES (%s,true)", (public,)
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,false)", (corpus, public)
        )
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, public)
        )
        with pool.connection() as db, registry.transaction(db, public):
            initial = cloud_query.snapshot(db, corpus, cloud_query.Meter(uuid4()))
        pinned = cloud_query.scope_sha256(initial)
        assert initial and len(initial) == 1

        def public_results():
            return cloud_query.query(
                registry, public, request, index, encoder, uuid4(), pinned_scope=pinned
            )

        assert public_results() == reference

        def public_answer():
            question = request.model_copy(update={"question": "When is MS-123 due?"})
            return cloud_query.query(
                registry,
                public,
                question,
                index,
                encoder,
                uuid4(),
                pinned_scope=pinned,
                public_answer=True,
            )

        actual_answer = public_answer()
        assert actual_answer.status == "answered"
        assert "December 31, 2026" in actual_answer.text
        assert len(actual_answer.sources) == 1
        doc_id, chunk_id = reference.sources[0].id.split(".")
        from uuid import UUID

        target = (UUID(doc_id), UUID(chunk_id))
        verified = public_showcase.read(
            registry, public, corpus, pinned, uuid4(), target
        )
        assert isinstance(verified, workspace.Preview) and verified.text
        admin.execute(
            "DELETE FROM veridex.document_grants WHERE actor_id=%s", (public,)
        )
        with pytest.raises(Problem, match="target_unavailable"):
            public_results()
        with pytest.raises(Problem, match="target_unavailable"):
            public_answer()
        with pytest.raises(Problem, match="target_unavailable"):
            public_showcase.read(registry, public, corpus, pinned, uuid4(), target)
        admin.execute(
            "INSERT INTO veridex.document_grants VALUES (%s,%s,false)", (doc, public)
        )
        admin.execute(
            "UPDATE veridex.production_principals SET enabled=false WHERE actor_id=%s",
            (public,),
        )
        with pytest.raises(Problem, match="identity_not_admitted"):
            public_results()
        admin.execute(
            "UPDATE veridex.production_principals SET enabled=true WHERE actor_id=%s",
            (public,),
        )
        assert public_results() == reference
        assert public_answer() == actual_answer

        marker = os.getenv("VERIDEX_BROWSER_MARKER")
        if not marker:
            return
        # Serve the real public API/index over isolated loopback for Chromium.
        # The production HTTPS config is validated separately; only the test
        # origin is replaced for browser loopback, and lifespan is disabled.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            public_config = config(public, corpus, pinned).model_copy(
                update={"public_origin": url}
            )

            # Only the external model transport is stubbed. Browser -> FastAPI ->
            # current RLS publication -> real index -> quote validation stays real.
            def select_fixture(req: httpx.Request) -> httpx.Response:
                body = json.loads(req.content)
                payload = json.loads(body["messages"][1]["content"])
                assert (
                    payload["question"]
                    == "What event is listed in the handover record?"
                )
                for evidence in payload["evidence"]:
                    for number, line in enumerate(evidence["lines"], 1):
                        if "MS-123 Project handover is due December 31, 2026." in line:
                            return httpx.Response(
                                200,
                                json={
                                    "model": showcase_groq.MODEL,
                                    "choices": [
                                        {
                                            "finish_reason": "stop",
                                            "message": {
                                                "content": json.dumps(
                                                    {
                                                        "status": "answered",
                                                        "selections": [
                                                            {
                                                                "source": evidence[
                                                                    "id"
                                                                ],
                                                                "first": number,
                                                                "focus": number,
                                                                "last": number,
                                                            }
                                                        ],
                                                    }
                                                )
                                            },
                                        }
                                    ],
                                    "usage": {
                                        "prompt_tokens": 200,
                                        "completion_tokens": 50,
                                    },
                                },
                            )
                raise AssertionError("Expected real current handover evidence")

            provider_client = httpx.Client(
                base_url=showcase_groq.ORIGIN,
                transport=httpx.MockTransport(select_fixture),
            )
            public_services = Services(
                registry,
                services.store,
                identify,
                lambda: None,
                "local",
                index,
                encoder,
                RLock(),
                showcase_groq.Groq(
                    provider_client,
                    showcase_groq.Quota(tmp_path / "browser-groq-quota.sqlite"),
                ),
            )
            public_app = fixture_app(public_config, public_services)
            public_server = uvicorn.Server(
                uvicorn.Config(
                    public_app, access_log=False, log_level="warning", lifespan="off"
                )
            )
            public_thread = Thread(
                target=public_server.run, kwargs={"sockets": [sock]}, daemon=True
            )
            public_thread.start()
            try:
                for _ in range(100):
                    if public_server.started:
                        break
                    time.sleep(0.05)
                assert public_server.started
                subprocess.run(
                    ["npm", "test", "--", "--workers=1", "showcase.spec.ts"],
                    cwd="apps/web",
                    env={**os.environ, "SHOWCASE_URL": url},
                    check=True,
                    timeout=100,
                )
            finally:
                public_server.should_exit = True
                provider_client.close()
                public_thread.join(10)
                assert not public_thread.is_alive()
        # Only in the dedicated fresh browser cluster. Exercise a real worker failure.
        admin.execute(
            """INSERT INTO veridex.development_clearances
            (asset_id,sha256,stage,execution_scope,approval_reference)
            SELECT asset_id,sha256,stage,'local_metadata','synthetic browser fixture'
            FROM veridex.processing_jobs WHERE version_id=%s AND stage='verify_registration'""",
            (first.version_id,),
        )
        admin.execute("SELECT veridex.maintain_jobs()")
        worker = uuid4()
        job, claim = admin.execute(
            "SELECT job_id,token FROM veridex.claim_job(%s,30)", (worker,)
        ).fetchone()
        assert admin.execute(
            "SELECT veridex.finish_job(%s,%s,%s,'temporary_failure',60000)",
            (job, worker, claim),
        ).fetchone() == ("queued",)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            server = uvicorn.Server(
                uvicorn.Config(app, access_log=False, log_level="warning")
            )
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                assert server.started
                if directory := os.getenv("VERIDEX_DRILL"):
                    from .operations import drill

                    drill(
                        f"http://127.0.0.1:{sock.getsockname()[1]}",
                        body,
                        path.split("/")[-1],
                        reader,
                        outsider,
                        index,
                        encoder,
                        Path(directory),
                        tmp_path / "originals",
                    )
                subprocess.run(
                    ["npm", "test", "--", "--workers=1", "workspace.spec.ts"],
                    cwd="apps/web",
                    env={
                        **os.environ,
                        "WORKSPACE_URL": f"http://127.0.0.1:{sock.getsockname()[1]}",
                        "FIXTURE_PDF": str(tmp_path / "table.pdf"),
                    },
                    check=True,
                    timeout=100,
                )
                Path(marker).touch()
            finally:
                server.should_exit = True
                thread.join(10)
                assert not thread.is_alive()
