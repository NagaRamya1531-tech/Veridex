"""Operator-only, generated Meridian fixtures. No admin or provider credential."""

import argparse
import json
import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import UUID

import demo_pipeline
import httpx

from veridex.ingestion.contracts import Metadata, Receipt
from veridex.ingestion.email import parse_email
from veridex.mailbox import import_metadata, message_key


@dataclass(frozen=True)
class Fixture:
    path: Path
    metadata: Metadata
    digest: str
    key: str
    mime: str
    revision: bool = False


def generated(root: Path) -> list[Fixture]:
    files = []
    for title, path in demo_pipeline.fixtures(root):
        digest = sha256(path.read_bytes()).hexdigest()
        files.append(
            Fixture(
                path,
                Metadata(
                    title=title,
                    project="PRJ-001",
                    source_reference="M21 synthetic Meridian v1/" + path.name,
                ),
                digest,
                "m21-seed-" + digest,
                "application/octet-stream",
                path.name == "contract-v2.docx",
            )
        )
    for path in demo_pipeline.email_fixtures(root):
        raw = path.read_bytes()
        mail = parse_email(raw)
        key = message_key(demo_pipeline.MAILBOX, mail.message_id)
        files.append(
            Fixture(
                path,
                import_metadata(mail, key),
                sha256(raw).hexdigest(),
                key,
                "message/rfc822",
            )
        )
    return files


def register(
    client: httpx.Client, fixture: Fixture, corpus: UUID, document: UUID | None
) -> Receipt:
    if fixture.revision != (document is not None):
        raise ValueError(
            "A revision requires the prior document ID, and only a revision."
        )
    raw = fixture.path.read_bytes()
    if sha256(raw).hexdigest() != fixture.digest or len(raw) > 1048576:
        raise ValueError("Generated fixture changed or exceeds the showcase limit.")
    path = f"/v1/documents/{document}/versions" if document else "/v1/documents"
    result = client.post(
        path,
        headers={"Idempotency-Key": fixture.key},
        files={"file": (fixture.path.name, raw, fixture.mime)},
        data={"corpus_id": str(corpus), "metadata": fixture.metadata.model_dump_json()},
    )
    if result.status_code != 202:
        raise RuntimeError(f"Fixture registration failed: HTTP {result.status_code}")
    return Receipt.model_validate_json(result.content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="Generated fixture filename from the manifest")
    parser.add_argument("--url")
    parser.add_argument("--corpus", type=UUID)
    parser.add_argument("--document", type=UUID)
    parser.add_argument("--confirm-synthetic", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="veridex-cloud-fixture-") as directory:
        fixtures = generated(Path(directory))
        if not args.file:
            print(
                json.dumps(
                    [
                        {
                            "file": f.path.name,
                            "title": f.metadata.title,
                            "sha256": f.digest,
                            "revision": f.revision,
                        }
                        for f in fixtures
                    ],
                    indent=2,
                )
            )
            return
        token = os.environ.get("VERIDEX_SHOWCASE_ACCESS_TOKEN")
        url = urlsplit(args.url or "")
        if (
            not args.confirm_synthetic
            or not token
            or not args.corpus
            or url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.path
            or url.query
            or url.fragment
        ):
            parser.error(
                "Upload requires explicit HTTPS origin, corpus, verified token and synthetic confirmation."
            )
        selected = next((f for f in fixtures if f.path.name == args.file), None)
        if not selected:
            parser.error("Not a generated fixture.")
        with httpx.Client(
            base_url=args.url,
            headers={"Authorization": "Bearer " + token},
            timeout=30,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            receipt = register(client, selected, args.corpus, args.document)
        print(
            json.dumps(
                {
                    "file": selected.path.name,
                    "sha256": selected.digest,
                    "receipt": receipt.model_dump(mode="json"),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
