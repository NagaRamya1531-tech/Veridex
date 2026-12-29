"""Infer regular label-plus-numeric tables from aligned words in page points."""

import re
from dataclasses import dataclass
from math import isfinite

from .contracts import Box, Cell, Element, Page


@dataclass(frozen=True)
class Token:
    text: str
    box: Box
    confidence: float = 100


def bounds(words: list[Token]) -> Box:
    return (
        min(w.box[0] for w in words),
        min(w.box[1] for w in words),
        max(w.box[2] for w in words),
        max(w.box[3] for w in words),
    )


NUMBER = re.compile(r"[$€£]?-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?%?")


def divide(line: list[Token]) -> list[list[Token]]:
    end = len(line)
    while end > 0 and NUMBER.fullmatch(line[end - 1].text):
        end -= 1
    if (
        not end
        or not 2 <= len(line) - end <= 12
        or any(NUMBER.fullmatch(w.text) for w in line[:end])
    ):
        return []
    return [line[:end]] + [[word] for word in line[end:]]


def detect(words: list[Token], page: Page, parent: int, *, ocr: bool) -> list[Element]:
    if not 9 <= len(words) <= 10000 or any(
        not all(isfinite(x) for x in w.box)
        or w.box[2] <= w.box[0]
        or w.box[3] <= w.box[1]
        or not w.text.strip()
        for w in words
    ):
        return []
    lines: list[list[Token]] = []
    for word in sorted(words, key=lambda w: w.box[1]):
        if not lines or word.box[1] - lines[-1][0].box[1] > 3:
            lines.append([])
        lines[-1].append(word)
    for line in lines:
        line.sort(key=lambda w: w.box[0])
    result = []
    i = 0
    while i + 2 < len(lines):
        header = lines[i]
        first = divide(lines[i + 1])
        i += 1
        if (
            not first
            or len(first) != len(header)
            or not all(w.text.isalpha() for w in header)
            or len({w.text.casefold() for w in header}) != len(header)
        ):
            continue
        gap = lines[i][0].box[1] - header[0].box[1]
        if not 7 <= gap <= 65:
            continue
        rows = [[[w] for w in header]]
        invalid = False
        while i < len(lines):
            line = lines[i]
            parts = divide(line)
            if abs(line[0].box[1] - rows[-1][0][0].box[1] - gap) > 4:
                invalid = bool(parts) and abs(line[0].box[0] - header[0].box[0]) <= 4
                break
            if max(w.box[3] for col in rows[-1] for w in col) > min(
                w.box[1] for w in line
            ):
                invalid = True
                break
            if not parts and not any(NUMBER.fullmatch(w.text) for w in line):
                break
            if len(parts) != len(header) or any(
                abs(col[0].box[0] - h.box[0]) > 4
                for col, h in zip(parts, header, strict=True)
            ):
                invalid = True
                break
            rows.append(parts)
            i += 1
        if invalid or len(rows) < 3 or len(rows) > 300:
            continue
        flat = [w for row in rows for col in row for w in col]
        confidence = min(w.confidence for w in flat)
        if any(not 80 <= w.confidence <= 100 for w in flat) or any(
            a[-1].box[2] >= b[0].box[0] for row in rows for a, b in zip(row, row[1:])
        ):
            continue
        cells = [
            Cell(
                row=r,
                column=c,
                value=" ".join(w.text for w in col),
                box=bounds(col),
                headers=[header[c - 1].text] if r > 1 else [],
            )
            for r, row in enumerate(rows, 1)
            for c, col in enumerate(row, 1)
        ]
        result.append(
            Element(
                kind="table",
                method="ocr_aligned" if ocr else "native_aligned",
                locator=page.model_copy(update={"box": bounds(flat)}),
                cells=cells,
                parent=parent,
                confidence=confidence if ocr else None,
                warnings=["inferred_grid_review_required"],
            )
        )
    return result
