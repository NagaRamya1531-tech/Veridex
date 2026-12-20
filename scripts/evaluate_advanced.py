"""Recompute the M9/M10 controls and both M15 variants on identical inputs."""

import json
import sys
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import Any

import numpy as np
from evaluate_benchmark import MANIFEST, QUESTIONS
from evaluate_retrieval import ROOT, LocalLSA, frozen, metrics, units

from veridex.advanced import Policy, Snapshot, retrieve
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage
from veridex.retrieval import Mode, rank

Row = dict[str, Any]
POLICIES: tuple[Policy, ...] = ("hybrid", "rerank", "corrective", "adaptive")
# SHA-256 of the frozen M10 evidence, as a big-endian integer (see m14_scan).
BASE = 84232245377534145294007574631584422827926198088051790155921607284378208295473


def summarize(rows: list[Row]) -> Row:
    scored = [r for r in rows if r["gold"]]
    if len(rows) != 14 or len(scored) != 8:
        raise ValueError("sample drift")
    return dict(
        n=len(rows),
        calls=sum(r["calls"] for r in rows),
        mean_tokens=mean(r["tokens"] for r in rows),
        coverage=mean(r["coverage"] for r in scored),
        incomplete=[r["id"] for r in scored if r["coverage"] < 1],
        negatives={r["id"]: bool(r["keys"]) for r in rows if not r["gold"]},
        p50_p95_ms=np.percentile([r["ms"] for r in rows], [50, 95]).round(5).tolist(),
        scores={
            k: {m: mean(r[k][m] for r in scored) for m in scored[0][k]}
            for k in ("at3", "at10")
        },
    )


def main() -> None:
    raw = Path("docs/milestones/evidence/M10-v1.json").read_bytes()
    if int.from_bytes(sha256(raw).digest()) != BASE:
        raise ValueError("baseline drift")
    controls = json.loads(raw)["results"]
    questions = {
        q["question_id"]: q for q in frozen("questions.json", QUESTIONS)["questions"]
    }
    docs: Snapshot = {}
    groups = {}
    for a in frozen("manifest.json", MANIFEST)["assets"]:
        key = a["asset_id"]
        if a["corpus_id"] != "meridian" or a["approval"] != "approved" or "scan" in key:
            continue
        path = ROOT / "raw/v0.1.0" / a["path"]
        if sha256(path.read_bytes()).hexdigest() != a["sha256"]:
            raise ValueError("fixture drift")
        groups[key] = a["access_group"]
        docs[key] = tuple(Passage(f"{key}:{i}", key, t) for i, t in units(path).items())
    encoder = load_tokenizer(VOCAB_PATH)
    results: list[Row] = []
    summary: Row = {}
    for limit, budget in ((3, 512), (5, 1024)):
        for policy in POLICIES:
            rows: list[Row] = []
            for control in controls:
                if control["limit"] != limit or control["rerank"] != (
                    policy != "hybrid"
                ):
                    continue
                q = questions[control["id"]]
                if q["split"] != "held_out" or q["corpus_id"] != "meridian":
                    raise ValueError("split drift")

                def read() -> Snapshot:
                    return {
                        k: v
                        for k, v in docs.items()
                        if groups[k] in q["access_groups"]
                        and k not in q["restricted_assets"]
                    }

                allowed = read()
                model = LocalLSA(
                    {p.key: p.text for group in allowed.values() for p in group}
                )

                modes: list[Mode] = []

                def search(text: str, mode: Mode, scope: Snapshot) -> list[str]:
                    if scope != allowed:
                        raise ValueError("stale model")
                    modes.append(mode)
                    vec = model.encode(text) if mode == "hybrid" else []
                    return [
                        h.key
                        for h in rank(
                            model.rows, text, vec, mode if any(vec) else "bm25"
                        )
                    ]

                start = perf_counter()
                trial = retrieve(
                    q["text"], policy, read, search, encoder, limit=limit, budget=budget
                )
                ms = round((perf_counter() - start) * 1000, 5)
                keys = [p.key for p in trial.context.items]
                ranked = list(trial.ranked)
                if policy in ("hybrid", "rerank") and (
                    ranked != control["ranked"]
                    or keys != control["keys"]
                    or trial.context.tokens != control["tokens"]
                ):
                    raise ValueError("control drift")
                if (
                    not set(keys + ranked)
                    <= {p.key for g in read().values() for p in g}
                    or trial.context.tokens > budget
                    or len(keys) > limit
                ):
                    raise ValueError("invalid evidence")
                gold = set(control["gold"])
                rows.append(
                    dict(
                        id=control["id"],
                        category=q["category"],
                        outcome=q["outcome"],
                        gold=sorted(gold),
                        policy=policy,
                        limit=limit,
                        budget=budget,
                        calls=trial.attempts,
                        modes=modes,
                        route=trial.route,
                        ranked=ranked,
                        keys=keys,
                        tokens=trial.context.tokens,
                        ms=ms,
                        coverage=len(gold.intersection(keys)) / len(gold)
                        if gold
                        else None,
                        at3=metrics(ranked, gold, 3) if gold else {},
                        at10=metrics(ranked, gold, 10) if gold else {},
                    )
                )
            summary[f"{limit}/{budget}/{policy}"] = summarize(rows)
            results.extend(rows)
    report = dict(
        version="M15-v1",
        baseline="M10-v1",
        release="v0.1.0",
        summary=summary,
        results=results,
    )
    if len(sys.argv) == 1:
        print(json.dumps(report, indent=2))
        return
    expected = json.loads(Path(sys.argv[1]).read_text())
    for r, old in zip(results, expected["results"], strict=True):
        r["ms"] = old["ms"]
    for key, s in summary.items():
        s["p50_p95_ms"] = expected["summary"][key]["p50_p95_ms"]
    if report != expected:
        raise ValueError("M15 replay drift")
    print(f"M15 replay matched {len(results)} rows excluding timing")


if __name__ == "__main__":
    main()
