from dataclasses import replace

import pytest
from reportlab.pdfgen.canvas import Canvas

from veridex.extraction.contracts import Page
from veridex.extraction.grid import Token, detect
from veridex.extraction.parsers import pdf

ROWS = [
    ["Area", "Expected", "Used"],
    ["Lab", "$10", "$7"],
    ["Gym", "$15", "$14"],
    ["Office", "$30", "$2"],
]


def tokens():
    return [
        Token(w, (10 + c * 90, 20 + r * 24, 55 + c * 90, 31 + r * 24), 94)
        for r, row in enumerate(ROWS)
        for c, w in enumerate(row)
    ]


def test_native_bands(tmp_path):
    path = tmp_path / "grid.pdf"
    canvas = Canvas(str(path))
    for r, row in enumerate(ROWS):
        canvas.setFillGray(0.8 if r % 2 else 0.9)
        canvas.rect(40, 730 - 25 * r, 360, 25, fill=1, stroke=0)
        canvas.setFillGray(0)
        for c, text in enumerate(row):
            canvas.drawString(45 + 100 * c, 736 - 25 * r, text)
    canvas.save()
    assert not any(e.method == "native_aligned" for e in pdf(path).elements)
    artifact = pdf(path, aligned=True)
    (table,) = [e for e in artifact.elements if e.kind == "table"]
    assert table.method == "native_aligned"
    assert [c.value for c in table.cells] == sum(ROWS, [])
    assert table.cells[-1].headers == ["Used"]
    assert artifact.elements[table.parent].kind == "page"


def test_ocr_preserves_provenance():
    (table,) = detect(tokens(), Page(page=4, dpi=300), 5, ocr=True)
    assert table.method == "ocr_aligned" and table.confidence == 94
    assert table.locator.page == 4 and table.locator.dpi == 300 and table.parent == 5
    assert table.cells[-1].box == tokens()[-1].box and table.warnings


@pytest.mark.parametrize(
    "change",
    [
        dict(confidence=20),
        dict(text="3O"),
        dict(box=(180, 68, 220, 79)),
        dict(box=(0, 0, 0, 0)),
    ],
)
def test_unreliable_row(change):
    words = tokens()
    words[7] = replace(words[7], **change)
    assert not detect(words, Page(page=1), 0, ocr=True)


@pytest.mark.parametrize("mutation", ["gap", "overlap", "nan", "high"])
def test_reject_corrupt_tail(mutation):
    words = tokens()
    for i in range(9, 12):
        left, top, right, bottom = words[i].box
        if mutation == "gap":
            words[i] = replace(words[i], box=(left, top + 9, right, bottom + 9))
        elif mutation == "overlap":
            words[i - 3] = replace(words[i - 3], box=(left, top - 24, right, top + 6))
        else:
            words[i] = replace(
                words[i], confidence=float("nan") if mutation == "nan" else 125
            )
    assert not detect(words, Page(page=1), 0, ocr=True)
