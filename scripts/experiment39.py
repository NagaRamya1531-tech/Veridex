"""Paired public-fixture retrieval, without inference or held-out data."""

import json
from pathlib import Path

from experiment37 import documents

from veridex.api.semantic import REVISION, rank
from veridex.benchmark37 import frozen
from veridex.retrieval import Mode


def main() -> None:
    texts: dict[str, str] = {}
    docs = documents(texts)
    modes: tuple[Mode, ...] = ("bm25", "dense", "hybrid")
    rows = []
    counts = {m: 0 for m in modes}
    for q in frozen():
        if q.split != "development" or q.disposition != "answered":
            continue
        allowed = [
            d
            for d in docs[q.corpus]
            if q.scope == "archive+current" or not d.key.endswith("/prior-contract")
        ]
        gold = sorted({a.split("#")[0] for a in q.anchors})
        for m in modes:
            ranked = [h.key for h in rank(allowed, texts, q.question, m)]
            if not set(ranked) <= {d.key for d in allowed}:
                raise ValueError("scope error")
            complete = set(gold) <= set(ranked[:3])
            counts[m] += int(complete)
            rows.append(
                dict(id=q.id, mode=m, ranked=ranked, gold=gold, complete=complete)
            )
    if len(rows) != 264 or counts["bm25"] != 83:
        raise ValueError("baseline drift")
    print(counts)
    Path(".veridex/m39.json").write_text(
        json.dumps(dict(model=REVISION, counts=counts, rows=rows), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
