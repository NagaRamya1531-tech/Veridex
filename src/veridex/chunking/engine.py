import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid5

from tiktoken import Encoding

from veridex.normalization.contracts import (
    CanonicalCell,
    CanonicalDocument,
    CanonicalElement,
    PublicationManifest,
)
from veridex.normalization.mapping import validate_evidence

from .contracts import (
    Chunk,
    ChunkingConfig,
    ChunkParent,
    ChunkSet,
    EvidenceSpan,
    chunk_id,
)
from .tokenizer import VOCAB_SHA256

MAX_ARTIFACT = 64 * 1024 * 1024
MAX_CHUNKS = 50_000
PARENTS = {"heading", "page", "sheet", "slide", "table"}


@dataclass(frozen=True)
class Piece:
    text: str
    span: EvidenceSpan

    def slice(self, start: int, end: int) -> "Piece":
        return Piece(
            self.text[start:end],
            self.span.model_copy(
                update={"start": self.span.start + start, "end": self.span.start + end}
            ),
        )


def paragraph(element: CanonicalElement) -> Piece:
    text = element.text or ""
    return Piece(
        text,
        EvidenceSpan(
            element_id=element.id,
            locator=element.evidence,
            field="text",
            start=0,
            end=len(text),
        ),
    )


def cell_text(cell: CanonicalCell) -> str:
    return json.dumps(
        cell.model_dump(mode="json", exclude={"evidence"}, exclude_none=True),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def cell_piece(element: CanonicalElement, cell: CanonicalCell) -> Piece:
    piece = cell_text(cell)
    return Piece(
        piece,
        EvidenceSpan(
            element_id=element.id,
            locator=cell.evidence,
            field="cell",
            start=0,
            end=len(piece),
            row=cell.row,
            column=cell.column,
        ),
    )


def context(piece: Piece, role: Literal["context", "overlap"]) -> Piece:
    return Piece(piece.text, piece.span.model_copy(update={"role": role}))


class Builder:
    def __init__(
        self, result: ChunkSet, encoder: Encoding, expires_at: float | None
    ) -> None:
        self.result = result
        self.encoder = encoder
        self.expires_at = expires_at
        self.projected_bytes = 0

    def count(self, text: str) -> int:
        if self.expires_at is not None and time.monotonic() >= self.expires_at:
            raise TimeoutError("chunking deadline exceeded")
        return len(self.encoder.encode_ordinary(text))

    @staticmethod
    def render(pieces: list[Piece]) -> str:
        return "\n".join(piece.text for piece in pieces)

    def fits(self, pieces: list[Piece], limit: int) -> bool:
        return self.count(self.render(pieces)) <= limit

    def emit(
        self, pieces: list[Piece], kind: Literal["prose", "table"], parent: UUID | None
    ) -> None:
        text = self.render(pieces)
        count = self.count(text)
        if not count or not text.strip():
            return
        if count > self.result.config.maximum:
            raise ValueError("required context exceeds chunk maximum")
        evidence = [piece.span for piece in pieces]
        chunk = Chunk(
            id=chunk_id(self.result.id, kind, evidence),
            ordinal=len(self.result.chunks),
            kind=kind,
            parent_id=parent,
            text=text,
            tokens=count,
            evidence=evidence,
        )
        self.projected_bytes += len(chunk.model_dump_json().encode())
        if self.projected_bytes > MAX_ARTIFACT or len(self.result.chunks) >= MAX_CHUNKS:
            raise ValueError("chunk set resource budget exceeded")
        self.result.chunks.append(chunk)

    def split(
        self,
        piece: Piece,
        prefix: list[Piece],
        limit: int,
        recursive: bool,
        first_only: bool = False,
    ) -> list[Piece]:
        parts = []
        offset = 0
        while offset < len(piece.text):
            limit_chars = min(len(piece.text) - offset, limit * 8)
            low, high = 1, limit_chars
            best = 0
            candidate = piece.slice(offset, offset + limit_chars)
            if self.fits([*prefix, candidate], limit):
                best = limit_chars
            else:
                while low <= high:
                    middle = (low + high) // 2
                    if self.fits(
                        [*prefix, piece.slice(offset, offset + middle)], limit
                    ):
                        best = middle
                        low = middle + 1
                    else:
                        high = middle - 1
            if not best:
                raise ValueError("required context leaves no room for source fragment")
            if recursive and offset + best < len(piece.text):
                boundary = list(
                    re.finditer(
                        r"\n+|(?<=[.!?])\s+|\s+", piece.text[offset : offset + best]
                    )
                )
                if boundary and boundary[-1].end() >= best // 2:
                    best = boundary[-1].end()
            parts.append(piece.slice(offset, offset + best))
            if first_only:
                break
            offset += best
        return parts

    def prose(
        self, pieces: list[Piece], headings: list[Piece], parent: UUID | None
    ) -> None:
        config = self.result.config
        limit: int = config.target
        if headings and not self.fits(headings, limit - 16):
            limit = config.maximum
        if headings and not self.fits(headings, limit - 1):
            raise ValueError("heading context exceeds chunk maximum")
        pending: list[Piece] = []
        preceding: list[Piece] = []
        for piece in pieces:
            if config.strategy == "fixed" and pending:
                remainder = limit - self.count(self.render([*headings, *pending]))
                if remainder > 8 and not self.fits([*headings, *pending, piece], limit):
                    split = self.split(piece, [], remainder - 4, False, first_only=True)
                    if split and self.fits([*headings, *pending, split[0]], limit):
                        pending.append(split[0])
                        piece = piece.slice(len(split[0].text), len(piece.text))
            for part in self.split(piece, headings, limit, config.strategy != "fixed"):
                if pending and not self.fits(
                    [*headings, *preceding, *pending, part], limit
                ):
                    self.emit([*headings, *preceding, *pending], "prose", parent)
                    tail = pending[-1]
                    preceding = []
                    if config.overlap:
                        start = len(tail.text)
                        while start and len(tail.text) - start < config.overlap * 8:
                            candidate = tail.slice(start - 1, len(tail.text))
                            if self.count(candidate.text) > config.overlap:
                                break
                            start -= 1
                        if start < len(tail.text):
                            overlap = context(
                                tail.slice(start, len(tail.text)), "overlap"
                            )
                            if self.fits([*headings, overlap, part], limit):
                                preceding = [overlap]
                    pending = []
                pending.append(part)
        if pending:
            self.emit([*headings, *preceding, *pending], "prose", parent)

    def table(self, element: CanonicalElement, parent: UUID) -> None:
        assert element.table is not None
        lookup = {cell.address: cell for cell in element.table.cells if cell.address}
        rows: dict[int, list[CanonicalCell]] = {}
        for cell in sorted(
            element.table.cells, key=lambda item: (item.row, item.column)
        ):
            rows.setdefault(cell.row, []).append(cell)
        pending: list[Piece] = []
        threshold = self.result.config.target
        maximum = self.result.config.maximum

        def headers(cells: list[CanonicalCell]) -> list[Piece]:
            references = dict.fromkeys(link for cell in cells for link in cell.headers)
            if any(link not in lookup for link in references):
                raise ValueError("unresolved canonical table header")
            return [
                context(cell_piece(element, lookup[link]), "context")
                for link in references
            ]

        pending_cells: list[CanonicalCell] = []
        for row in rows.values():
            body = [cell_piece(element, cell) for cell in row]
            group = [*headers([*pending_cells, *row]), *pending, *body]
            if pending and not self.fits(group, threshold):
                self.emit([*headers(pending_cells), *pending], "table", parent)
                pending, pending_cells = [], []
            full = [*headers(row), *body]
            if self.fits(full, maximum):
                pending.extend(body)
                pending_cells.extend(row)
                continue
            columns: list[CanonicalCell] = []
            content: list[Piece] = []
            first = row[0]
            for cell, piece in zip(row, body, strict=True):
                if content and not self.fits(
                    [*headers([*columns, cell]), *content, piece], maximum
                ):
                    self.emit([*headers(columns), *content], "table", parent)
                    columns, content = [], []
                anchors = headers([cell])
                if (
                    cell is not first
                    and isinstance(first.original, str)
                    and first.formula is None
                ):
                    label = context(body[0], "context")
                    if self.fits([*anchors, label], maximum - 16):
                        anchors.append(label)
                if not content and not self.fits([*anchors, piece], maximum):
                    for fragment in self.split(piece, anchors, maximum, True):
                        self.emit([*anchors, fragment], "table", parent)
                elif not content and len(anchors) > len(headers([cell])):
                    self.emit([*anchors, piece], "table", parent)
                else:
                    columns.append(cell)
                    content.append(piece)
            if content:
                self.emit([*headers(columns), *content], "table", parent)
        if pending:
            self.emit([*headers(pending_cells), *pending], "table", parent)


def build(
    raw: bytes,
    publication: PublicationManifest,
    config: ChunkingConfig,
    encoder: Encoding,
    *,
    expires_at: float | None = None,
) -> ChunkSet:
    if (
        len(raw) > 32 * 1024 * 1024
        or hashlib.sha256(raw).hexdigest() != publication.artifact_sha256
    ):
        raise ValueError("canonical artifact checksum or size mismatch")
    if config.vocabulary_sha256 != VOCAB_SHA256 or encoder.name != config.tokenizer:
        raise ValueError("unexpected tokenizer configuration")
    document = CanonicalDocument.model_validate_json(raw)
    validate_evidence(document)
    version = document.version
    if (
        document.document_id != publication.document_id
        or version.id != publication.version_id
        or version.completeness != "complete"
        or version.covered != version.expected
        or any(warning.blocking for warning in version.warnings)
    ):
        raise ValueError("canonical artifact is not eligible")
    result = ChunkSet(
        id=uuid5(
            publication.publication_id,
            f"{publication.artifact_sha256}:{config.fingerprint}",
        ),
        corpus_id=document.corpus_id,
        document_id=document.document_id,
        version_id=version.id,
        asset_id=version.asset_id,
        publication_id=publication.publication_id,
        artifact_id=publication.artifact_id,
        artifact_sha256=publication.artifact_sha256,
        config=config,
        parents=[],
        chunks=[],
    )
    builder = Builder(result, encoder, expires_at)
    ancestors: dict[UUID, UUID | None] = {}
    heading_paths: dict[UUID | None, list[Piece]] = {None: []}
    active_headings: dict[UUID | None, UUID] = {}
    current: UUID | None = None
    pending: list[Piece] = []
    for element in version.elements:
        parent = ancestors.get(element.parent_id) if element.parent_id else None
        scope = parent
        if config.strategy == "structure" and element.kind != "heading":
            parent = active_headings.get(scope, scope)
        if element.kind in PARENTS:
            identity = uuid5(result.id, str(element.id))
            result.parents.append(
                ChunkParent(
                    id=identity,
                    parent_id=parent,
                    title=element.text,
                    evidence=element.evidence,
                    element_id=element.id,
                )
            )
            heading_paths[identity] = list(heading_paths[parent])
            if element.kind == "heading" and element.text and element.text.strip():
                heading_paths[identity].append(context(paragraph(element), "context"))
                active_headings[scope] = identity
            ancestors[element.id] = identity
        else:
            ancestors[element.id] = parent
        if element.table is not None:
            builder.prose(pending, heading_paths[current], current)
            pending = []
            try:
                table_parent = ancestors[element.id]
                assert table_parent is not None
                builder.table(element, table_parent)
            except ValueError as exc:
                result.blocking_errors.append(str(exc))
        if element.text and element.text.strip():
            group = parent if config.strategy == "structure" else None
            if pending and group != current:
                builder.prose(pending, heading_paths[current], current)
                pending = []
            current = group
            pending.append(paragraph(element))
    builder.prose(pending, heading_paths[current], current)
    if not result.chunks:
        result.blocking_errors.append("no content chunks")
    if not result.blocking_errors:
        try:
            validate_chunk_set(result, document, encoder)
        except ValueError as exc:
            result.blocking_errors.append(str(exc))
    return result


def validate_chunk_set(
    result: ChunkSet, document: CanonicalDocument, encoder: Encoding
) -> None:
    """Verify the complete primary reconstruction independently of the splitter."""
    elements = {element.id: element for element in document.version.elements}
    parents: set[UUID] = set()
    for parent in result.parents:
        if (
            parent.id in parents
            or parent.parent_id is not None
            and parent.parent_id not in parents
        ):
            raise ValueError("invalid chunk parent hierarchy")
        element = elements.get(parent.element_id)
        if element is None or element.evidence != parent.evidence:
            raise ValueError("invalid chunk parent evidence")
        parents.add(parent.id)
    expected: dict[tuple[UUID, int | None, int | None], Piece] = {}
    for element in elements.values():
        if element.text and element.text.strip():
            piece = paragraph(element)
            expected[(element.id, None, None)] = piece
        if element.table is not None:
            for cell in element.table.cells:
                expected[(element.id, cell.row, cell.column)] = cell_piece(
                    element, cell
                )
    covered: dict[tuple[UUID, int | None, int | None], list[tuple[int, int]]] = {}
    ids: set[UUID] = set()
    for index, chunk in enumerate(result.chunks):
        if (
            chunk.id in ids
            or chunk.ordinal != index
            or chunk.id != chunk_id(result.id, chunk.kind, chunk.evidence)
            or chunk.parent_id is not None
            and chunk.parent_id not in parents
            or not chunk.text.strip()
            or chunk.tokens != len(encoder.encode_ordinary(chunk.text))
            or chunk.tokens > result.config.maximum
        ):
            raise ValueError("invalid chunk identity, parent, or tokens")
        ids.add(chunk.id)
        rendered = []
        for span in chunk.evidence:
            key = (span.element_id, span.row, span.column)
            source = expected.get(key)
            if (
                source is None
                or span.field != source.span.field
                or span.locator != source.span.locator
                or not 0 <= span.start < span.end <= len(source.text)
            ):
                raise ValueError("invalid chunk source span")
            rendered.append(source.text[span.start : span.end])
            if span.role == "primary":
                covered.setdefault(key, []).append((span.start, span.end))
        if chunk.text != "\n".join(rendered):
            raise ValueError("rendered text disagrees with evidence")
    for key, source in expected.items():
        cursor = 0
        for start, end in sorted(covered.get(key, ())):
            if start != cursor:
                raise ValueError("primary source coverage is incomplete or duplicated")
            cursor = end
        if cursor != len(source.text):
            raise ValueError("primary source coverage is incomplete")
