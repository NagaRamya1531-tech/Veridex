import hashlib
import json
import math
import os
import stat
import subprocess
import sys
import time
from io import BufferedReader
from pathlib import Path
from tempfile import TemporaryDirectory

from psycopg.conninfo import conninfo_to_dict
from pydantic import ValidationError

from veridex.ingestion.files import FORMATS
from veridex.processing.worker import Claim, Outcome, Queue, log

from .contracts import Email, Extraction, Format, Page
from .isolation import run_parser
from .parsers import MAX_INPUT, MAX_OUTPUT, PROFILE

FORMATS_BY_TYPE: dict[str, Format] = {
    FORMATS[".pdf"][0]: "pdf",
    FORMATS[".eml"][0]: "eml",
    FORMATS[".xlsx"][0]: "xlsx",
    FORMATS[".pptx"][0]: "pptx",
    FORMATS[".docx"][0]: "docx",
}


def local_database(dsn: str) -> bool:
    config = conninfo_to_dict(dsn)
    host = str(config.get("host") or "")
    # Require an explicit local endpoint and forbid a separate routing address.
    return (
        "hostaddr" not in config
        and (host in {"localhost", "127.0.0.1", "::1"} or host.startswith("/"))
        and "," not in host
        and not config.get("service")
    )


class ExtractionQueue(Queue):
    original_root: Path

    def claim(self, lease_seconds: int) -> Claim | None:
        with self.pool.connection() as db:
            row = db.execute(
                "SELECT * FROM veridex.claim_extraction(%s,%s)",
                (self.worker_id, lease_seconds),
            ).fetchone()
            return Claim(*row) if row else None

    def process(self, claim: Claim, deadline: float) -> tuple[Outcome, str | None]:
        started = time.monotonic()
        with self.pool.connection(timeout=deadline) as db:
            row = db.execute(
                "SELECT * FROM veridex.extraction_input(%s,%s,%s)",
                (claim.job_id, self.worker_id, claim.token),
            ).fetchone()
        if row is None:
            return "clearance_denied", None
        key, digest, size, media_type, corpus, document, vers, asset = row
        fmt = FORMATS_BY_TYPE.get(media_type)
        if fmt is None:
            return "unsupported_extraction", None
        if size > MAX_INPUT:
            return "permanent_failure", None
        with TemporaryDirectory(prefix="veridex-parser-") as directory:
            root = Path(directory)
            source = root / f"input.{fmt}"
            output = root / "artifact.json"
            try:
                if not self._copy_verified(key, source, size, digest):
                    return "permanent_failure", None
                remaining = deadline - (time.monotonic() - started)
                if remaining <= 0:
                    return "deadline_exceeded", None
                run_parser(
                    [
                        sys.executable,
                        "-I",
                        "-m",
                        "veridex.extraction",
                        fmt,
                        str(source),
                        str(output),
                    ],
                    root,
                    remaining,
                )
                if output.stat().st_size > MAX_OUTPUT:
                    return "permanent_failure", None
                extraction = Extraction.model_validate_json(output.read_bytes())
            except subprocess.TimeoutExpired:
                return "deadline_exceeded", None
            except subprocess.CalledProcessError as exc:
                # A fixed numeric status and job trace are safe diagnostics.
                # Do not log subprocess output, paths, content or exception text.
                log(
                    "extraction_parser_failed",
                    job_id=str(claim.job_id),
                    trace_id=str(claim.trace),
                    format=fmt,
                    exit_code=exc.returncode,
                )
                return "permanent_failure", None
            except ValidationError:
                log(
                    "extraction_contract_invalid",
                    job_id=str(claim.job_id),
                    trace_id=str(claim.trace),
                    format=fmt,
                )
                return "permanent_failure", None
            except OSError:
                return "temporary_failure", None
        if (
            extraction.format != fmt
            or "grid" in extraction.toolchain
            or not valid_elements(extraction)
        ):
            return "permanent_failure", None
        if fmt == "pdf":
            for item in extraction.elements:
                if item.kind != "page" or not isinstance(item.locator, Page):
                    continue
                reason = item.metadata.get("retry_reason")
                outcome = item.metadata.get("retry_outcome")
                if reason in (
                    "ocr_unavailable",
                    "table_geometry_failed",
                ) and outcome in ("failed", "recovered"):
                    log(
                        "extraction_page_retry",
                        job_id=str(claim.job_id),
                        trace_id=str(claim.trace),
                        page=item.locator.page,
                        reason=reason,
                        outcome=outcome,
                    )
        if extraction.completeness != "complete":
            return "partial_extraction", None
        envelope = json.dumps(
            {
                **extraction.model_dump(mode="json"),
                "corpus_id": str(corpus),
                "document_id": str(document),
                "version_id": str(vers),
                "asset_id": str(asset),
                "source_sha256": digest,
                "configuration_revision": PROFILE,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        if len(envelope.encode()) > MAX_OUTPUT:
            return "permanent_failure", None
        remaining = deadline - (time.monotonic() - started)
        if remaining <= 0:
            return "deadline_exceeded", None
        with self.pool.connection(timeout=remaining) as db, db.transaction():
            db.execute(
                "SELECT set_config('statement_timeout',%s,true)",
                (str(max(1, int(remaining * 1000))),),
            )
            published = db.execute(
                "SELECT veridex.publish_extraction(%s,%s,%s,%s,%s)",
                (
                    claim.job_id,
                    self.worker_id,
                    claim.token,
                    hashlib.sha256(envelope.encode()).hexdigest(),
                    envelope,
                ),
            ).fetchone()
        assert published is not None
        if published[0] == "invalid":
            return "permanent_failure", None
        return "verified", str(published[0])

    def _copy_verified(
        self, key: object, target: Path, size: int, expected: str
    ) -> bool:
        file = os.open(
            self.original_root / str(key), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
        digest = hashlib.sha256()
        count = 0
        with (
            BufferedReader(os.fdopen(file, "rb", buffering=0)) as stream,
            target.open("xb") as staged,
        ):
            if not stat.S_ISREG(os.fstat(file).st_mode):
                return False
            while chunk := stream.read(65536):
                count += len(chunk)
                if count > size:
                    return False
                digest.update(chunk)
                staged.write(chunk)
        return count == size and digest.hexdigest() == expected


def valid_elements(artifact: Extraction) -> bool:
    if not 0 <= artifact.covered <= artifact.expected or not artifact.elements:
        return False
    for index, element in enumerate(artifact.elements):
        if element.locator.kind != artifact.format:
            return False
        if isinstance(element.locator, Email) and (
            element.locator.message_id != artifact.metadata.get("message_id")
            or element.locator.thread_id != artifact.metadata.get("thread_id")
        ):
            return False
        if element.parent is not None and not 0 <= element.parent < index:
            return False
        if (
            isinstance(element.locator, Page)
            and element.locator.page > artifact.expected
        ):
            return False
        anchor = (
            element.locator.attachment_anchor
            if isinstance(element.locator, Email)
            else element.locator
        )
        box = anchor.box if isinstance(anchor, Page) else None
        for bounds in [box, *(cell.box for cell in element.cells)]:
            if bounds is not None and (
                not all(math.isfinite(value) for value in bounds)
                or bounds[2] <= bounds[0]
                or bounds[3] <= bounds[1]
            ):
                return False
    return True
