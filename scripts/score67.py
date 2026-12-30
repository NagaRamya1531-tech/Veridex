"""Check observed terms and citation integrity separately from semantic grading."""

import json
import re
import sys
from pathlib import Path
from typing import Any

from benchmark67 import CASES


def terms_present(text: str, terms: tuple[str, ...]) -> bool:
    normalized = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.casefold())
    normalized = re.sub(r"(?<=\d)\.00(?!\d)", "", normalized)
    return all(
        re.search(
            r"(?<![\w.+-])" + re.escape(term.casefold()) + r"(?!\w|\.\d)", normalized
        )
        for term in terms
    )


def observed(
    d: dict[str, Any], previews: dict[str, str], terms: tuple[str, ...]
) -> bool:
    if d.get("reason") in {
        "quota",
        "invalid_response",
        "provider_unavailable",
        "context_limit",
    }:
        return False
    if not terms:
        return (
            d.get("status") == "insufficient"
            and not previews
            and not d.get("sources")
            and not d.get("claims")
            and d.get("reason") in (None, "selected", "deterministic")
        )
    if d.get("status") != "answered" or not terms_present(d["text"], terms):
        return False
    ids = [s["id"] for s in d["sources"]]
    if (
        not ids
        or len(set(ids)) != len(ids)
        or set(ids) != set(previews)
        or not all(previews.values())
    ):
        return False
    if d.get("method") == "model":
        claims = d["claims"]
        return (
            d.get("reason") == "selected"
            and [c["source_id"] for c in claims] == ids
            and all(
                c["focus"].strip()
                and c["focus"] in c["support"].splitlines()
                and c["support"] in previews[c["source_id"]]
                for c in claims
            )
            and d["text"] == "\n\n".join(c["support"] for c in claims)
        )
    return d.get("method") in (None, "extractive")


def score(path: Path, revision: str) -> list[list[object]]:
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    expected = [
        (route, i, q, terms)
        for route in ("answer", "generate")
        for i, (q, terms) in enumerate(CASES)
    ]
    results = []
    for row, (route, i, q, terms) in zip(rows, expected, strict=True):
        rev, actual, index, prompt, code, elapsed, data, previews = row
        if (rev, actual, index, prompt) != (revision, route, i, q):
            raise ValueError("incorrect release, route or case")
        hit = code == 200 and observed(data, previews, terms)
        results.append(
            [
                route,
                i,
                code,
                elapsed,
                data.get("method"),
                data.get("reason"),
                data.get("status"),
                len(previews),
                hit,
            ]
        )
    return results


if __name__ == "__main__":
    for result in score(Path(sys.argv[1]), sys.argv[2]):
        print(json.dumps(result))
