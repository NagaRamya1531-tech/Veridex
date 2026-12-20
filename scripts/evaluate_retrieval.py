"""Offline M09 source-unit experiment. No production embeddings or network."""

import json
import math
from hashlib import sha256
from pathlib import Path
from statistics import mean
from time import perf_counter
from typing import Any

import numpy as np
from docx import Document
from openpyxl import load_workbook  # type: ignore[import-untyped]
from pptx import Presentation
from pypdf import PdfReader

from veridex.indexing import frequencies
from veridex.retrieval import Candidate, Mode, rank

ROOT = Path("datasets")
MODES: tuple[Mode, ...] = ("dense", "bm25", "hybrid")


def frozen(name: str, checksum: str) -> dict[str, Any]:
    data = (ROOT / "releases/v0.1.0" / name).read_bytes()
    if sha256(data).hexdigest() != checksum:
        raise ValueError("release drift")
    return dict(json.loads(data))


def units(path: Path) -> dict[str, str]:
    match path.suffix:
        case ".pdf":
            return {
                str(i): page.extract_text()
                for i, page in enumerate(PdfReader(path).pages, 1)
            }
        case ".xlsx":
            book = load_workbook(path, data_only=True)
            return {
                s.title: s.title
                + " "
                + " ".join(str(x) for row in s.values for x in row if x is not None)
                for s in book
            }
        case ".pptx":
            return {
                str(i): " ".join(getattr(shape, "text", "") for shape in slide.shapes)
                for i, slide in enumerate(Presentation(str(path)).slides, 1)
            }
        case ".docx":
            return {
                str(i): p.text for i, p in enumerate(Document(str(path)).paragraphs, 1)
            }
        case _:
            raise ValueError("unexpected fixture")


class LocalLSA:
    """Fit log-TF IDF truncated SVD only on allowed documents, never questions."""

    def __init__(self, docs: dict[str, str]):
        sparse = [frequencies(text) for text in docs.values()]
        self.vocab = sorted({t for s in sparse for t in s.indices})
        matrix = np.asarray([self.counts(text) for text in docs.values()])
        self.idf = 1 + np.log((1 + len(docs)) / (1 + (matrix > 0).sum(axis=0)))
        self.axes = np.linalg.svd(matrix * self.idf, full_matrices=False)[2][:8]
        self.rows = [
            Candidate(k, self.encode(text), s)
            for (k, text), s in zip(docs.items(), sparse, strict=True)
        ]

    def counts(self, text: str) -> list[float]:
        s = frequencies(text)
        tf = dict(zip(s.indices, s.values, strict=True))
        return [math.log1p(tf.get(i, 0)) for i in self.vocab]

    def encode(self, text: str) -> list[float]:
        v = self.axes @ (self.counts(text) * self.idf)
        return [float(x) for x in (v / (np.linalg.norm(v) or 1)).round(10)]


def metrics(keys: list[str], gold: set[str], k: int) -> dict[str, float]:
    ranks = [i for i, key in enumerate(keys[:k], 1) if key in gold]
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, len(gold)) + 1))
    return {
        "recall": len(ranks) / len(gold),
        "precision": len(ranks) / k,
        "hit": float(bool(ranks)),
        "mrr": 1 / ranks[0] if ranks else 0.0,
        "ndcg": sum(1 / math.log2(i + 1) for i in ranks) / ideal,
    }


def main() -> None:
    questions = frozen(
        "questions.json",
        "ed14deefd64f560436951bfd1e672e95fb62e10785ce0c2bfb97c68498bae6e0",
    )["questions"]
    assets = frozen(
        "manifest.json",
        "89ae5a98c525c52d1d4db33ab47345eb0d336b9913943f238e3022dbfbd538cd",
    )["assets"]
    docs = {}
    groups = {}
    for a in assets:
        if (
            a["corpus_id"] != "meridian"
            or a["approval"] != "approved"
            or "scan" in a["asset_id"]
        ):
            continue
        path = ROOT / "raw/v0.1.0" / a["path"]
        if sha256(path.read_bytes()).hexdigest() != a["sha256"]:
            raise ValueError("fixture drift")
        for locator, text in units(path).items():
            key = f"{a['asset_id']}:{locator}"
            docs[key] = text
            groups[key] = a["access_group"]
    models: dict[tuple[str, ...], LocalLSA] = {}
    results: list[dict[str, Any]] = []
    excluded = []
    for q in questions:
        if q["split"] != "held_out" or q["corpus_id"] != "meridian":
            continue
        gold = set()
        for e in q["evidence"]:
            loc = e["locator"]
            anchor = next(
                loc[x] for x in ("page", "sheet", "slide", "paragraph") if x in loc
            )
            gold.add(f"{e['asset_id']}:{anchor}")
        if not gold <= docs.keys():
            excluded.append(q["question_id"])
            continue
        scope = tuple(q["access_groups"])
        if scope not in models:
            models[scope] = LocalLSA(
                {k: v for k, v in docs.items() if groups[k] in scope}
            )
        model = models[scope]
        for mode in MODES:
            start = perf_counter()
            vec = model.encode(q["text"]) if mode != "bm25" else []
            hits = (
                rank(model.rows, q["text"], vec, mode)
                if any(vec) or mode == "bm25"
                else (
                    [] if mode == "dense" else rank(model.rows, q["text"], [], "bm25")
                )
            )
            ms = (perf_counter() - start) * 1000
            keys = [h.key for h in hits]
            if any(
                groups[k] not in scope or k.split(":")[0] in q["restricted_assets"]
                for k in keys
            ):
                raise ValueError("scope leak")
            results.append(
                dict(
                    id=q["question_id"],
                    category=q["category"],
                    outcome=q["outcome"],
                    mode=mode,
                    ms=round(ms, 5),
                    keys=keys,
                    gold=sorted(gold),
                    scores={str(k): metrics(keys, gold, k) for k in (3, 10)}
                    if gold
                    else {},
                )
            )
    if len(results) != 42 or len(excluded) != 6:
        raise ValueError("unexpected benchmark coverage")
    summary: dict[str, Any] = {}
    for mode in MODES:
        rows = [r for r in results if r["mode"] == mode]
        times = [r["ms"] for r in rows]
        summary[mode] = {
            "p50_p95_ms": np.percentile(times, [50, 95]).round(5).tolist(),
            "means": {
                k: {
                    m: round(mean(r["scores"][k][m] for r in rows if r["gold"]), 5)
                    for m in ("recall", "precision", "hit", "mrr", "ndcg")
                }
                for k in ("3", "10")
            },
            "incomplete_at_10": [
                r["id"] for r in rows if r["gold"] and r["scores"]["10"]["recall"] < 1
            ],
            "insufficient_with_hits": [
                r["id"]
                for r in rows
                if r["outcome"] == "insufficient_evidence" and r["keys"]
            ],
        }
    print(
        json.dumps(
            dict(
                version="M09-lsa-v1",
                units=len(docs),
                excluded=excluded,
                summary=summary,
                results=results,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
