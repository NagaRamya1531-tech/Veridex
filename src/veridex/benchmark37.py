"""Build frozen M37 cases from the reviewed synthetic M31 labels."""

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from veridex.corpus31 import Label, Split, load_release

ROOT = Path("datasets/releases/v0.3.0")
MIX = dict(
    zip(
        "direct legal table multi-document numerical version scanned unanswerable authorization".split(),
        (40, 30, 30, 25, 20, 15, 15, 15, 10),
        strict=True,
    )
)
ANCHORS = {
    "deck": "inspection-deck#slide1/shape3",
    "handover": "handover-report#block2",
    "mail": "inspection-mail#1.1",
    "attachment": "inspection-mail#1.2/current-contract.pdf/page1",
    "notice": "current-contract#page1",
    "prior": "prior-contract#page1",
    "scan": "contract-scan#page1",
    "record": "approval-sheet#Approvals!A1:A2",
    "amount": "approval-sheet#Approvals!A1:B2",
    "status": "approval-sheet#Approvals!A1:C2",
}


@dataclass(frozen=True)
class Case:
    id: str
    split: Split
    corpus: str
    role: str
    scope: str
    category: str
    question: str
    disposition: str
    answers: dict[str, str]
    anchors: tuple[str, ...]
    calculation: str | None


def gold(label: Label, fields: str) -> tuple[dict[str, str], list[str], str | None]:
    def date(s: str) -> datetime:
        return datetime.strptime(s, "%B %d, %Y")

    amount = Decimal(label.budget)
    days = (date(label.handover) - date(label.inspection)).days
    increase = int(label.current_notice.split()[0]) - int(label.prior_notice.split()[0])
    formulas = {
        "half": ("amount / 2", ["amount"], f"USD {amount / 2:.2f}"),
        "tenth": ("amount / 10", ["amount"], f"USD {amount / 10:.2f}"),
        "less": ("amount - USD 10000", ["amount"], f"USD {amount - 10000:.2f}"),
        "plus": ("amount + USD 5000", ["amount"], f"USD {amount + 5000:.2f}"),
        "gap": ("handover - deck", ["deck", "handover"], f"{days} calendar days"),
        "increase": (
            "notice - prior",
            ["prior", "notice"],
            f"{increase} calendar days",
        ),
    }
    values = dict(
        deck=label.inspection,
        mail=label.inspection,
        handover=label.handover,
        prior=label.prior_notice,
        notice=label.current_notice,
        scan=label.current_notice,
        attachment=label.current_notice,
        record=label.record,
        status=label.status,
        amount=f"USD {amount:.2f}",
    )
    if fields in formulas:
        formula, inputs, value = formulas[fields]
        return {fields: value}, inputs, formula
    if fields == "-":
        return {}, [], None
    parts = fields.split(",")
    return {p: values[p] for p in parts}, parts, None


def cases() -> list[Case]:
    records, labels = load_release()
    rows = []
    prompts = (ROOT / "questions.psv").read_text().splitlines()
    splits: tuple[Split, ...] = ("development", "heldout")
    for column, split in enumerate(splits, 2):
        projects = [r for r in records if r.split == split]
        count = 0
        for line in prompts:
            category, fields, dev, test = line.split("|")
            prompt = dev if column == 2 else test
            if not prompt:
                continue
            record = projects[count % 2]
            count += 1
            answers, inputs, formula = gold(labels[record.id], fields)
            denied = category == "authorization"
            if bool(answers) == (denied or category == "unanswerable"):
                raise ValueError("invalid answerability")
            rows.append(
                Case(
                    f"{split}-{count:03}",
                    split,
                    record.id,
                    "outsider" if denied else "reader",
                    "archive+current" if "prior" in inputs else "current",
                    category,
                    prompt.format(p=record.project, r=record.record),
                    "denied" if denied else "answered" if answers else "insufficient",
                    answers,
                    tuple(f"{record.id}/{ANCHORS[k]}" for k in inputs),
                    formula,
                )
            )
    if (
        Counter(r.category for r in rows) != MIX
        or len({r.question.casefold() for r in rows}) != 200
        or Counter(r.corpus for r in rows) != {r.id: 50 for r in records}
    ):
        raise ValueError("incorrect coverage")
    return rows


def frozen() -> list[Case]:
    rows = cases()
    payload = json.dumps([asdict(r) for r in rows], sort_keys=True).encode()
    if sha256(payload).hexdigest() != (ROOT / "cases.sha256").read_text().strip():
        raise ValueError("question or evidence drift")
    return rows
