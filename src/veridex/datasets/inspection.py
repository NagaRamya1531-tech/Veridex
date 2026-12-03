"""Inspect locators using the optional dataset tooling."""

from importlib import import_module
from pathlib import Path

from .contracts import Asset, PDFLocator, SheetLocator, SlideLocator, WordLocator


def inspect_anchors(asset: Asset, path: Path) -> list[str]:
    errors: list[str] = []
    if asset.format in {"pdf", "scan"}:
        pdf = import_module("pypdf")
        try:
            reader = pdf.PdfReader(path)
        except pdf.errors.PdfReadError as error:
            return [f"cannot read PDF: {error}"]
        pages = reader.pages
        if asset.format == "scan" and any(
            page.extract_text().strip() for page in pages
        ):
            errors.append("scan has a text layer")
        if asset.format == "scan" and any(not page.images for page in pages):
            errors.append("scan page has no image")
        for locator in asset.expected_locators:
            if isinstance(locator, PDFLocator) and locator.page > len(pages):
                errors.append(f"page {locator.page} is outside the PDF")
    elif asset.format == "xlsx":
        book = import_module("openpyxl").load_workbook(
            path, read_only=True, data_only=True
        )
        try:
            bounds = import_module("openpyxl.utils.cell").range_boundaries
            for locator in asset.expected_locators:
                if not isinstance(locator, SheetLocator):
                    continue
                if locator.sheet not in book.sheetnames:
                    errors.append(f"missing sheet {locator.sheet}")
                    continue
                sheet = book[locator.sheet]
                first_col, first_row, last_col, last_row = bounds(locator.cells)
                if not (
                    first_col <= last_col <= min(sheet.max_column, 16384)
                    and first_row <= last_row <= min(sheet.max_row, 1048576)
                ):
                    errors.append(
                        f"range {locator.cells} is outside sheet {locator.sheet}"
                    )
        finally:
            book.close()
    elif asset.format == "pptx":
        slides = import_module("pptx").Presentation(path).slides
        for locator in asset.expected_locators:
            if isinstance(locator, SlideLocator) and (
                locator.slide > len(slides)
                or (
                    locator.shape
                    and locator.shape > len(slides[locator.slide - 1].shapes)
                )
            ):
                errors.append(f"invalid slide or shape at slide {locator.slide}")
    elif asset.format == "docx":
        paragraphs = import_module("docx").Document(path).paragraphs
        for locator in asset.expected_locators:
            if not isinstance(locator, WordLocator):
                continue
            if locator.paragraph > len(paragraphs):
                errors.append(f"missing paragraph {locator.paragraph}")
                continue
            headings = [
                p.text
                for p in paragraphs[: locator.paragraph]
                if p.style.name.startswith("Heading")
            ]
            if not headings or headings[-1] != locator.heading:
                errors.append(f"heading mismatch at paragraph {locator.paragraph}")
    return errors
