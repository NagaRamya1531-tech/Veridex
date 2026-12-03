from dataclasses import dataclass
from typing import IO, Annotated, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

ShortText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Mode = Literal["local", "managed"]


class Problem(Exception):
    def __init__(self, status: int, code: str) -> None:
        self.status = status
        self.code = code


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ShortText
    project: ShortText | None = None
    period: ShortText | None = None
    source_reference: ShortText | None = None


class Target(BaseModel):
    corpus_id: UUID
    document_id: UUID | None = None


class Receipt(BaseModel):
    document_id: UUID
    version_id: UUID
    asset_id: UUID
    job_id: UUID | None = None
    status: Literal["quarantined"] = "quarantined"


@dataclass(frozen=True)
class Upload:
    body: IO[bytes]
    sha256: str
    size: int
    name: str
    media_type: str


class ObjectStore(Protocol):
    def create(self, key: UUID, upload: Upload) -> None: ...
    def verify(self, key: UUID, upload: Upload) -> None: ...
    def remove(self, key: UUID) -> None: ...
