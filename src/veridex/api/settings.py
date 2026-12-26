import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, model_validator

from veridex.ingestion.contracts import Mode


class Settings(BaseModel):
    mode: Mode = "local"
    database_url: SecretStr
    local_root: Path = Path(".veridex/originals")
    index_path: Path | None = None
    supabase_url: str | None = None
    publishable_key: SecretStr | None = None
    storage_secret: SecretStr | None = None
    bucket: str = Field(default="veridex-quarantine", pattern=r"^[a-z0-9][a-z0-9-]+$")
    file_bytes: int | None = Field(default=None, gt=0, le=100 * 1024**2)
    multipart_overhead: int = Field(default=128 * 1024, ge=1024, le=1024**2)
    concurrent_uploads: int = Field(default=2, ge=1, le=8)
    network_timeout: float = Field(default=10, gt=0, le=60)
    processing_timeout: float = Field(default=10, gt=0, le=60)
    receive_timeout: float = Field(default=30, gt=0, le=120)
    auth_mode: Literal["supabase", "disabled"] = "supabase"
    profile: Literal["development", "production"] = "development"
    public_origin: str | None = None
    requests_per_peer_minute: int = Field(default=60, ge=1, le=600)
    requests_per_actor_minute: int = Field(default=45, ge=1, le=600)
    requests_global_minute: int = Field(default=300, ge=1, le=3000)
    concurrent_requests: int = Field(default=8, ge=1, le=32)
    showcase_actor: UUID | None = None
    showcase_corpus: UUID | None = None
    showcase_scope_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    showcase_groq_key: SecretStr | None = None
    showcase_groq_free_confirmed: bool = False

    @model_validator(mode="after")
    def validate_mode(self) -> "Settings":
        if self.auth_mode == "supabase" or self.mode == "managed":
            address = urlsplit(self.supabase_url or "")
            if (
                address.scheme != "https"
                or not address.hostname
                or (
                    address.username
                    or address.password
                    or address.path not in {"", "/"}
                    or address.query
                    or address.fragment
                )
            ):
                raise ValueError("Supabase requires an HTTPS project origin.")
            if not self.publishable_key:
                raise ValueError("Supabase requires a publishable key.")
        if self.mode == "managed" and (
            not self.storage_secret or self.auth_mode != "supabase"
        ):
            raise ValueError(
                "Managed storage requires server credentials and verified identities."
            )
        if self.profile == "production":
            origin = urlsplit(self.public_origin or "")
            if (
                self.auth_mode != "supabase"
                or origin.scheme != "https"
                or not origin.hostname
                or origin.username is not None
                or origin.password is not None
                or origin.path
                or origin.query
                or origin.fragment
                or self.public_origin != f"https://{origin.netloc}"
                or origin.netloc != origin.netloc.lower()
            ):
                raise ValueError(
                    "Production requires verified identity and an exact HTTPS public origin."
                )
            # Accessing port validates a malformed/out-of-range port.
            _ = origin.port
        public = (self.showcase_actor, self.showcase_corpus, self.showcase_scope_sha256)
        if any(value is not None for value in public) and (
            not all(public)
            or self.showcase_actor == UUID(int=0)
            or self.showcase_corpus == UUID(int=0)
            or self.profile != "production"
            or self.mode != "local"
            or self.index_path != Path("/data/index")
        ):
            raise ValueError(
                "Public showcase requires a complete isolated production scope."
            )
        if self.showcase_groq_free_confirmed:
            if (
                not all(public)
                or self.showcase_groq_key is None
                or not self.showcase_groq_key.get_secret_value().strip()
            ):
                raise ValueError(
                    "Groq requires a pinned public scope and confirmed Free plan."
                )
        return self

    @property
    def upload_limit(self) -> int:
        return self.file_bytes or (5 if self.mode == "managed" else 25) * 1024**2

    @classmethod
    def from_env(cls) -> "Settings":
        values = {
            name: os.environ[f"VERIDEX_{name.upper()}"]
            for name in cls.model_fields
            if f"VERIDEX_{name.upper()}" in os.environ
        }
        return cls.model_validate(values)
