"""Import a bounded, locally exported *synthetic* mailbox through the normal upload API.

Registration is incremental and durable through the server's existing idempotency
registry. No provider credentials, remote mail APIs, deletion, or private inbox access.
"""

import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
from uuid import UUID

import httpx

from veridex.ingestion.contracts import Metadata, Problem, Receipt
from veridex.ingestion.email import MAX_MESSAGE_BYTES, MailMessage, parse_email

MAX_MESSAGES = 100


def message_key(mailbox: str, message_id: str) -> str:
    return (
        "m18-"
        + hashlib.sha256(
            json.dumps([mailbox, message_id], separators=(",", ":")).encode()
        ).hexdigest()
    )


def import_metadata(mail: MailMessage, key: str) -> Metadata:
    return Metadata(
        title="Email · " + mail.subject[:180], source_reference="m18-local-email:" + key
    )


def read_export(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise Problem(422, "invalid_email_export")
        raw = source.read(MAX_MESSAGE_BYTES + 1)
    if len(raw) > MAX_MESSAGE_BYTES:
        raise Problem(413, "email_size_limit")
    return raw


def sync_export(
    client: httpx.Client, directory: Path, corpus: UUID, mailbox: str
) -> list[Receipt]:
    if not mailbox.strip() or len(mailbox) > 128:
        raise ValueError("invalid mailbox identifier")
    if (
        client.base_url.scheme != "http"
        or client.base_url.host != "127.0.0.1"
        or client.base_url.path != "/"
        or client.base_url.username
        or client.base_url.password
    ):
        raise ValueError("mailbox import requires the local demo API")
    files = sorted(directory.glob("*.eml"))
    if not 0 < len(files) <= MAX_MESSAGES:
        raise Problem(422, "email_export_count_limit")
    # Validate all input identities and reject same-ID/different-byte conflicts
    # before any registration. Exact duplicate files in the same export collapse.
    staged: dict[str, tuple[Path, str]] = {}
    for path in files:
        raw = read_export(path)
        mail = parse_email(raw)
        key = message_key(mailbox, mail.message_id)
        digest = hashlib.sha256(raw).hexdigest()
        previous = staged.get(key)
        if previous is not None and previous[1] != digest:
            raise Problem(409, "email_message_conflict")
        if previous is None:
            staged[key] = (path, digest)
    receipts = []
    for key, (path, digest) in staged.items():
        raw = read_export(path)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise Problem(409, "email_export_changed")
        mail = parse_email(raw)
        metadata = import_metadata(mail, key)
        response = client.post(
            "/v1/documents",
            headers={"Idempotency-Key": key, "X-Demo-Synthetic": "confirmed"},
            files={"file": (key + ".eml", raw, "message/rfc822")},
            data={"corpus_id": str(corpus), "metadata": metadata.model_dump_json()},
            follow_redirects=False,
        )
        if response.status_code != 202:
            raise Problem(response.status_code, "email_registration_failed")
        receipts.append(Receipt.model_validate_json(response.content))
    return receipts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--corpus", type=UUID, required=True)
    parser.add_argument("--mailbox", required=True)
    parser.add_argument("--confirm-synthetic", action="store_true", required=True)
    args = parser.parse_args()
    # Only the existing local-demo identity is accepted in this milestone.
    role = os.environ.get("VERIDEX_DEMO_ROLE", "owner")
    if role not in {"owner", "editor"}:
        parser.error("select authorized local demo owner or editor")
    try:
        with httpx.Client(
            base_url=args.url,
            headers={"Authorization": f"Bearer {role}"},
            trust_env=False,
            timeout=60,
        ) as client:
            receipts = sync_export(client, args.directory, args.corpus, args.mailbox)
    except (Problem, httpx.HTTPError, ValueError, OSError):
        print(
            "Mailbox registration stopped; correct input/authorization and retry safely."
        )
        return 1
    print(
        f"Accepted or previously registered {len(receipts)} distinct messages; approval remains required."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
