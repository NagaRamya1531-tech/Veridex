"""Generate local Meridian fixtures from the reviewed business records."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pypdfium2 as pdfium
from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.table import Table, TableStyleInfo
from PIL import ImageEnhance
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

STAMP = datetime(2026, 10, 15, tzinfo=UTC)
HORIZON = "Meridian_Project_Horizon_Q3_2026_Financial_Report.pdf"


def canonical_office(path: Path) -> None:
    """Normalize archive order and entry timestamps."""
    with TemporaryDirectory() as directory:
        packaged = Path(directory) / path.name
        with ZipFile(path) as source, ZipFile(packaged, "w") as output:
            for name in sorted(source.namelist()):
                output.writestr(
                    ZipInfo(name, (2026, 10, 15, 0, 0, 0)),
                    source.read(name),
                    compress_type=ZIP_DEFLATED,
                )
        copyfile(packaged, path)


def pdf_pages(path, organization, pages):
    canvas = Canvas(str(path), invariant=True)
    canvas.setTitle(path.stem)
    canvas.setAuthor(organization)
    for title, lines in pages:
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(52, 776, title)
        text = canvas.beginText(52, 741)
        text.setFont("Helvetica", 11)
        text.setLeading(19)
        text.textLine(organization)
        for line in lines:
            text.textLine(line)
        canvas.drawText(text)
        canvas.showPage()
    canvas.save()


def scan_pdf(source: Path, output: Path, scale: float, contrast: float) -> None:
    canvas = Canvas(str(output), invariant=True)
    with pdfium.PdfDocument(source) as document:
        for page in document:
            try:
                width, height = page.get_size()
                bitmap = page.render(scale=scale)
                try:
                    image = ImageEnhance.Contrast(bitmap.to_pil()).enhance(contrast)
                    canvas.setPageSize((width, height))
                    canvas.drawImage(ImageReader(image), 0, 0, width, height)
                    canvas.showPage()
                finally:
                    bitmap.close()
            finally:
                page.close()
    canvas.save()


def workbook(path, data, revision):
    wb = Workbook()
    wb.properties.created = STAMP.replace(tzinfo=None)
    wb.properties.creator = data["organization"]
    budget = wb.active
    budget.title = "Budget"
    budget.append(
        ["Project", "Category", "Approved USD", "Actual USD", "Remaining USD"]
    )
    for category, approved, actual in data["cost_categories"]:
        planned = Decimal(approved)
        spent = Decimal(actual)
        if revision and category == "Ride systems":
            planned += Decimal(data["change"]["amount"])
        budget.append([data["project_id"], category, planned, spent, planned - spent])
    table = Table(displayName="BudgetCategories", ref="A1:E6")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    budget.add_table(table)
    budget.freeze_panes = "C2"
    for column in "ABCDE":
        budget.column_dimensions[column].width = 24
    for row in budget.iter_rows(min_row=2, min_col=3):
        for cell in row:
            cell.number_format = "#,##0.00"
            cell.font = Font(name="Arial")
    changes = wb.create_sheet("Change Log")
    changes.append(["Request", "Status", "Amount USD", "Approval date"])
    change = data["change"]
    changes.append(
        [
            change["id"],
            "Approved" if revision else "Pending",
            Decimal(change["amount"]),
            change["approved_on"] if revision else None,
        ]
    )
    changes.column_dimensions["B"].width = 18
    payments = wb.create_sheet("Posted Spend")
    payments.append(["Period", "Amount USD"])
    payments.append(["Through Q2", Decimal(data["prior_expenditure"])])
    for month, amount in data["monthly_expenditure"].items():
        payments.append([month, Decimal(amount)])
    wb.save(path)
    # openpyxl writes the current modified timestamp on save.
    with TemporaryDirectory() as directory:
        normalized = Path(directory) / path.name
        with ZipFile(path) as source, ZipFile(normalized, "w") as output:
            for name in source.namelist():
                content = source.read(name)
                if name == "docProps/core.xml":
                    import re

                    content = re.sub(
                        rb"(<dcterms:modified[^>]*>)[^<]+",
                        rb"\g<1>2026-10-15T00:00:00Z",
                        content,
                    )
                output.writestr(name, content)
        copyfile(normalized, path)
    canonical_office(path)


def deck(path, title, blocks):
    presentation = Presentation()
    presentation.core_properties.created = STAMP
    presentation.core_properties.modified = STAMP
    presentation.core_properties.title = title
    for heading, lines in blocks:
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = heading
        panel = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1), Inches(2), Inches(8), Inches(3.8)
        )
        panel.text = "\n".join(lines)
        for paragraph in panel.text_frame.paragraphs:
            paragraph.font.name = "Arial"
            paragraph.font.size = Pt(20)
    presentation.save(path)
    canonical_office(path)


def generate(records: Path, supplied: Path, output: Path) -> None:
    data = json.loads(records.read_text())
    output.mkdir(parents=True, exist_ok=True)
    copyfile(supplied, output / HORIZON)
    contract = data["contract"]
    project = data["project_id"]
    organization = data["organization"]
    base = [
        f"Contract {contract['id']} | Project {project} | Approved",
        f"1. Supplier: {contract['vendor']}",
        f"2. Contract ceiling: USD {Decimal(contract['amount']):,.2f}",
        f"3. Notice: {contract['notice_days']} calendar days before termination.",
    ]
    pdf_pages(
        output / "supplier-agreement.pdf",
        organization,
        [
            ("Ride systems supplier agreement", base),
            (
                "Warranty and closeout",
                [
                    f"4. Warranty: {contract['warranty_months']} months from acceptance.",
                    "5. Closeout: supplier submits safety documentation before acceptance.",
                ],
            ),
        ],
    )
    pdf_pages(
        output / "supplier-amendment-draft.pdf",
        organization,
        [
            (
                "Draft warranty amendment",
                [
                    f"Contract {contract['id']} | Project {project} | Draft",
                    f"Proposed warranty: {contract['draft_warranty_months']} months from acceptance.",
                    "The approved agreement remains effective pending signature.",
                ],
            ),
        ],
    )
    workbook(output / "horizon-budget-q3.xlsx", data, False)
    workbook(output / "horizon-budget-revised.xlsx", data, True)
    milestone = data["milestone"]
    risk = data["risk"]
    change = data["change"]
    deck(
        output / "horizon-q3-review.pptx",
        "Horizon Q3 project review",
        [
            (
                "Quarter-end progress",
                [f"Project {project}", f"Reporting period {data['period']}"],
            ),
            (
                "Milestones and risks",
                [
                    f"{milestone['id']} | {milestone['name']}",
                    f"Due {milestone['due_on']} | Owner {milestone['owner']}",
                    f"{risk['id']} | {risk['severity']} | {risk['description']}",
                ],
            ),
        ],
    )
    deck(
        output / "horizon-change-review.pptx",
        "Horizon change review",
        [
            (
                "Change control decision",
                [
                    f"{change['id']} | Project {project}",
                    f"Approved {change['approved_on']}",
                    change["scope"],
                ],
            ),
            (
                "Delivery coordination",
                [
                    f"Update budget workbook for {change['id']}.",
                    f"Retain milestone {milestone['id']} for safety review.",
                ],
            ),
        ],
    )
    policy = Document()
    policy.core_properties.created = STAMP
    policy.core_properties.modified = STAMP
    policy.core_properties.author = organization
    policy.add_heading("Capital change control", 0)
    policy.add_paragraph(f"{organization} | {data['policy']['id']} | Approved")
    policy.add_heading("Approval threshold", level=1)
    amount = Decimal(data["policy"]["threshold"])
    approver = data["policy"]["approver"]
    policy.add_paragraph(f"Changes above USD {amount:,.2f} require the {approver}.")
    policy.add_heading("Evidence retention", level=1)
    policy.add_paragraph(
        "Retain the signed decision and the budget version it updates."
    )
    policy.save(output / "capital-change-policy.docx")
    canonical_office(output / "capital-change-policy.docx")
    scan_pdf(output / HORIZON, output / "horizon-q3-scan.pdf", 1.5, 0.85)
    scan_pdf(
        output / "supplier-agreement.pdf", output / "supplier-agreement-scan.pdf", 2, 1
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--supplied", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    generate(args.records, args.supplied, args.out)
