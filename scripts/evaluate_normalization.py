"""Measure the local M4-to-M5 mapping on verified Meridian development files."""

import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from veridex.datasets.contracts import Manifest
from veridex.extraction.contracts import Extraction
from veridex.extraction.isolation import run_parser
from veridex.normalization.mapping import normalize, serialize, validate_evidence

CASES = {
    "horizon-report",
    "agreement-scan",
    "budget-q3",
    "budget-revised",
    "q3-review",
    "policy",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    manifest = Manifest.model_validate_json(
        Path("datasets/releases/v0.1.0/manifest.json").read_bytes()
    )
    cases = [item for item in manifest.assets if item.asset_id in CASES]
    if len(cases) != len(CASES):
        raise ValueError("missing development fixture")
    for item in cases:
        original = (args.root / item.path).resolve(strict=True)
        with original.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != item.sha256 or item.rights.local_use != "approved":
            raise ValueError("source verification failed")
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            output = directory / "artifact.json"
            run_parser(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "veridex.extraction",
                    "pdf" if item.format == "scan" else item.format,
                    str(original),
                    str(output),
                ],
                directory,
                120,
            )
            extraction = Extraction.model_validate_json(output.read_bytes())
        ids = {
            key: str(uuid5(NAMESPACE_URL, f"veridex:m5:{key}:{value}"))
            for key, value in {
                "corpus_id": item.corpus_id,
                "document_id": item.document_id,
                "version_id": item.version_id,
                "asset_id": item.asset_id,
            }.items()
        }
        body = json.dumps(
            {
                **extraction.model_dump(mode="json"),
                **ids,
                "source_sha256": digest,
                "configuration_revision": "m4-baseline-v1",
            }
        ).encode()
        source_id = uuid5(NAMESPACE_URL, f"veridex:m5:extraction:{item.asset_id}")
        checksum = hashlib.sha256(body).hexdigest()
        start = time.perf_counter()
        document = normalize(body, source_id, checksum)
        validate_evidence(document)
        encoded = serialize(document)
        elapsed = time.perf_counter() - start
        assert serialize(normalize(body, source_id, checksum)) == encoded
        source_cells = sum(len(element.cells) for element in extraction.elements)
        canonical_cells = sum(
            len(element.table.cells)
            for element in document.version.elements
            if element.table is not None
        )
        print(
            json.dumps(
                {
                    "asset": item.asset_id,
                    "format": item.format,
                    "coverage": document.version.completeness,
                    "locators": sum(
                        original.locator == canonical.evidence.anchor
                        for original, canonical in zip(
                            extraction.elements, document.version.elements, strict=True
                        )
                    ),
                    "elements": len(extraction.elements),
                    "source_cells": source_cells,
                    "canonical_cells": canonical_cells,
                    "artifact_bytes": len(encoded),
                    "normalize_ms": round(elapsed * 1000, 2),
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
