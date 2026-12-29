"""External operator command. No API route or new database grants."""

import argparse
import os
import sys
from uuid import UUID

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    owner: UUID
    document: UUID
    version: UUID
    artifact: UUID
    previous: UUID | None
    original_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    artifact_sha256: str = Field(pattern="^[0-9a-f]{64}$")


def advances(db: psycopg.Connection, document: UUID, version: UUID) -> bool:
    return (
        db.execute(
            """SELECT 1 FROM veridex.document_versions candidate
           WHERE candidate.id=%s AND candidate.document_id=%s AND NOT EXISTS (
              SELECT 1 FROM veridex.current_canonical_publications c
              JOIN veridex.canonical_publications p ON p.id=c.publication_id
              JOIN veridex.canonical_artifacts a ON a.id=p.artifact_id
              JOIN veridex.document_versions old ON old.id=a.version_id
              WHERE c.document_id=candidate.document_id AND old.ordinal>=candidate.ordinal
           )""",
            (version, document),
        ).fetchone()
        is not None
    )


def approve(db: psycopg.Connection, review: Decision) -> bool:
    with db.transaction():
        if db.execute("SHOW transaction_isolation").fetchone() != ("read committed",):
            return False
        db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s::uuid::text,49315))",
            (review.document,),
        )
        if not advances(db, review.document, review.version):
            return False
        row = db.execute(
            """INSERT INTO veridex.canonical_approvals
            (artifact_id,artifact_sha256,actor_id,previous_publication)
            SELECT a.id,a.sha256,d.owner_id,c.publication_id
            FROM veridex.canonical_artifacts a
            JOIN veridex.documents d ON d.id=a.document_id
            JOIN veridex.production_principals p ON p.actor_id=d.owner_id AND p.enabled
            JOIN veridex.processing_jobs j ON j.id=a.job_id AND j.version_id=a.version_id
              AND j.document_id=a.document_id AND j.stage='normalize_document' AND j.status='succeeded'
            JOIN veridex.cloud_synthetic_assets s ON s.asset_id=j.asset_id
              AND s.sha256=j.sha256 AND s.revoked_at IS NULL
            LEFT JOIN veridex.current_canonical_publications c ON c.document_id=d.id
            WHERE a.id=%(artifact)s AND d.owner_id=%(owner)s AND d.id=%(document)s
              AND a.version_id=%(version)s AND j.sha256=%(original_sha256)s
              AND a.sha256=%(artifact_sha256)s
              AND encode(sha256(convert_to(a.payload,'UTF8')),'hex')=a.sha256
              AND c.publication_id IS NOT DISTINCT FROM %(previous)s::uuid
              AND veridex.canonical_approver(d.id,d.owner_id)
              AND veridex.job_eligible(j)
              AND NOT EXISTS (SELECT 1 FROM veridex.canonical_approvals g WHERE g.artifact_id=a.id)
            ON CONFLICT DO NOTHING RETURNING id""",
            review.model_dump(),
        ).fetchone()
        return row is not None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-reviewed", required=True, action="store_true")
    parser.parse_args()
    try:
        data = sys.stdin.buffer.read(4097)
        if len(data) > 4096:
            return 2
        review = Decision.model_validate_json(data)
        with psycopg.connect(
            os.environ["VERIDEX_OPERATOR_DSN"], connect_timeout=10
        ) as db:
            if not approve(db, review):
                return 1
    except (KeyError, ValidationError, psycopg.Error):
        return 2
    print("Canonical approval recorded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
