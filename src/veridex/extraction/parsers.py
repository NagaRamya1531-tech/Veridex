import csv
import importlib
import io
import re
import subprocess
from collections.abc import Callable
from datetime import date, datetime, time
from importlib.metadata import version
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

from veridex.ingestion.email import MAX_MESSAGE_BYTES, parse_email

from .contracts import (
    Cell,
    Element,
    Email,
    Extraction,
    Format,
    Page,
    Scalar,
    Sheet,
    Slide,
    Word,
)
from .grid import Token, detect

MAX_PAGES = 200
MAX_OCR_PAGES = 24
MAX_PIXELS = 12_000_000
MAX_CELLS = 100_000
MAX_INPUT = 25 * 1024**2
MAX_OUTPUT = 16 * 1024**2
PROFILE = "m4-baseline-v1"
Tool = Callable[[Path], Extraction]


def _scalar(value: Any) -> Scalar:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return str(value)


def _toolchain(*names: str) -> dict[str, str]:
    return {name: version(name) for name in names}


def _ocr(
    path: Path, index: int
) -> tuple[str, list[tuple[str, tuple[float, float, float, float], float]], float]:
    pdfium = importlib.import_module("pypdfium2")
    with pdfium.PdfDocument(path) as document:
        page = document[index]
        try:
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                raise ValueError("invalid raster bounds")
            scale = min(300 / 72, ((MAX_PIXELS * 0.99) / (width * height)) ** 0.5)
            bitmap = page.render(scale=scale)
            try:
                image = page_png(bitmap)
            finally:
                bitmap.close()
        finally:
            page.close()
    output = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "3", "tsv"],
        input=image,
        capture_output=True,
        check=True,
        timeout=30,
    )
    rows = csv.DictReader(io.StringIO(output.stdout.decode()), delimiter="\t")
    lines: dict[tuple[str, str, str], list[str]] = {}
    words = []
    for row in rows:
        text = row["text"].strip()
        confidence = float(row["conf"])
        if not text or confidence < 0:
            continue
        x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
        words.append(
            (text, (x / scale, y / scale, (x + w) / scale, (y + h) / scale), confidence)
        )
        key = (row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(key, []).append(text)
    return "\n".join(" ".join(line) for line in lines.values()), words, scale * 72


def page_png(bitmap: Any) -> bytes:
    image = bitmap.to_pil().convert("L")
    if image.width * image.height > MAX_PIXELS:
        raise ValueError("raster exceeds pixel budget")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def pdf(path: Path, *, aligned: bool = False) -> Extraction:
    reader = PdfReader(path, strict=False)
    if reader.is_encrypted or len(reader.pages) > MAX_PAGES:
        raise ValueError("unsupported PDF size or encryption")
    result = Extraction(
        format="pdf",
        toolchain=_toolchain("pypdf", "pdfplumber"),
        expected=len(reader.pages),
        covered=0,
        metadata={
            str(k): _scalar(v)
            for k, v in (reader.metadata or {}).items()
            if isinstance(v, (str, int, float, bool))
        },
    )
    if aligned:
        result.toolchain["grid"] = "m45-aligned-v1"
    # Open each layout page lazily and release its caches immediately.
    ocr_pages = 0
    retries = 0
    with importlib.import_module("pdfplumber").open(path) as layout:
        for index, page in enumerate(reader.pages):
            locator = Page(page=index + 1, rotation=page.rotation)
            parent = len(result.elements)
            result.elements.append(
                Element(kind="page", locator=locator, method="native")
            )
            try:
                native = page.extract_text(extraction_mode="layout")
            except (ValueError, KeyError):
                native = ""
            controls = sum(ord(char) < 32 and char not in "\n\t\r" for char in native)
            corrupt = bool(
                native and (controls or native.count("�") > len(native) / 20)
            )
            if not native.strip() or corrupt:
                if ocr_pages >= MAX_OCR_PAGES:
                    result.warnings.append(f"page_{index + 1}_ocr_page_limit")
                    continue
                ocr_pages += 1
                history = result.elements[parent].metadata
                try:
                    text, words, dpi = _ocr(path, index)
                except (OSError, subprocess.SubprocessError, ValueError):
                    if retries >= 2 or ocr_pages >= MAX_OCR_PAGES:
                        result.warnings.append(f"page_{index + 1}_ocr_unavailable")
                        continue
                    history["retry_reason"] = "ocr_unavailable"
                    history["retry_outcome"] = "failed"
                    retries += 1
                    ocr_pages += 1
                    try:
                        text, words, dpi = _ocr(path, index)
                    except (OSError, subprocess.SubprocessError, ValueError):
                        result.warnings.append(f"page_{index + 1}_ocr_unavailable")
                        continue
                    if text:
                        history["retry_outcome"] = "recovered"
                result.toolchain.update(_toolchain("pypdfium2", "pillow"))
                if "tesseract" not in result.toolchain:
                    version_line = (
                        subprocess.run(
                            ["tesseract", "--version"],
                            capture_output=True,
                            check=True,
                            timeout=5,
                        )
                        .stdout.decode()
                        .splitlines()[0]
                    )
                    result.toolchain["tesseract"] = version_line
                if not text:
                    result.warnings.append(f"page_{index + 1}_no_recognized_text")
                    continue
                result.elements.append(
                    Element(
                        kind="text",
                        locator=locator,
                        method="ocr",
                        text=text,
                        parent=parent,
                    )
                )
                if aligned:
                    result.elements.extend(
                        detect(
                            [Token(*w) for w in words],
                            locator.model_copy(update={"dpi": dpi}),
                            parent,
                            ocr=True,
                        )
                    )
                for word, box, confidence in words:
                    result.elements.append(
                        Element(
                            kind="text",
                            method="ocr_word",
                            text=word,
                            locator=Page(
                                page=index + 1, box=box, rotation=page.rotation, dpi=dpi
                            ),
                            confidence=confidence,
                            parent=parent,
                        )
                    )
            else:
                result.elements.append(
                    Element(
                        kind="text",
                        locator=locator,
                        method="native_layout",
                        text=native,
                        parent=parent,
                    )
                )
                layout_page = layout.pages[index]
                checkpoint = len(result.elements)
                history = result.elements[parent].metadata
                for attempt in range(2):
                    try:
                        # Preserve the text layer separately from inferred line order and headings.
                        current_parent = parent
                        for line in layout_page.extract_text_lines(return_chars=True):
                            value = str(line["text"])
                            box = (line["x0"], line["top"], line["x1"], line["bottom"])
                            if not all(
                                isinstance(coordinate, (int, float))
                                for coordinate in box
                            ):
                                continue
                            is_heading = (
                                bool(re.match(r"^\d+(?:\.\d+)*[.)]\s", value))
                                and len(value) < 120
                            )
                            result.elements.append(
                                Element(
                                    kind="heading" if is_heading else "text",
                                    locator=Page(
                                        page=index + 1, box=box, rotation=page.rotation
                                    ),
                                    method="geometry_inferred",
                                    text=value,
                                    parent=parent if is_heading else current_parent,
                                )
                            )
                            if is_heading:
                                current_parent = len(result.elements) - 1
                        tables = layout_page.find_tables()
                        if aligned and not tables:
                            tokens = [
                                Token(
                                    w["text"], (w["x0"], w["top"], w["x1"], w["bottom"])
                                )
                                for w in layout_page.extract_words()
                            ]
                            result.elements.extend(
                                detect(tokens, locator, parent, ocr=False)
                            )
                        for table in tables:
                            values = table.extract()
                            if (
                                aligned
                                and len(values) >= 3
                                and all(len(row) == 1 for row in values)
                            ):
                                band = [
                                    Token(
                                        w["text"],
                                        (w["x0"], w["top"], w["x1"], w["bottom"]),
                                    )
                                    for w in layout_page.crop(
                                        table.bbox
                                    ).extract_words()
                                ]
                                inferred = detect(band, locator, parent, ocr=False)
                                if (
                                    len(inferred) == 1
                                    and inferred[0].cells[-1].row == len(values)
                                    and " ".join(
                                        str(c.value) for c in inferred[0].cells
                                    ).split()
                                    == " ".join(str(row[0]) for row in values).split()
                                ):
                                    result.elements.extend(inferred)
                                    continue
                            cells = [
                                Cell(
                                    row=i,
                                    column=j,
                                    value=value,
                                    box=tuple(row.cells[j - 1])
                                    if row.cells[j - 1] is not None
                                    else None,
                                )
                                for i, (row, values_row) in enumerate(
                                    zip(table.rows, values, strict=True), 1
                                )
                                for j, value in enumerate(values_row, 1)
                            ]
                            result.elements.append(
                                Element(
                                    kind="table",
                                    method="ruled_geometry",
                                    locator=Page(
                                        page=index + 1,
                                        box=tuple(table.bbox),
                                        rotation=page.rotation,
                                    ),
                                    cells=cells,
                                    parent=parent,
                                    warnings=["header_roles_unverified"],
                                )
                            )
                        if attempt:
                            history["retry_outcome"] = "recovered"
                        break
                    except (ValueError, KeyError, IndexError, TypeError):
                        del result.elements[checkpoint:]
                        if attempt or retries >= 2:
                            result.warnings.append(
                                f"page_{index + 1}_table_geometry_failed"
                            )
                            break
                        retries += 1
                        history["retry_reason"] = "table_geometry_failed"
                        history["retry_outcome"] = "failed"
                    finally:
                        layout_page.close()
            result.covered += 1
    if result.warnings or result.covered != result.expected:
        result.completeness = "partial"
    return result


def workbook_parts(archive: ZipFile) -> dict[str, str]:
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    links = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {
        link.attrib["Id"]: link.attrib["Target"]
        for link in links
        if link.attrib.get("Type", "").endswith("/worksheet")
        and link.attrib.get("TargetMode") != "External"
    }
    result = {}
    for sheet in workbook.findall(".//{*}sheet"):
        rel = sheet.get(
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        )
        target = targets.get(rel or "")
        if target:
            part = PurePosixPath(
                target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            )
            if ".." not in part.parts and str(part).startswith("xl/"):
                result[sheet.attrib["name"]] = str(part)
    return result


def raw_numeric_cells(archive: ZipFile, part: str) -> dict[str, str]:
    values = {}
    with archive.open(part) as stream:
        for _, element in ElementTree.iterparse(stream, events=("end",)):
            if element.tag.endswith("}c"):
                if element.get("t", "n") == "n":
                    value = element.find("{*}v")
                    if value is not None and value.text and element.get("r"):
                        values[element.attrib["r"]] = value.text
                element.clear()
    return values


def excel(path: Path) -> Extraction:
    openpyxl = importlib.import_module("openpyxl")
    workbook = openpyxl.load_workbook(
        path, read_only=False, data_only=False, keep_links=False
    )
    cached = openpyxl.load_workbook(
        path, read_only=True, data_only=True, keep_links=False
    )
    result = Extraction(
        format="xlsx",
        toolchain=_toolchain("openpyxl"),
        expected=len(workbook.worksheets),
        covered=0,
    )
    archive = ZipFile(path)
    count = 0
    try:
        parts = workbook_parts(archive)
        for sheet in workbook.worksheets:
            parent = len(result.elements)
            whole = Sheet(sheet=sheet.title, range=sheet.calculate_dimension())
            result.elements.append(
                Element(
                    kind="sheet",
                    locator=whole,
                    method="ooxml",
                    metadata={
                        "visibility": sheet.sheet_state,
                        "merged_ranges": ",".join(
                            str(x) for x in sheet.merged_cells.ranges
                        ),
                    },
                )
            )
            if sheet.sheet_state != "visible":
                result.warnings.append("hidden_sheet_skipped")
                continue
            count += sheet.max_row * sheet.max_column
            if count > MAX_CELLS:
                raise ValueError("cell budget exceeded")
            raw = (
                raw_numeric_cells(archive, parts[sheet.title])
                if sheet.title in parts
                else {}
            )
            tables = list(sheet.tables.values())
            cached_rows = (
                cached[sheet.title].iter_rows(
                    max_row=sheet.max_row, max_col=sheet.max_column
                )
                if any(
                    cell.data_type == "f" for row in sheet.iter_rows() for cell in row
                )
                else None
            )
            cells = []
            for row in sheet.iter_rows():
                cached_row = next(cached_rows) if cached_rows is not None else None
                for position, cell in enumerate(row):
                    if cell.value is None or sheet.row_dimensions[cell.row].hidden:
                        continue
                    value = _scalar(cell.value)
                    formula = str(value) if cell.data_type == "f" else None
                    anchor = next(
                        (
                            m
                            for m in sheet.merged_cells.ranges
                            if m.start_cell.coordinate == cell.coordinate
                        ),
                        None,
                    )
                    headers = []
                    unit = None
                    for table in tables:
                        left, top, right, bottom = openpyxl.utils.range_boundaries(
                            table.ref
                        )
                        if (
                            left <= cell.column <= right
                            and top < cell.row <= bottom
                            and table.headerRowCount
                        ):
                            header = sheet.cell(top, cell.column)
                            headers.append(header.coordinate)
                            matched = re.search(r"\b(USD|EUR|GBP)\b", str(header.value))
                            if matched:
                                unit = matched[1]
                    cells.append(
                        Cell(
                            row=cell.row,
                            column=cell.column,
                            address=cell.coordinate,
                            value=None if formula else value,
                            raw=raw.get(cell.coordinate, str(value))
                            if not formula
                            else formula,
                            data_type=cell.data_type,
                            formula=formula,
                            cached=_scalar(cached_row[position].value)
                            if formula and cached_row
                            else None,
                            number_format=cell.number_format,
                            unit=unit,
                            headers=headers,
                            row_span=anchor.max_row - anchor.min_row + 1
                            if anchor
                            else 1,
                            column_span=anchor.max_col - anchor.min_col + 1
                            if anchor
                            else 1,
                        )
                    )
            result.elements.append(
                Element(
                    kind="table",
                    locator=whole,
                    method="ooxml_cells",
                    cells=cells,
                    parent=parent,
                    metadata={
                        "hidden_rows": ",".join(
                            str(i)
                            for i, dim in sheet.row_dimensions.items()
                            if dim.hidden
                        )
                    },
                )
            )
            for table in tables:
                result.elements.append(
                    Element(
                        kind="table",
                        locator=Sheet(sheet=sheet.title, range=table.ref),
                        method="ooxml_named_table",
                        parent=parent,
                        metadata={"name": table.name},
                    )
                )
            result.covered += 1
    finally:
        archive.close()
        workbook.close()
        cached.close()
    if result.warnings:
        result.completeness = "partial"
    return result


def powerpoint(path: Path) -> Extraction:
    deck = importlib.import_module("pptx").Presentation(path)
    result = Extraction(
        format="pptx",
        toolchain=_toolchain("python-pptx"),
        expected=len(deck.slides),
        covered=0,
    )

    def shapes(items: Any, index: int, parent: int, group: int | None = None) -> None:
        for shape in items:
            locator = Slide(slide=index, shape=shape.shape_id)
            metadata = {
                "name": shape.name,
                "left_emu": int(shape.left),
                "top_emu": int(shape.top),
                "group": group,
            }
            if hasattr(shape, "shapes"):
                shapes(shape.shapes, index, parent, shape.shape_id)
            elif shape.has_table:
                cells = [
                    Cell(
                        row=i,
                        column=j,
                        value=cell.text,
                        row_span=cell.span_height,
                        column_span=cell.span_width,
                    )
                    for i, row in enumerate(shape.table.rows, 1)
                    for j, cell in enumerate(row.cells, 1)
                    if not cell.is_spanned
                ]
                result.elements.append(
                    Element(
                        kind="table",
                        locator=locator,
                        method="ooxml",
                        parent=parent,
                        cells=cells,
                        metadata=metadata,
                    )
                )
            elif shape.has_text_frame and shape.text:
                result.elements.append(
                    Element(
                        kind="text",
                        locator=locator,
                        method="ooxml",
                        parent=parent,
                        text=shape.text,
                        metadata=metadata,
                    )
                )
            else:
                result.warnings.append(f"slide_{index}_unsupported_shape")

    for index, slide in enumerate(deck.slides, 1):
        parent = len(result.elements)
        title = slide.shapes.title
        result.elements.append(
            Element(
                kind="slide",
                locator=Slide(slide=index),
                method="ooxml",
                text=title.text if title is not None else None,
            )
        )
        shapes(slide.shapes, index, parent)
        result.covered += 1
    if result.warnings:
        result.completeness = "partial"
    return result


def word(path: Path) -> Extraction:
    doc = importlib.import_module("docx").Document(path)
    blocks = list(doc.iter_inner_content())
    result = Extraction(
        format="docx",
        toolchain=_toolchain("python-docx"),
        expected=len(blocks),
        covered=0,
    )
    headings: list[tuple[int, str, int]] = []
    for index, block in enumerate(blocks, 1):
        heading = (
            re.fullmatch(r"Heading (\d+)", block.style.name or "")
            if hasattr(block, "text")
            else None
        )
        if heading:
            level = int(heading[1])
            while headings and headings[-1][0] >= level:
                headings.pop()
        parent = headings[-1][2] if headings else None
        locator = Word(block=index, heading=tuple(item[1] for item in headings))
        if hasattr(block, "text"):
            result.elements.append(
                Element(
                    kind="heading" if heading else "paragraph",
                    locator=locator,
                    method="ooxml",
                    text=block.text,
                    parent=parent,
                    metadata={"style": block.style.name},
                )
            )
            if heading:
                headings.append((int(heading[1]), block.text, len(result.elements) - 1))
            if block._p.xpath(".//w:drawing | .//w:object"):
                result.warnings.append(f"block_{index}_unsupported_object")
        else:
            positions: dict[Any, Cell] = {}
            for i, row in enumerate(block.rows, 1):
                for j, cell in enumerate(row.cells, row.grid_cols_before + 1):
                    if cell._tc not in positions:
                        positions[cell._tc] = Cell(row=i, column=j, value=cell.text)
                    entry = positions[cell._tc]
                    entry.row_span = max(entry.row_span, i - entry.row + 1)
                    entry.column_span = max(entry.column_span, j - entry.column + 1)
            cells = list(positions.values())
            result.elements.append(
                Element(
                    kind="table",
                    locator=locator,
                    method="ooxml",
                    cells=cells,
                    parent=parent,
                )
            )
        result.covered += 1
    if result.warnings:
        result.completeness = "partial"
    return result


def email_message(path: Path) -> Extraction:
    with path.open("rb") as stream:
        mail = parse_email(stream.read(MAX_MESSAGE_BYTES + 1))
    metadata: dict[str, Scalar] = {
        "message_id": mail.message_id,
        "thread_id": mail.thread_id,
        "references": " ".join(mail.references),
        "in_reply_to": mail.in_reply_to,
        "subject": mail.subject,
        "sender": mail.sender,
        "recipients": mail.recipients,
        "date": mail.date,
    }
    result = Extraction(
        format="eml",
        toolchain={"veridex-email": "m18-v1"},
        metadata=metadata,
        expected=1 + len(mail.parts),
        covered=1,
        elements=[
            Element(
                kind="heading",
                locator=Email(
                    message_id=mail.message_id, thread_id=mail.thread_id, part="headers"
                ),
                method="rfc5322",
                text=f"Subject: {mail.subject}\nFrom: {mail.sender}\nTo: {mail.recipients}\nDate: {mail.date}",
            )
        ],
    )
    for part in mail.parts:
        if part.filename is None:
            if part.text:
                result.elements.append(
                    Element(
                        kind="paragraph",
                        locator=Email(
                            message_id=mail.message_id,
                            thread_id=mail.thread_id,
                            part=part.path,
                        ),
                        method="mime-text"
                        if part.content_type == "text/plain"
                        else "mime-html-text",
                        text=part.text,
                        parent=0,
                    )
                )
            result.covered += 1
            continue
        suffix = PurePosixPath(part.filename).suffix.lower()
        parser = {".pdf": pdf, ".xlsx": excel, ".pptx": powerpoint, ".docx": word}[
            suffix
        ]
        with TemporaryDirectory(
            prefix="mail-attachment-", dir=path.parent
        ) as directory:
            attachment = Path(directory) / ("input" + suffix)
            attachment.write_bytes(part.body)
            content = parser(attachment)
        if (
            content.completeness != "complete"
            or not content.elements
            or content.covered != content.expected
            or any(
                e.locator.kind != content.format
                or (e.parent is not None and not 0 <= e.parent < i)
                or (isinstance(e.locator, Page) and e.locator.page > content.expected)
                for i, e in enumerate(content.elements)
            )
        ):
            result.completeness = "partial"
            result.warnings.append("email_attachment_partial")
            continue
        result.toolchain.update(content.toolchain)
        offset = len(result.elements)
        for element in content.elements:
            anchor = element.locator
            if isinstance(anchor, Email):
                raise ValueError("nested message attachments unsupported")
            result.elements.append(
                element.model_copy(
                    update={
                        "locator": Email(
                            message_id=mail.message_id,
                            thread_id=mail.thread_id,
                            part=part.path,
                            filename=part.filename,
                            attachment_anchor=anchor,
                        ),
                        "parent": 0
                        if element.parent is None
                        else offset + element.parent,
                    }
                )
            )
        result.covered += 1
    return result


PARSERS: dict[Format, Tool] = {
    "pdf": pdf,
    "eml": email_message,
    "xlsx": excel,
    "pptx": powerpoint,
    "docx": word,
}
