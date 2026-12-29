"""Bounded, source-derived answers for the reviewed synthetic public corpus.

No model calls. Unsupported intents abstain; exact values must come from the
authorized current passages, not fixture-answer constants. The caller fences
the whole publication scope before assembly and before release.
"""

import json
import re
from datetime import date
from decimal import Decimal
from typing import Any, NamedTuple

from veridex import generation
from veridex.context import Passage
from veridex.extraction.contracts import Email, Page, Sheet, Word

from . import financial
from .question import horizon_balance

MAX_TEXT = 65536
IDENTIFIER = re.compile(r"\b[A-Z][A-Z0-9]*-[0-9]{3,}\b", re.I)
MONEY = r"(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3}){0,4})(?:\.[0-9]{2})?"
DATE = r"[A-Z][a-z]+ [0-9]{1,2}, [0-9]{4}"


class Fact(NamedTuple):
    value: str
    quote: str
    item: Passage


def _finish(
    facts: list[Fact], *, prefix: str = "", suffix: str = ""
) -> generation.Answer:
    if not facts or any(len(f.quote) > 512 for f in facts):
        return generation.MISSING
    unique = tuple({f.item.key: f.item for f in facts}.values())
    if len({f.value for f in facts}) > 1:
        return generation.Answer(
            "conflict",
            "Conflicting verified source values. Review both sources.",
            sources=unique,
            limitations=("Conflicting source values",),
        )
    fact = facts[0]
    return generation.Answer(
        "answered",
        prefix + fact.value + suffix,
        (generation.Claim(evidence_id=fact.item.key, quote=fact.quote),),
        (fact.item,),
    )


def _word(item: Passage) -> bool:
    return bool(
        item.anchor
        and item.anchor.spans
        and all(isinstance(span.locator.anchor, Word) for span in item.anchor.spans)
    )


def _sheet(item: Passage) -> bool:
    return bool(
        item.anchor
        and item.anchor.spans
        and all(
            isinstance(span.locator.anchor, Sheet)
            and span.locator.anchor.sheet == "Change Log"
            for span in item.anchor.spans
        )
    )


def _change_rows(item: Passage, identifier: str) -> list[tuple[str, str, str, str]]:
    """A complete header and data row with matching canonical cell anchors."""
    if not _sheet(item):
        return []
    assert item.anchor
    coords = {(s.row, s.column) for s in item.anchor.spans if s.field == "cell"}
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    try:
        for line in item.text.splitlines():
            cell = json.loads(line)
            if not isinstance(cell, dict):
                return []
            row, col = cell["row"], cell["column"]
            if (
                type(row) is not int
                or type(col) is not int
                or not 1 <= row <= 1000000
                or not 1 <= col <= 4
                or (row, col) not in coords
                or (row, col) in cells
                or cell.get("address") != f"{chr(64 + col)}{row}"
                or cell.get("presence") != "value"
                or cell.get("row_span") != 1
                or cell.get("column_span") != 1
            ):
                return []
            cells[row, col] = cell
        if [cells[1, c]["raw"] for c in range(1, 5)] != [
            "Request",
            "Status",
            "Amount USD",
            "Approval date",
        ]:
            return []
        result = []
        for (row, col), cell in cells.items():
            if row == 1 or col != 1 or cell.get("raw") != identifier:
                continue
            status, amount, approved = (cells[row, c] for c in (2, 3, 4))
            if (
                status.get("raw") != "Approved"
                or status.get("source_type") != "s"
                or amount.get("source_type") != "n"
                or not isinstance(amount.get("raw"), str)
                or not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,2})?", amount["raw"])
                or amount.get("decimal") != amount["raw"]
                or approved.get("source_type") != "s"
                or not isinstance(approved.get("raw"), str)
            ):
                continue
            when = date.fromisoformat(approved["raw"]).isoformat()
            number = f"USD {Decimal(amount['raw']):,.2f}"
            quote = next(
                line for line in item.text.splitlines() if json.loads(line) == amount
            )
            result.append(
                (
                    number,
                    when,
                    quote,
                    next(
                        line
                        for line in item.text.splitlines()
                        if json.loads(line) == approved
                    ),
                )
            )
        return result
    except (ValueError, TypeError, KeyError, StopIteration):
        return []


def _contract(item: Passage, identifier: str, field: str) -> Fact | None:
    if not _word(item):
        return None
    lines = item.text.splitlines()
    if not lines or not re.fullmatch(
        rf"Contract {re.escape(identifier)} \| Project PRJ-[0-9]+ \| Approved", lines[0]
    ):
        return None
    matches = {}
    for line in lines[1:]:
        m = re.fullmatch(r"([1-3])\. (Supplier|Contract ceiling|Notice): (.+)", line)
        if (
            not m
            or m[2] in matches
            or int(m[1]) != ("Supplier", "Contract ceiling", "Notice").index(m[2]) + 1
        ):
            return None
        if m[2] == "Contract ceiling" and not re.fullmatch("USD " + MONEY, m[3]):
            return None
        if m[2] == "Notice" and not re.fullmatch(
            r"[1-9][0-9]* calendar days before termination\.", m[3]
        ):
            return None
        if m[2] == "Supplier" and not re.fullmatch(
            r"[A-Za-z][A-Za-z .&-]{1,100}", m[3]
        ):
            return None
        matches[m[2]] = Fact(m[3], line, item)
    return matches.get(field)


def _email_attachment(item: Passage) -> bool:
    return bool(
        item.anchor
        and any(
            isinstance(span.locator.anchor, Email)
            and span.locator.anchor.attachment_anchor is not None
            for span in item.anchor.spans
        )
    )


def _line_facts(
    items: tuple[Passage, ...], expression: str, *, attachment: bool = False
) -> list[Fact]:
    out = []
    for item in items:
        if attachment and not _email_attachment(item):
            continue
        for line in item.text.splitlines():
            m = re.fullmatch(expression, line)
            if m:
                out.append(Fact(m[1], line, item))
    return out


def answer(question: str, items: tuple[Passage, ...]) -> generation.Answer:
    if not items or any(len(item.text) > MAX_TEXT for item in items):
        return generation.MISSING
    q = " ".join(question.casefold().strip(" ?.!").split())
    ids = {m.upper() for m in IDENTIFIER.findall(question)}
    # Recognize bounded intents, not arbitrary instructions or question rewriting.
    if len(ids) != 1 or re.search(
        r"\b(ignore|pretend|invent|override|not|except|before|previous|unapproved|rejected)\b",
        q,
    ):
        return generation.MISSING
    identifier = next(iter(ids))
    key = re.escape(identifier.casefold())
    esc = re.escape(identifier)
    if identifier.startswith("CR-"):
        amount_q = re.fullmatch(
            rf"(?:what is the |what was the )?(?:approved amount|approved budget|approval amount) (?:for|of) {key}",
            q,
        ) or re.fullmatch(rf"how much (?:was approved for|is approved for) {key}", q)
        date_q = re.fullmatch(
            rf"when was {key} approved|(?:what is the )?approval date (?:for|of) {key}",
            q,
        )
        if not amount_q and not date_q:
            return generation.MISSING
        facts = []
        for item in items:
            for number, when, amount_quote, date_quote in _change_rows(
                item, identifier
            ):
                facts.append(
                    Fact(
                        number if amount_q else when,
                        amount_quote if amount_q else date_quote,
                        item,
                    )
                )
        return _finish(
            facts,
            prefix=f"{identifier} approved amount: "
            if amount_q
            else f"{identifier} approval date: ",
        )
    if identifier.startswith("CTR-"):
        field = None
        if re.fullmatch(
            rf"(?:who is the supplier for|who supplies|supplier for) {key}", q
        ):
            field = "Supplier"
        elif re.fullmatch(
            rf"(?:what is the |what was the )?(?:current |approved )?(?:contract ceiling|contract value|contract amount) (?:for|of) {key}",
            q,
        ):
            field = "Contract ceiling"
        elif re.fullmatch(
            rf"what notice does {key} require|(?:what is the )?(?:termination notice|notice period|notice) (?:for|of) {key}",
            q,
        ):
            field = "Notice"
        if field:
            facts = [
                fact for item in items if (fact := _contract(item, identifier, field))
            ]
            return _finish(facts, prefix=f"{identifier} {field.casefold()}: ")
        if re.fullmatch(
            rf"how much did (?:the )?{key} amendment (?:a )?increase the ceiling|(?:what is the )?ceiling increase (?:for|of) {key}",
            q,
        ):
            facts = _line_facts(
                items,
                rf"{esc} amendment A increases the ceiling from USD ({MONEY}) to USD ({MONEY})\.",
            )
            changes = []
            for fact in facts:
                m = re.fullmatch(
                    rf"{esc} amendment A increases the ceiling from USD ({MONEY}) to USD ({MONEY})\.",
                    fact.quote,
                )
                assert m
                old, new = (Decimal(n.replace(",", "")) for n in m.groups())
                if new > old:
                    changes.append(
                        Fact(
                            f"USD {new - old:,.2f} (USD {old:,.2f} → USD {new:,.2f})",
                            fact.quote,
                            fact.item,
                        )
                    )
            return _finish(changes, prefix=f"{identifier} amendment increase: ")
    if identifier.startswith("INV-") and re.fullmatch(
        rf"(?:what is the )?(?:total|invoice total|amount) (?:for|of) {key}", q
    ):
        return _finish(
            _line_facts(items, rf"Invoice {esc} total: (USD {MONEY})"),
            prefix=f"{identifier} total: ",
        )
    if identifier.startswith("PRJ-") and re.fullmatch(
        rf"what (?:are|is) the remaining budget and utilization for {key} in 2026-q3", q
    ):
        if identifier == "PRJ-001":
            return _horizon(items)
    if re.fullmatch(
        rf"when is {key}(?: ventilation)? inspection(?: scheduled)?|when is the {key} inspection|(?:what is the )?inspection date for {key}",
        q,
    ):
        return _finish(
            _line_facts(
                items,
                rf"{esc} ventilation inspection is scheduled for ({DATE})\.",
                attachment=True,
            ),
            prefix=f"{identifier} inspection: ",
            suffix=".",
        )
    if re.fullmatch(
        rf"what did facilities confirm about {key}|what was confirmed about {key}", q
    ):
        return _finish(
            [
                fact
                for fact in _line_facts(
                    items,
                    rf"(Facilities confirmed {esc} [A-Za-z ]+\.) See the attached inspection note\.",
                )
                if fact.item.anchor
                and any(
                    isinstance(span.locator.anchor, Email)
                    and span.locator.anchor.part != "headers"
                    and span.locator.anchor.attachment_anchor is None
                    for span in fact.item.anchor.spans
                )
            ]
        )
    if re.fullmatch(
        rf"when is {key}(?: due)?|(?:what is the )?due date (?:for|of) {key}", q
    ):
        return _finish(
            _line_facts(items, rf"{esc} [A-Za-z ]+ is due ({DATE})\."),
            prefix=f"{identifier} due date: ",
            suffix=".",
        )
    return generation.MISSING


def _horizon(items: tuple[Passage, ...]) -> generation.Answer:
    reports = [
        p
        for p in items
        if _word(p)
        and "FIN-PRJ001-2026Q3" in p.text
        and "2. Financial position" in p.text.splitlines()
    ]
    return generation._reconcile(reports)


COMPARE = re.compile(
    r"(?:does (?:the )?(?:approved )?(?:contract )?ceiling (?:for|of) (ctr-[0-9]{3,}) match (?:the )?amendment a"
    r"|does (ctr-[0-9]{3,}) amendment a agree with the (?:approved )?contract ceiling"
    r"|compare (?:the )?(?:approved )?(?:contract )?ceiling (?:for|of) (ctr-[0-9]{3,}) (?:with|to) amendment a)"
)


def comparison_id(question: str) -> str | None:
    match = COMPARE.fullmatch(" ".join(question.casefold().strip(" ?.!").split()))
    return next(value.upper() for value in match.groups() if value) if match else None


def requires_reconciliation(question: str) -> bool:
    """Keep unsupported comparisons and unrecognized amendments out of quote selection."""
    q = question.casefold()
    if re.search(r"\bamendments?\b", q):
        return True
    return bool(
        re.search(r"\b(?:contract|ceiling|agreement|ctr-\d+)\b", q)
        and re.search(
            r"\b(?:match\w*|compar\w*|reconcil\w*|agree(?:s|d|ing)?|consistent|inconsistent|differ\w*|conflict\w*|disagree(?:s|d|ing)?|discrepanc\w*|versus|vs|same|equal\w*)\b",
            q,
        )
    )


def _compare(identifier: str, items: tuple[Passage, ...]) -> generation.Answer:
    agreements = [
        fact
        for item in items
        if (fact := _contract(item, identifier, "Contract ceiling"))
    ]
    revisions = []
    pattern = re.compile(
        rf"{re.escape(identifier)} amendment A increases the ceiling from USD ({MONEY}) to USD ({MONEY})\."
    )
    for item in items:
        if (
            not item.anchor
            or not item.anchor.spans
            or not all(isinstance(s.locator.anchor, Page) for s in item.anchor.spans)
        ):
            continue
        # PDF text and layout extraction can repeat the same sentence.
        # Collapse exact repeats only within this verified passage.
        for line in dict.fromkeys(item.text.splitlines()):
            if match := pattern.fullmatch(line):
                old, new = (Decimal(v.replace(",", "")) for v in match.groups())
                revisions.append((old, new, line, item))
    if not agreements or not revisions:
        return generation.MISSING
    sources = tuple(
        {
            p.key: p for p in [a.item for a in agreements] + [r[3] for r in revisions]
        }.values()
    )
    docs = {p.anchor.document for p in sources if p.anchor}
    if (
        len(docs) != len(sources)
        or len(sources) > 4
        or len(sources) != len(agreements) + len(revisions)
    ):
        return generation.MISSING
    values = {Decimal(a.value[4:].replace(",", "")) for a in agreements}
    changes = {(o, n) for o, n, _, _ in revisions}
    old, new, line, item = revisions[0]
    if len(changes) != 1 or values != {new} or old >= new:
        return generation.Answer(
            "conflict",
            f"{identifier} has inconsistent ceiling evidence. Review the agreement and Amendment A.",
            sources=sources,
            limitations=("Inconsistent contract amounts",),
        )
    agreement = agreements[0]
    return generation.Answer(
        "answered",
        f"{identifier} matches. The approved ceiling and Amendment A both show USD {new:,.2f}. Amendment A increased the ceiling from USD {old:,.2f} by USD {new - old:,.2f}.",
        (
            generation.Claim(evidence_id=agreement.item.key, quote=agreement.quote),
            generation.Claim(evidence_id=item.key, quote=line),
        ),
        (agreement.item, item),
    )


def public_answer(question: str, items: tuple[Passage, ...]) -> generation.Answer:
    if items and all(len(p.text) <= MAX_TEXT for p in items):
        if identifier := comparison_id(question):
            return _compare(identifier, items)
        if horizon_balance(question):
            return _horizon(items)
        if op := financial.operation(question):
            return financial.calculate(op, _horizon(items))
    return answer(question, items)
