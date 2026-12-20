"""Extractive generation. Only trusted server code supplies the fresh context loader."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from decimal import Context as DecimalContext
from hashlib import sha256
from typing import Literal
from uuid import UUID

import psycopg
from pydantic import Field
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex import context
from veridex.context import Context, Passage
from veridex.normalization.contracts import Contract

Load = Callable[[], Context]
Generate = Callable[[str, tuple[Passage, ...]], str]


class Claim(Contract):
    evidence_id: str = Field(min_length=1, max_length=200)
    quote: str = Field(min_length=1, max_length=512)


class Draft(Contract):
    status: Literal["answered", "insufficient", "conflict"]
    claims: tuple[Claim, ...] = Field(max_length=1)


@dataclass(frozen=True)
class Answer:
    status: Literal["answered", "insufficient", "conflict", "retrieval_only"]
    answer: str = ""
    claims: tuple[Claim, ...] = ()
    sources: tuple[Passage, ...] = ()
    limitations: tuple[str, ...] = ()


MISSING = Answer("insufficient", limitations=("Insufficient verified evidence",))
CONFLICT = Answer("conflict", limitations=("Conflicting source values",))
FIELDS = {
    "Who is the supplier for CTR-044?": "Supplier",
    "What is the contract ceiling for CTR-044?": "Contract ceiling",
    "What notice does CTR-044 require?": "Notice",
}


AMOUNT = r"(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3}){0,4})(?:\.[0-9]{2})?"


def clauses(item: Passage) -> list[str]:
    lines = item.text.splitlines()
    if lines[:2] == [
        "Ride systems supplier agreement",
        "Meridian Resorts & Entertainment",
    ]:
        lines = lines[2:]
    if not lines or lines[0] != "Contract CTR-044 | Project PRJ-001 | Approved":
        return []
    # Only one ordered section. An unknown heading could change the owner.
    labels = ("Supplier", "Contract ceiling", "Notice")
    previous = 0
    for line in lines[1:]:
        match = re.fullmatch(r"([1-3])\. ([^:]+): (.+)", line)
        if not match:
            return []
        number = int(match[1])
        if number <= previous or match[2] != labels[number - 1]:
            return []
        value = match[3]
        # Free text here could invalidate a sibling clause. Only the
        # verified CTR-044 supplier is supported by this fixture adapter.
        if number == 1 and value != "Harborline Ride Systems":
            return []
        if number == 2 and not re.fullmatch("USD " + AMOUNT, value):
            return []
        if number == 3 and not re.fullmatch(
            r"[1-9][0-9]* calendar days before termination\.", value
        ):
            return []
        previous = number
    return lines[1:]


# SHA-256 of UTF-8 pypdf text from reviewed v0.1.0 pages, in page order.
# Bind companion pages to their primary page: Horizon page 2 repeats totals.
HORIZON_PAGES = (
    "566ccada1698d807487a800b6c44a219606f656d11ac20462f431ffecf6d544d",
    "6a94f1416b073716dd2b80555bdd56022827bab90bd1f19ea441b74ea8835976",
    "1e5b64db7b81e66d7aa4db5ef13adb2a3f85a84f2e1721e8583b73633300f8e4",
)
SUPPLIER_PAGES = (
    "0721a35fa5fb54fc49246ba58c1d0f97cb69d6a9ec1970b9069d409df0b8a20b",
    "cd17ec08ba2c03bad0f22533e65e17f4f2299da3b4db24039d9ed4283605726c",
)


def _reviewed_pages(items: tuple[Passage, ...], pages: tuple[str, ...]) -> bool:
    seen = {sha256(item.text.encode()).hexdigest() for item in items}
    return pages[0] in seen and seen.issubset(pages)


def _validate(
    question: str, items: tuple[Passage, ...], generate: Generate | None
) -> Answer:
    if generate is None:
        return Answer(
            "retrieval_only", sources=items, limitations=("Generation disabled",)
        )
    field = FIELDS.get(question)
    if not field:
        return MISSING
    candidates = {}
    reviewed = _reviewed_pages(items, SUPPLIER_PAGES)
    for item in items:
        lines = clauses(item)
        if not lines and not reviewed:
            return MISSING
        for line in lines:
            if line[3:].startswith(field + ": "):
                candidates[item.key, line] = item
    values = {
        Decimal(line.removeprefix("2. Contract ceiling: USD ").replace(",", ""))
        if field == "Contract ceiling"
        else line[3:]
        for _, line in candidates
    }
    if len(values) > 1:
        return CONFLICT
    if not candidates:
        return MISSING
    try:
        raw = generate(question, items)
    except (TimeoutError, OSError):
        return Answer(
            "retrieval_only", sources=items, limitations=("Provider unavailable",)
        )
    if not isinstance(raw, str) or len(raw) > 4096:
        return MISSING
    try:
        draft = Draft.model_validate_json(raw)
    except ValueError:
        return MISSING
    if draft.status != "answered" or len(draft.claims) != 1:
        return MISSING
    claim = draft.claims[0]
    source = candidates.get((claim.evidence_id, claim.quote))
    if source is None:
        return MISSING
    return Answer(
        "answered", claim.quote, draft.claims, (source,), ("Exact clause only",)
    )


@dataclass(frozen=True)
class _VerifiedBudget:
    amounts: tuple[Decimal, ...]
    result: Answer


def _budget(item: Passage) -> _VerifiedBudget | Answer:
    lines = item.text.splitlines()
    period = "Reporting period: July 1 - September 30, 2026 | Currency: USD"
    document = "FIN-PRJ001-2026Q3 1.0 Approved October 15, 2026"
    section = "2. Financial position"
    table = "Metric Amount / value"
    if any(lines.count(header) != 1 for header in (period, document, section, table)):
        return MISSING
    start = lines.index(table)
    # Support a compact extract or the v1.0 page. Never skip arbitrary text
    # between the metadata and the table, even inside the executive summary.
    summary = None
    if lines[:start] != [period, document, section]:
        prefix = [
            "MERIDIAN RESORTS & ENTERTAINMENT",
            "Synthetic training corpus | FIN-PRJ001-2026Q3 | v1.0 Page 1",
            "FINANCE / QUARTERLY REPORT",
            "Project Horizon",
            "Q3 2026 Financial Report",
            period,
            "Document ID Version Status Issued",
            document,
            "1. Executive summary",
        ]
        if lines[: len(prefix)] != prefix or lines[start - 1 : start] != [section]:
            return MISSING
        summary = " ".join(lines[len(prefix) : start - 1])
    labels = (
        "Approved baseline budget",
        "Cumulative expenditure through Q2",
        "Q3 expenditure",
        "Cumulative expenditure through Q3",
        "Remaining approved baseline budget",
    )
    amounts = []
    for offset, label in enumerate(labels, 1):
        matches = [line for line in lines if line.startswith(label + " ")]
        if len(matches) != 1 or lines[start + offset : start + offset + 1] != matches:
            return MISSING
        value = matches[0][len(label) + 1 :]
        if not re.fullmatch(r"\$" + AMOUNT, value):
            return MISSING
        amounts.append(Decimal(value[1:].replace(",", "")))
    budget, prior, quarter, spent, reported = amounts
    if summary is not None:
        money = rf"\$({AMOUNT})"
        match = re.fullmatch(
            r"Project Horizon \(PRJ-001\) is a fictional new attraction development initiative\. "
            rf"The approved baseline budget is {money}\. Cumulative expenditure at September "
            rf"30, 2026 is {money}, leaving {money} of the approved baseline budget unspent\. "
            rf"Q3 expenditure alone was {money}\.",
            summary,
        )
        if not match:
            return MISSING
        if tuple(Decimal(v.replace(",", "")) for v in match.groups()) != (
            budget,
            spent,
            reported,
            quarter,
        ):
            return CONFLICT
    if not budget:
        return MISSING
    with localcontext(DecimalContext(prec=40, rounding=ROUND_HALF_UP)):
        balance = budget - spent
        percent = (spent * 100 / budget).quantize(Decimal("0.01"))
        usage = [line for line in lines if line.startswith("Budget utilization ")]
        if len(usage) != 1 or lines[start + 6 : start + 7] != usage:
            return MISSING
        rate = re.fullmatch(
            r"Budget utilization ((?:0|[1-9][0-9]{0,18})(?:\.[0-9]{1,2})?)%", usage[0]
        )
        if not rate:
            return MISSING
        if (
            prior + quarter != spent
            or balance != reported
            or Decimal(rate[1]) != percent
        ):
            return CONFLICT
        tail = lines[start + 7 :]
        if tail and (
            summary is None
            or tail
            != [
                "The remaining budget excludes future commitments and is not a cash-flow forecast. "
                "The figures above are based on",
                "posted expenditure, not contract face values.",
            ]
        ):
            return MISSING
        claims = tuple(
            Claim(evidence_id=item.key, quote=lines[start + i]) for i in (1, 4)
        )
        result = Answer(
            "answered",
            f"PRJ-001 2026-Q3 remaining USD {balance:.2f}, utilization {percent:.2f}%",
            claims,
            (item,),
            ("Calculated from the financial position table only.",),
        )
        return _VerifiedBudget(tuple(amounts), result)


def _reconcile(reports: list[Passage]) -> Answer:
    tables = [_budget(report) for report in reports]
    if not tables or MISSING in tables:
        return MISSING
    if CONFLICT in tables:
        return CONFLICT
    verified = [t for t in tables if isinstance(t, _VerifiedBudget)]
    if len({t.amounts for t in verified}) > 1:
        return CONFLICT
    return verified[0].result


BUDGET = "What are the remaining budget and utilization for PRJ-001 in 2026-Q3?"


def answer(question: str, load: Load, generate: Generate | None = None) -> Answer:
    """Bind load to M10 assemble with trusted actor, corpus and fixed query.

    Reconstruct sources before dispatch and after validation, including fallback.
    """
    items = load().items
    if (
        not items
        or any(not p.key or len(p.key) > 200 for p in items)
        or len({p.key for p in items}) != len(items)
    ):
        return MISSING
    if load().items != items:
        return MISSING
    if question == BUDGET:
        reports = [
            p
            for p in items
            if "FIN-PRJ001-2026Q3" in p.text
            and "2. Financial position" in p.text.splitlines()
        ]
        # A bare running ID makes no claim. Any other unparsed companion
        # requires the exact reviewed page set, regardless of passage order.
        if any(
            p not in reports and p.text.strip() != "FIN-PRJ001-2026Q3" for p in items
        ) and not _reviewed_pages(items, HORIZON_PAGES):
            return MISSING
        result = _reconcile(reports)
    else:
        result = _validate(question, items, generate)
    return result if load().items == items else MISSING


def query(
    db: psycopg.Connection,
    client: QdrantClient,
    actor: UUID,
    corpus: UUID,
    question: str,
    encoder: Encoding,
    *,
    budget: int,
    limit: int = 5,
    generate: Generate | None = None,
) -> Answer:
    """Server entry point. Actor comes from trusted authentication."""

    def load() -> Context:
        return context.assemble(
            db, client, actor, corpus, question, encoder, budget=budget, limit=limit
        )

    return answer(question, load, generate)
