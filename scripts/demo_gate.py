"""One disposable demo cluster at a time. Fail on missing browser or incomplete seed."""

import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage
from pathlib import Path
from tempfile import mkdtemp
from uuid import UUID

import httpx
import psycopg
from demo_pipeline import EMAIL_SUBJECT, MAILBOX, RESTRICTED_EMAIL_SUBJECT, ROLES

from veridex.ingestion.contracts import Problem, Receipt
from veridex.mailbox import sync_export

# Local-only demo chat performs two complete searches, each with a fresh
# release-time evidence check. The hosted M22 p95 requirement is independent.
LOCAL_DEMO_CHAT_SECONDS = 20.0


@contextmanager
def running(root: Path) -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from demo import serve,Path; import sys; serve(Path(sys.argv[1]),int(sys.argv[2]))",
            str(root),
            str(port),
        ],
        env={**os.environ, "PYTHONPATH": "scripts", "DEMO_GEMMA": "0"},
    )
    try:
        for _ in range(900):
            if process.poll() is not None:
                raise RuntimeError("demo exited before readiness")
            if (root / "url").exists():
                yield f"http://127.0.0.1:{port}"
                return
            time.sleep(0.2)
        raise TimeoutError("startup")
    finally:
        (root / "stop").touch()
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            (root / "preserve").touch()
            raise
        if code != 0 or (root / "pg/postmaster.pid").exists():
            raise RuntimeError("unclean shutdown")


def wait_for_email_version(
    owner: httpx.Client,
    receipt: Receipt,
    stage: str,
    *,
    require_active: bool = False,
    timeout_seconds: float = 45,
) -> None:
    """Wait for the authoritative lifecycle state, not a racing search request.

    A source can be authorized in one read and disappear from the rechecked
    retrieval scope during publication. The API intentionally fails closed.
    Do not retry/ignore query errors or use job completion as index readiness.
    """
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        documents = owner.get("/v1/workspace").raise_for_status().json()["documents"]
        doc = next((d for d in documents if d["id"] == str(receipt.document_id)), None)
        if doc is None:
            raise RuntimeError("email unavailable in owner's authorized workspace")
        version = next(
            (v for v in doc["versions"] if v["id"] == str(receipt.version_id)), None
        )
        if version is None:
            raise RuntimeError("registered email version unavailable")
        jobs = version["jobs"]
        if any(j["status"] in {"dead_letter", "rejected"} for j in jobs):
            raise RuntimeError("email processing failed")
        if any(j["stage"] == stage and j["status"] == "succeeded" for j in jobs) and (
            not require_active or version["active"] is True
        ):
            return
        time.sleep(0.2)
    raise TimeoutError(f"email did not reach {stage} (active={require_active})")


def incremental_email(
    owner: httpx.Client, reader: httpx.Client, root: Path, corpus: UUID
) -> None:
    directory = root / "incremental-mailbox"
    directory.mkdir()
    for path in (root / "fixtures/mailbox").glob("*.eml"):
        shutil.copyfile(path, directory / path.name)
    message = EmailMessage(policy=policy.SMTP)
    message["Message-ID"] = "<horizon-3@meridian.example.invalid>"
    message["In-Reply-To"] = "<horizon-1@meridian.example.invalid>"
    message["References"] = "<horizon-1@meridian.example.invalid>"
    message["From"] = "Facilities <facilities@meridian.example.invalid>"
    message["To"] = "Project <project@meridian.example.invalid>"
    message["Date"] = "21 Nov 2026 12:00:00 +0000"
    message["Subject"] = "Synthetic logistics follow-up"
    message.set_content("AMBER-832 logistics follow-up is ready for approval.")
    path = directory / "horizon-3.eml"
    path.write_bytes(message.as_bytes())
    before = owner.get("/v1/workspace").raise_for_status().json()["documents"]
    existing = {d["id"] for d in before}
    imports = sync_export(owner, directory, corpus, MAILBOX)
    assert len(imports) == 3
    (new,) = (r for r in imports if str(r.document_id) not in existing)
    assert sync_export(owner, directory, corpus, MAILBOX) == imports
    assert (
        len(owner.get("/v1/workspace").raise_for_status().json()["documents"])
        == len(before) + 1
    )
    query = {"corpus_id": str(corpus), "mode": "search", "question": "AMBER-832"}
    assert not any(
        s["id"].startswith(str(new.document_id))
        for s in owner.post("/v1/query", json=query)
        .raise_for_status()
        .json()["sources"]
    )
    wait_for_email_version(owner, new, "normalize_document")
    assert owner.post("/v1/demo/approve/" + str(new.version_id)).status_code == 200
    # Embedding completion alone does not mean the PostgreSQL index publication
    # pointer has committed. Wait for both before requiring a successful query.
    wait_for_email_version(owner, new, "embed_chunk_set", require_active=True)
    sources = owner.post("/v1/query", json=query).raise_for_status().json()["sources"]
    matches = [
        s
        for s in sources
        if s["id"].startswith(str(new.document_id)) and "MIME part" in s["locator"]
    ]
    assert matches, "approved email missing from authorized search"
    source_path = "/v1/sources/" + matches[0]["id"]
    assert "AMBER-832" in owner.get(source_path).raise_for_status().json()["text"]
    assert reader.get(source_path).status_code == 404
    message.set_content("Changed same identity; must not replace the message.")
    path.write_bytes(message.as_bytes())
    try:
        sync_export(owner, directory, corpus, MAILBOX)
    except Problem as exc:
        assert exc.status == 409
    else:
        raise AssertionError("changed message was silently imported")
    assert "AMBER-832" in owner.get(source_path).raise_for_status().json()["text"]
    assert (
        len(owner.get("/v1/workspace").raise_for_status().json()["documents"])
        == len(before) + 1
    )


def contract_source(client: httpx.Client, body: dict[str, str]) -> str:
    """One deterministic chat request; no retry or fallback on failure."""
    start = time.monotonic()
    response = client.post(
        "/v1/demo/ask",
        json=body,
        timeout=httpx.Timeout(LOCAL_DEMO_CHAT_SECONDS, connect=5.0),
    ).raise_for_status()
    elapsed = time.monotonic() - start
    print(f"M16 local demo chat: {elapsed:.3f}s", flush=True)
    if elapsed > LOCAL_DEMO_CHAT_SECONDS:
        raise TimeoutError("local demo chat exceeded deadline")
    source: str = response.json()["sources"][0]["id"]
    return source


def gate() -> None:
    root = Path(mkdtemp(prefix="m16-", dir="/tmp"))
    try:
        with running(root) as url:
            with httpx.Client(
                base_url=url,
                trust_env=False,
                headers={"Authorization": "Bearer reader"},
            ) as client:
                workspace = client.get("/v1/workspace").raise_for_status().json()
                assert len(workspace["documents"]) == 11
                titles = {record["title"] for record in workspace["documents"]}
                assert "Email · " + EMAIL_SUBJECT in titles
                assert "Email · " + RESTRICTED_EMAIL_SUBJECT not in titles
                corpus = UUID(workspace["corpora"][0]["id"])
                email_query = {
                    "corpus_id": str(corpus),
                    "mode": "search",
                    "question": "LANTERN-905",
                }
                email_result = (
                    client.post("/v1/query", json=email_query).raise_for_status().json()
                )
                email_source = next(
                    s
                    for s in email_result["sources"]
                    if "inspection-note.pdf" in s["locator"]
                )
                email_path = "/v1/sources/" + email_source["id"]
                assert (
                    "November 23, 2026"
                    in client.get(email_path).raise_for_status().json()["text"]
                )
                with httpx.Client(
                    base_url=url,
                    trust_env=False,
                    headers={"Authorization": "Bearer owner"},
                ) as owner:
                    initial = (
                        owner.get("/v1/workspace")
                        .raise_for_status()
                        .json()["documents"]
                    )
                    receipts = sync_export(
                        owner, root / "fixtures/mailbox", corpus, MAILBOX
                    )
                    assert len(receipts) == 2 and receipts == sync_export(
                        owner, root / "fixtures/mailbox", corpus, MAILBOX
                    )
                    assert (
                        owner.get("/v1/workspace")
                        .raise_for_status()
                        .json()["documents"]
                        == initial
                    )
                    private_query = email_query | {"question": "NIGHTFALL-512"}
                    private_result = (
                        owner.post("/v1/query", json=private_query)
                        .raise_for_status()
                        .json()
                    )
                    private_source = next(
                        s
                        for s in private_result["sources"]
                        if RESTRICTED_EMAIL_SUBJECT in s["title"]
                        and "MIME part" in s["locator"]
                    )
                    private_path = "/v1/sources/" + private_source["id"]
                    assert (
                        "NIGHTFALL-512"
                        in owner.get(private_path).raise_for_status().json()["text"]
                    )
                    assert client.get(private_path).status_code == 404
                    assert not any(
                        RESTRICTED_EMAIL_SUBJECT in s["title"]
                        for s in client.post("/v1/query", json=private_query)
                        .raise_for_status()
                        .json()["sources"]
                    )
                    incremental_email(owner, client, root, corpus)
                with psycopg.connect(
                    f"host={root.resolve()} dbname=postgres user=postgres",
                    autocommit=True,
                ) as db:
                    params = (email_source["id"].split(".")[0], ROLES["reader"])
                    db.execute(
                        "DELETE FROM veridex.document_grants WHERE document_id=%s AND actor_id=%s",
                        params,
                    )
                    assert client.get(email_path).status_code == 404
                    db.execute(
                        "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
                        params,
                    )
                body = {
                    "corpus_id": workspace["corpora"][0]["id"],
                    "mode": "chat",
                    "question": "What is the contract ceiling for CTR-044?",
                }
                source = contract_source(client, body)
                path = "/v1/sources/" + source
                assert client.get(path).status_code == 200
                with psycopg.connect(
                    f"host={root.resolve()} dbname=postgres user=postgres",
                    autocommit=True,
                ) as db:
                    params = (source.split(".")[0], ROLES["reader"])
                    db.execute(
                        "DELETE FROM veridex.document_grants WHERE document_id=%s AND actor_id=%s",
                        params,
                    )
                    assert client.get(path).status_code == 404
                    db.execute(
                        "INSERT INTO veridex.document_grants VALUES (%s,%s,false)",
                        params,
                    )
        with running(root) as url:
            subprocess.run(
                ["npm", "test", "--", "--workers=1", "demo.spec.ts"],
                cwd="apps/web",
                env={
                    **os.environ,
                    "DEMO_URL": url,
                    "DEMO_FILE": str(root / "fixtures/schedule.pdf"),
                },
                check=True,
                timeout=180,
            )

    finally:
        if (
            not (root / "preserve").exists()
            and not (root / "pg/postmaster.pid").exists()
        ):
            shutil.rmtree(root)
