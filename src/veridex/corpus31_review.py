"""Verify an independently completed M31 review record; never generate approval."""

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from veridex.corpus31 import RELEASE


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: Literal["m31-independent-review-v1"]
    reviewer: str = Field(min_length=3, max_length=120)
    reviewed_on: str
    sources_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    labels_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    project_group_isolation: Literal[True]
    version_and_scan_relationships: Literal[True]
    exact_labels_and_locators: Literal[True]
    privacy_and_provenance: Literal[True]


def verify(path: Path, release: Path = RELEASE) -> None:
    review = Review.model_validate_json(path.read_bytes())
    if not review.reviewer.strip() or review.reviewer.strip().casefold() in {
        "pending",
        "placeholder",
        "assistant",
        "chatgpt",
        "unknown",
    }:
        raise ValueError("Independent reviewer identity required")
    if date.fromisoformat(review.reviewed_on) > date.today():
        raise ValueError("Review date is in the future")
    for filename, wanted in (
        ("synthetic-records.json", review.sources_sha256),
        ("extraction-labels.json", review.labels_sha256),
    ):
        if hashlib.sha256((release / filename).read_bytes()).hexdigest() != wanted:
            raise ValueError("Review refers to a different dataset version")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    args = parser.parse_args()
    verify(args.review)
    print(
        json.dumps(
            {
                "review_record_valid": True,
                "note": "Record integrity checked; independent reviewer attestation must also be reviewed.",
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
