from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]*$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Decision = Literal["approved", "denied", "unverified"]
Format = Literal["pdf", "scan", "xlsx", "pptx", "docx"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rights(Record):
    terms: Text
    attribution: Text
    privacy_review: Text
    local_use: Decision
    redistribution: Decision
    external_processing: Decision


class Provenance(Record):
    kind: Literal["public", "supplied", "generated"]
    publisher: Text
    source: Text
    upstream_id: Text
    original_filing: Text | None = None
    retrieved_on: date | None = None
    generator_revision: Identifier | None = None


class PDFLocator(Record):
    kind: Literal["pdf"]
    page: PositiveInt
    section: Text | None = None


class SheetLocator(Record):
    kind: Literal["xlsx"]
    sheet: Text
    cells: Annotated[
        str,
        StringConstraints(
            pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}(:[A-Z]{1,3}[1-9][0-9]{0,6})?$"
        ),
    ]


class SlideLocator(Record):
    kind: Literal["pptx"]
    slide: PositiveInt
    shape: PositiveInt | None = None


class WordLocator(Record):
    kind: Literal["docx"]
    heading: Text
    paragraph: PositiveInt


Locator = Annotated[
    PDFLocator | SheetLocator | SlideLocator | WordLocator,
    Field(discriminator="kind"),
]


class Relationship(Record):
    kind: Literal["supersedes", "amends", "scan_of", "references"]
    asset_id: Identifier


class Asset(Record):
    asset_id: Identifier
    corpus_id: Identifier
    document_id: Identifier
    version_id: Identifier
    path: Text
    format: Format
    category: Literal[
        "financial", "contract", "budget", "presentation", "scan", "policy", "revision"
    ]
    sha256: Digest
    size: PositiveInt
    organization: Text
    department: Literal["finance", "legal", "project_management"]
    project: Text | None = None
    period: Text | None = None
    effective_date: date | None = None
    approval: Literal["approved", "superseded", "draft", "unknown"]
    access_group: Identifier
    provenance: Provenance
    rights: Rights
    relationships: list[Relationship] = Field(default_factory=list)
    expected_locators: list[Locator] = Field(min_length=1)


class Manifest(Record):
    schema_version: Literal[1]
    dataset_version: Identifier
    assets: list[Asset]


class Evidence(Record):
    asset_id: Identifier
    locator: Locator


class Question(Record):
    question_id: Identifier
    family: Identifier
    split: Literal["development", "held_out"]
    text: Text
    corpus_id: Identifier
    access_groups: list[Identifier]
    category: Identifier
    as_of: date | None = None
    version_scope: Literal["current", "explicit"] = "current"
    outcome: Literal["answerable", "insufficient_evidence", "access_denied"]
    answer: Text | None = None
    variants: list[Text] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    restricted_assets: list[Identifier] = Field(default_factory=list)
    review: Text
    calculation: Text | None = None


class Benchmark(Record):
    schema_version: Literal[1]
    dataset_version: Identifier
    questions: list[Question]
