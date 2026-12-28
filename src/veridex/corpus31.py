"""Versioned synthetic extraction benchmark; no network calls or serving changes."""

import hashlib
import importlib
import json
import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.message import EmailMessage
from pathlib import Path
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from veridex.extraction.contracts import (
    Email,
    Extraction,
    Format,
    Page,
    Sheet,
    Slide,
    Word,
)
from veridex.extraction.isolation import run_parser
from veridex.extraction.parsers import PARSERS

RELEASE = Path("datasets/releases/v0.2.0")
Split = Literal["development", "heldout"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-z]{3,12}$")
    split: Split
    project: str = Field(min_length=1, max_length=80)
    record: str = Field(pattern=r"^[A-Z]{3}-[0-9]{3}$")
    prior_notice: int = Field(gt=0, le=365)
    current_notice: int = Field(gt=0, le=365)
    budget: int = Field(gt=0)
    status: Literal["Approved", "Pending"]
    handover: str
    inspection: str


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-z]{3,12}$")
    split: Split
    prior_notice: str
    current_notice: str
    budget: int
    status: Literal["Approved", "Pending"]
    handover: str
    inspection: str
    record: str


@dataclass(frozen=True)
class Asset:
    id: str
    kind: str
    format: Format
    path: Path
    logical_version: str
    group: str
    split: Split


def load_release(root: Path = RELEASE) -> tuple[list[Record], dict[str, Label]]:
    sources = json.loads((root / "synthetic-records.json").read_text())
    annotations = json.loads((root / "extraction-labels.json").read_text())
    if (
        sources["revision"] != "m31-synthetic-v1"
        or annotations["source_revision"] != sources["revision"]
        or annotations["revision"] != "m31-labels-v1"
    ):
        raise ValueError("release revision mismatch")
    records = TypeAdapter(list[Record]).validate_python(sources["groups"])
    labels = TypeAdapter(list[Label]).validate_python(annotations["groups"])
    lookup = {item.id: item for item in labels}
    if (
        len(records) != 4
        or len(labels) != 4
        or len(lookup) != 4
        or {item.id for item in records} != set(lookup)
    ):
        raise ValueError("missing or duplicated group")
    if (
        len({r.record for r in records}) != 4
        or len({r.project.casefold() for r in records}) != 4
    ):
        raise ValueError("project or identifier leakage between groups")
    if Counter(r.split for r in records) != {"development": 2, "heldout": 2}:
        raise ValueError("unexpected split composition")
    for record in records:
        if (
            record.split != lookup[record.id].split
            or record.prior_notice == record.current_notice
        ):
            raise ValueError("group split or version mismatch")
        label = lookup[record.id]
        if (
            label.prior_notice != f"{record.prior_notice} calendar days"
            or label.current_notice != f"{record.current_notice} calendar days"
            or label.budget != record.budget
            or label.status != record.status
            or label.handover != record.handover
            or label.inspection != record.inspection
            or label.record != record.record
        ):
            raise ValueError("source and label mismatch")
        for value in (record.handover, record.inspection):
            datetime.strptime(value, "%B %d, %Y")
    return records, lookup


def _pdf(path: Path, text: str) -> None:
    canvas = importlib.import_module("reportlab.pdfgen.canvas").Canvas(
        str(path), pagesize=(612, 792), invariant=True
    )
    canvas.setFont("Helvetica", 18)
    canvas.drawString(48, 720, text)
    canvas.save()


def _scan(source: Path, path: Path) -> None:
    pdfium = importlib.import_module("pypdfium2")
    utils = importlib.import_module("reportlab.lib.utils")
    with pdfium.PdfDocument(source) as doc:
        page = doc[0]
        try:
            bitmap = page.render(scale=2)
            try:
                image = bitmap.to_pil().copy()
            finally:
                bitmap.close()
        finally:
            page.close()
    canvas = importlib.import_module("reportlab.pdfgen.canvas").Canvas(
        str(path), pagesize=(612, 792), invariant=True
    )
    canvas.drawImage(utils.ImageReader(image), 0, 0, 612, 792)
    canvas.save()


def _stable_zip(path: Path) -> None:
    # Normalize container timestamps and member order, not payloads.
    staged = path.with_suffix(".tmp")
    with (
        ZipFile(path) as source,
        ZipFile(staged, "w", compression=ZIP_DEFLATED) as dest,
    ):
        for name in sorted(source.namelist()):
            item = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            payload = source.read(name)
            if name == "docProps/core.xml":
                # openpyxl writes the current modification date during save.
                # Only generated metadata is normalized; document values are unchanged.
                payload = re.sub(
                    rb"(<dcterms:modified\b[^>]*>)[^<]*(</dcterms:modified>)",
                    rb"\g<1>2020-01-01T00:00:00Z\g<2>",
                    payload,
                )
            dest.writestr(item, payload)
    staged.replace(path)


def build_assets(record: Record, root: Path) -> list[Asset]:
    folder = root / record.id
    folder.mkdir()
    assets: list[Asset] = []

    def file(kind: str, fmt: Format, version: str) -> Path:
        path = folder / f"{kind}.{fmt}"
        assets.append(
            Asset(
                f"{record.id}/{kind}",
                kind,
                fmt,
                path,
                f"{record.id}/{version}",
                record.id,
                record.split,
            )
        )
        return path

    _pdf(
        file("prior-contract", "pdf", "contract-v1"),
        f"Termination notice: {record.prior_notice} calendar days.",
    )
    current = file("current-contract", "pdf", "contract-v2")
    _pdf(current, f"Termination notice: {record.current_notice} calendar days.")
    _scan(current, file("contract-scan", "pdf", "contract-v2"))
    workbook = importlib.import_module("openpyxl").Workbook()
    stamp = datetime(2020, 1, 1)
    workbook.properties.created = stamp
    workbook.properties.modified = stamp
    sheet = workbook.active
    sheet.title = "Approvals"
    sheet.append(["Record", "Amount USD", "Status", "Calculated"])
    sheet.append([record.record, record.budget, record.status, "=B2*2"])
    sheet["B2"].number_format = "#,##0.00"
    sheet.append(["INTERNAL-HIDDEN", 999999, "Draft", None])
    sheet.row_dimensions[3].hidden = True
    path = file("approval-sheet", "xlsx", "approval-v1")
    workbook.save(path)
    workbook.close()
    _stable_zip(path)
    deck = importlib.import_module("pptx").Presentation()
    deck.core_properties.created = stamp
    deck.core_properties.last_modified_by = "Veridex"
    deck.core_properties.author = "Veridex"
    deck.core_properties.modified = stamp
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = record.project
    shape = slide.shapes.add_textbox(100000, 1000000, 9000000, 1000000)
    shape.text = f"Inspection date: {record.inspection}"
    path = file("inspection-deck", "pptx", "inspection-v1")
    deck.save(path)
    _stable_zip(path)
    doc = importlib.import_module("docx").Document()
    doc.core_properties.created = stamp
    doc.core_properties.modified = stamp
    doc.add_heading(record.project, 1)
    doc.add_paragraph(f"Handover date: {record.handover}")
    path = file("handover-report", "docx", "handover-v1")
    doc.save(path)
    _stable_zip(path)
    mail = EmailMessage(policy=policy.SMTP)
    mail["Message-ID"] = f"<{record.id}-inspection@meridian.example.invalid>"
    mail["From"] = "Synthetic Coordinator <coordinator@meridian.example.invalid>"
    mail["To"] = "Synthetic Reviewer <reviewer@meridian.example.invalid>"
    mail["Date"] = "Tue, 02 Feb 2027 12:00:00 +0000"
    mail["Subject"] = f"{record.project} inspection"
    mail.set_content(f"Inspection date: {record.inspection}")
    mail.add_attachment(
        current.read_bytes(),
        maintype="application",
        subtype="pdf",
        filename="current-contract.pdf",
    )
    mail.set_boundary(f"veridex-m31-{record.id}")
    file("inspection-mail", "eml", "email-v1").write_bytes(mail.as_bytes())
    return assets


def _field_matches(text: str | None, expected: str) -> bool:
    return " ".join((text or "").split()) == " ".join(expected.split())


def _text(
    result: Extraction,
    expected: str,
    locator: type[Page] | type[Slide] | type[Word],
    index: int,
    method: str | None = None,
) -> bool:
    for element in result.elements:
        anchor = element.locator
        if not isinstance(anchor, locator):
            continue
        actual_index = (
            anchor.page
            if isinstance(anchor, Page)
            else anchor.slide
            if isinstance(anchor, Slide)
            else anchor.block
            if isinstance(anchor, Word)
            else 0
        )
        if (
            actual_index == index
            and (method is None or element.method == method)
            and _field_matches(element.text, expected)
        ):
            return True
    return False


def checks(asset: Asset, result: Extraction, label: Label) -> dict[str, bool]:
    outcome = {
        "complete": result.format == asset.format
        and result.expected > 0
        and result.expected == result.covered
        and result.completeness == "complete",
        "locator_kind": all(
            e.locator.kind == asset.format and (e.parent is None or 0 <= e.parent < i)
            for i, e in enumerate(result.elements)
        )
        and bool(result.elements),
    }
    kind = asset.kind
    if kind in {"prior-contract", "current-contract", "contract-scan"}:
        expected = (
            label.prior_notice if kind == "prior-contract" else label.current_notice
        )
        outcome["notice_page"] = _text(
            result,
            f"Termination notice: {expected}.",
            Page,
            1,
            "ocr" if kind == "contract-scan" else "native_layout",
        )
        other = label.current_notice if kind == "prior-contract" else label.prior_notice
        outcome["other_version_absent"] = not any(
            re.search(
                r"(?<!\w)" + re.escape(other) + r"(?!\w)",
                " ".join((e.text or "").split()),
            )
            for e in result.elements
        )
    elif kind == "approval-sheet":
        # The sheet extent includes the hidden row, but extracted cells must
        # cover precisely the visible fixture coordinates, without duplicates.
        entries = [c for e in result.elements for c in e.cells]
        cells = {c.address: c for c in entries}
        expected_coordinates = {
            f"{letter}{row}": (row, column)
            for row in (1, 2)
            for column, letter in enumerate("ABCD", 1)
        }
        outcome["locator_kind"] = (
            outcome["locator_kind"]
            and all(
                isinstance(e.locator, Sheet)
                and e.locator.sheet == "Approvals"
                and e.locator.range == "A1:D3"
                for e in result.elements
            )
            and all(
                address in cells and cells[address].value == value
                for address, value in zip(
                    ("A1", "B1", "C1", "D1"),
                    ("Record", "Amount USD", "Status", "Calculated"),
                    strict=True,
                )
            )
            and (
                len(entries) == len(expected_coordinates)
                and set(cells) == set(expected_coordinates)
                and all(
                    address in cells
                    and (cells[address].row, cells[address].column) == position
                    and cells[address].row_span == cells[address].column_span == 1
                    for address, position in expected_coordinates.items()
                )
            )
        )
        amount = cells.get("B2")
        formula = cells.get("D2")
        outcome.update(
            {
                "identifier": "A2" in cells and cells["A2"].value == label.record,
                "amount_and_format": amount is not None
                and amount.value == label.budget
                and amount.number_format == "#,##0.00",
                "status": "C2" in cells and cells["C2"].value == label.status,
                "formula_not_recalculated": formula is not None
                and formula.value is None
                and formula.data_type == "f"
                and formula.formula == "=B2*2"
                and formula.cached is None,
                "hidden_excluded": not any(
                    (address or "").endswith("3") for address in cells
                ),
            }
        )
    elif kind == "inspection-deck":
        outcome["inspection_slide"] = _text(
            result, f"Inspection date: {label.inspection}", Slide, 1
        )
    elif kind == "handover-report":
        outcome["handover_paragraph"] = _text(
            result, f"Handover date: {label.handover}", Word, 2
        )
    elif kind == "inspection-mail":
        identity = f"<{label.id}-inspection@meridian.example.invalid>"
        outcome["locator_kind"] = outcome["locator_kind"] and all(
            isinstance(e.locator, Email)
            and e.locator.message_id == identity
            and e.locator.thread_id == identity
            and (
                (
                    e.locator.part in {"headers", "1.1"}
                    and e.locator.filename is None
                    and e.locator.attachment_anchor is None
                )
                or (
                    e.locator.part == "1.2"
                    and e.locator.filename == "current-contract.pdf"
                    and isinstance(e.locator.attachment_anchor, Page)
                    and e.locator.attachment_anchor.page == 1
                )
            )
            for e in result.elements
        )
        outcome["message_header"] = any(
            isinstance(e.locator, Email)
            and e.locator.part == "headers"
            and e.locator.message_id == identity
            and e.locator.thread_id == identity
            for e in result.elements
        )
        outcome["message_body"] = any(
            isinstance(e.locator, Email)
            and e.locator.message_id == identity
            and e.locator.thread_id == identity
            and e.locator.filename is None
            and e.locator.part == "1.1"
            and _field_matches(e.text, f"Inspection date: {label.inspection}")
            for e in result.elements
        )
        # Layout and full-page text must agree on the attached version.
        attachment_text = [
            e.text
            for e in result.elements
            if isinstance(e.locator, Email) and e.locator.part == "1.2" and e.text
        ]
        outcome["attachment_page"] = all(
            _field_matches(text, f"Termination notice: {label.current_notice}.")
            for text in attachment_text
        ) and any(
            isinstance(e.locator, Email)
            and e.locator.message_id == identity
            and e.locator.thread_id == identity
            and e.locator.part == "1.2"
            and e.locator.filename == "current-contract.pdf"
            and isinstance(e.locator.attachment_anchor, Page)
            and e.locator.attachment_anchor.page == 1
            and _field_matches(e.text, f"Termination notice: {label.current_notice}.")
            for e in result.elements
        )
    else:
        raise ValueError("Unexpected asset kind")
    return outcome


def evaluate(root: Path, *, isolated: bool = True) -> dict[str, object]:
    records, labels = load_release()
    rows: list[dict[str, object]] = []
    totals: Counter[str] = Counter()
    successes: Counter[str] = Counter()
    for record in records:
        for asset in build_assets(record, root):
            if isolated:
                artifact = asset.path.with_suffix(f".{asset.format}.json")
                run_parser(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "veridex.extraction",
                        asset.format,
                        str(asset.path.resolve()),
                        str(artifact.resolve()),
                    ],
                    root.resolve(),
                    120,
                )
                result = Extraction.model_validate_json(artifact.read_bytes())
            else:
                result = PARSERS[asset.format](asset.path)
            scores = checks(asset, result, labels[record.id])
            totals[asset.split] += len(scores)
            successes[asset.split] += sum(scores.values())
            rows.append(
                {
                    "asset": asset.id,
                    "group": asset.group,
                    "split": asset.split,
                    "format": asset.format,
                    "kind": asset.kind,
                    "logical_version": asset.logical_version,
                    "sha256": hashlib.sha256(asset.path.read_bytes()).hexdigest(),
                    "checks": scores,
                    "parser_toolchain": result.toolchain,
                    "passed": all(scores.values()),
                }
            )
    return {
        "revision": "m31-extraction-v1",
        "isolated": isolated,
        "asset_count": len(rows),
        "passed_assets": sum(row["passed"] is True for row in rows),
        "checks_by_split": dict(totals),
        "passed_checks_by_split": dict(successes),
        "source_manifest_sha256": hashlib.sha256(
            (RELEASE / "synthetic-records.json").read_bytes()
        ).hexdigest(),
        "labels_sha256": hashlib.sha256(
            (RELEASE / "extraction-labels.json").read_bytes()
        ).hexdigest(),
        "rows": rows,
        "passed": len(rows) == 28
        and totals == {"development": 60, "heldout": 60}
        and successes == totals
        and all(row["passed"] is True for row in rows),
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--scratch-direct",
        action="store_true",
        help="Non-qualifying direct-parser smoke only",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        result = evaluate(Path(temp), isolated=not args.scratch_direct)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "rows"}, indent=2
        )
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
