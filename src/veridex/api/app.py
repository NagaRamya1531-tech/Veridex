import asyncio
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import (
    AbstractContextManager,
    ExitStack,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Annotated, Any
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Error as DatabaseError
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import ValidationError
from qdrant_client import QdrantClient
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect
from tiktoken import Encoding

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.ingestion.contracts import (
    Metadata,
    ObjectStore,
    Problem,
    Receipt,
    Target,
    Upload,
)
from veridex.ingestion.files import CHUNK
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore, SupabaseStore

from . import (
    archive,
    browser_auth,
    cloud_query,
    public_showcase,
    showcase_groq,
    workspace,
)
from .security import WindowLimiter
from .settings import Settings

logger = logging.getLogger("veridex.api")


@dataclass
class Services:
    registry: Registry
    store: ObjectStore
    identity: Callable[[str], UUID]
    ready: Callable[[], None]
    destination: str
    index: QdrantClient | None = None
    encoder: Encoding | None = None
    index_lock: AbstractContextManager[object] | None = None
    groq: showcase_groq.Groq | None = None


def verify_identity(
    client: httpx.Client, token: str, *, production: bool = False
) -> UUID:
    result = client.get("user", headers={"Authorization": f"Bearer {token}"})
    if result.status_code in {400, 401, 403, 422}:
        raise Problem(401, "invalid_identity")
    result.raise_for_status()
    try:
        body = result.json()
        if not isinstance(body, dict):
            raise ValueError("invalid user record")
        if body.get("is_anonymous"):
            raise Problem(401, "invalid_identity")
        if production:
            if (
                body.get("is_anonymous") is not False
                or body.get("role") != "authenticated"
                or body.get("aud") != "authenticated"
                or not isinstance(body.get("email_confirmed_at"), str)
            ):
                raise Problem(401, "invalid_identity")
            try:
                confirmed = datetime.fromisoformat(body["email_confirmed_at"])
                if confirmed.utcoffset() is None:
                    raise ValueError("missing timezone")
            except ValueError:
                raise Problem(401, "invalid_identity") from None
        actor = UUID(body["id"])
        if actor.int == 0:
            raise Problem(401, "invalid_identity")
        return actor
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise Problem(503, "identity_unavailable") from exc


def disabled_identity(token: str) -> UUID:
    raise Problem(401, "invalid_identity")


async def receive_form(request: Request, limit: int, timeout: float) -> FormData:
    async def bounded_body() -> AsyncGenerator[bytes, None]:
        received = 0
        stream = request.stream()
        deadline = asyncio.get_running_loop().time() + timeout
        try:
            while True:
                async with asyncio.timeout_at(deadline):
                    chunk = await anext(stream)
                received += len(chunk)
                if received > limit:
                    raise MultiPartException("request_too_large")
                yield chunk
        except StopAsyncIteration:
            return
        except TimeoutError as exc:
            raise MultiPartException("upload_timeout") from exc
        except ClientDisconnect as exc:
            raise MultiPartException("client_disconnected") from exc

    try:
        return await MultiPartParser(
            request.headers,
            bounded_body(),
            max_files=1,
            max_fields=2,
            max_part_size=8192,
        ).parse()
    except MultiPartException as exc:
        if exc.message == "request_too_large":
            raise Problem(413, "request_too_large") from exc
        if exc.message == "upload_timeout":
            raise Problem(408, "upload_timeout") from exc
        raise Problem(422, "invalid_multipart") from exc


def persist(
    services: Services,
    settings: Settings,
    actor: UUID,
    target: Target,
    metadata: Metadata,
    file: UploadFile,
    key: str,
    trace_id: UUID,
) -> Receipt:
    with NamedTemporaryFile() as staged:
        size = 0
        while chunk := file.file.read(CHUNK):
            size += len(chunk)
            if size > settings.upload_limit:
                raise Problem(413, "file_too_large")
            staged.write(chunk)
        staged.flush()
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "veridex.ingestion.inspect_file",
                    staged.name,
                    file.filename or "",
                    file.content_type or "",
                    str(settings.upload_limit),
                ],
                timeout=settings.processing_timeout,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={},
                check=True,
            )
            evidence = json.loads(result.stdout)
        except subprocess.TimeoutExpired as exc:
            raise Problem(422, "inspection_timeout") from exc
        except (subprocess.CalledProcessError, ValueError) as exc:
            raise Problem(422, "malformed_file") from exc
        if "code" in evidence:
            raise Problem(evidence["status"], evidence["code"])
        staged.seek(0)
        upload = Upload(
            staged.file,
            evidence["sha256"],
            evidence["size"],
            file.filename or "",
            evidence["media_type"],
        )
        return services.registry.receipt(
            actor,
            target,
            metadata,
            upload,
            key,
            settings.mode,
            services.destination,
            services.store,
            trace_id,
        )


def create_app(
    settings: Settings | None = None,
    services: Services | None = None,
    *,
    cloud_index_dsn: str | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config = settings or Settings.from_env()
        if cloud_index_dsn and (
            config.profile != "production"
            or config.index_path != Path("/data/index")
            or config.mode != "local"
            or services is not None
        ):
            raise ValueError(
                "Cloud index publishing requires the isolated production contract."
            )
        if config.showcase_actor is not None and not cloud_index_dsn:
            raise ValueError("Public showcase requires the cloud index publisher.")
        app.state.settings = config
        app.state.upload_slots = asyncio.Semaphore(config.concurrent_uploads)
        app.state.request_slots = asyncio.Semaphore(config.concurrent_requests)
        app.state.peer_limits = WindowLimiter(
            config.requests_per_peer_minute, global_limit=config.requests_global_minute
        )
        app.state.showcase_limits = WindowLimiter(24, global_limit=24)
        app.state.showcase_slots = asyncio.Semaphore(1)
        app.state.actor_limits = WindowLimiter(
            config.requests_per_actor_minute, global_limit=config.requests_global_minute
        )
        if services:
            if config.profile == "production":
                raise ValueError("Production cannot use injected development services.")
            app.state.services = services
            yield
            return
        with ExitStack() as stack:
            pool = stack.enter_context(
                ConnectionPool(
                    config.database_url.get_secret_value(),
                    min_size=0,
                    max_size=config.concurrent_uploads + 2,
                    timeout=config.network_timeout,
                    kwargs={
                        "autocommit": True,
                        "connect_timeout": max(1, int(config.network_timeout)),
                        "options": f"-c statement_timeout={int(config.network_timeout * 1000)}",
                    },
                )
            )

            def ready() -> None:
                with pool.connection() as db:
                    with db.transaction():
                        db.execute("SET LOCAL ROLE veridex_app")
                        db.execute("SELECT id FROM veridex.corpora LIMIT 1")
                        db.execute(
                            "SELECT document_id FROM veridex.index_publications LIMIT 0"
                        )
                        if config.profile == "production":
                            db.execute(
                                "SELECT veridex.production_actor_enabled()"
                            ).fetchone()
                        if db.execute(
                            "SELECT has_function_privilege('veridex.retry_job(uuid)', 'execute')"
                        ).fetchone() != (True,):
                            raise Problem(503, "schema_unavailable")
                        if cloud_index_dsn and db.execute(
                            "SELECT has_function_privilege("
                            "'veridex.batch_context_scope(uuid)', 'execute')"
                        ).fetchone() != (True,):
                            raise Problem(503, "schema_unavailable")

            identity = disabled_identity
            project_url = (config.supabase_url or "").rstrip("/")
            if config.auth_mode == "supabase" and config.publishable_key:
                auth = stack.enter_context(
                    httpx.Client(
                        base_url=f"{project_url}/auth/v1/",
                        headers={"apikey": config.publishable_key.get_secret_value()},
                        timeout=config.network_timeout,
                        trust_env=False,
                        follow_redirects=False,
                    )
                )
                identity = partial(
                    verify_identity, auth, production=config.profile == "production"
                )
            store: ObjectStore
            local_root: Path | None = None
            if config.mode == "managed" and config.storage_secret:
                storage_key = config.storage_secret.get_secret_value()
                storage = stack.enter_context(
                    httpx.Client(
                        base_url=f"{project_url}/storage/v1/",
                        headers={
                            "apikey": storage_key,
                            **(
                                {"Authorization": f"Bearer {storage_key}"}
                                if storage_key.startswith("eyJ")
                                else {}
                            ),
                        },
                        timeout=config.network_timeout,
                    )
                )
                managed_store = SupabaseStore(storage, config.bucket)
                store = managed_store
                destination = f"{project_url}/{config.bucket}"
            else:
                local_root = config.local_root
                local_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                store = LocalStore(local_root)
                destination = "local"

            def check_ready() -> None:
                ready()
                if local_root is not None and not local_root.is_dir():
                    raise Problem(503, "storage_unavailable")
                if publisher is not None and not publisher.ready():
                    raise Problem(503, "index_unavailable")
                if index is not None:
                    try:
                        with publisher.lock if publisher else nullcontext():
                            index.get_collections()
                    except (ValueError, RuntimeError) as exc:
                        raise Problem(503, "index_unavailable") from exc
                if config.mode == "managed":
                    managed_store.check_private()

            index = None
            encoder = None
            publisher = None
            if config.index_path:
                encoder = load_tokenizer(VOCAB_PATH)
                index = QdrantClient(
                    path=str(config.index_path),
                    force_disable_check_same_thread=bool(cloud_index_dsn),
                )
                stack.callback(index.close)
                if cloud_index_dsn:
                    from veridex.cloud_index import IndexPublisher

                    publisher = stack.enter_context(
                        IndexPublisher(cloud_index_dsn, index).active()
                    )
            provider = None
            if (
                config.showcase_groq_free_confirmed
                and config.showcase_groq_key is not None
            ):
                client = stack.enter_context(
                    httpx.Client(
                        base_url=showcase_groq.ORIGIN,
                        headers={
                            "Authorization": "Bearer "
                            + config.showcase_groq_key.get_secret_value()
                        },
                        timeout=showcase_groq.TIMEOUT,
                        trust_env=False,
                        follow_redirects=False,
                    )
                )
                provider = showcase_groq.Groq(
                    client, showcase_groq.Quota(Path("/data/groq-quota.sqlite3"))
                )
            app.state.services = Services(
                Registry(pool, production=config.profile == "production"),
                store,
                identity,
                check_ready,
                destination,
                index,
                encoder,
                publisher.lock if publisher else None,
                provider,
            )
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def trace(request: Request, call_next: Any) -> Response:
        request.state.trace_id = str(uuid4())
        started = monotonic()
        # Explicit development settings support the isolated demo boundary
        # tests even when ASGI lifespan has not run. An uninitialized or
        # production app without established services never admits requests.
        config: Settings | None = getattr(request.app.state, "settings", settings)
        production = config is not None and config.profile == "production"
        if config is None or (
            production and not hasattr(request.app.state, "services")
        ):
            response: Response = await problem(
                request, Problem(503, "service_not_initialized")
            )
        elif production and request.url.path.startswith("/v1/"):
            origin = request.headers.get("Origin")
            peer = request.client.host if request.client else "unknown"
            # Do not accept caller-controlled forwarded IP headers.
            if origin is not None and origin != config.public_origin:
                response = await problem(request, Problem(403, "origin_denied"))
            elif request.url.path.startswith("/v1/showcase"):
                if config.showcase_actor is None:
                    response = await problem(
                        request, Problem(404, "target_unavailable")
                    )
                elif not request.app.state.showcase_limits.admit(peer):
                    response = await problem(
                        request, Problem(429, "request_rate_limited")
                    )
                elif request.app.state.showcase_slots.locked():
                    response = await problem(
                        request, Problem(503, "request_capacity_reached")
                    )
                else:
                    async with request.app.state.showcase_slots:
                        response = await call_next(request)
            elif not request.app.state.peer_limits.admit(peer):
                response = await problem(request, Problem(429, "request_rate_limited"))
            elif request.app.state.request_slots.locked():
                response = await problem(
                    request, Problem(503, "request_capacity_reached")
                )
            else:
                async with request.app.state.request_slots:
                    response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Trace-ID"] = request.state.trace_id
        if production:
            assert config is not None
            response.headers["Content-Security-Policy"] = browser_auth.login_csp(
                config, request.url.path
            )
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
            response.headers["Permissions-Policy"] = (
                "camera=(), microphone=(), geolocation=()"
            )
            if response.status_code == 429:
                response.headers["Retry-After"] = "60"
        logger.info(
            json.dumps(
                {
                    "event": "request_finished",
                    "trace_id": request.state.trace_id,
                    "duration_ms": round((monotonic() - started) * 1000, 2),
                    "method": request.method
                    if request.method in {"GET", "POST", "HEAD", "OPTIONS"}
                    else "OTHER",
                    "status": response.status_code,
                }
            )
        )
        return response

    @app.exception_handler(Problem)
    async def problem(request: Request, error: Problem) -> JSONResponse:
        return JSONResponse(
            {
                "code": error.code,
                "message": error.code.replace("_", " "),
                "trace_id": request.state.trace_id,
            },
            status_code=error.status,
        )

    @app.exception_handler(RequestValidationError)
    async def validation(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        return await problem(request, Problem(422, "invalid_request"))

    async def dependency_failure(request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, DatabaseError):
            sqlstate = error.sqlstate
            logger.warning(
                json.dumps(
                    {
                        "event": "database_dependency_failed",
                        "trace_id": request.state.trace_id,
                        "sqlstate": sqlstate
                        if isinstance(sqlstate, str)
                        and re.fullmatch(r"[A-Z0-9]{5}", sqlstate)
                        else "unknown",
                    }
                )
            )
        return await problem(request, Problem(503, "dependency_unavailable"))

    for error_type in (httpx.HTTPError, DatabaseError, PoolTimeout, OSError):
        app.add_exception_handler(error_type, dependency_failure)

    def current_services(request: Request) -> Services:
        result: Services | None = getattr(request.app.state, "services", None)
        if result is None:
            raise Problem(503, "service_not_initialized")
        return result

    @app.get("/v1/auth/browser")
    def browser_sign_in(request: Request) -> browser_auth.BrowserAuth:
        config = browser_auth.configuration(request.app.state.settings)
        if config is None:
            raise Problem(404, "target_unavailable")
        return config

    @app.get("/healthz")
    def health(response: Response) -> dict[str, str]:
        revision = os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")
        if re.fullmatch("[0-9a-f]{40}", revision):
            response.headers["X-Veridex-Revision"] = revision
        return {"status": "ok"}

    @app.get("/readyz")
    def ready(deps: Annotated[Services, Depends(current_services)]) -> dict[str, str]:
        deps.ready()
        return {"status": "ready"}

    def identity(
        request: Request, deps: Annotated[Services, Depends(current_services)]
    ) -> UUID:
        headers = request.headers.getlist("Authorization")
        match = (
            re.fullmatch(r"Bearer ([^\s]{1,8192})", headers[0], re.I)
            if len(headers) == 1
            else None
        )
        if not match:
            raise Problem(401, "invalid_identity")
        actor = deps.identity(match[1])
        if actor == request.app.state.settings.showcase_actor:
            raise Problem(403, "identity_not_admitted")
        if request.app.state.settings.profile == "production":
            if not request.app.state.actor_limits.admit(str(actor)):
                raise Problem(429, "request_rate_limited")
            deps.registry.require_access(actor)
        return actor

    async def ingest(
        request: Request, actor: UUID, document_id: UUID | None
    ) -> Receipt:
        config: Settings = request.app.state.settings
        deps = current_services(request)
        key = request.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", key):
            raise Problem(422, "invalid_idempotency_key")
        if (
            not request.headers.get("Content-Type", "")
            .lower()
            .startswith("multipart/form-data;")
        ):
            raise Problem(415, "multipart_required")
        limit = config.upload_limit + config.multipart_overhead
        length = request.headers.get("Content-Length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 12:
                raise Problem(422, "invalid_content_length")
            if int(length) > limit:
                raise Problem(413, "request_too_large")
        slots: asyncio.Semaphore = request.app.state.upload_slots
        if slots.locked():
            raise Problem(503, "upload_capacity_reached")
        async with slots:
            form = await receive_form(request, limit, config.receive_timeout)
            try:
                if sorted(key for key, _ in form.multi_items()) != [
                    "corpus_id",
                    "file",
                    "metadata",
                ]:
                    raise Problem(422, "invalid_multipart_fields")
                file = form["file"]
                if not isinstance(file, UploadFile):
                    raise Problem(422, "file_required")
                try:
                    target = Target.model_validate(
                        {"corpus_id": form["corpus_id"], "document_id": document_id}
                    )
                    raw_metadata = form["metadata"]
                    if not isinstance(raw_metadata, str):
                        raise Problem(422, "invalid_metadata")
                    metadata = Metadata.model_validate_json(raw_metadata)
                except (ValidationError, TypeError) as exc:
                    raise Problem(422, "invalid_metadata") from exc
                return await run_in_threadpool(
                    persist,
                    deps,
                    config,
                    actor,
                    target,
                    metadata,
                    file,
                    key,
                    UUID(request.state.trace_id),
                )
            finally:
                await form.close()

    @app.post("/v1/documents", status_code=202)
    async def create_document(
        request: Request, actor: Annotated[UUID, Depends(identity)]
    ) -> Receipt:
        return await ingest(request, actor, None)

    @app.post("/v1/documents/{document_id}/versions", status_code=202)
    async def add_version(
        document_id: UUID, request: Request, actor: Annotated[UUID, Depends(identity)]
    ) -> Receipt:
        return await ingest(request, actor, document_id)

    @app.get("/v1/documents/{document_id}")
    def view_document(
        document_id: UUID,
        actor: Annotated[UUID, Depends(identity)],
        deps: Annotated[Services, Depends(current_services)],
    ) -> dict[str, Any]:
        return deps.registry.view(actor, document_id)

    @app.get("/v1/jobs/{job_id}")
    def view_job(
        job_id: UUID,
        actor: Annotated[UUID, Depends(identity)],
        deps: Annotated[Services, Depends(current_services)],
    ) -> dict[str, Any]:
        return deps.registry.job_status(actor, job_id)

    @app.get("/v1/workspace")
    def dashboard(
        request: Request, actor: Annotated[UUID, Depends(identity)]
    ) -> dict[str, object]:
        return workspace.workspace(
            current_services(request).registry, actor, request.app.state.settings.mode
        )

    @app.post("/v1/jobs/{job_id}/retry")
    def retry(
        job_id: UUID, request: Request, actor: Annotated[UUID, Depends(identity)]
    ) -> dict[str, str]:
        registry = current_services(request).registry
        with registry.pool.connection() as db, registry.transaction(db, actor):
            if db.execute("SELECT veridex.retry_job(%s)", (job_id,)).fetchone() != (
                True,
            ):
                if db.execute(
                    """SELECT 1 FROM veridex.processing_jobs j
                   JOIN veridex.documents d ON d.id=j.document_id
                   WHERE j.id=%s AND d.owner_id=veridex.actor()""",
                    (job_id,),
                ).fetchone():
                    raise Problem(409, "retry_unavailable")
                raise Problem(404, "target_unavailable")
        return {"status": "queued"}

    async def query_body(request: Request) -> bytes:
        if (
            request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            raise Problem(415, "json_required")
        raw = bytearray()
        try:
            async with asyncio.timeout(request.app.state.settings.receive_timeout):
                async for piece in request.stream():
                    if len(raw) + len(piece) > 8192:
                        raise Problem(413, "request_too_large")
                    raw.extend(piece)
        except TimeoutError as exc:
            raise Problem(408, "request_timeout") from exc
        except ClientDisconnect as exc:
            raise Problem(400, "client_disconnected") from exc
        return bytes(raw)

    @app.post("/v1/documents/{doc}/versions/{version}/search")
    async def version_search(
        doc: UUID,
        version: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(identity)],
    ) -> archive.Matches:
        try:
            lookup = archive.Lookup.model_validate_json(await query_body(request))
        except ValidationError as exc:
            raise Problem(422, "invalid_request") from exc
        registry = current_services(request).registry

        def execute() -> archive.Matches:
            with registry.pool.connection() as db, registry.transaction(db, actor):
                return archive.search(db, doc, version, lookup.term)

        return await run_in_threadpool(execute)

    @app.post("/v1/documents/{doc}/compare")
    async def compare_revisions(
        doc: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(identity)],
    ) -> archive.Comparison:
        try:
            lookup = archive.Pair.model_validate_json(await query_body(request))
        except ValidationError as exc:
            raise Problem(422, "invalid_request") from exc
        registry = current_services(request).registry

        def execute() -> archive.Comparison:
            with registry.pool.connection() as db, registry.transaction(db, actor):
                return archive.compare(db, doc, lookup)

        return await run_in_threadpool(execute)

    @app.post("/v1/query")
    async def ask(
        request: Request,
        actor: Annotated[UUID, Depends(identity)],
    ) -> workspace.Result:
        try:
            q = workspace.Question.model_validate_json(await query_body(request))
        except ValidationError as exc:
            raise Problem(422, "invalid_request") from exc
        deps = current_services(request)
        if deps.index is None or deps.encoder is None:
            raise Problem(503, "index_unavailable")

        def locked_query() -> workspace.Result:
            assert deps.index is not None and deps.encoder is not None
            with deps.index_lock if deps.index_lock else nullcontext():
                if cloud_index_dsn:
                    return cloud_query.query(
                        deps.registry,
                        actor,
                        q,
                        deps.index,
                        deps.encoder,
                        UUID(request.state.trace_id),
                    )
                return workspace.query(
                    deps.registry, actor, q, deps.index, deps.encoder
                )

        try:
            return await run_in_threadpool(locked_query)
        except (ValueError, RuntimeError, KeyError) as exc:
            raise Problem(503, "index_unavailable") from exc

    @app.get("/v1/sources/{doc}.{chunk}")
    def source(
        doc: UUID,
        chunk: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(identity)],
    ) -> workspace.Preview:
        registry = current_services(request).registry
        with registry.pool.connection() as db, registry.transaction(db, actor):
            try:
                return workspace.preview(db, doc, chunk)
            except ValueError as exc:
                raise Problem(503, "index_unavailable") from exc

    def public_scope(request: Request) -> tuple[Services, UUID, UUID, str]:
        config: Settings | None = getattr(request.app.state, "settings", settings)
        if (
            config is None
            or config.profile != "production"
            or config.showcase_actor is None
            or config.showcase_corpus is None
            or config.showcase_scope_sha256 is None
            or not cloud_index_dsn
            or request.headers.getlist("Authorization")
        ):
            raise Problem(404, "target_unavailable")
        deps = current_services(request)
        if (
            not deps.registry.production
            or deps.index is None
            or deps.encoder is None
            or deps.index_lock is None
        ):
            raise Problem(503, "index_unavailable")
        return (
            deps,
            config.showcase_actor,
            config.showcase_corpus,
            config.showcase_scope_sha256,
        )

    @app.get("/v1/showcase")
    def public_overview(request: Request) -> public_showcase.Overview:
        deps, actor, corpus, pinned = public_scope(request)
        try:
            result = public_showcase.read(
                deps.registry, actor, corpus, pinned, UUID(request.state.trace_id)
            )
        except (ValueError, RuntimeError, KeyError) as exc:
            raise Problem(503, "index_unavailable") from exc
        assert isinstance(result, public_showcase.Overview)
        return result.model_copy(update={"ai_available": deps.groq is not None})

    @app.post("/v1/showcase/answer")
    @app.post("/v1/showcase/query")
    async def public_query(request: Request) -> workspace.Result:
        deps, actor, corpus, pinned = public_scope(request)
        try:
            payload = await query_body(request)
            question = (
                public_showcase.EvidenceSearch.model_validate_json(payload)
                if request.url.path == "/v1/showcase/query"
                else public_showcase.Search.model_validate_json(payload)
            )
        except ValidationError as exc:
            raise Problem(422, "invalid_request") from exc

        def locked_query() -> workspace.Result:
            assert (
                deps.index is not None
                and deps.encoder is not None
                and deps.index_lock is not None
            )
            with deps.index_lock:
                return cloud_query.query(
                    deps.registry,
                    actor,
                    workspace.Question(
                        corpus_id=corpus, question=question.question, mode="search"
                    ),
                    deps.index,
                    deps.encoder,
                    UUID(request.state.trace_id),
                    pinned_scope=pinned,
                    public_answer=request.url.path == "/v1/showcase/answer",
                    hybrid=isinstance(question, public_showcase.EvidenceSearch)
                    and question.ranking == "hybrid",
                )

        try:
            return await run_in_threadpool(locked_query)
        except (ValueError, RuntimeError, KeyError) as exc:
            raise Problem(503, "index_unavailable") from exc

    @app.post("/v1/showcase/generate")
    async def public_generate(request: Request) -> workspace.AIResult:
        deps, actor, corpus, pinned = public_scope(request)
        if deps.groq is None:
            raise Problem(404, "target_unavailable")
        try:
            question = public_showcase.Generate.model_validate_json(
                await query_body(request)
            )
        except ValidationError as exc:
            raise Problem(422, "invalid_request") from exc

        def locked_generate() -> workspace.AIResult:
            assert (
                deps.index is not None
                and deps.encoder is not None
                and deps.index_lock is not None
                and deps.groq is not None
            )
            with deps.index_lock:
                result = cloud_query.query(
                    deps.registry,
                    actor,
                    workspace.Question(
                        corpus_id=corpus, question=question.question, mode="search"
                    ),
                    deps.index,
                    deps.encoder,
                    UUID(request.state.trace_id),
                    pinned_scope=pinned,
                    public_answer=True,
                    groq=deps.groq,
                )
            assert isinstance(result, workspace.AIResult)
            return result

        try:
            return await run_in_threadpool(locked_generate)
        except (ValueError, RuntimeError, KeyError) as exc:
            raise Problem(503, "index_unavailable") from exc

    @app.get("/v1/showcase/sources/{doc}.{chunk}")
    def public_source(doc: UUID, chunk: UUID, request: Request) -> workspace.Preview:
        deps, actor, corpus, pinned = public_scope(request)
        try:
            result = public_showcase.read(
                deps.registry,
                actor,
                corpus,
                pinned,
                UUID(request.state.trace_id),
                (doc, chunk),
            )
        except (ValueError, RuntimeError, KeyError) as exc:
            raise Problem(503, "index_unavailable") from exc
        assert isinstance(result, workspace.Preview)
        return result

    dist = Path("apps/web/dist")
    if (dist / "index.html").is_file():

        @app.get("/showcase", include_in_schema=False)
        def showcase_page() -> FileResponse:
            return FileResponse(dist / "index.html")

        app.mount("/", StaticFiles(directory=dist, html=True))
    return app


def local_server() -> FastAPI:
    """Container entry point. Emit only the API's structured request events."""
    logger.handlers = [logging.StreamHandler()]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    return create_app(cloud_index_dsn=os.environ.get("VERIDEX_INDEX_DATABASE_URL"))
