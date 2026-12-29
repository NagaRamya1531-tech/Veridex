import hashlib
import json
from uuid import uuid4

from pdfplumber.page import Page
from pypdf import PdfWriter

from veridex.chunking.contracts import ChunkingConfig, stable_bytes
from veridex.chunking.engine import build, validate_chunk_set
from veridex.extraction import parsers
from veridex.extraction.worker import valid_elements
from veridex.normalization.mapping import normalize

from . import test_chunking, test_extraction

encoder = test_chunking.encoder
digital = test_extraction.digital


def blank(tmp_path, n):
    path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    for _ in range(n):
        writer.add_blank_page(width=250, height=400)
    writer.write(path)
    return path


def test_targeted_retry_and_dependents(monkeypatch, tmp_path, encoder):
    calls = []

    def ocr(path, index):
        calls.append(index)
        if index == 1 and calls.count(index) == 1:
            raise OSError("fixture")
        return f"Inspection phase {index + 1}", [], 300

    path = blank(tmp_path, 3)
    monkeypatch.setattr(parsers, "_ocr", ocr)
    result = parsers.pdf(path)
    assert calls == [0, 1, 1, 2]
    assert (
        valid_elements(result)
        and result.covered == 3
        and result.completeness == "complete"
    )
    assert result.elements[2].metadata == {
        "retry_reason": "ocr_unavailable",
        "retry_outcome": "recovered",
    }
    envelope = result.model_dump(mode="json")
    envelope.update(
        {
            k: str(uuid4())
            for k in ("corpus_id", "document_id", "version_id", "asset_id")
        }
    )
    envelope.update(
        source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        configuration_revision=parsers.PROFILE,
    )
    body = json.dumps(envelope).encode()
    doc = normalize(body, uuid4(), hashlib.sha256(body).hexdigest())
    raw = stable_bytes(doc)
    publication = test_chunking.manifest(doc, raw)
    config = ChunkingConfig(strategy="structure")
    chunks = build(raw, publication, config, encoder)
    assert not chunks.blocking_errors
    validate_chunk_set(chunks, doc, encoder)
    assert chunks.digest == build(raw, publication, config, encoder).digest
    assert any(
        "Inspection phase 2" in c.text
        and any(s.locator.anchor.page == 2 for s in c.evidence)
        for c in chunks.chunks
    )


def test_persistent_failure_remains_partial(monkeypatch, tmp_path):
    calls = []

    def ocr(path, index):
        calls.append(index)
        raise OSError("fixture")

    monkeypatch.setattr(parsers, "_ocr", ocr)
    result = parsers.pdf(blank(tmp_path, 4))
    assert calls == [0, 0, 1, 1, 2, 3]
    assert result.completeness == "partial" and not result.covered
    assert (
        len(result.warnings) == 4
        and result.elements[0].metadata["retry_outcome"] == "failed"
    )


def test_geometry_retry_does_not_duplicate_lines(monkeypatch, digital):
    base = parsers.pdf(digital)
    find = Page.find_tables
    calls = []

    def flaky(self):
        calls.append(self.page_number)
        if len(calls) == 1:
            raise ValueError("fixture")
        return find(self)

    monkeypatch.setattr(Page, "find_tables", flaky)
    result = parsers.pdf(digital)
    assert calls == [1, 1] and result.completeness == "complete"
    assert result.elements[0].metadata["retry_outcome"] == "recovered"
    assert result.elements[1:] == base.elements[1:]
