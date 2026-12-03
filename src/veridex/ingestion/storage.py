import hashlib
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path
from uuid import UUID

import httpx

from .contracts import Problem, Upload
from .files import CHUNK


def verify_chunks(chunks: Iterable[bytes], upload: Upload) -> None:
    digest = hashlib.sha256()
    size = 0
    for chunk in chunks:
        size += len(chunk)
        if size > upload.size:
            raise Problem(503, "stored_integrity_failure")
        digest.update(chunk)
    if size != upload.size or digest.hexdigest() != upload.sha256:
        raise Problem(503, "stored_integrity_failure")


class LocalStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def create(self, key: UUID, upload: Upload) -> None:
        upload.body.seek(0)
        with tempfile.NamedTemporaryFile(dir=self.root) as staged:
            while chunk := upload.body.read(CHUNK):
                staged.write(chunk)
            staged.flush()
            os.fsync(staged.fileno())
            try:
                os.link(staged.name, self.root / str(key))
            except FileExistsError:
                pass
            directory = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)

    def verify(self, key: UUID, upload: Upload) -> None:
        with (self.root / str(key)).open("rb") as stream:
            verify_chunks(iter(lambda: stream.read(CHUNK), b""), upload)

    def remove(self, key: UUID) -> None:
        (self.root / str(key)).unlink(missing_ok=True)


class SupabaseStore:
    def __init__(self, client: httpx.Client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def check_private(self) -> None:
        result = self.client.get(f"bucket/{self.bucket}")
        result.raise_for_status()
        if result.json().get("public") is not False:
            raise Problem(503, "storage_unavailable")

    def create(self, key: UUID, upload: Upload) -> None:
        self.check_private()
        upload.body.seek(0)
        result = self.client.post(
            f"object/{self.bucket}/{key}",
            content=iter(lambda: upload.body.read(CHUNK), b""),
            headers={
                "Content-Type": upload.media_type,
                "Content-Length": str(upload.size),
                "x-upsert": "false",
            },
        )
        # Storage can report an existing key as 400 or 409. Verify the exact
        # bytes independently after any such uncertain create result.
        if result.status_code not in {400, 409}:
            result.raise_for_status()

    def verify(self, key: UUID, upload: Upload) -> None:
        with self.client.stream(
            "GET", f"object/authenticated/{self.bucket}/{key}"
        ) as result:
            result.raise_for_status()
            verify_chunks(result.iter_bytes(CHUNK), upload)

    def remove(self, key: UUID) -> None:
        self.client.request(
            "DELETE", f"object/{self.bucket}", json={"prefixes": [str(key)]}
        ).raise_for_status()
