"""Evaluate M4 on local manifest assets without contacting external services."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

from veridex.datasets.contracts import Manifest
from veridex.datasets.validation import artifact_path
from veridex.extraction.contracts import Extraction, Page, Sheet
from veridex.extraction.isolation import run_parser
from veridex.extraction.worker import valid_elements


def distance(expected: Sequence[str], actual: Sequence[str]) -> int:
    previous = list(range(len(actual) + 1))
    for i, left in enumerate(expected, 1):
        row = [i]
        for j, right in enumerate(actual, 1):
            row.append(
                min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right))
            )
        previous = row
    return previous[-1]


def score(result, reference):
    metrics = {}
    if "text" in reference:
        expected = " ".join(reference["text"].split())
        actual = " ".join(
            " ".join(
                e.text or ""
                for e in result.elements
                if isinstance(e.locator, Page)
                and e.locator.page == reference["page"]
                and e.method == reference["method"]
            ).split()
        )
        positions = [actual.find(snippet) for snippet in reference["ordered"]]
        metrics.update(
            cer=[distance(expected, actual), len(expected)],
            wer=[distance(expected.split(), actual.split()), len(expected.split())],
            order=[
                sum(0 <= a < b for a, b in zip(positions, positions[1:], strict=False)),
                len(positions) - 1,
            ],
        )
    if "table" in reference:
        tables = [
            e
            for e in result.elements
            if e.kind == "table"
            and isinstance(e.locator, Page)
            and e.locator.page == reference["page"]
        ]
        samples = (
            tables[reference["table"] - 1].cells
            if len(tables) >= reference["table"]
            else []
        )
        actual_cells = {(c.row, c.column): c.value for c in samples}
        rows = reference["cells"]
        comparisons = [
            (i, j, actual_cells.get((i, j)) == value)
            for i, row in enumerate(rows, 1)
            for j, value in enumerate(row, 1)
        ]
        numerics = [equal for i, j, equal in comparisons if i > 1 and j > 1]
        metrics.update(
            table_cells=[sum(equal for _, _, equal in comparisons), len(comparisons)],
            numeric_pdf_cells=[sum(numerics), len(numerics)],
            table_headers=[
                sum(equal for i, _, equal in comparisons if i == 1),
                len(rows[0]),
            ],
            table_rows=[
                sum(
                    all(equal for k, _, equal in comparisons if k == i)
                    for i in range(2, len(rows) + 1)
                ),
                len(rows) - 1,
            ],
        )
    if "references" in reference:
        cells = {
            c.address: c
            for e in result.elements
            if isinstance(e.locator, Sheet) and e.locator.sheet == reference["sheet"]
            for c in e.cells
        }
        numeric = headers = 0
        for entry in reference["references"]:
            cell = cells.get(entry["address"])
            if cell is not None:
                numeric += (
                    isinstance(cell.value, (int, float))
                    and Decimal(str(cell.value)) == Decimal(entry["number"])
                    and cell.number_format == entry["format"]
                )
                headers += entry["header"] in cell.headers
        metrics.update(
            numeric_xlsx=[numeric, len(reference["references"])],
            xlsx_header_links=[headers, len(reference["references"])],
        )
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument(
        "--manifest", type=Path, default=Path("datasets/releases/v0.1.0/manifest.json")
    )
    parser.add_argument(
        "--references", type=Path, default=Path("datasets/extraction/reference-v1.json")
    )
    args = parser.parse_args()
    assets = Manifest.model_validate_json(args.manifest.read_bytes()).assets
    annotations = json.loads(args.references.read_text())
    references = defaultdict(list)
    for item in annotations["references"]:
        references[item["asset"]].append(item)
    counts = defaultdict(Counter)
    for item in assets:
        fmt = "pdf" if item.format == "scan" else item.format
        if item.rights.local_use != "approved":
            counts[item.format]["skipped"] += 1
            continue
        path = artifact_path(args.root, item.path)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item.sha256:
                raise ValueError("manifest SHA-256 mismatch")
        with tempfile.TemporaryDirectory() as tmp:
            start = time.monotonic()
            out = Path(tmp) / "artifact.json"
            invocation = [
                "/usr/bin/time",
                "-l" if sys.platform == "darwin" else "-v",
                sys.executable,
                "-I",
                "-m",
                "veridex.extraction",
                fmt,
                str(path),
                str(out),
            ]
            try:
                diagnostics = run_parser(
                    invocation, Path(tmp), 120, measure=True
                ).decode()
            except subprocess.TimeoutExpired:
                counts[item.format]["timeout"] += 1
                print(
                    json.dumps({"asset": item.asset_id, "status": "timeout"}),
                    flush=True,
                )
                continue
            except subprocess.CalledProcessError:
                counts[item.format]["failed"] += 1
                print(
                    json.dumps({"asset": item.asset_id, "status": "failed"}), flush=True
                )
                continue
            result = Extraction.model_validate_json(out.read_bytes())
            elapsed = time.monotonic() - start
            rss = re.search(r"(\d+)\s+maximum resident set size", diagnostics)
            if sys.platform != "darwin":
                rss = re.search(
                    r"Maximum resident set size \(kbytes\):\s*(\d+)", diagnostics
                )
            counts[item.format][result.completeness] += 1
            print(
                json.dumps(
                    {
                        "asset": item.asset_id,
                        "format": item.format,
                        "status": result.completeness,
                        "covered": result.covered,
                        "expected": result.expected,
                        "elements": len(result.elements),
                        "locator_check": valid_elements(result),
                        "warnings": result.warnings,
                        "seconds": round(elapsed, 3),
                        "artifact_bytes": out.stat().st_size,
                        "peak_rss_bytes": int(rss[1])
                        * (1 if sys.platform == "darwin" else 1024)
                        if rss
                        else None,
                        "scores": {
                            r["split"]: score(result, r)
                            for r in references[item.asset_id]
                        },
                    }
                )
            )
    print(
        json.dumps(
            {"counts": counts, "configuration": annotations["configuration_revision"]}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
