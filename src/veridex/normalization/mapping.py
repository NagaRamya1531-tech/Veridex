import hashlib
import json
from uuid import UUID, uuid5

from veridex.extraction.contracts import Extraction
from veridex.extraction.worker import valid_elements

from .contracts import (
    CanonicalDocument,
    CanonicalElement,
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
                table=None,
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
