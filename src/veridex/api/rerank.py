"""Stable ranking of authorized search results. Never create candidates."""

import re
from collections.abc import Mapping, Sequence

from veridex.context import Passage

from .question import understand

SIGNALS = {
    "xlsx": r"\b(?:spreadsheet|workbook|sheet|tab|column|row|cell|record (?:code|id)|(?!(?:q[1-4]|v[0-9]+)\b)[a-z]{1,3}[1-9]\d{0,5})\b",
    "pptx": r"\b(?:slides?|deck|presentation)\b",
    "eml": r"\b(?:e-?mail(?:ed)?|attachment|attached|enclosure|message|correspondence)\b",
    "docx": r"\b(?:docx|word document|paragraph)\b",
    "pdf": r"\b(?:pdf|scanned|scan|raster|native)\b",
}


def reorder(
    query: str, hits: Sequence[Passage], formats: Mapping[str, set[str]]
) -> list[Passage]:
    preferred = {
        fmt for fmt, pattern in SIGNALS.items() if re.search(pattern, query, re.I)
    }
    references = set(understand(query).references)

    def priority(p: Passage) -> tuple[int, bool]:
        found = set(understand(p.text).references) if references else set()
        return len(found & references), bool(preferred & formats.get(p.key, set()))

    return sorted(hits, key=priority, reverse=True)


def focus(
    query: str, hits: Sequence[Passage], groups: dict[str, list[Passage]]
) -> list[Passage]:
    formats: dict[str, set[str]] = {
        p.key: {span.locator.anchor.kind for span in p.anchor.spans}
        for p in hits
        if p.anchor
    }
    ranked = reorder(query, hits, formats)
    seen = set()
    for hit in ranked:
        if hit.group in seen:
            continue
        seen.add(hit.group)
        group = groups[hit.group]
        group.insert(0, group.pop(group.index(hit)))
    return ranked
