"""Measure original reviewed native and OCR grids in bounded parser processes."""

import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from veridex.extraction.contracts import Extraction, Page
from veridex.extraction.isolation import run_parser
from veridex.extraction.worker import valid_elements


def main() -> None:
    manifest = json.loads(Path("datasets/releases/v0.1.0/manifest.json").read_bytes())
    ref = next(
        r
        for r in json.loads(Path("datasets/extraction/reference-v1.json").read_bytes())[
            "references"
        ]
        if r["asset"] == "horizon-report" and "table" in r
    )
    gold = {
        (i, j): v for i, row in enumerate(ref["cells"], 1) for j, v in enumerate(row, 1)
    }
    rows = []
    for name in ("horizon-report", "horizon-scan"):
        asset = next(a for a in manifest["assets"] if a["asset_id"] == name)
        source = Path("datasets/raw/v0.1.0", asset["path"]).resolve()
        if (
            asset["rights"]["local_use"] != "approved"
            or hashlib.sha256(source.read_bytes()).hexdigest() != asset["sha256"]
        ):
            raise ValueError("invalid fixture")
        for aligned in (False, True):
            with TemporaryDirectory() as temp:
                out = Path(temp) / "parsed.json"
                run_parser(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "veridex.extraction",
                        "pdf",
                        str(source),
                        str(out),
                        *(["--aligned"] if aligned else []),
                    ],
                    Path(temp),
                    120,
                )
                parsed = Extraction.model_validate_json(out.read_bytes())
            if not valid_elements(parsed) or parsed.completeness != "complete":
                raise ValueError("invalid extraction")
            tables = [
                e
                for e in parsed.elements
                if e.kind == "table"
                and isinstance(e.locator, Page)
                and e.locator.page == ref["page"]
            ]
            cells = tables[0].cells if tables else []
            actual = {(c.row, c.column): c.value for c in cells}
            hits = [k for k, v in gold.items() if actual.get(k) == v]
            rows.append(
                dict(
                    asset=name,
                    aligned=aligned,
                    cells=len(hits),
                    numeric=sum(i > 1 and j > 1 for i, j in hits),
                    headers=sum(i == 1 for i, j in hits),
                )
            )
            print(rows[-1])
            if aligned and (
                actual != gold
                or len(cells) != 28
                or not all(
                    c.box and (c.row == 1 or c.headers == [gold[1, c.column]])
                    for c in cells
                )
            ):
                raise ValueError("grid regression")
    Path(".veridex/grids45.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
