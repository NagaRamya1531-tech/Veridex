"""Owner-only canonical revision lookup. Independent of the live search pointer."""

import re
from hashlib import sha256
from typing import NamedTuple
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field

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
