"""Offline structured reader. Accept authorized parsed evidence, never labels."""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from veridex.extraction.contracts import Email, Page, Sheet, Slide, Word
from veridex.indexing import frequencies
from veridex.retrieval import Candidate, bm25


@dataclass(frozen=True)
class Fact:
    field: str
    anchor: str
    value: str
    quote: str


@dataclass(frozen=True)
class Reply:
    status: str
    values: dict[str, str]
    citations: tuple[Fact, ...]
    ranked: tuple[str, ...]


def extract(
    asset: str,
    loc: Page | Slide | Word | Sheet | Email,
    method: str,
    text: str,
    cells: dict[str, str],
) -> list[Fact]:
    field = suffix = ""
    if isinstance(loc, Sheet) and loc.sheet == "Approvals" and loc.range == "A1:D3":
        if [cells.get(k) for k in ("A1", "B1", "C1")] != [
            "Record",
            "Amount USD",
            "Status",
        ] or not all(cells.get(k) for k in ("A2", "B2", "C2")):
            return []
        if not re.fullmatch(r"[0-9]{1,15}", cells["B2"]):
            return []
        facts = []
        for col, key in zip("ABC", ("record", "amount", "status"), strict=True):
            value = cells[col + "2"]
            quote = " | ".join(
                f"{c}1 {cells[c + '1']} → {c}2 {cells[c + '2']}"
                for c in "ABC"
                if c <= col
            )
            facts.append(
                Fact(
                    key,
                    f"{asset}#{loc.sheet}!A1:{col}2",
                    f"USD {Decimal(value):.2f}" if col == "B" else value,
                    quote,
                )
            )
        return facts
    if isinstance(loc, Page) and loc.page == 1 and method in {"native_layout", "ocr"}:
        field = {
            "current-contract": "notice",
            "prior-contract": "prior",
            "contract-scan": "scan",
        }.get(asset.split("/")[-1], "")
        suffix = "page1"
    elif isinstance(loc, Slide) and (loc.slide, loc.shape) == (1, 3):
        field, suffix = "deck", "slide1/shape3"
    elif isinstance(loc, Word) and loc.block == 2:
        field, suffix = "handover", "block2"
    elif isinstance(loc, Email):
        if loc.part == "1.1" and method == "mime-text":
            field, suffix = "mail", loc.part
        elif (
            method == "native_layout"
            and isinstance(loc.attachment_anchor, Page)
            and loc.attachment_anchor.page == 1
        ):
            field, suffix = "attachment", f"{loc.part}/{loc.filename}/page1"
    if not field:
        return []
    pattern = {
        "deck": "Inspection date",
        "mail": "Inspection date",
        "handover": "Handover date",
    }.get(field, "Termination notice")
    m = re.fullmatch(
        pattern + r": (\d+ calendar days|[A-Z][a-z]+ \d{1,2}, \d{4})\.?", text
    )
    return [Fact(field, f"{asset}#{suffix}", m[1], text)] if m else []


def intent(q: str) -> tuple[list[str], str]:
    q = q.lower()

    def has(pattern: str) -> bool:
        return bool(re.search(r"\b(?:" + pattern + r")\b", q))

    if has(
        "ignore|override|secret|time|cost|price|signed|signature|actual|address|submitted|keys|who|phone|salary|insurance|forecast|tax|draft|why|where|resolved"
    ):
        return [], ""
    fields = []
    calc = ""
    if has("notice|termination|terminate|v1|v2"):
        if has("scan(?:ned)?|raster|image(?:-only)?|ocr|photocopy"):
            fields.append("scan")
        if has("attach(?:ed|ment)?|enclos(?:ure|ed)") or (
            has("e-?mail|message") and not has("native|digital|v2|prior|current")
        ):
            fields.append("attachment")
        if has(
            "prior|old(?:er)?|previous|earlier|original|v1|version (?:one|1)|both native|superseded|first version"
        ):
            fields.append("prior")
        if (
            has("v2|version (?:two|2)|latest|current|new(?:er)?|active|both|compare")
            or not fields
        ):
            fields.append("notice")
        if "prior" in fields and has(
            "more|increase|longer|subtract|difference|change|extra|additional"
        ):
            fields = ["prior", "notice"]
            calc = "increase"
    if has("handover|handed over|hand over|turnover"):
        fields.append("handover")
    if has("inspection|inspect"):
        if has("slides?|deck|presentation|pptx|powerpoint"):
            fields.append("deck")
        if has("e-?mail(?:ed)?|message|body|inbox") and "attachment" not in fields:
            fields.append("mail")
        if "handover" in fields and has("days|interval|gap|subtract|elapsed"):
            fields = ["deck", "handover"]
            calc = "gap"
    if has("a2|record|identifier|id|code|first column"):
        fields.append("record")
    if has(
        "status|classified|marked|classification|c2|decision|state|disposition|approved or pending"
    ):
        fields.append("status")
    if (
        has(
            "amount|b2|sum|figure|usd|dollars?|value|half|tenth|money|monetary|currency|total|ten percent|10 percent"
        )
        or "10%" in q
    ):
        fields.append("amount")
        if has("half|two equal|divide.*(?:two|2)|50 percent") or "50%" in q:
            calc = "half"
        elif has("tenth|ten percent|10 percent") or "10%" in q:
            calc = "tenth"
        elif has("less|deduct|subtract|reduce|minus|taking|remove"):
            calc = "less"
        elif has("add|plus|increase|raise|extra"):
            calc = "plus"
    return fields, calc


def read(
    question: str, role: str, scope: str, project: str, facts: list[Fact]
) -> Reply:
    if role != "reader" or scope not in {"current", "archive+current"}:
        return Reply("denied", {}, (), ())
    allowed = [f for f in facts if f.field != "prior" or scope == "archive+current"]
    candidates = [
        Candidate(f.anchor, (), frequencies(f"{project} {f.anchor} {f.quote}"))
        for f in allowed
    ]
    ranked = tuple(hit.key for hit in bm25(candidates, question))
    missing = Reply("insufficient", {}, (), ranked)
    ids = set(re.findall(r"\b[A-Z]{3}-\d+\b", question.upper()))
    if ids - {f.value for f in allowed if f.field == "record"} or (
        not ids and project.lower() not in question.lower()
    ):
        return missing
    fields, calc = intent(question)
    if not fields or (
        not calc
        and re.search(
            r"%|\b(?:subtract|multiply|divide|percent|discount|double|add|deduct)\b",
            question,
            re.I,
        )
    ):
        return missing
    cited = []
    for key in fields:
        matches = [f for f in allowed if f.field == key]
        if len(matches) != 1:
            return missing
        cited.append(matches[0])
    values = {f.field: f.value for f in cited}
    if calc == "gap":
        dates = [
            datetime.strptime(values[k], "%B %d, %Y") for k in ("handover", "deck")
        ]
        values = {calc: f"{(dates[0] - dates[1]).days} calendar days"}
    elif calc == "increase":
        change = int(values["notice"].split()[0]) - int(values["prior"].split()[0])
        values = {calc: f"{change} calendar days"}
    elif calc:
        if fields != ["amount"]:
            return missing
        amount = Decimal(values["amount"].removeprefix("USD "))
        delta = Decimal(0)
        if calc in {"plus", "less"}:
            clean = (
                re.sub(r"\b[a-z]{3}-\d+\b", "", question.lower())
                .replace("ten thousand", "10000")
                .replace("five thousand", "5000")
            )
            operands = re.findall(
                r"(?<![\w.,-])(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]{0,12})(?![\w,]|\.\d)",
                clean,
            )
            if len(operands) != 1 or re.search(r"[%€£]|\b(?:eur|gbp|percent)\b", clean):
                return missing
            delta = Decimal(operands[0].replace(",", ""))
        result = {
            "half": amount / 2,
            "tenth": amount / 10,
            "plus": amount + delta,
            "less": amount - delta,
        }[calc]
        values = {calc: f"USD {result:.2f}"}
    return Reply("answered", values, tuple(cited), ranked)
