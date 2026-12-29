"""Synthetic, quiescent rehearsal only, never opens a hosted store."""

import hashlib
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from uuid import UUID

from veridex.api.showcase_groq import Quota


def copy_verified(
    source: Path, dest: Path, records: list[tuple[UUID, str, int]]
) -> int:
    if not records or source.is_symlink():
        raise ValueError("Missing inventory")
    dest.mkdir(mode=0o700)
    for key, digest, size in records:
        name = str(UUID(str(key)))
        with os.fdopen(
            os.open(source / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as file:
            meta = os.fstat(file.fileno())
            if not stat.S_ISREG(meta.st_mode) or size < 1 or size != meta.st_size:
                raise ValueError("Invalid source")
            with (dest / name).open("xb") as out:
                while chunk := file.read(65536):
                    out.write(chunk)
        with (dest / name).open("rb") as restored:
            if hashlib.file_digest(restored, "sha256").hexdigest() != digest:
                raise ValueError("Corrupt copy")
    return len(records)


def quota_drill(directory: Path) -> None:
    source = directory / "mock-quota.sqlite"
    restored = directory / "restored-quota.sqlite"
    if source.exists() or restored.exists() or not Quota(source).reserve(1000, now=100):
        raise RuntimeError("Reservation failed")
    with (
        closing(sqlite3.connect(source)) as db,
        closing(sqlite3.connect(restored)) as target,
    ):
        db.backup(target)
        if target.execute("PRAGMA integrity_check").fetchall() != [
            ("ok",)
        ] or target.execute("SELECT at,tokens FROM reservations").fetchall() != [
            (100, 1000)
        ]:
            raise RuntimeError("Reservation mismatch")
    if Quota(restored).reserve(7000, now=101):
        raise RuntimeError("Restored minute limit lost")
    if not Quota(restored).reserve(7000, now=162):
        raise RuntimeError("Restored quota unusable")
