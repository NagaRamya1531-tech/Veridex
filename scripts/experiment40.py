"""Paired development-only retrieval and context coverage."""

import json
from pathlib import Path

from experiment37 import documents

from veridex import context
from veridex.api import rerank, semantic
from veridex.benchmark37 import frozen
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.retrieval import Mode


def main() -> None:
    texts: dict[str, str] = {}
    formats: dict[str, set[str]] = {}
    docs = documents(texts, formats)
    encoder = load_tokenizer(VOCAB_PATH)
    rows = []
    counts = {"bm25": 0, "hybrid": 0, "source": 0}
    modes: tuple[Mode, ...] = ("bm25", "hybrid")
    for q in frozen():
        if q.split != "development" or q.disposition != "answered":
            continue
        allowed = [
            d
            for d in docs[q.corpus]
            if q.scope == "archive+current" or not d.key.endswith("/prior-contract")
        ]
        groups = {d.key: [context.Passage(d.key, d.key, texts[d.key])] for d in allowed}
        profiles: dict[str, list[context.Passage]] = {
            m: [groups[h.key][0] for h in semantic.rank(allowed, texts, q.question, m)]
            for m in modes
        }
        gold = {a.split("#")[0] for a in q.anchors}
        for name, hits in {
            **profiles,
            "source": rerank.reorder(q.question, profiles["hybrid"], formats),
        }.items():
            packed = context.pack(hits, groups, encoder, budget=512, limit=3)
            keys = [p.key for p in packed.items]
            if packed.tokens > 512 or len(keys) > 3 or not set(keys) <= groups.keys():
                raise ValueError("context bounds")
            complete = gold <= set(keys)
            counts[name] += int(complete)
            rows.append(
                dict(
                    id=q.id,
                    mode=name,
                    packed=keys,
                    gold=sorted(gold),
                    tokens=packed.tokens,
                    complete=complete,
                )
            )
    print(counts)
    if (
        len(rows) != 264
        or counts["source"] <= counts["hybrid"]
        or counts["source"] < counts["bm25"]
    ):
        raise ValueError("insufficient development coverage")
    Path(".veridex/m40.json").write_text(
        json.dumps(dict(counts=counts, rows=rows), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
