import hashlib
import json
from uuid import uuid4

import pytest

from veridex.normalization.contracts import CanonicalDocument
from veridex.normalization.mapping import normalize, serialize


def test_pdf_contract_preserves_page_and_hierarchy() -> None:
    extraction = uuid4()
    page = {"kind": "pdf", "page": 2, "box": [10, 20, 30, 40], "rotation": 90}
    body = json.dumps(
        {
            "format": "pdf",
            "toolchain": {"pypdf": "fixture"},
            "expected": 2,
            "covered": 2,
            "elements": [
                {"kind": "page", "locator": page, "method": "native"},
                {
                    "kind": "text",
                    "locator": page,
                    "method": "ocr",
                    "parent": 0,
                    "text": "  Horizon ",
                },
            ],
            **{
                key: str(uuid4())
                for key in ("corpus_id", "document_id", "version_id", "asset_id")
            },
            "source_sha256": "a" * 64,
            "configuration_revision": "m4-baseline-v1",
        }
    ).encode()
    digest = hashlib.sha256(body).hexdigest()
    doc = normalize(body, extraction, digest)
    first, second = doc.version.elements
    assert second.parent_id == first.id
    assert second.evidence.anchor.model_dump(mode="json", exclude_none=True) == page
    assert second.raw_text == "  Horizon " and second.text == "Horizon"
    assert CanonicalDocument.model_validate_json(serialize(doc)) == doc
    assert serialize(normalize(body, extraction, digest)) == serialize(doc)
    assert "$defs" in CanonicalDocument.model_json_schema()
    with pytest.raises(ValueError, match="checksum"):
        normalize(body, extraction, "0" * 64)
