import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid5

from veridex.extraction.contracts import Cell, Email, Extraction, Sheet
from veridex.extraction.worker import valid_elements

from .contracts import (
    CanonicalCell,
    CanonicalDocument,
    CanonicalElement,
    CanonicalTable,
    CanonicalVersion,
    NormalizationWarning,
    SourceLocator,
)


def serialize(document: CanonicalDocument) -> bytes:
    return json.dumps(
        document.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def map_cell(cell: Cell, evidence: SourceLocator) -> CanonicalCell:
    outer = evidence.anchor
    anchor = outer.attachment_anchor if isinstance(outer, Email) else outer
    if isinstance(anchor, Sheet) and cell.address:
        evidence = evidence.model_copy(
            update={
                "anchor": outer.model_copy(
                    update={
                        "attachment_anchor": Sheet(
                            sheet=anchor.sheet, range=cell.address
                        )
                    }
                )
                if isinstance(outer, Email)
                else Sheet(sheet=anchor.sheet, range=cell.address)
            }
        )
    result = CanonicalCell(
        row=cell.row,
        column=cell.column,
        evidence=evidence,
        original=cell.value,
        raw=cell.raw,
        presence=(
            "formula"
            if cell.formula is not None
            else "unknown"
            if cell.value is None
            else "empty"
            if cell.value == ""
            else "value"
        ),
        unit=cell.unit,
        source_type=cell.data_type,
        formula=cell.formula,
        cached=cell.cached,
        number_format=cell.number_format,
        address=cell.address,
        box=cell.box,
        row_span=cell.row_span,
        column_span=cell.column_span,
        headers=cell.headers,
    )
    match cell.unit:
        case "USD" | "EUR" | "GBP" as currency:
            result.currency = currency
    if type(cell.value) in (int, float):
        try:
            value = Decimal(cell.raw if cell.raw is not None else str(cell.value))
        except InvalidOperation as exc:
            raise ValueError("invalid numeric source") from exc
        if not value.is_finite():
            raise ValueError("non-finite numeric source")
        result.decimal = str(value)
        if (
            isinstance(anchor, Sheet)
            and cell.unit is None
            and cell.number_format is not None
            and re.fullmatch(r"0(?:\.0+)?%", cell.number_format)
        ):
            result.unit = "ratio"
    if cell.data_type == "d" and isinstance(cell.value, str):
        for parser in (date.fromisoformat, datetime.fromisoformat):
            try:
                result.normalized_date = parser(cell.value).isoformat()
                break
            except ValueError:
                continue
    return result


def normalize(body: bytes, extraction_id: UUID, checksum: str) -> CanonicalDocument:
    if hashlib.sha256(body).hexdigest() != checksum:
        raise ValueError("extraction checksum mismatch")
    envelope = json.loads(body)
    source = Extraction.model_validate(envelope)
    if not valid_elements(source):
        raise ValueError("invalid extraction evidence")
    elements: list[CanonicalElement] = []
    warnings = [NormalizationWarning(code=code) for code in source.warnings]
    for index, item in enumerate(source.elements):
        evidence = SourceLocator(
            extraction_id=extraction_id, element_index=index, anchor=item.locator
        )
        elements.append(
            CanonicalElement(
                id=uuid5(extraction_id, f"m5-v1:{index}"),
                parent_id=elements[item.parent].id if item.parent is not None else None,
                order=index,
                kind=item.kind,
                evidence=evidence,
                method=item.method,
                confidence=item.confidence,
                raw_text=item.text,
                text=item.text.strip() if item.text is not None else None,
                table=(
                    CanonicalTable(
                        cells=[map_cell(cell, evidence) for cell in item.cells]
                    )
                    if item.kind == "table"
                    else None
                ),
                metadata=item.metadata,
            )
        )
        warnings.extend(
            NormalizationWarning(code=code, evidence=evidence) for code in item.warnings
        )
    return CanonicalDocument(
        corpus_id=UUID(envelope["corpus_id"]),
        document_id=UUID(envelope["document_id"]),
        version=CanonicalVersion(
            id=UUID(envelope["version_id"]),
            asset_id=UUID(envelope["asset_id"]),
            original_sha256=envelope["source_sha256"],
            extraction_id=extraction_id,
            extraction_sha256=checksum,
            extraction_revision=envelope["configuration_revision"],
            format=source.format,
            toolchain=source.toolchain,
            expected=source.expected,
            covered=source.covered,
            completeness=source.completeness,
            elements=elements,
            warnings=warnings,
        ),
        metadata=source.metadata,
    )


def validate_evidence(document: CanonicalDocument) -> None:
    version = document.version
    if version.covered > version.expected:
        raise ValueError("invalid coverage")
    seen: set[UUID] = set()
    for index, element in enumerate(version.elements):
        evidence = element.evidence
        if (
            element.id in seen
            or element.order != index
            or evidence.element_index != index
            or evidence.extraction_id != version.extraction_id
            or evidence.anchor.kind != version.format
            or element.parent_id is not None
            and element.parent_id not in seen
        ):
            raise ValueError("invalid element identity or evidence")
        seen.add(element.id)
        if element.table is not None:
            coordinates = set()
            for cell in element.table.cells:
                position = (cell.row, cell.column)
                if position in coordinates:
                    raise ValueError("duplicate table coordinate")
                coordinates.add(position)
