"""Offline M12. Print a new run or verify a recorded run."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import Any

import numpy as np
from evaluate_retrieval import ROOT, frozen, metrics, units
from tiktoken import Encoding

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage, order, pack
from veridex.evaluation import grade, permitted, vector
from veridex.extraction.parsers import _ocr
from veridex.generation import BUDGET, answer
from veridex.indexing import frequencies
from veridex.retrieval import Candidate, Mode, rank

Row = dict[str, Any]
MODES: tuple[Mode, ...] = ("dense", "bm25", "hybrid", "hybrid")
MANIFEST = "89ae5a98c525c52d1d4db33ab47345eb0d336b9913943f238e3022dbfbd538cd"
QUESTIONS = "ed14deefd64f560436951bfd1e672e95fb62e10785ce0c2bfb97c68498bae6e0"


def load() -> tuple[dict[str, Row], dict[str, list[Passage]], list[Row]]:
    assets = {a["asset_id"]: a for a in frozen("manifest.json", MANIFEST)["assets"]}
    questions = frozen("questions.json", QUESTIONS)["questions"]
    docs = {}
    for key, a in assets.items():
        path = ROOT / "raw/v0.1.0" / a["path"]
        if sha256(path.read_bytes()).hexdigest() != a["sha256"]:
            raise ValueError("fixture drift")
        pages = units(path)
        if key.endswith("-scan"):
            pages = {i: _ocr(path, int(i) - 1)[0] for i in pages}
        docs[key] = [
            Passage(f"{key}:{i}", key, t) for i, t in pages.items() if t.strip()
        ]
        if not docs[key]:
            raise ValueError("empty asset")
    return assets, docs, questions


def run(
    q: Row,
    allowed: dict[str, list[Passage]],
    rows: list[Candidate],
    encoder: Encoding,
    mode: Mode,
    rerank: bool,
) -> Row:
    index = {p.key: p for group in allowed.values() for p in group}
    text = q["text"]
    start = perf_counter()
    hits = rank(rows, text, [] if mode == "bm25" else vector(text), mode)
    ranking = order(text, [index[h.key] for h in hits], rerank)
    ctx = pack(ranking, allowed, encoder, budget=2048, limit=3)
    operation = BUDGET if "approved baseline" in text and "Q3 close" in text else text
    result = answer(operation, lambda: ctx)
    ms = (perf_counter() - start) * 1000
    gold = set()
    for e in q["evidence"]:
        loc = e["locator"]
        anchor = next(
            loc[x] for x in ("page", "sheet", "slide", "paragraph") if x in loc
        )
        gold.add(f"{e['asset_id']}:{anchor}")
    ranked = [p.key for p in ranking]
    return dict(
        id=q["question_id"],
        split=q["split"],
        category=q["category"],
        outcome=q["outcome"],
        config="rerank" if rerank else mode,
        ms=round(ms, 5),
        ranked=ranked,
        context=[p.key for p in ctx.items],
        tokens=ctx.tokens,
        gold=sorted(gold),
        at10=metrics(ranked, gold, 10) if gold else {},
        **grade(q, gold, ranked, ctx, result),
    )


def summary(rows: list[Row]) -> Row:
    scored = [r for r in rows if r["gold"]]
    times = [r["ms"] for r in rows]
    return dict(
        n=len(rows),
        answerable=len(scored),
        at10={k: mean(r["at10"][k] for r in scored) for k in scored[0]["at10"]},
        means={
            k: mean(values)
            if (values := [r[k] for r in scored if r[k] is not None])
            else None
            for k in (
                "coverage",
                "correct",
                "quote_match",
                "supported",
                "citation_coverage",
            )
        },
        failures=[r["id"] for r in scored if not r["correct"] or not r["supported"]],
        missing_at10=[r["id"] for r in scored if r["at10"]["recall"] < 1],
        negatives={
            o: [
                dict(id=r["id"], status=r["status"], withheld=r["withheld"])
                for r in rows
                if r["outcome"] == o
            ]
            for o in ("insufficient_evidence", "access_denied")
        },
        tokens=sum(r["tokens"] for r in rows),
        p50_p95_ms=np.percentile(times, [50, 95]).round(5).tolist(),
        qps=round(1000 * len(rows) / sum(times), 3),
    )


def main() -> None:
    assets, docs, questions = load()
    encoder = load_tokenizer(VOCAB_PATH)
    candidates = {
        p.key: Candidate(p.key, vector(p.text), frequencies(p.text))
        for group in docs.values()
        for p in group
    }
    results = []
    for q in questions:
        allowed = {k: v for k, v in docs.items() if permitted(q, assets[k])}
        rows = [candidates[p.key] for group in allowed.values() for p in group]
        for i, mode in enumerate(MODES):
            results.append(run(q, allowed, rows, encoder, mode, i == 3))
    if len(docs) != 20 or len(results) != 120:
        raise ValueError("sample drift")
    report: Row = dict(
        version="M12-v1",
        manifest=MANIFEST,
        questions=QUESTIONS,
        units={k: len(v) for k, v in docs.items()},
        results=results,
        summary={
            f"{split}/{config}": summary(
                [r for r in results if r["config"] == config and r["split"] == split]
            )
            for split in ("development", "held_out")
            for config in ("dense", "bm25", "hybrid", "rerank")
        },
    )
    if len(sys.argv) == 1:
        print(json.dumps(report, indent=2))
        return
    expected = json.loads(Path(sys.argv[1]).read_text())
    for actual, old in zip(results, expected["results"], strict=True):
        actual["ms"] = old["ms"]
    for key, s in report["summary"].items():
        for field in ("p50_p95_ms", "qps"):
            s[field] = expected["summary"][key][field]
    if report != expected:
        raise ValueError("M12 replay drift")
    print("M12 replay matched 120 rows excluding timing")


if __name__ == "__main__":
    main()
