"""Paired retrieval and evidence packing on M31 native source anchors."""

import json
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

from evaluate_retrieval import LocalLSA, metrics
from tiktoken import Encoding

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage, order, pack
from veridex.corpus31 import Split, build_assets, checks, load_release
from veridex.extraction.contracts import Page, Slide, Word
from veridex.extraction.parsers import PARSERS
from veridex.retrieval import Mode, rank


@dataclass(frozen=True)
class Question:
    text: str
    gold: str
    value: str


def corpus(split: Split) -> tuple[dict[str, str], list[Question]]:
    records, labels = load_release()
    docs: dict[str, str] = {}
    cases: list[Question] = []
    with tempfile.TemporaryDirectory() as folder:
        for record in records:
            if record.split != split:
                continue
            label = labels[record.id]
            # One canonical current source per field. No scan or attachment duplicates.
            fields = {
                "current-contract": (
                    "page1",
                    "termination notice",
                    label.current_notice,
                ),
                "approval-sheet": ("Approvals!B2", "amount in USD", str(label.budget)),
                "inspection-deck": ("slide1", "inspection date", label.inspection),
                "handover-report": ("block2", "handover date", label.handover),
            }
            for asset in build_assets(record, Path(folder)):
                if asset.kind not in fields:
                    continue
                anchor, field, value = fields[asset.kind]
                parsed = PARSERS[asset.format](asset.path)
                if not all(checks(asset, parsed, label).values()):
                    raise ValueError("unverified source")
                key = f"{asset.id}#{anchor}"
                if asset.format == "xlsx":
                    cells = {
                        c.address: c.value for e in parsed.elements for c in e.cells
                    }
                    body = f"{cells['A2']} {cells['B1']}: {cells['B2']}"
                else:
                    body = next(
                        e.text
                        for e in parsed.elements
                        if e.text
                        and (
                            (
                                isinstance(e.locator, Page)
                                and e.locator.page == 1
                                and e.method == "native_layout"
                            )
                            or (
                                isinstance(e.locator, Slide)
                                and e.locator.slide == 1
                                and e.locator.shape == 3
                            )
                            or (isinstance(e.locator, Word) and e.locator.block == 2)
                        )
                    )
                docs[key] = f"{record.project} | {body}"
                cases.append(
                    Question(f"What is the {field} for {record.project}?", key, value)
                )
    if len(cases) != 8 or len(docs) != 8:
        raise ValueError("missing source")
    return docs, cases


@lru_cache(maxsize=1)
def encoder() -> Encoding:
    return load_tokenizer(VOCAB_PATH)


def select(
    index: LocalLSA,
    docs: dict[str, str],
    query: str,
    mode: Mode,
    rerank: bool,
    budget: int,
) -> tuple[list[str], list[str], int]:
    hits = rank(index.rows, query, index.encode(query), mode, limit=8)
    groups = {k: [Passage(k, k, v)] for k, v in docs.items()}
    ranked = order(query, [groups[h.key][0] for h in hits], rerank)
    ctx = pack(ranked, groups, encoder(), budget=budget, limit=3)
    keys = [p.key for p in ctx.items]
    if len(keys) != len(set(keys)) or len(keys) > 3 or ctx.tokens > budget:
        raise ValueError("invalid context")
    return [p.key for p in ranked], keys, ctx.tokens


def main() -> None:
    docs, cases = corpus("development")
    index = LocalLSA(docs)
    results: list[dict[str, Any]] = []
    modes: tuple[Mode, ...] = ("bm25", "dense", "hybrid")
    for mode in modes:
        for rerank in (False, True):
            for budget in (64, 160):
                rows: list[dict[str, Any]] = []
                for q in cases:
                    ranking, context, tokens = select(
                        index, docs, q.text, mode, rerank, budget
                    )
                    scores = metrics(ranking, {q.gold}, 3)
                    rows.append(
                        dict(
                            query=q.text,
                            gold=q.gold,
                            ranking=ranking,
                            context=context,
                            tokens=tokens,
                            **scores,
                        )
                    )
                summary = {
                    name: mean(float(r[name]) for r in rows)
                    for name in ("recall", "precision", "mrr", "ndcg", "tokens")
                }
                summary["coverage"] = mean(
                    q.gold in row["context"] for q, row in zip(cases, rows, strict=True)
                )
                print(mode, rerank, budget, summary)
                results.append(
                    dict(
                        mode=mode,
                        rerank=rerank,
                        budget=budget,
                        rows=rows,
                        summary=summary,
                    )
                )
    if (
        len(results) != 12
        or results[0]["summary"]["coverage"] != 1
        or results[0]["summary"]["mrr"] != 1
    ):
        raise ValueError("baseline regression")
    Path(".veridex/m32.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
