"""Held-out extractive evaluation. Never dispatch provider calls."""

import json
import math
import re
from pathlib import Path
from time import perf_counter

from evaluate_retrieval import LocalLSA
from experiment32 import Question, corpus, encoder, select

PATTERNS = {
    "termination notice": r"Termination notice: ([0-9]+ calendar days)\.",
    "amount in USD": r"[A-Z]{3}-[0-9]{3} Amount USD: ([0-9]+)",
    "inspection date": r"Inspection date: ([A-Z][a-z]+ [0-9]{1,2}, [0-9]{4})",
    "handover date": r"Handover date: ([A-Z][a-z]+ [0-9]{1,2}, [0-9]{4})",
}


def extract(query: str, context: dict[str, str]) -> tuple[str, str] | None:
    match = re.fullmatch(r"What is the (.+?) for (.+)\?", query)
    if not match or match[1] not in PATTERNS:
        return None
    matches = []
    for key, text in context.items():
        project, sep, body = text.partition(" | ")
        if (
            sep
            and project == match[2]
            and (found := re.fullmatch(PATTERNS[match[1]], body))
        ):
            matches.append((found[1], key))
    return matches[0] if len(matches) == 1 else None


def grade(q: Question, result: tuple[str, str] | None, context: dict[str, str]) -> bool:
    if not q.gold:
        return result is None
    if result is None:
        return False
    value, key = result
    return (
        (value, key) == (q.value, q.gold)
        and key in context
        and extract(q.text, {key: context[key]}) == result
        and context[key].endswith((": " + value, ": " + value + "."))
    )


def main() -> None:
    docs, cases = corpus("heldout")
    index = LocalLSA(docs)
    encoder()
    projects = sorted({text.partition(" | ")[0] for text in docs.values()})
    negatives = [
        Question(f"What is the insurance limit for {p}?", "", "") for p in projects
    ]
    negatives += [
        Question("What is the inspection date for Missing Project?", "", ""),
        Question("What is the termination notice for Unknown Site?", "", ""),
    ]
    rows = []
    elapsed = []
    for q in cases + negatives:
        start = perf_counter()
        ranking, keys, tokens = select(index, docs, q.text, "bm25", False, 64)
        context = {k: docs[k] for k in keys}
        result = extract(q.text, context)
        ms = 1000 * (perf_counter() - start)
        elapsed.append(ms)
        rows.append(
            dict(
                query=q.text,
                expected=q.value,
                gold=q.gold,
                ranking=ranking,
                context=keys,
                tokens=tokens,
                result=result,
                passed=grade(q, result, context),
                ms=ms,
            )
        )
    for q in cases:
        if (
            grade(q, ("unsupported", q.gold), docs)
            or grade(q, (q.value, "invented"), docs)
            or grade(q, (q.value, q.gold), {})
            or extract(q.text, {q.gold: docs[q.gold], "duplicate": docs[q.gold]})
            is not None
        ):
            raise ValueError("negative control accepted")
    p95 = sorted(elapsed)[math.ceil(0.95 * len(elapsed)) - 1]
    summary = dict(
        answered=sum(r["passed"] is True for r in rows[:8]),
        abstained=sum(r["passed"] is True for r in rows[8:]),
        p95_ms=p95,
        provider_calls=0,
    )
    print(summary)
    Path(".veridex/m33.json").write_text(
        json.dumps(dict(summary=summary, rows=rows), indent=2) + "\n"
    )
    if len(rows) != 12 or not all(r["passed"] for r in rows) or p95 > 5000:
        raise ValueError("held-out regression")


if __name__ == "__main__":
    main()
