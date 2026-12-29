from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest

from veridex.api import archive
from veridex.chunking.contracts import stable_bytes
from veridex.ingestion.contracts import Problem

from .test_chunking import fixture


def test_exact_duplicates_and_bounded_excerpts():
    a = fixture()
    b = a.model_copy(deep=True)
    a.version.elements[1].raw_text = "USD 23\nUSD 23\nUSD 4"
    b.version.elements[1].raw_text = (
        "USD 23\nUSD 5\n" + "a" * 600 + "\n" + "more\n" * 30
    )
    result = archive.differences(a, b, 1, 3)
    assert [c.excerpt for c in result.removed] == ["USD 23", "USD 4"]
    assert result.added_count == 32 and len(result.added) == 20
    assert result.added[1].clipped and len(result.added[1].excerpt) == 512
    assert result.added[0].locator == "Page 1"


def test_both_revisions_must_survive_release():
    a = fixture()
    b = a.model_copy(deep=True)
    b.version.id = uuid4()

    def row(index, doc):
        raw = stable_bytes(doc)
        return (
            index,
            uuid4(),
            sha256(raw).hexdigest(),
            index,
            index == 2,
            doc.corpus_id,
            raw.decode(),
        )

    db = Mock()
    db.execute.return_value.fetchone.return_value = ("read committed",)
    rows = [row(1, a), row(2, b)]
    db.execute.return_value.fetchall.side_effect = [rows, rows[1:]]
    pair = archive.Pair(earlier=a.version.id, later=b.version.id)
    with pytest.raises(Problem, match="target_unavailable"):
        archive.compare(db, a.document_id, pair)
    with pytest.raises(Problem, match="invalid_request"):
        archive.compare(
            db, a.document_id, archive.Pair(earlier=a.version.id, later=a.version.id)
        )


def test_numeric_cell_change_and_formula_are_not_evaluated():
    from veridex.normalization.contracts import CanonicalCell, CanonicalTable

    doc = fixture(kind="xlsx")
    e = doc.version.elements[1]
    e.table = CanonicalTable(
        cells=[
            CanonicalCell(
                row=2,
                column=1,
                address="A2",
                evidence=e.evidence,
                original=12,
                raw="12",
                presence="value",
                unit="USD",
                source_type="n",
                formula=None,
                cached=None,
                number_format=None,
                box=None,
                row_span=1,
                column_span=1,
                headers=[],
            )
        ]
    )
    changed = doc.model_copy(deep=True)
    cell = changed.version.elements[1].table.cells[0]
    cell.presence = "formula"
    cell.formula = "=SUM(A4:A8)"
    cell.cached = 12
    result = archive.differences(doc, changed, 1, 2)
    assert result.removed[0].excerpt == "12"
    assert result.added[0].locator == "Budget · A2"
    assert result.added[0].excerpt == cell.formula


@pytest.mark.parametrize("attached", [False, True])
def test_same_page_table_swap(attached):
    from veridex.extraction.contracts import Email, Page
    from veridex.normalization.contracts import CanonicalCell, CanonicalTable

    a = fixture()
    for i, e in enumerate(a.version.elements):
        page = Page(page=1, box=(1, 20 + i * 100, 30, 50 + i * 100))
        e.evidence.anchor = (
            Email(
                message_id="<a@b.invalid>",
                thread_id="<a@b.invalid>",
                part=f"1.{i + 2}",
                filename="budget.pdf",
                attachment_anchor=page,
            )
            if attached
            else page
        )
        e.kind = "table"
        e.method = "ruled_geometry"
        e.table = CanonicalTable(
            cells=[
                CanonicalCell(
                    row=2,
                    column=1,
                    address=None,
                    evidence=e.evidence,
                    original=i + 1,
                    raw=None,
                    presence="value",
                    unit=None,
                    source_type=None,
                    formula=None,
                    cached=None,
                    number_format=None,
                    box=None,
                    row_span=1,
                    column_span=1,
                    headers=[],
                )
            ]
        )
    b = a.model_copy(deep=True)
    for i, e in enumerate(b.version.elements):
        e.table.cells[0].original = 2 - i
    result = archive.differences(a, b, 1, 2)
    assert result.added_count == result.removed_count == 2
    assert len({c.locator for c in result.added}) == 2
