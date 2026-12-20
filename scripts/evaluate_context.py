"""Paired CPU replay over frozen M09 hybrid rankings."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import Any

import numpy as np
from evaluate_retrieval import ROOT, frozen, metrics, units

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage, order, pack


def main() -> None:
    raw = Path("docs/milestones/evidence/M09-lsa-v1.json").read_bytes()
    if (
        sha256(raw).hexdigest()
        != "cea20e693d41fadc6753634e6df3d09e9dd875179a9c8d7903fb87ff6a1a4a58"
    ):
        raise ValueError("baseline drift")
    questions = frozen(
        "questions.json",
        "ed14deefd64f560436951bfd1e672e95fb62e10785ce0c2bfb97c68498bae6e0",
    )["questions"]
    queries = {q["question_id"]: q for q in questions}
    assets = frozen(
        "manifest.json",
        "89ae5a98c525c52d1d4db33ab47345eb0d336b9913943f238e3022dbfbd538cd",
    )["assets"]
    docs = {}
    access = {}
    for a in assets:
        group = a["asset_id"]
        if (
            a["corpus_id"] != "meridian"
            or a["approval"] != "approved"
            or "scan" in group
        ):
            continue
        path = ROOT / "raw/v0.1.0" / a["path"]
        if sha256(path.read_bytes()).hexdigest() != a["sha256"]:
            raise ValueError("fixture drift")
        docs[group] = [
            Passage(f"{group}:{i}", group, t) for i, t in units(path).items()
        ]
        access[group] = a["access_group"]
    encoder = load_tokenizer(VOCAB_PATH)
    results: list[dict[str, Any]] = []
    summary = {}
    for limit, budget in [(3, 512), (5, 1024)]:
        for enabled in (False, True):
            rows: list[dict[str, Any]] = []
            for r in json.loads(raw)["results"]:
                if r["mode"] != "hybrid":
                    continue
                q = queries[r["id"]]
                allowed = {
                    k: v
                    for k, v in docs.items()
                    if access[k] in q["access_groups"]
                    and k not in q["restricted_assets"]
                }
                index = {p.key: p for group in allowed.values() for p in group}
                candidates = [index[k] for k in r["keys"]]
                start = perf_counter()
                ranking = order(q["text"], candidates, enabled)
                ctx = pack(ranking, allowed, encoder, budget=budget, limit=limit)
                ms = (perf_counter() - start) * 1000
                keys = [p.key for p in ctx.items]
                if (
                    len(keys) != len(set(keys))
                    or not set(keys) <= index.keys()
                    or ctx.tokens > budget
                    or len(keys) > limit
                ):
                    raise ValueError("invalid selection")
                gold = set(r["gold"])
                ranked = [p.key for p in ranking]
                rows.append(
                    dict(
                        id=r["id"],
                        outcome=r["outcome"],
                        category=r["category"],
                        rerank=enabled,
                        limit=limit,
                        budget=budget,
                        ms=round(ms, 5),
                        tokens=ctx.tokens,
                        ranked=ranked,
                        keys=keys,
                        gold=sorted(gold),
                        scores=metrics(ranked, gold, 3) if gold else {},
                        coverage=len(gold.intersection(keys)) / len(gold)
                        if gold
                        else None,
                    )
                )
            scored = [r for r in rows if r["gold"]]
            if len(rows) != 14 or len(scored) != 8:
                raise ValueError("sample drift")
            summary[f"{limit}/{budget}/{enabled}"] = dict(
                coverage=mean(r["coverage"] for r in scored),
                incomplete=[r["id"] for r in scored if r["coverage"] < 1],
                at3={
                    m: mean(r["scores"][m] for r in scored) for m in scored[0]["scores"]
                },
                mean_tokens=mean(r["tokens"] for r in rows),
                p50_p95_ms=np.percentile([r["ms"] for r in rows], [50, 95])
                .round(5)
                .tolist(),
            )
            results.extend(rows)
    print(
        json.dumps(dict(version="M10-v1", summary=summary, results=results), indent=2)
    )


if __name__ == "__main__":
    main()
