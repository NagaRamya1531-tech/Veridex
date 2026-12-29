"""Build CI-only Meridian fixtures from the tracked synthetic ledger."""

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluate_benchmark import MANIFEST, QUESTIONS, Row
from evaluate_retrieval import frozen, units
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]

from veridex.context import Passage
from veridex.extraction.parsers import _ocr


def fixtures() -> tuple[dict[str, Row], dict[str, list[Passage]], list[Row]]:
    ledger = Path("datasets/sources/meridian/v1/business_records.json")
    data = json.loads(ledger.read_text())
    budget = sum(Decimal(row[1]) for row in data["cost_categories"])
    actual = sum(Decimal(row[2]) for row in data["cost_categories"])
    prior = Decimal(data["prior_expenditure"])
    months = data["monthly_expenditure"]
    quarter = sum(Decimal(v) for v in months.values())
    assets = {
        a["asset_id"]: a
        for a in frozen("manifest.json", MANIFEST)["assets"]
        if a["corpus_id"] != "public"
    }
    docs = {}
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "compact.pdf"
        out = Path(tmp) / "meridian"
        canvas = Canvas(str(source), invariant=True)
        for lines in (
            [
                "Reporting period: July 1 - September 30, 2026 | Currency: USD",
                "FIN-PRJ001-2026Q3 1.0 Approved October 15, 2026",
                "2. Financial position",
                "Metric Amount / value",
                f"Approved baseline budget ${budget:,.0f}",
                f"Cumulative expenditure through Q2 ${prior:,.0f}",
                f"Q3 expenditure ${quarter:,.0f}",
                f"Cumulative expenditure through Q3 ${actual:,.0f}",
                f"Remaining approved baseline budget ${budget - actual:,.0f}",
                f"Budget utilization {actual * 100 / budget:.2f}%",
            ],
            [
                f"{month} 2026 ${Decimal(amount):,.0f}"
                for month, amount in months.items()
            ],
        ):
            canvas.setFont("Helvetica", 14)
            for index, line in enumerate(lines):
                canvas.drawString(40, 760 - 25 * index, line)
            canvas.showPage()
        canvas.save()
        subprocess.run(
            [
                sys.executable,
                "scripts/generate_meridian.py",
                "--records",
                str(ledger),
                "--supplied",
                str(source),
                "--out",
                str(out),
            ],
            check=True,
        )
        for key, asset in assets.items():
            path = Path(tmp) / asset["path"]
            pages = units(path)
            if key.endswith("-scan"):
                pages = {i: _ocr(path, int(i) - 1)[0] for i in pages}
            docs[key] = [
                Passage(f"{key}:{i}", key, t) for i, t in pages.items() if t.strip()
            ]
    return assets, docs, frozen("questions.json", QUESTIONS)["questions"]
