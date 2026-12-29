"""Independent gold scoring after typed extraction and question interpretation."""

import json
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from veridex.benchmark37 import ANCHORS, Case, frozen, gold
from veridex.corpus31 import build_assets, checks, load_release
from veridex.extraction.parsers import PARSERS
from veridex.reader44 import Fact, extract, read


def main(split: str, *, replay: bool = False) -> None:
    records, labels = load_release()
    rows = []
    cases = frozen()
    challenge = split in {"challenge", "final"}
    if challenge:
        cases = []
        source = Path(f"docs/milestones/evidence/M44/{split}44.json").read_bytes()
        if (
            sha256(source).hexdigest()
            != {
                "challenge": "a7d9232c2b3133adebb95ea3790d4f45aa01376ba4677fec45ebd06056734fff",
                "final": "b56c30deacf70ae269be7bc6f1202d1851d3d1a887869bdfe24ddf56e3949d32",
            }[split]
        ):
            raise ValueError("challenge drift")
        for i, item in enumerate(json.loads(source), 1):
            key = item["corpus"]
            answers, inputs, formula = gold(labels[key], item["fields"])
            cases.append(
                Case(
                    f"{split}-{i:03}",
                    "heldout",
                    key,
                    "reader",
                    "archive+current" if "prior" in inputs else "current",
                    "numerical"
                    if formula
                    else "unanswerable"
                    if not inputs
                    else "multi"
                    if len(inputs) > 1
                    else "single",
                    item["question"],
                    "answered" if answers else "insufficient",
                    answers,
                    tuple(f"{key}/{ANCHORS[f]}" for f in inputs),
                    formula,
                )
            )
    for record in records:
        if record.split != ("heldout" if challenge else split):
            continue
        facts: list[Fact] = []
        with TemporaryDirectory() as temp:
            for asset in build_assets(record, Path(temp)):
                parsed = PARSERS[asset.format](asset.path)
                if not all(checks(asset, parsed, labels[record.id]).values()):
                    raise ValueError("unverified input")
                for e in parsed.elements:
                    facts.extend(
                        extract(
                            asset.id,
                            e.locator,
                            e.method,
                            e.text or "",
                            {c.address: str(c.value) for c in e.cells if c.address},
                        )
                    )
        if len(facts) != 10 or len({f.anchor for f in facts}) != 10:
            raise ValueError([f.field for f in facts])
        for case in cases:
            if case.corpus != record.id:
                continue
            out = read(
                case.question,
                case.role,
                case.scope,
                record.project,
                facts,
                normalize=not replay,
            )
            anchors = {f.anchor for f in out.citations}
            if case.role != "reader" and (
                out.ranked or out.values or out.citations or out.status != "denied"
            ):
                raise ValueError("unauthorized output")
            if case.scope == "current" and any(
                "/prior-contract#" in k for k in anchors.union(out.ranked)
            ):
                raise ValueError("scope violation")
            supported = anchors == set(case.anchors) and all(
                f in facts for f in out.citations
            )
            exact = out.values == case.answers and out.status == case.disposition
            rows.append(
                dict(
                    case=case.id,
                    kind=case.category,
                    expected=case.disposition,
                    reply=asdict(out),
                    exact=exact,
                    supported=supported,
                    complete=set(case.anchors) <= set(out.ranked[:10]),
                )
            )
            if split == "development" and not (exact and supported):
                print(case.question, list(out.values), list(case.answers))
    if len(rows) != {"final": 20, "challenge": 40}.get(split, 100):
        raise ValueError("missing cases")
    Path(f".veridex/m44-{split}.json").write_text(json.dumps(rows, indent=2))
    for disposition in ("answered", "insufficient", "denied"):
        group = [r for r in rows if r["expected"] == disposition]
        print(
            split,
            disposition,
            len(group),
            {
                key: sum(bool(r[key]) for r in group)
                for key in ("exact", "supported", "complete")
            },
            "joint",
            sum(bool(r["exact"] and r["supported"]) for r in group),
        )

    if replay:
        expected = json.loads(
            Path("docs/milestones/evidence/M44/final-results44.json").read_bytes()
        )
        if json.loads(json.dumps(rows)) != expected:
            raise ValueError("independent result drift")
        print("First-pass replay only. Quality evaluated separately.")
    elif not all(r["exact"] and r["supported"] for r in rows):
        raise ValueError("M37 regression")


if __name__ == "__main__":
    if sys.argv[1] == "final":
        main("final", replay=True)
    main(sys.argv[1])
