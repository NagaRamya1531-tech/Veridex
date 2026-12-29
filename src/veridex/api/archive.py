"""Owner-only canonical revision lookup. Independent of the live search pointer."""

import re
from hashlib import sha256
from typing import NamedTuple
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field

from veridex.extraction.contracts import Email, Page, Sheet
from veridex.indexing import _require_fresh_reads
from veridex.ingestion.contracts import Problem
from veridex.normalization.contracts import CanonicalDocument
from veridex.normalization.mapping import validate_evidence

from .workspace import location

SQL = """SELECT p.id,a.sha256,v.ordinal,p.id=c.publication_id,d.corpus_id,a.payload
 FROM veridex.documents d
 JOIN veridex.document_versions v ON v.document_id=d.id
 JOIN veridex.canonical_artifacts a ON a.document_id=d.id AND a.version_id=v.id
 JOIN veridex.canonical_publications p ON p.artifact_id=a.id AND p.document_id=d.id
 JOIN veridex.current_canonical_publications c ON c.document_id=d.id
 WHERE d.id=%s AND v.id=%s AND d.owner_id=veridex.actor()
 AND octet_length(a.payload)<=8388608 AND veridex.archive_approved(p.id)"""


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    term: str = Field(min_length=1, max_length=128)


class Hit(BaseModel):
    element: UUID
    locator: str
    excerpt: str


class Matches(BaseModel):
    version: UUID
    ordinal: int
    current: bool
    hits: list[Hit]
    truncated: bool


class Snapshot(NamedTuple):
    publication: UUID
    digest: str
    ordinal: int
    current: bool
    corpus: UUID
    payload: str


def snapshot(db: Connection, doc: UUID, version: UUID) -> Snapshot:
    _require_fresh_reads(db)
    row = db.execute(SQL, (doc, version)).fetchone()
    if row is None:
        raise Problem(404, "target_unavailable")
    return Snapshot(*row)


def checked(s: Snapshot, doc: UUID, version: UUID) -> CanonicalDocument:
    if sha256(s.payload.encode()).hexdigest() != s.digest:
        raise Problem(503, "index_unavailable")
    try:
        data = CanonicalDocument.model_validate_json(s.payload)
        validate_evidence(data)
    except ValueError as exc:
        raise Problem(503, "index_unavailable") from exc
    v = data.version
    if (
        data.document_id != doc
        or data.corpus_id != s.corpus
        or v.id != version
        or v.completeness != "complete"
        or v.covered != v.expected
        or any(w.blocking for w in v.warnings)
    ):
        raise Problem(503, "index_unavailable")
    return data


def search(db: Connection, doc: UUID, version: UUID, term: str) -> Matches:
    s = snapshot(db, doc, version)
    artifact = checked(s, doc, version)
    pattern = re.compile(re.escape(term), re.IGNORECASE)
    hits = []
    for e in artifact.version.elements:
        text = e.raw_text or e.text or ""
        if e.table:
            text = "\n".join(
                f"{c.address or (c.row, c.column)} {c.original}"
                for c in e.table.cells
                if c.presence == "value"
            )
        if match := pattern.search(text):
            hits.append(
                Hit(
                    element=e.id,
                    locator=location(e.evidence.anchor),
                    excerpt=text[max(match.start() - 160, 0) : match.end() + 240],
                )
            )
            if len(hits) > 10:
                break
    if s != snapshot(db, doc, version):
        raise Problem(404, "target_unavailable")
    return Matches(
        version=version,
        ordinal=s.ordinal,
        current=s.current,
        hits=hits[:10],
        truncated=len(hits) > 10,
    )


class Pair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    earlier: UUID
    later: UUID


class Change(BaseModel):
    locator: str
    element: UUID
    excerpt: str
    clipped: bool


class Comparison(BaseModel):
    earlier: int
    later: int
    removed: list[Change]
    added: list[Change]
    removed_count: int
    added_count: int


def entries(data: CanonicalDocument) -> dict[tuple[str, str], list[UUID]]:
    result: dict[tuple[str, str], list[UUID]] = {}

    count = 0
    table_numbers: dict[str, int] = {}

    def put(label: str, value: str, element: UUID) -> None:
        nonlocal count
        count += 1
        if count > 20000 or len(label) > 1024:
            raise Problem(413, "request_too_large")
        if value.strip():
            result.setdefault((label, value), []).append(element)

    for e in data.version.elements:
        if e.method in {"geometry_inferred", "ocr_word"}:
            continue
        label = location(e.evidence.anchor)
        if isinstance(e.evidence.anchor, Email) and e.evidence.anchor.attachment_anchor:
            label += f" · MIME part {e.evidence.anchor.part}"
        if e.table:
            source = e.evidence.anchor
            region = source.sheet if isinstance(source, Sheet) else label
            if isinstance(source, Page) or (
                isinstance(source, Email) and isinstance(source.attachment_anchor, Page)
            ):
                table_numbers[label] = table_numbers.get(label, 0) + 1
                region = f"{label} · Table {table_numbers[label]}"
            for c in e.table.cells:
                if c.presence in {"value", "formula"}:
                    coord = c.address or f"R{c.row}C{c.column}"
                    value = c.formula if c.formula is not None else str(c.original)
                    put(f"{region} · {coord}", value, e.id)
        else:
            body = e.raw_text or e.text or ""
            if len(body) > 262144:
                raise Problem(413, "request_too_large")
            for line in body.splitlines():
                put(label, line, e.id)
    return result


def differences(
    left: CanonicalDocument, right: CanonicalDocument, first: int, last: int
) -> Comparison:
    a, b = entries(left), entries(right)

    def changes(
        x: dict[tuple[str, str], list[UUID]], y: dict[tuple[str, str], list[UUID]]
    ) -> tuple[list[Change], int]:
        results: list[Change] = []
        count = 0
        for key, ids in x.items():
            start = len(y.get(key, []))
            count += max(len(ids) - start, 0)
            for element in ids[start : start + 20 - len(results)]:
                results.append(
                    Change(
                        locator=key[0],
                        element=element,
                        excerpt=key[1][:512],
                        clipped=len(key[1]) > 512,
                    )
                )
        return results, count

    removed, r = changes(a, b)
    added, n = changes(b, a)
    return Comparison(
        earlier=first,
        later=last,
        removed=removed,
        added=added,
        removed_count=r,
        added_count=n,
    )


def compare(db: Connection, doc: UUID, pair: Pair) -> Comparison:
    _require_fresh_reads(db)
    if pair.earlier == pair.later:
        raise Problem(422, "invalid_request")

    def both() -> tuple[Snapshot, Snapshot]:
        rows = db.execute(
            "SELECT * FROM ("
            + "SELECT 1 AS side,x.* FROM ("
            + SQL
            + ") x"
            + " UNION ALL "
            + "SELECT 2 AS side,y.* FROM ("
            + SQL
            + ") y"
            + ") revisions ORDER BY side",
            (doc, pair.earlier, doc, pair.later),
        ).fetchall()
        if len(rows) != 2 or rows[0][0] != 1 or rows[1][0] != 2:
            raise Problem(404, "target_unavailable")
        return Snapshot(*rows[0][1:]), Snapshot(*rows[1][1:])

    older, newer = both()
    if older.ordinal >= newer.ordinal or older.corpus != newer.corpus:
        raise Problem(404, "target_unavailable")
    result = differences(
        checked(older, doc, pair.earlier),
        checked(newer, doc, pair.later),
        older.ordinal,
        newer.ordinal,
    )
    if both() != (older, newer):
        raise Problem(404, "target_unavailable")
    return result
