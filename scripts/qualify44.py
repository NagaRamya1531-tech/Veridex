"""Independent gold scoring after typed extraction and question interpretation."""

import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from veridex.benchmark37 import frozen
from veridex.corpus31 import build_assets, checks, load_release
from veridex.extraction.parsers import PARSERS
from veridex.reader44 import Fact, extract, read


def main(split: str) -> None:
    records, labels = load_release()
    rows = []
    cases = frozen()
    for record in records:
        if record.split != split:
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
            out = read(case.question, case.role, case.scope, record.project, facts)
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
    if len(rows) != 100:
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


if __name__ == "__main__":
    main(sys.argv[1])
