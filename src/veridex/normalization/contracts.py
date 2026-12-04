from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from veridex.extraction.contracts import Format, Locator, Scalar

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class SourceLocator(Contract):
    extraction_id: UUID
    element_index: int = Field(ge=0)
    anchor: Locator


class NormalizationWarning(Contract):
    code: str
    evidence: SourceLocator | None = None
    blocking: bool = False


class CanonicalCell(Contract):
    row: int = Field(gt=0)
    column: int = Field(gt=0)
    evidence: SourceLocator
    original: Scalar
    raw: str | None
    presence: Literal["value", "empty", "null", "unknown", "formula"]
    decimal: str | None = None
    normalized_date: str | None = None
    currency: Literal["USD", "EUR", "GBP"] | None = None
    unit: str | None
    source_type: str | None
    formula: str | None
    cached: Scalar
    number_format: str | None
    address: str | None
    box: tuple[float, float, float, float] | None
    row_span: int = Field(gt=0)
    column_span: int = Field(gt=0)
    headers: list[str]


class CanonicalTable(Contract):
    cells: list[CanonicalCell]


class CanonicalElement(Contract):
    id: UUID
    parent_id: UUID | None
    order: int = Field(ge=0)
    kind: Literal["page", "text", "heading", "table", "sheet", "slide", "paragraph"]
    evidence: SourceLocator
    method: str
    confidence: float | None
    raw_text: str | None
    text: str | None
    table: CanonicalTable | None
    metadata: dict[str, Scalar]


class DocumentRelationship(Contract):
    id: UUID
    corpus_id: UUID
    source_document: UUID
    target_document: UUID
    kind: Literal["references", "amends", "parent_of", "supports", "project_record"]
    evidence: str = Field(min_length=1)


class CanonicalVersion(Contract):
    id: UUID
    asset_id: UUID
    original_sha256: Digest
    extraction_id: UUID
    extraction_sha256: Digest
    extraction_revision: str
    normalization_revision: Literal["m5-v1"] = "m5-v1"
    format: Format
    toolchain: dict[str, str]
    expected: int = Field(gt=0)
    covered: int = Field(ge=0)
    completeness: Literal["complete", "partial"]
    elements: list[CanonicalElement]
    warnings: list[NormalizationWarning]


class CanonicalDocument(Contract):
    schema_version: Literal[1] = 1
    corpus_id: UUID
    document_id: UUID
    version: CanonicalVersion
    metadata: dict[str, Scalar]


class PublicationManifest(Contract):
    publication_id: UUID
    artifact_id: UUID
    artifact_sha256: Digest
    document_id: UUID
    version_id: UUID
    previous_publication: UUID | None
    approval_id: UUID
