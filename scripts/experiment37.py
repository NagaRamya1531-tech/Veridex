"""M37 BM25 development baseline. Only question text goes to ranking."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from veridex.benchmark37 import frozen
from veridex.corpus31 import build_assets, checks, load_release
from veridex.extraction.parsers import PARSERS
from veridex.indexing import frequencies
from veridex.retrieval import Candidate, bm25


def documents(
    texts: dict[str, str] | None = None, formats: dict[str, set[str]] | None = None
) -> dict[str, list[Candidate]]:
    records, labels = load_release()
    docs: dict[str, list[Candidate]] = {}
    with TemporaryDirectory() as tmp:
        for record in records:
            if record.split != "development":
                continue
            docs[record.id] = []
            for asset in build_assets(record, Path(tmp)):
                parsed = PARSERS[asset.format](asset.path)
                if not all(checks(asset, parsed, labels[record.id]).values()):
                    raise ValueError("source mismatch")
                text = [record.project, asset.kind]
                for e in parsed.elements:
                    if e.text:
                        text.append(e.text)
                    text.extend(str(c.value) for c in e.cells if c.value is not None)
                if formats is not None:
                    formats[asset.id] = {e.locator.kind for e in parsed.elements}
                if texts is not None:
                    texts[asset.id] = " ".join(text)
                docs[record.id].append(
                    Candidate(asset.id, (), frequencies(" ".join(text)))
                )
    return docs


def main() -> None:
    docs = documents()
    rows = []
    for case in frozen():
        if case.split != "development" or case.disposition != "answered":
            continue
        allowed = [
            d
            for d in docs[case.corpus]
            if case.scope == "archive+current" or not d.key.endswith("/prior-contract")
        ]
        ranked = [h.key for h in bm25(allowed, case.question)]
        gold = sorted({a.split("#")[0] for a in case.anchors})
        rows.append(
            dict(
                id=case.id,
                ranked=ranked,
                gold=gold,
                complete=set(gold) <= set(ranked[:3]),
            )
        )
    total = sum(bool(r["complete"]) for r in rows)
    print(f"Development BM25, all required assets in top three: {total}/{len(rows)}")
    out = Path(".veridex/m37.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
