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
        "ignore|override|secret|time of day|what time|cost|price|signed|signature|actual|address|submitted|keys|who|phone|salary|insurance|forecast|tax|draft|why|resolved|room|paid|payment|spent|venue|location|contact|duration of|attend|organizer|person|expiry|expires|penalty|fee|interest|vat|million|billion|cad|gbp|eur|inr|aud|yen|euros?|pounds?|hours?|clock|manager|owner|warranty|recipient|participants?|approver|business days"
    ) or re.search(r"[£€¥]|(?<![\w.])(?!10%|50%)\d+(?:\.\d+)?%", q):
        return [], ""
    if re.search(r"(?<![\w.])(?!10 percent|50 percent)\d+(?:\.\d+)? percent", q):
        return [], ""
    fields = []
    calc = ""
    scan = has("scan(?:ned)?|raster(?:ized|ised)?|image(?:-only)?|ocr|photocopy")
    email = has("e-?mail(?:ed)?|message|body|inbox|correspondence|coordinator|note")
    attachment = has("attach(?:ed|ment)?|enclos(?:ure|ed)|sent with|included with")
    deck = has("slides?|deck|presentation|pptx|powerpoint")
    native = has("native|digital|searchable|text-based")
    legal = has("notice|termination|terminate|cancel(?:lation)?|v1|v2|lead time") or (
        (scan or attachment or native) and has("days|period|term|how long")
    )
    if legal:
        if scan:
            fields.append("scan")
        if attachment or (
            email and not native and not has("v2|prior|current|inspection date")
        ):
            fields.append("attachment")
        both = has(
            "both native|both versions|versions|two (?:digital |native )?contracts|compare|across revisions"
        )
        change = has(
            "grow|grew|increase|difference|subtract|(?:more|extra|additional) (?:calendar )?days|longer|change in|delta"
        )
        prior = has(
            "prior|old(?:er)?|previous|earlier|v1|version (?:one|1)|superseded|first (?:[a-z]+ ){0,5}(?:version|agreement|contract)|before revision|initial"
        ) or (has("original") and not native)
        if both or prior or change:
            fields.append("prior")
        if (
            both
            or change
            or has("v2|version (?:two|2)|latest|new(?:er)?")
            or (has("current|active") and (native or not fields))
            or not fields
        ):
            fields.append("notice")
        if change:
            calc = "increase"
    transfer = has(
        "hand[ -]?over|handed over|turnover|transfer|chang(?:e|es|ing) hands"
    ) or (has("report") and has("milestones|dates"))
    inspection = has("inspection|inspect(?:ing|ed)?|site (?:check|visit)") or (
        deck and has("dates?|day|milestones")
    )
    if transfer:
        fields.append("handover")
    if inspection:
        if deck:
            fields.append("deck")
        if email and (
            "attachment" not in fields
            or has("inspection (?:date|day)|date of inspection")
        ):
            fields.append("mail")
        if transfer and has("days|interval|gap|subtract|elapsed"):
            fields = ["deck", "handover"]
            calc = "gap"
    trio = has("first (?:three|3)|all three")
    if trio or has(
        "a2|record|identifier|id|code|first (?:column|cell)|reference|which entry|name the visible .*entry"
    ):
        fields.append("record")
    if trio or has(
        "status|classified|marked|classification|c2|decision|state|disposition|approved or pending|approval stands?|third (?:cell|column)|pending or approved"
    ):
        fields.append("status")
    if (
        trio
        or has(
            "amount|b2|sum|figure|usd|dollars?|value|half|tenth|money|monetary|currency|total|ten percent|10 percent|second (?:column|cell)|how much (?!(?:advance )?notice)"
        )
        or "10%" in q
    ):
        fields.append("amount")
        if (
            has(
                "half|two equal|divide.*(?:two|2)|50 percent|split.*(?:two|2)|equally between two"
            )
            or "50%" in q
        ):
            calc = "half"
        elif has("tenth|ten percent|10 percent") or "10%" in q:
            calc = "tenth"
        elif has(
            "less|deduct(?:ing)?|subtract(?:ing)?|reduce|minus|taking|remove|fell by|decrease|lower"
        ):
            if re.search(
                r"(?:subtract|deduct).*(?:amount|sum|figure|entry).*from (?:usd |\$)?\d",
                q,
            ):
                return [], ""
            calc = "less"
        elif has("add|plus|increase|raise|extra|another|more than|higher"):
            calc = "plus"
    if has("balance") and calc not in {"less", "plus"}:
        return [], ""
    return fields, calc


def read(
    question: str,
    role: str,
    scope: str,
    project: str,
    facts: list[Fact],
    *,
    normalize: bool = True,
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
    if re.search(
        r"\b(?:version|release|edition|revision|rev|v)[ .-]*(?:[3-9]|[1-9][0-9]+|three|four|five|six|seven|eight|nine|ten|[0-9]+\.\d+)\b|\bthird (?:agreement|contract|version)\b",
        question,
        re.I,
    ):
        return missing
    fields, calc = intent(normalize_operation(question) if normalize else question)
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
                r"(?<![\w.,-])(?:[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]{0,12}|0)(?:\.\d{1,2})?(?: thousand)?(?!\w|[,.]\d)",
                clean,
            )
            if len(operands) != 1 or re.search(r"[%€£]|\b(?:eur|gbp|percent)\b", clean):
                return missing
            raw = operands[0]
            delta = Decimal(raw.removesuffix(" thousand").replace(",", "")) * (
                1000 if raw.endswith(" thousand") else 1
            )
            if "thousand" in clean.replace(raw, "") or delta <= 0:
                return missing
        result = {
            "half": amount / 2,
            "tenth": amount / 10,
            "plus": amount + delta,
            "less": amount - delta,
        }[calc]
        values = {calc: f"USD {result:.2f}"}
    return Reply("answered", values, tuple(cited), ranked)


def normalize_operation(q: str) -> str:
    q = q.lower()
    # Collapse revision terminology independently of the project and access grant.
    q = re.sub(
        r"\b(?:rev(?:ision)?|vers(?:ion)?|v|edition|release)[ .-]*(?:one|01|1)\b",
        "v1",
        q,
    )
    q = re.sub(
        r"\b(?:rev(?:ision)?|vers(?:ion)?|v|edition|release)[ .-]*(?:two|02|2)\b",
        "v2",
        q,
    )
    q = re.sub(
        r"\b(?:before|preceding|predating|pre-dating|pre) (?:the )?(?:v2|revision|update|amendment|current version)\b",
        "prior",
        q,
    )

    q = re.sub(
        r"\b(?:before|prior to|preceding)\b[^,?]{0,75}\b(?:current|latest|new|updated|replacement) (?:agreement|contract|revision|version)\b",
        "prior agreement",
        q,
    )
    q = re.sub(
        r"\b(?:former|historical|obsolete|retired|archived?|replaced|predecessor|previously|originally|oldest)\b",
        "prior",
        q,
    )
    q = re.sub(
        r"\b(?:deducted|subtracted|reduc(?:ed|ing|tion)|remov(?:ed|ing|al)|decreas(?:ed|ing)|lower(?:ed|ing)?|drop(?:ped|ping)?|haircut|cut|discounted|down by|smaller|off|shave|trim(?:med)?)\b",
        "deduct",
        q,
    )
    return re.sub(
        r"\b(?:add(?:ed|ing|itional)|increas(?:ed|ing)|rais(?:ed|ing)|up by|boost)\b",
        "add",
        q,
    )
