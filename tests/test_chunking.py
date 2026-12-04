import hashlib
from pathlib import Path
from uuid import uuid4

import pytest

from veridex.chunking.contracts import ChunkingConfig, stable_bytes
from veridex.chunking.engine import build, validate_chunk_set
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.extraction.contracts import Page, Sheet
from veridex.normalization.contracts import (
    CanonicalCell,
    CanonicalDocument,
    CanonicalElement,
    CanonicalTable,
    CanonicalVersion,
    PublicationManifest,
    SourceLocator,
)


def fixture(kind="pdf", *, extra=""):
    extraction = uuid4()
    anchor = Page(page=1) if kind == "pdf" else Sheet(sheet="Budget", range="A1:B100")
    evidence = SourceLocator(extraction_id=extraction, element_index=0, anchor=anchor)
    heading = CanonicalElement(
        id=uuid4(),
        parent_id=None,
        order=0,
        kind="heading",
        evidence=evidence,
        method="fixture",
        confidence=None,
        raw_text="Horizon",
        text="Horizon",
        table=None,
        metadata={},
    )
    text = ("東京 🙂 café finance report. " * 340) + extra
    paragraphs = heading.model_copy(
        update={
            "id": uuid4(),
            "parent_id": heading.id,
            "order": 1,
            "kind": "paragraph",
            "evidence": evidence.model_copy(update={"element_index": 1}),
            "text": text,
            "raw_text": text,
        }
    )
    doc = CanonicalDocument(
        corpus_id=uuid4(),
        document_id=uuid4(),
        metadata={},
        version=CanonicalVersion(
            id=uuid4(),
            asset_id=uuid4(),
            original_sha256="a" * 64,
            extraction_id=extraction,
            extraction_sha256="b" * 64,
            extraction_revision="m4-baseline-v1",
            format=kind,
            toolchain={},
            expected=1,
            covered=1,
            completeness="complete",
            elements=[heading, paragraphs],
            warnings=[],
        ),
    )
    return doc


def manifest(doc, raw):
    return PublicationManifest(
        publication_id=uuid4(),
        artifact_id=uuid4(),
        artifact_sha256=hashlib.sha256(raw).hexdigest(),
        document_id=doc.document_id,
        version_id=doc.version.id,
        previous_publication=None,
        approval_id=uuid4(),
    )


@pytest.fixture(scope="module")
def encoder():
    assert VOCAB_PATH.is_file(), (
        "prepare the pinned vocabulary described in docs/chunking.md"
    )
    return load_tokenizer(VOCAB_PATH)


@pytest.mark.parametrize("strategy", ["fixed", "recursive", "structure"])
def test_unicode_reconstruction(strategy, encoder):
    doc = fixture()
    raw = stable_bytes(doc)
    publication = manifest(doc, raw)
    config = ChunkingConfig(strategy=strategy, overlap=32)
    result = build(raw, publication, config, encoder)
    assert not result.blocking_errors
    assert len(result.chunks) > 2
    assert stable_bytes(result) == stable_bytes(
        build(raw, publication, config, encoder)
    )
    assert all("\ufffd" not in chunk.text for chunk in result.chunks)
    bad = result.model_copy(deep=True)
    bad.chunks[0].evidence[0].end += 100000
    with pytest.raises(ValueError):
        validate_chunk_set(bad, doc, encoder)


def test_table_overflow_preserves_headers_and_continuations(encoder):
    doc = fixture("xlsx")
    element = doc.version.elements[1]
    element.kind = "table"
    element.text = None
    element.raw_text = None

    def cell(row, column, address, value, headers):
        return CanonicalCell(
            row=row,
            column=column,
            evidence=element.evidence.model_copy(
                update={"anchor": Sheet(sheet="Budget", range=address)}
            ),
            original=value,
            raw=None,
            presence="value",
            unit="USD",
            source_type="s",
            formula=None,
            cached=None,
            number_format=None,
            address=address,
            box=None,
            row_span=1,
            column_span=2 if row == 1 else 1,
            headers=headers,
        )

    element.table = CanonicalTable(
        cells=[
            cell(1, 1, "A1", "Approved USD", []),
            cell(2, 1, "A2", "🧾 item " * 900, ["A1"]),
            *[cell(row, 1, f"A{row}", "Amount", ["A1"]) for row in range(3, 120)],
        ]
    )
    raw = stable_bytes(doc)
    result = build(raw, manifest(doc, raw), ChunkingConfig(), encoder)
    assert not result.blocking_errors
    spans = [
        span for chunk in result.chunks for span in chunk.evidence if span.row == 2
    ]
    assert len(spans) > 1
    assert any(
        span.role == "context" and span.row == 1
        for chunk in result.chunks
        for span in chunk.evidence
    )
    element.table.cells[0].original = "oversized header " * 900
    raw = stable_bytes(doc)
    blocked = build(raw, manifest(doc, raw), ChunkingConfig(), encoder)
    assert blocked.blocking_errors


def test_tokenizer_checksum(tmp_path: Path):
    path = tmp_path / "invalid"
    path.write_bytes(b"invalid vocabulary")
    with pytest.raises(ValueError, match="checksum"):
        load_tokenizer(path)


def test_empty_elements_and_blocked_hierarchy(encoder):
    doc = fixture()
    doc.version.elements[1].text = ""
    raw = stable_bytes(doc)
    result = build(raw, manifest(doc, raw), ChunkingConfig(), encoder)
    assert not result.blocking_errors
    assert [chunk.text for chunk in result.chunks] == ["Horizon"]

    result.parents[0].parent_id = result.parents[0].id
    with pytest.raises(ValueError, match="hierarchy"):
        validate_chunk_set(result, doc, encoder)

    doc.version.elements[0].text = ""
    raw = stable_bytes(doc)
    result = build(raw, manifest(doc, raw), ChunkingConfig(), encoder)
    assert result.blocking_errors == ["no content chunks"]


def test_offline_encoder_matches_known_token_ids(encoder):
    assert encoder.encode_ordinary("hello world") == [15339, 1917]
    assert 100257 not in encoder.encode_ordinary("<|endoftext|>")
