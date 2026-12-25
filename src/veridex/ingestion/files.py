import hashlib
import re
from io import BytesIO
from pathlib import PurePosixPath
from typing import IO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from pypdf.generic import DictionaryObject

from .contracts import Problem, Upload
from .email import MAX_MESSAGE_BYTES, parse_email

OFFICE = "application/vnd.openxmlformats-officedocument."
FORMATS = {
    ".pdf": ("application/pdf", ""),
    ".eml": ("message/rfc822", ""),
    ".xlsx": (OFFICE + "spreadsheetml.sheet", "xl/workbook.xml"),
    ".pptx": (OFFICE + "presentationml.presentation", "ppt/presentation.xml"),
    ".docx": (OFFICE + "wordprocessingml.document", "word/document.xml"),
}
CHUNK = 64 * 1024


def inspect_upload(body: IO[bytes], name: str, declared: str, limit: int) -> Upload:
    if not name or len(name) > 180 or re.search(r"[/\\:\x00-\x1f\x7f]", name):
        raise Problem(422, "invalid_filename")
    extension = PurePosixPath(name).suffix.lower()
    if extension not in FORMATS:
        raise Problem(415, "unsupported_format")
    mime, required_part = FORMATS[extension]
    if declared not in {mime, "application/octet-stream"}:
        raise Problem(415, "mime_mismatch")
    size = 0
    digest = hashlib.sha256()
    while chunk := body.read(CHUNK):
        size += len(chunk)
        if size > limit:
            raise Problem(413, "file_too_large")
        digest.update(chunk)
    if not size:
        raise Problem(422, "empty_file")
    body.seek(0)
    signature = body.read(5)
    body.seek(0)
    try:
        if extension == ".pdf":
            if signature != b"%PDF-":
                raise Problem(415, "signature_mismatch")
            pdf = PdfReader(body, strict=True)
            if (
                pdf.is_encrypted
                or (
                    isinstance(root := pdf.trailer["/Root"], DictionaryObject)
                    and root.get("/OpenAction")
                )
                or not pdf.pages
            ):
                raise Problem(422, "unsupported_pdf_structure")
        elif extension == ".eml":
            message = parse_email(body.read(MAX_MESSAGE_BYTES + 1))
            for part in message.parts:
                if part.filename is not None:
                    inspect_upload(
                        BytesIO(part.body), part.filename, part.content_type, limit
                    )
        else:
            if not signature.startswith(b"PK\x03\x04"):
                raise Problem(415, "signature_mismatch")
            _inspect_office(body, required_part)
    except (
        BadZipFile,
        PdfReadError,
        ValueError,
        KeyError,
        RecursionError,
        TypeError,
    ) as exc:
        raise Problem(422, "malformed_file") from exc
    body.seek(0)
    return Upload(body, digest.hexdigest(), size, name, mime)


def _inspect_office(body: IO[bytes], required: str) -> None:
    with ZipFile(body) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 2048
            or sum(entry.file_size for entry in entries) > 100 * 1024**2
        ):
            raise Problem(422, "archive_expansion_limit")
        names = set()
        for entry in entries:
            name = entry.filename
            path = PurePosixPath(name)
            if (
                name in names
                or path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or ":" in name
                or entry.flag_bits & 1
                or name.lower().endswith(("vbaproject.bin", ".exe", ".dll"))
                or "embeddings" in name.lower().split("/")
            ):
                raise Problem(422, "unsafe_archive_entry")
            names.add(name)
        if not {required, "[Content_Types].xml", "_rels/.rels"} <= names:
            raise Problem(415, "office_structure_mismatch")
        types = _read_xml(archive, "[Content_Types].xml", 256 * 1024)
        relationships = _read_xml(archive, "_rels/.rels", 256 * 1024)
        if not any(
            child.get("Target", "").lstrip("/") == required
            and child.get("Type", "").endswith("/officeDocument")
            and child.get("TargetMode") != "External"
            for child in relationships
        ):
            raise Problem(415, "office_structure_mismatch")
        root = _read_xml(archive, required, 8 * 1024**2)
        root_names = {
            "xl/workbook.xml": "workbook",
            "ppt/presentation.xml": "presentation",
            "word/document.xml": "document",
        }
        if not root.tag.endswith("}" + root_names[required]):
            raise Problem(415, "office_structure_mismatch")
        expected = {
            "xl/workbook.xml": "spreadsheetml.sheet.main+xml",
            "ppt/presentation.xml": "presentationml.presentation.main+xml",
            "word/document.xml": "wordprocessingml.document.main+xml",
        }
        if not any(
            child.get("PartName") == f"/{required}"
            and child.get("ContentType") == OFFICE + expected[required]
            for child in types
        ):
            raise Problem(415, "office_structure_mismatch")


def _read_xml(archive: ZipFile, part: str, limit: int) -> ElementTree.Element:
    with archive.open(part) as stream:
        body = stream.read(limit + 1)
    if len(body) > limit or b"\x00" in body or b"<!" in body:
        raise Problem(422, "unsafe_office_metadata")
    try:
        return ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise Problem(422, "malformed_office_metadata") from exc
