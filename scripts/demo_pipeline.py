"""Meridian-only local operator. No production entry points import this module."""

import json
import runpy
from email import policy
from email.message import EmailMessage
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from psycopg import Connection, OperationalError
from psycopg_pool import ConnectionPool, PoolTimeout
from qdrant_client import QdrantClient
from tiktoken import Encoding

from veridex.chunking.contracts import ChunkingConfig, stable_bytes
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.chunking.worker import ChunkQueue
from veridex.embeddings.contracts import EmbeddingConfiguration
from veridex.embeddings.worker import EmbeddingQueue
from veridex.extraction.worker import ExtractionQueue
from veridex.indexing import publish
from veridex.ingestion.contracts import Metadata, Target
from veridex.ingestion.email import parse_email
from veridex.ingestion.files import inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore
from veridex.mailbox import import_metadata, message_key
from veridex.normalization.worker import CanonicalQueue
from veridex.processing.worker import Queue, retry_delay_ms

Pool = ConnectionPool[Connection[Any]]
CORPUS = uuid5(NAMESPACE_URL, "veridex:meridian:m16")
ROLES = {
    name: uuid5(CORPUS, name) for name in ("owner", "editor", "reader", "outsider")
}
CONTRACT = "CTR-044 supplier agreement"
BUDGET = "PRJ-001 quarterly utilization"


def fixtures(root: Path) -> list[tuple[str, Path]]:
    gen = runpy.run_path("scripts/generate_meridian.py")
    data = json.loads(
        Path("datasets/sources/meridian/v1/business_records.json").read_text()
    )
    manifest = json.loads(Path("datasets/releases/v0.1.0/manifest.json").read_text())
    root.mkdir(exist_ok=True)
    workbook = root / "horizon-budget-revised.xlsx"
    gen["workbook"](workbook, data, True)
    asset = next(
        a for a in manifest["assets"] if a["path"] == "meridian/" + workbook.name
    )
    if (
        asset["rights"]["local_use"] != "approved"
        or asset["approval"] != "approved"
        or sha256(workbook.read_bytes()).hexdigest() != asset["sha256"]
    ):
        raise ValueError("Meridian workbook provenance mismatch")
    files = [("Capital budget • October revision", workbook)]
    for name, title, body in [
        (
            "contract-v1",
            CONTRACT,
            "Contract CTR-044 | Project PRJ-001 | Approved\n2. Contract ceiling: USD 850,000.00",
        ),
        (
            "contract-v2",
            CONTRACT,
            "Contract CTR-044 | Project PRJ-001 | Approved\n1. Supplier: Harborline Ride Systems\n2. Contract ceiling: USD 900,000.00\n3. Notice: 30 calendar days before termination.",
        ),
        (
            "utilization",
            BUDGET,
            """Reporting period: July 1 - September 30, 2026 | Currency: USD
FIN-PRJ001-2026Q3 1.0 Approved October 15, 2026
2. Financial position
Metric Amount / value
Approved baseline budget $5,000,000
Cumulative expenditure through Q2 $2,100,000
Q3 expenditure $1,100,000
Cumulative expenditure through Q3 $3,200,000
Remaining approved baseline budget $1,800,000
Budget utilization 64%""",
        ),
        ("invoice", "Supplier invoice", "Invoice INV-072 total: USD 8,000.00"),
        ("ledger", "Invoice ledger", "Invoice INV-072 total: USD 9,000.00"),
    ]:
        path = root / (name + ".docx")
        doc = gen["Document"]()
        doc.core_properties.created = doc.core_properties.modified = gen["STAMP"]
        doc.core_properties.author = data["organization"]
        doc.add_paragraph(body)
        doc.save(path)
        gen["canonical_office"](path)
        files.append((title, path))
    for name, title, line in [
        (
            "schedule",
            "Project schedule",
            "MS-014 Integrated ride safety review is due November 20, 2026.",
        ),
        (
            "procurement",
            "Procurement register",
            "Restricted bid reference PO-822. Purchasing contact pending.",
        ),
        (
            "scope",
            "Statement of work",
            "SOW-021 includes ride safety integration. Delivery date unconfirmed.",
        ),
        (
            "change",
            "Contract amendment",
            "CTR-044 amendment A increases the ceiling from USD 850,000 to USD 900,000.",
        ),
        (
            "policy",
            "Capital change policy",
            "POL-006 requires Finance Director approval above USD 250,000.",
        ),
        (
            "financial",
            "Project financial report",
            "September 2026 posted expenditure was USD 350,000 for PRJ-001.",
        ),
    ]:
        path = root / (name + ".pdf")
        gen["pdf_pages"](path, data["organization"], [(title, [line])])
        files.append((title, path))
    (root / "manifest.json").write_text(
        json.dumps(
            [
                {
                    "file": p.name,
                    "title": title,
                    "sha256": sha256(p.read_bytes()).hexdigest(),
                    "source": "Meridian v1 + synthetic demo_pipeline v1",
                    "local_use": "approved",
                }
                for title, p in files
            ],
            indent=2,
        )
    )
    return files


def approve(admin: Connection, version: UUID, actor: UUID) -> bool:
    """Bind owner consent to the artifact digest and prior publication."""
    with admin.transaction():
        admin.execute("SET LOCAL ROLE veridex_app")
        admin.execute("SELECT set_config('veridex.actor',%s,true)", (str(actor),))
        visible = admin.execute(
            """SELECT 1 FROM veridex.document_versions v
            JOIN veridex.documents d ON d.id=v.document_id
            WHERE v.id=%s AND d.owner_id=veridex.actor() AND d.corpus_id=%s""",
            (version, CORPUS),
        ).fetchone()
        if not visible:
            return False
        admin.execute("RESET ROLE")
        return bool(
            admin.execute(
                """INSERT INTO veridex.canonical_approvals
            (artifact_id,artifact_sha256,actor_id,previous_publication)
            SELECT a.id,a.sha256,%s,c.publication_id FROM veridex.canonical_artifacts a
            LEFT JOIN veridex.current_canonical_publications c USING(document_id)
            WHERE a.version_id=%s AND veridex.canonical_approver(a.document_id,%s)
            AND NOT EXISTS (SELECT 1 FROM veridex.canonical_approvals WHERE artifact_id=a.id)
            ON CONFLICT DO NOTHING RETURNING id""",
                (actor, version, actor),
            ).fetchone()
        )


STAGES = [
    ("verify_registration", "local_metadata", None),
    ("extract_document", "local_extraction", "m4-baseline-v1"),
    ("normalize_document", "local_normalization", "m5-v1"),
    ("publish_document", "local_normalization", "m5-v1"),
    ("chunk_document", "local_chunking", "m6-v1"),
    ("embed_chunk_set", "local_fake_embeddings", "m7-v1"),
]


def schedule(admin: Connection) -> None:
    """One local scheduler. Job and immutable request commit together."""
    rows = admin.execute(
        """SELECT j.asset_id,j.sha256,j.document_id,j.version_id,
       jsonb_object_agg(j.stage,j.status) FROM veridex.processing_jobs j
       WHERE j.corpus_id=%s GROUP BY 1,2,3,4
       HAVING NOT bool_or(j.stage='embed_chunk_set')""",
        (CORPUS,),
    ).fetchall()
    for asset, digest, doc, version, states in rows:
        for stage, scope, revision in STAGES:
            if states.get(stage) == "succeeded":
                continue
            if (
                stage == "publish_document"
                and not admin.execute(
                    """SELECT 1 FROM veridex.canonical_artifacts a
                 JOIN veridex.canonical_approvals r ON r.artifact_id=a.id
                 WHERE a.version_id=%s AND r.revoked_at IS NULL""",
                    (version,),
                ).fetchone()
            ):
                break
            with admin.transaction():
                admin.execute(
                    """INSERT INTO veridex.development_clearances
                (asset_id,sha256,stage,execution_scope,approval_reference,configuration_revision)
                VALUES (%s,%s,%s,%s,'M16 synthetic local processing',%s) ON CONFLICT DO NOTHING""",
                    (asset, digest, stage, scope, revision),
                )
                if stage in states:
                    break
                row = admin.execute(
                    """INSERT INTO veridex.processing_jobs
                 (asset_id,sha256,document_id,version_id,corpus_id,stage)
                 VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (asset, digest, doc, version, CORPUS, stage),
                ).fetchone()
                assert row
                if stage == "chunk_document":
                    config = ChunkingConfig()
                    admin.execute(
                        """INSERT INTO veridex.chunk_requests
                    SELECT %s,p.id,a.sha256,%s,%s FROM veridex.canonical_publications p
                    JOIN veridex.canonical_artifacts a ON a.id=p.artifact_id
                    WHERE a.version_id=%s""",
                        (
                            row[0],
                            stable_bytes(config).decode(),
                            config.fingerprint,
                            version,
                        ),
                    )
                elif stage == "embed_chunk_set":
                    cfg = EmbeddingConfiguration()
                    admin.execute(
                        """INSERT INTO veridex.embedding_requests
                    SELECT %s,s.id,s.sha256,%s,%s FROM veridex.chunk_sets s
                    JOIN veridex.processing_jobs j ON j.id=s.job_id WHERE j.version_id=%s""",
                        (row[0], stable_bytes(cfg).decode(), cfg.fingerprint, version),
                    )
            break


@cache
def tokenizer() -> Encoding:
    return load_tokenizer(VOCAB_PATH)


def process(admin: Connection, worker: Pool, root: Path, index: QdrantClient) -> None:
    extractor = ExtractionQueue(worker)
    extractor.original_root = root / "originals"
    chunker = ChunkQueue(worker)
    embedder = EmbeddingQueue(worker)
    embedder.encoder = chunker.encoder = tokenizer()
    canonical = CanonicalQueue(worker)
    for queue in (Queue(worker), extractor, canonical, canonical, chunker, embedder):
        schedule(admin)
        queue.maintain()
        claim = queue.claim(60)
        if not claim:
            continue
        if not queue.verify_registration(claim, 30):
            queue.finish(claim, "clearance_denied")
            continue
        try:
            outcome, committed = queue.process(claim, 30)
        except (OperationalError, PoolTimeout, OSError):
            queue.finish(claim, "temporary_failure", retry_delay_ms(claim.attempt))
            continue
        except ValueError:
            queue.finish(claim, "permanent_failure")
            continue
        if not committed:
            queue.finish(claim, outcome, retry_delay_ms(claim.attempt))
    for key, digest, previous in admin.execute(
        """SELECT e.id,e.sha256,i.embedding_id
        FROM veridex.embedding_sets e JOIN veridex.processing_jobs j ON j.id=e.job_id
        JOIN veridex.chunk_sets s ON s.id=e.chunk_set_id
        JOIN veridex.current_canonical_publications p ON p.publication_id=s.publication_id
        LEFT JOIN veridex.index_publications i ON i.document_id=j.document_id
        WHERE j.corpus_id=%s AND i.embedding_id IS DISTINCT FROM e.id""",
        (CORPUS,),
    ).fetchall():
        with admin.transaction():
            admin.execute(
                "INSERT INTO veridex.local_index_grants (embedding_id,sha256) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (key, digest),
            )
            admin.execute("SET LOCAL ROLE veridex_indexer")
            publish(admin, index, key, previous=previous)


def seed(
    admin: Connection, app: Pool, worker: Pool, root: Path, index: QdrantClient
) -> None:
    admin.execute("""CREATE TABLE IF NOT EXISTS veridex.demo_seed
       (revision integer PRIMARY KEY)""")
    if admin.execute("SELECT 1 FROM veridex.demo_seed WHERE revision=1").fetchone():
        return
    original = root / "originals"
    original.mkdir(exist_ok=True)
    admin.execute(
        """INSERT INTO veridex.corpora VALUES (%s,'Meridian • Project Horizon','local')
        ON CONFLICT DO NOTHING""",
        (CORPUS,),
    )
    for role, actor in ROLES.items():
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (CORPUS, actor, role in {"owner", "editor"}),
        )
    documents: dict[str, UUID] = {}
    for title, path in fixtures(root / "fixtures"):
        with path.open("rb") as stream:
            upload = inspect_upload(
                stream, path.name, "application/octet-stream", 1048576
            )
            receipt = Registry(app).receipt(
                ROLES["owner"],
                Target(corpus_id=CORPUS, document_id=documents.get(title)),
                Metadata(
                    title=title,
                    project="PRJ-001",
                    source_reference="M16 synthetic v1/" + path.name,
                ),
                upload,
                "m16-seed-" + path.name,
                "local",
                "local",
                LocalStore(original),
            )
        documents[title] = receipt.document_id
        for role in ("editor", "reader"):
            if title == "Procurement register" and role == "reader":
                continue
            admin.execute(
                "INSERT INTO veridex.document_grants VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (receipt.document_id, ROLES[role], role == "editor"),
            )
        process(admin, worker, root, index)
        approve(admin, receipt.version_id, ROLES["owner"])
        process(admin, worker, root, index)
        if not admin.execute(
            """SELECT 1 FROM veridex.processing_jobs WHERE version_id=%s
                AND stage='embed_chunk_set' AND status='succeeded'""",
            (receipt.version_id,),
        ).fetchone():
            raise RuntimeError(f"Seed pipeline incomplete for {path.name}")
    if admin.execute(
        "SELECT count(*) FROM veridex.index_publications WHERE document_id=ANY(%s)",
        (list(documents.values()),),
    ).fetchone() != (len(documents),):
        raise RuntimeError("Incomplete seed index")
    admin.execute("INSERT INTO veridex.demo_seed VALUES (1)")


MAILBOX = "meridian-project-horizon-v1"
EMAIL_SUBJECT = "Horizon ventilation inspection"
RESTRICTED_EMAIL_SUBJECT = "Horizon restricted contingency"


def email_fixtures(root: Path) -> list[Path]:
    directory = root / "mailbox"
    directory.mkdir(exist_ok=True)
    gen = runpy.run_path("scripts/generate_meridian.py")
    attachment = root / "inspection-note.pdf"
    gen["pdf_pages"](
        attachment,
        "Meridian Resorts & Entertainment",
        [
            (
                "Inspection note",
                [
                    "LANTERN-905 ventilation inspection is scheduled for November 23, 2026."
                ],
            )
        ],
    )
    messages = []
    for number, subject, text in [
        (
            1,
            EMAIL_SUBJECT,
            "Facilities confirmed ZEPHYR-427 preparatory work. See the attached inspection note.",
        ),
        (
            2,
            RESTRICTED_EMAIL_SUBJECT,
            "NIGHTFALL-512 private contingency is reserved for authorized project managers.",
        ),
    ]:
        msg = EmailMessage(policy=policy.SMTP)
        msg["Message-ID"] = f"<horizon-{number}@meridian.example.invalid>"
        msg["From"] = "Facilities <facilities@meridian.example.invalid>"
        msg["To"] = "Project <project@meridian.example.invalid>"
        msg["Date"] = f"{18 + number} Nov 2026 12:00:00 +0000"
        msg["Subject"] = subject
        msg.set_content(text)
        if number == 1:
            msg.add_attachment(
                attachment.read_bytes(),
                maintype="application",
                subtype="pdf",
                filename="inspection-note.pdf",
            )
            msg.set_boundary("meridian-m18-attachment-v1")
        else:
            msg["In-Reply-To"] = "<horizon-1@meridian.example.invalid>"
            msg["References"] = "<horizon-1@meridian.example.invalid>"
        path = directory / f"horizon-{number}.eml"
        path.write_bytes(msg.as_bytes())
        messages.append(path)
    return messages


def seed_email(
    admin: Connection, app: Pool, worker: Pool, root: Path, index: QdrantClient
) -> None:
    if admin.execute("SELECT 1 FROM veridex.demo_seed WHERE revision=2").fetchone():
        return
    documents: list[UUID] = []
    for path in email_fixtures(root / "fixtures"):
        raw = path.read_bytes()
        mail = parse_email(raw)
        key = message_key(MAILBOX, mail.message_id)
        with path.open("rb") as stream:
            receipt = Registry(app).receipt(
                ROLES["owner"],
                Target(corpus_id=CORPUS),
                import_metadata(mail, key),
                inspect_upload(stream, key + ".eml", "message/rfc822", 1048576),
                key,
                "local",
                "local",
                LocalStore(root / "originals"),
            )
        documents.append(receipt.document_id)
        for role in ("editor", "reader"):
            if mail.subject == RESTRICTED_EMAIL_SUBJECT and role == "reader":
                continue
            admin.execute(
                "INSERT INTO veridex.document_grants VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (receipt.document_id, ROLES[role], role == "editor"),
            )
        process(admin, worker, root, index)
        approve(admin, receipt.version_id, ROLES["owner"])
        process(admin, worker, root, index)
    if admin.execute(
        "SELECT count(*) FROM veridex.index_publications WHERE document_id=ANY(%s)",
        (documents,),
    ).fetchone() != (len(documents),):
        raise RuntimeError("Incomplete email seed index")
    admin.execute("INSERT INTO veridex.demo_seed VALUES (2)")
