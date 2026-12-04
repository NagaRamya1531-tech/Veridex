from typing import Annotated, Literal

from pydantic import BaseModel, Field

Format = Literal["pdf", "xlsx", "pptx", "docx"]
Box = tuple[float, float, float, float]
Scalar = str | int | float | bool | None


class Page(BaseModel):
    kind: Literal["pdf"] = "pdf"
    page: int = Field(gt=0)
    box: Box | None = None  # points, top-left origin, displayed page
    rotation: int = 0
    dpi: float | None = None


class Sheet(BaseModel):
    kind: Literal["xlsx"] = "xlsx"
    sheet: str
    range: str


class Slide(BaseModel):
    kind: Literal["pptx"] = "pptx"
    slide: int = Field(gt=0)
    shape: int | None = None


class Word(BaseModel):
    kind: Literal["docx"] = "docx"
    block: int = Field(gt=0)
    heading: tuple[str, ...] = ()


Locator = Annotated[Page | Sheet | Slide | Word, Field(discriminator="kind")]


class Cell(BaseModel):
    row: int = Field(gt=0)
    column: int = Field(gt=0)
    value: Scalar = None
    raw: str | None = None
    data_type: str | None = None
    formula: str | None = None
    cached: Scalar = None
    number_format: str | None = None
    unit: str | None = None
    address: str | None = None
    box: Box | None = None
    row_span: int = Field(default=1, gt=0)
    column_span: int = Field(default=1, gt=0)
    headers: list[str] = Field(default_factory=list)


class Element(BaseModel):
    kind: Literal["page", "text", "heading", "table", "sheet", "slide", "paragraph"]
    locator: Locator
    method: str
    text: str | None = None
    cells: list[Cell] = Field(default_factory=list)
    parent: int | None = None
    confidence: float | None = Field(default=None, ge=0, le=100)
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Scalar] = Field(default_factory=dict)


class Extraction(BaseModel):
    schema_version: Literal[1] = 1
    format: Format
    toolchain: dict[str, str]
    metadata: dict[str, Scalar] = Field(default_factory=dict)
    elements: list[Element] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    expected: int = Field(ge=0)
    covered: int = Field(ge=0)
    completeness: Literal["complete", "partial"] = "complete"
