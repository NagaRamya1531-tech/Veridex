import hashlib
import json
from uuid import uuid4

import pytest

from veridex.normalization.contracts import CanonicalDocument
from veridex.normalization.mapping import normalize, serialize


def test_pdf_contract_preserves_page_and_hierarchy() -> None:
    extraction = uuid4()
    page = {"kind": "pdf", "page": 2, "box": [10, 20, 30, 40], "rotation": 90}
    body = json.dumps(
        {
            "format": "pdf",
            "toolchain": {"pypdf": "fixture"},
            "expected": 2,
            "covered": 2,
            "elements": [
                {"kind": "page", "locator": page, "method": "native"},
                {
                    "kind": "text",
                    "locator": page,
                    "method": "ocr",
                    "parent": 0,
                    "text": "  Horizon ",
                },
            ],
            **{
                key: str(uuid4())
                for key in ("corpus_id", "document_id", "version_id", "asset_id")
            },
            "source_sha256": "a" * 64,
            "configuration_revision": "m4-baseline-v1",
        }
    ).encode()
    digest = hashlib.sha256(body).hexdigest()
    doc = normalize(body, extraction, digest)
    first, second = doc.version.elements
    assert second.parent_id == first.id
    assert second.evidence.anchor.model_dump(mode="json", exclude_none=True) == page
    assert second.raw_text == "  Horizon " and second.text == "Horizon"
    assert CanonicalDocument.model_validate_json(serialize(doc)) == doc
    assert serialize(normalize(body, extraction, digest)) == serialize(doc)
    assert "$defs" in CanonicalDocument.model_json_schema()
    with pytest.raises(ValueError, match="checksum"):
        normalize(body, extraction, "0" * 64)


@pytest.mark.parametrize(
    ("format_name", "anchor"),
    [
        ("pdf", {"kind": "pdf", "page": 1}),
        ("xlsx", {"kind": "xlsx", "sheet": "Budget", "range": "A1:D1"}),
        ("pptx", {"kind": "pptx", "slide": 1, "shape": 2}),
        ("docx", {"kind": "docx", "block": 1, "heading": ["Policy"]}),
    ],
)
def test_table_projection(format_name: str, anchor: dict[str, object]) -> None:
    body = json.dumps(
        {
            "format": format_name,
            "toolchain": {},
            "expected": 1,
            "covered": 1,
            "elements": [
                {
                    "kind": "table",
                    "locator": anchor,
                    "method": "fixture",
                    "cells": [
                        {"row": 1, "column": 1, "value": 0, "raw": "0.00"},
                        {"row": 1, "column": 2, "value": ""},
                        {"row": 1, "column": 3},
                        {"row": 1, "column": 4, "formula": "=A1", "cached": 0},
                    ],
                }
            ],
            **{
                key: str(uuid4())
                for key in ("corpus_id", "document_id", "version_id", "asset_id")
            },
            "source_sha256": "a" * 64,
            "configuration_revision": "m4-baseline-v1",
        }
    ).encode()
    doc = normalize(body, uuid4(), hashlib.sha256(body).hexdigest())
    table = doc.version.elements[0].table
    assert table is not None
    assert [cell.presence for cell in table.cells] == [
        "value",
        "empty",
        "unknown",
        "formula",
    ]
    assert table.cells[0].decimal == "0.00"
    assert table.cells[3].cached == 0 and table.cells[3].formula == "=A1"


def test_relationship_integrity() -> None:
    from veridex.normalization.contracts import DocumentRelationship
    from veridex.normalization.relationships import validate_relationships

    corpus, guideline, project = uuid4(), uuid4(), uuid4()
    documents = {guideline: corpus, project: corpus}
    edge = DocumentRelationship(
        id=uuid4(),
        corpus_id=corpus,
        source_document=project,
        target_document=guideline,
        kind="parent_of",
        evidence="controlled fixture mapping",
    )
    validate_relationships([edge], documents)
    with pytest.raises(ValueError, match="endpoint"):
        validate_relationships([edge], {guideline: uuid4(), project: corpus})
    with pytest.raises(ValueError, match="cyclic"):
        validate_relationships(
            [
                edge,
                edge.model_copy(
                    update={
                        "id": uuid4(),
                        "source_document": guideline,
                        "target_document": project,
                    }
                ),
            ],
            documents,
        )


def test_precise_numeric_and_explicit_percent_representation() -> None:
    from veridex.extraction.contracts import Cell, Sheet
    from veridex.normalization.contracts import SourceLocator
    from veridex.normalization.mapping import map_cell

    anchor = SourceLocator(
        extraction_id=uuid4(),
        element_index=0,
        anchor=Sheet(sheet="Budget", range="A1:B4"),
    )
    amount = map_cell(
        Cell(
            row=4,
            column=1,
            address="A4",
            value=1.23,
            raw="1.230000000000000001",
            unit="USD",
            headers=["A1"],
        ),
        anchor,
    )
    percent = map_cell(
        Cell(
            row=4, column=2, address="B4", value=0.64, raw="0.64", number_format="0.00%"
        ),
        anchor,
    )
    assert amount.decimal == "1.230000000000000001"
    assert amount.currency == "USD" and amount.headers == ["A1"]
    assert amount.evidence.anchor == Sheet(sheet="Budget", range="A4")
    assert percent.decimal == "0.64" and percent.unit == "ratio"
