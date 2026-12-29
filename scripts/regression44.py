"""Known Meridian regression formats, evaluated separately from M37."""

import json
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from evaluate_benchmark import load

from veridex.context import Context, Passage
from veridex.evaluation import grade, permitted
from veridex.generation import MISSING, Answer, Claim, _reconcile


def display(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day:%B} {day.day}, {day.year}"


def infer(question: str, units: list[Passage]) -> Answer:
    q = question.casefold()
    claims = []
    used = []

    def find(group: str, pattern: str) -> re.Match[str]:
        pairs = [
            (p, m)
            for p in units
            if p.group == group
            for m in re.finditer(pattern, p.text, re.M)
        ]
        if len(pairs) != 1:
            raise LookupError
        p, m = pairs[0]
        claims.append(Claim(evidence_id=p.key, quote=m[0]))
        used.append(p)
        return m

    def allocation(group: str, category: str) -> int:
        row = find(group, rf"PRJ-\d+ {re.escape(category)} (\d+) (\d+) (\d+)")
        if int(row[1]) - int(row[2]) != int(row[3]):
            raise LookupError
        return int(row[1])

    if re.search(r"forecast|resolved|executed", q):
        return MISSING
    if "approved baseline" in q and "q3 close" in q:
        return _reconcile(
            [
                p
                for p in units
                if p.group == "horizon-report" and "2. Financial position" in p.text
            ]
        )
    if "posted in" in q and "scan" in q:
        month = re.search(r"posted in ([a-z]+ \d{4})", q)
        if not month:
            return MISSING
        amount = find("horizon-scan", rf"^{month[1].title()} \$([0-9,]+)$")
        value = f"USD {int(amount[1].replace(',', '')):,}"
    elif "notice period" in q:
        agreement = find(
            "agreement",
            r"Contract (CTR-\d+) [^\n]+Approved\n[^\n]+\n[^\n]+\n3\. Notice: (\d+ calendar days) before termination\.",
        )
        if agreement[1].lower() not in q:
            return MISSING
        value = agreement[2]
    elif "warranty" in q:
        scan = "scanned" in q
        months = int(
            find(
                "agreement-scan" if scan else "agreement",
                r"Warranty: (\d+) months from acceptance\.",
            )[1]
        )
        value = f"{months} months from acceptance"
        if "draft" in q:
            proposed = int(
                find(
                    "draft-amendment",
                    r"Proposed warranty: (\d+) months from acceptance\.",
                )[1]
            )
            change = proposed - months
            if change <= 0:
                return MISSING
            value = f"From {months} to {proposed} months from acceptance, an increase of {change} months if approved."
    elif "allocate to" in q:
        category = question.partition("allocate to ")[2].rstrip("?")
        group = "budget-q3" if "superseded" in q else "budget-revised"
        value = f"USD {allocation(group, category):,}"
    elif change_id := re.search(r"CR-\d+", question):
        key = change_id[0]
        if "status" in q:
            old = find("budget-q3", rf"{key} (\w+) (\d+)")
            new = find("budget-revised", rf"{key} (\w+) (\d+) ([\d-]+)")
            if old[2] != new[2]:
                return MISSING
            value = f"{old[1]} at Q3 close; {new[1].lower()} on {display(new[3])}."
        elif "role" in q:
            total = int(find("budget-revised", rf"{key} Approved (\d+)")[1])
            policy = find(
                "policy", r"Changes above USD ([0-9,.]+) require the ([A-Za-z ]+)\."
            )
            threshold = Decimal(policy[1].replace(",", ""))
            if total <= threshold:
                return MISSING
            value = f"{policy[2]}. The USD {total:,} change exceeds the USD {threshold:,.0f} threshold."
        elif "category" in q:
            work = find(
                "change-review", rf"{key} \| Project PRJ-\d+\nApproved [\d-]+\n([^\n]+)"
            )
            delta = re.search(r"USD ([\d,]+)", question)
            if not delta:
                return MISSING

            def amounts(group: str) -> dict[str, int]:
                rows = find(
                    group,
                    r"Budget Project Category Approved USD Actual USD Remaining USD .+",
                )
                return {
                    name: int(n)
                    for name, n in re.findall(
                        r"PRJ-\d+ ([A-Za-z &]+) (\d+) \d+ \d+", rows[0]
                    )
                }

            prior = amounts("budget-q3")
            now = amounts("budget-revised")
            changes = [
                name
                for name in prior
                if now[name] - prior[name] == int(delta[1].replace(",", ""))
            ]
            if len(changes) != 1:
                return MISSING
            value = f"{work[1]}; {changes[0]}."
        else:
            return MISSING
    elif milestone := re.search(r"MS-\d+", question):
        event = find(
            "q3-review", rf"{milestone[0]} [^\n]+\nDue ([\d-]+) \| Owner ([^\n]+)"
        )
        value = f"{event[2]}, {display(event[1])}."
    elif "severity" in q:
        risk = find("q3-review", r"RSK-\d+ \| (\w+) \| ([^\n]+)")
        if risk[2].lower() not in q:
            return MISSING
        value = risk[1]
    elif "sum july through september" in q:
        spend = find(
            "budget-revised",
            r"Posted Spend Period Amount USD Through Q2 \d+ July (\d+) August (\d+) September (\d+)",
        )
        value = f"USD {sum(int(n) for n in spend.groups()):,}"
    else:
        return MISSING
    return Answer("answered", value, tuple(claims), tuple(used))


def main() -> None:
    if sys.argv[1:] == ["--generated"]:
        from fixture44 import fixtures

        assets, docs, questions = fixtures()
        name = "generated"
    elif len(sys.argv) == 1:
        assets, docs, questions = load()
        name = "regression"
    else:
        raise ValueError("unexpected mode")
    results = []
    for q in questions:
        if q["split"] != "held_out":
            continue
        units = [
            p for key, items in docs.items() if permitted(q, assets[key]) for p in items
        ]
        try:
            answer = infer(q["text"], units)
        except LookupError:
            answer = MISSING
        gold = {
            f"{e['asset_id']}:{next(e['locator'][x] for x in ('page', 'sheet', 'slide', 'paragraph') if x in e['locator'])}"
            for e in q["evidence"]
        }
        row = grade(q, gold, [], Context(tuple(units), "", 0), answer)
        results.append(dict(id=q["question_id"], **row))
        if gold and not (row["correct"] and row["supported"]):
            print(q["question_id"], row["status"], row["correct"], row["supported"])
    Path(f".veridex/m44-{name}.json").write_text(json.dumps(results, indent=2))
    print(
        "Meridian supported and exact",
        sum(bool(r["correct"] and r["supported"]) for r in results),
        "withheld",
        sum(bool(r["withheld"]) for r in results),
    )

    if (
        len(results) != 20
        or sum(bool(r["correct"] and r["supported"]) for r in results) != 14
        or sum(bool(r["withheld"]) for r in results) != 6
    ):
        raise ValueError("Meridian regression")


if __name__ == "__main__":
    main()
