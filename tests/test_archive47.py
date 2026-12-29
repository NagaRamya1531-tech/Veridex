from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from veridex.api import archive
from veridex.chunking.contracts import stable_bytes
from veridex.ingestion.contracts import Problem

from .test_chunking import fixture


def test_wrong_digest_version_or_document():
    doc = fixture()
    raw = stable_bytes(doc)
    s = archive.Snapshot(
        uuid4(), sha256(raw).hexdigest(), 1, False, doc.corpus_id, raw.decode()
    )
    assert archive.checked(s, doc.document_id, doc.version.id) == doc
    for changed, d, v in (
        (s._replace(digest="0" * 64), doc.document_id, doc.version.id),
        (s, uuid4(), doc.version.id),
        (s, doc.document_id, uuid4()),
    ):
        with pytest.raises(Problem):
            archive.checked(changed, d, v)


def test_recheck_before_release():
    doc = fixture()
    raw = stable_bytes(doc)
    db = Mock()
    db.execute.return_value.fetchone.side_effect = [
        ("read committed",),
        (uuid4(), sha256(raw).hexdigest(), 1, False, doc.corpus_id, raw.decode()),
        ("read committed",),
        None,
    ]
    with pytest.raises(Problem, match="target_unavailable"):
        archive.search(db, doc.document_id, doc.version.id, "Horizon")


@pytest.mark.parametrize(
    "body", [{"term": " "}, {"term": "abc", "actor": "admin"}, {"term": "x" * 129}]
)
def test_no_client_authority(body):
    with pytest.raises(ValidationError):
        archive.Lookup.model_validate(body)


def test_unicode_offsets_in_original_text():
    doc = fixture()
    doc.version.elements[1].raw_text = "İ" * 180 + "MATCH"
    raw = stable_bytes(doc)
    db = Mock()
    db.execute.return_value.fetchone.side_effect = [
        ("read committed",),
        (uuid4(), sha256(raw).hexdigest(), 1, False, doc.corpus_id, raw.decode()),
    ] * 2
    assert (
        archive.search(db, doc.document_id, doc.version.id, "match")
        .hits[0]
        .excerpt.endswith("MATCH")
    )
