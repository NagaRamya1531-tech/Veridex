"""Synthetic M18 email regressions; no external mail service or private data."""

import hashlib
import io
import json
import subprocess
import sys
from email import policy
from email.message import EmailMessage
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas

from veridex.api.workspace import location
from veridex.chunking.contracts import ChunkingConfig, stable_bytes
from veridex.chunking.engine import build, validate_chunk_set
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.extraction.contracts import Email, Extraction, Page, Sheet
from veridex.extraction.parsers import PARSERS
from veridex.extraction.worker import valid_elements
from veridex.ingestion.contracts import Problem
from veridex.ingestion.email import parse_email
from veridex.ingestion.files import inspect_upload
from veridex.mailbox import sync_export
from veridex.normalization.contracts import CanonicalDocument, PublicationManifest
from veridex.normalization.mapping import normalize, serialize, validate_evidence


def mail(
    number: int = 1, body: str = "ZEPHYR-427 preparation confirmed"
) -> EmailMessage:
    message = EmailMessage(policy=policy.SMTP)
    message["Message-ID"] = f"<notice-{number}@example.invalid>"
    message["From"] = "Facilities <facilities@example.invalid>"
    message["To"] = "Project <project@example.invalid>"
    message["Date"] = "19 Nov 2026 12:00:00 +0000"
    message["Subject"] = "Synthetic inspection"
    if number > 1:
        message["References"] = "<notice-1@example.invalid>"
        message["In-Reply-To"] = "<notice-1@example.invalid>"
    message.set_content(body)
    return message


def pdf_bytes() -> bytes:
    stream = io.BytesIO()
    pdf = Canvas(stream, invariant=True)
    pdf.drawString(72, 720, "LANTERN-905 scheduled November 23, 2026.")
    pdf.showPage()
    pdf.save()
    return stream.getvalue()


def workbook_bytes() -> bytes:
    stream = io.BytesIO()
    wb = Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Item", "Progress"])
    ws.append(["Prepared", 0.64])
    ws["B2"].number_format = "0.00%"
    wb.save(stream)
    return stream.getvalue()


def test_message_attachment_and_normalization(tmp_path: Path) -> None:
    message = mail(2)
    message.add_alternative(
        "<p>Alternative representation, not a second fact.</p>", subtype="html"
    )
    message.add_attachment(
        pdf_bytes(), maintype="application", subtype="pdf", filename="inspection.pdf"
    )
    message.add_attachment(
        workbook_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="budget.xlsx",
    )
    raw = message.as_bytes()
    parsed = parse_email(raw)
    assert parsed.thread_id == "<notice-1@example.invalid>"
    assert parsed.in_reply_to == parsed.references[0] == parsed.thread_id
    assert parsed.message_id == "<notice-2@example.invalid>"
    assert len(parsed.parts) == 3 and len([p for p in parsed.parts if p.filename]) == 2
    assert parsed.parts[0].text == "ZEPHYR-427 preparation confirmed"
    upload = inspect_upload(io.BytesIO(raw), "notice.eml", "message/rfc822", len(raw))
    assert upload.sha256 == hashlib.sha256(raw).hexdigest()
    source = tmp_path / "input.eml"
    source.write_bytes(raw)
    output = tmp_path / "artifact.json"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "veridex.extraction",
            "eml",
            str(source),
            str(output),
        ],
        check=True,
        timeout=45,
    )
    result = Extraction.model_validate_json(output.read_bytes())
    assert result == PARSERS["eml"](source)
    assert result.completeness == "complete" and result.expected == result.covered == 4
    assert valid_elements(result)
    pdf = next(e for e in result.elements if e.text and "LANTERN-905" in e.text)
    assert isinstance(pdf.locator, Email) and isinstance(
        pdf.locator.attachment_anchor, Page
    )
    assert (
        pdf.locator.attachment_anchor.page == 1
        and pdf.locator.filename == "inspection.pdf"
    )
    assert "inspection.pdf · Page 1" in location(pdf.locator)
    assert not any(
        "Alternative representation" in (e.text or "") for e in result.elements
    )
    envelope = json.dumps(
        {
            **result.model_dump(mode="json"),
            **{
                k: str(uuid4())
                for k in ("corpus_id", "document_id", "version_id", "asset_id")
            },
            "source_sha256": upload.sha256,
            "configuration_revision": "m4-baseline-v1",
        }
    ).encode()
    canonical = normalize(envelope, uuid4(), hashlib.sha256(envelope).hexdigest())
    validate_evidence(canonical)
    assert CanonicalDocument.model_validate_json(serialize(canonical)) == canonical
    percent = next(
        c
        for e in canonical.version.elements
        if e.table
        for c in e.table.cells
        if c.address == "B2"
    )
    anchor = percent.evidence.anchor
    assert isinstance(anchor, Email) and isinstance(anchor.attachment_anchor, Sheet)
    assert anchor.attachment_anchor.range == "B2" and percent.unit == "ratio"
    assert "budget.xlsx · Budget · B2" in location(anchor)
    assert canonical.metadata["thread_id"] == parsed.thread_id
    canonical_bytes = stable_bytes(canonical)
    publication = PublicationManifest(
        publication_id=uuid4(),
        artifact_id=uuid4(),
        artifact_sha256=hashlib.sha256(canonical_bytes).hexdigest(),
        document_id=canonical.document_id,
        version_id=canonical.version.id,
        previous_publication=None,
        approval_id=uuid4(),
    )
    encoder = load_tokenizer(VOCAB_PATH)
    chunks = build(canonical_bytes, publication, ChunkingConfig(), encoder)
    assert not chunks.blocking_errors
    validate_chunk_set(chunks, canonical, encoder)
    assert chunks == build(canonical_bytes, publication, ChunkingConfig(), encoder)
    spans = [span.locator.anchor for chunk in chunks.chunks for span in chunk.evidence]
    assert all(isinstance(a, Email) and a.thread_id == parsed.thread_id for a in spans)
    assert any(
        isinstance(a, Email) and isinstance(a.attachment_anchor, Page) for a in spans
    )
    assert any(
        isinstance(a, Email)
        and isinstance(a.attachment_anchor, Sheet)
        and a.attachment_anchor.range == "B2"
        for a in spans
    )
    tampered = result.model_copy(deep=True)
    assert isinstance(tampered.elements[0].locator, Email)
    tampered.elements[0].locator.message_id = "<other@example.invalid>"
    assert not valid_elements(tampered)


def test_html_is_static_not_rendered() -> None:
    message = mail()
    message.set_content(
        '<html><head><title>Ignored header</title></head><body><p>Visible inspection</p><script>BAD_SCRIPT</script><style>BAD_STYLE</style><img src="https://example.invalid/pixel" alt="BAD_ALT"><p>End &amp; done</p></body></html>',
        subtype="html",
    )
    part = parse_email(message.as_bytes()).parts[0]
    assert part.text and "Visible inspection" in part.text and "End & done" in part.text
    assert all(
        v not in part.text
        for v in ("BAD_SCRIPT", "BAD_STYLE", "BAD_ALT", "https://", "Ignored header")
    )


@pytest.mark.parametrize(
    "scenario,code",
    [
        ("missing", "malformed_email"),
        ("duplicates", "malformed_email"),
        ("thread", "malformed_email"),
        ("path", "unsupported_email_attachment"),
        ("unknown", "unsupported_email_attachment"),
        ("mime", "mime_mismatch"),
        ("corrupt", "signature_mismatch"),
        ("base64", "malformed_email"),
        ("empty", "empty_email_body"),
        ("charset", "unsupported_email_charset"),
        ("transfer", "unsupported_email_transfer_encoding"),
    ],
)
def test_rejects_bad_mail(scenario: str, code: str) -> None:
    message = mail()
    if scenario == "missing":
        del message["Message-ID"]
    elif scenario == "thread":
        message["In-Reply-To"] = "<notice-1@example.invalid>"
    elif scenario in {"path", "unknown", "mime", "corrupt"}:
        message.add_attachment(
            b"not a pdf",
            maintype="application",
            subtype="octet-stream" if scenario != "mime" else "zip",
            filename="../../report.pdf"
            if scenario == "path"
            else "report.exe"
            if scenario == "unknown"
            else "report.pdf",
        )
    elif scenario == "empty":
        message.set_content(" ")
    elif scenario == "charset":
        message.set_param("charset", "utf-16")
    elif scenario == "transfer":
        message.replace_header("Content-Transfer-Encoding", "unrecognized")
    raw = message.as_bytes()
    if scenario == "duplicates":
        raw = b"Message-ID: <duplicate@example.invalid>\r\n" + raw
    if scenario == "base64":
        raw = raw.replace(
            b"Content-Transfer-Encoding: 7bit", b"Content-Transfer-Encoding: base64"
        ).replace(b"ZEPHYR-427 preparation confirmed", b"!INVALID!")
    with pytest.raises(Problem, match=code):
        inspect_upload(io.BytesIO(raw), "notice.eml", "message/rfc822", len(raw))


def test_incremental_registration_conflicts_and_scope(tmp_path: Path) -> None:
    first = tmp_path / "01.eml"
    first.write_bytes(mail().as_bytes())
    (tmp_path / "duplicate.eml").write_bytes(first.read_bytes())
    requests: dict[str, tuple[bytes, dict[str, str]]] = {}

    def receive(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Demo-Synthetic"] == "confirmed"
        assert request.url.path == "/v1/documents"
        key = request.headers["Idempotency-Key"]
        # real durable API behavior is independently checked in demo_gate.py.
        existing = requests.get(key)
        if existing:
            return httpx.Response(202, json=existing[1])
        payload = {
            k: str(uuid4()) for k in ("document_id", "version_id", "asset_id", "job_id")
        }
        requests[key] = (request.read(), payload)
        return httpx.Response(202, json=payload)

    corpus = uuid4()
    with httpx.Client(
        base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(receive)
    ) as client:
        initial = sync_export(client, tmp_path, corpus, "synthetic")
        assert len(initial) == 1 == len(requests)
        assert initial == sync_export(client, tmp_path, corpus, "synthetic")
        (tmp_path / "reply.eml").write_bytes(mail(2).as_bytes())
        assert (
            len(sync_export(client, tmp_path, corpus, "synthetic"))
            == 2
            == len(requests)
        )
        (tmp_path / "duplicate.eml").write_bytes(
            mail(body="changed same identity").as_bytes()
        )
        with pytest.raises(Problem, match="email_message_conflict"):
            sync_export(client, tmp_path, corpus, "synthetic")
        assert len(requests) == 2
    with httpx.Client(
        base_url="https://example.invalid", transport=httpx.MockTransport(receive)
    ) as client:
        with pytest.raises(ValueError, match="local demo"):
            sync_export(client, tmp_path, corpus, "synthetic")
