"""Public, single-period budget operations over reconciled reports."""

import re
from dataclasses import replace
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from veridex import generation

SCOPE = r"(?:prj-001|(?:project )?horizon) (?:in |for )?(?:2026[ -]?q3|q3[ -]?2026)"
COST = r"(?:usd |\$)([1-9][0-9]{0,2}(?:,[0-9]{3}){1,4}|[1-9][0-9]{0,14}|0)(\.[0-9]{1,2})?( million| thousand)?"
EXPENSE = rf"(?:what (?:happens )?if we spend|can we afford) (?:an additional |another )?{COST}(?: expense)?"
SHARE = r"what (?:percentage|percent) (?:of the budget )?(?:remains|is left|is unspent)"
COMPARE = r"have we spent more than half(?: of the budget)?"


def operation(question: str) -> str | None:
    q = " ".join(question.lower().split()).removesuffix("?")
    match = re.fullmatch(rf"for {SCOPE},? (.+)", q) or re.fullmatch(
        rf"(.+) for {SCOPE}", q
    )
    if match and re.fullmatch(rf"{EXPENSE}|{SHARE}|{COMPARE}", match[1]):
        return match[1]
    return None


def calculate(op: str, result: generation.Answer) -> generation.Answer:
    if result.status != "answered":
        return result
    table = generation._budget(result.sources[0])
    if isinstance(table, generation.Answer):
        return table
    budget, _, _, spent, balance = table.amounts
    with localcontext(Context(prec=40, rounding=ROUND_HALF_UP)):
        inputs = f"PRJ-001 2026-Q3 · USD {budget:,.2f} approved − USD {spent:,.2f} posted = USD {balance:,.2f} remaining."
        if match := re.fullmatch(EXPENSE, op):
            scale = {None: 1, " million": 1000000, " thousand": 1000}[match[3]]
            cost = Decimal(match[1].replace(",", "") + (match[2] or "")) * scale
            if not cost:
                return generation.MISSING
            delta = balance - cost
            outcome = "remaining" if delta >= 0 else "shortfall"
            value = f"Hypothetical additional USD {cost:,.2f} → USD {abs(delta):,.2f} {outcome}. Excludes future commitments and does not authorize spending."
        elif re.fullmatch(SHARE, op):
            value = f"Unspent share (remaining ÷ approved) is {balance * 100 / budget:.2f}%."
        elif re.fullmatch(COMPARE, op):
            value = (
                ("Yes." if spent * 2 > budget else "No.")
                + f" Posted spending is {spent * 100 / budget:.2f}% of the budget (rounded)."
            )
        else:
            return generation.MISSING
        return replace(result, answer=f"{value} {inputs}")


def requires_calculation(question: str) -> bool:
    """Keep hypothetical outlays and budget math out of excerpt selection."""
    return bool(
        operation(question)
        or re.search(
            r"[$€£¥%]|\b(?:usd|eur|gbp|dollars?|afford|spend(?:ing)?|spent|"
            r"purchases?|expenses?|costs?|outlays?|pay(?:ing)?|payments?|"
            r"percent(?:age)?|half|shortfall|unspent|budget|balance|utilization)\b",
            question,
            re.I,
        )
    )
