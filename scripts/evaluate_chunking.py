"""Evaluate chunkers against locally approved M5 publications in a disposable database."""

import argparse
import itertools
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg_pool import ConnectionPool

from veridex.chunking.contracts import ChunkingConfig, stable_bytes
from veridex.chunking.engine import build
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.chunking.worker import ChunkQueue
from veridex.datasets.contracts import Manifest
from veridex.extraction.worker import ExtractionQueue, local_database
from veridex.ingestion.contracts import Metadata, Target
from veridex.ingestion.files import FORMATS, inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore
from veridex.normalization.contracts import CanonicalDocument, PublicationManifest
from veridex.normalization.worker import CanonicalQueue

STRATEGIES = ("fixed", "recursive", "structure")


def rss():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


def fresh(directory: Path):
    manifest = PublicationManifest.model_validate_json(
        (directory / "publication.json").read_bytes()
    )
    config = ChunkingConfig.model_validate_json(
        (directory / "config.json").read_bytes()
    )
    encoder = load_tokenizer(VOCAB_PATH)
    started = time.perf_counter()
    result = build((directory / "source.json").read_bytes(), manifest, config, encoder)
    digest = result.digest
    print(
        json.dumps(
            {
                "digest": digest,
                "ms": (time.perf_counter() - started) * 1000,
                "peak_rss": rss(),
            }
        )
    )


def metrics(result, doc, expected, elapsed):
    chunks = result.chunks
    spans = [span for chunk in chunks for span in chunk.evidence]
    primary = [span for span in spans if span.role == "primary"]
    locator_hit = any(
        span.locator.anchor.kind == expected["format"]
        and all(
            getattr(span.locator.anchor, key) == value
            for key, value in expected["anchor"].items()
        )
        for span in primary
    )
    header_hit = (
        any(
            span.role == "context"
            and getattr(span.locator.anchor, "range", None) == expected["header"]
            for span in spans
        )
        if "header" in expected
        else None
    )
    counts = sorted(chunk.tokens for chunk in chunks)
    return {
        "chunks": len(chunks),
        "tokens": sum(counts),
        "min": min(counts, default=0),
        "median": statistics.median(counts) if counts else 0,
        "p95": counts[(len(counts) * 95 - 1) // 100] if counts else 0,
        "max": max(counts, default=0),
        "over_limit": sum(count > result.config.maximum for count in counts),
        "empty": sum(not chunk.text.strip() for chunk in chunks),
        "short": sum(count < result.config.minimum for count in counts),
        "duplicates": len(chunks) - len({chunk.text for chunk in chunks}),
        "span_chars": sum(span.end - span.start for span in primary),
        "overlap_chars": sum(
            span.end - span.start for span in spans if span.role == "overlap"
        ),
        "context_chars": sum(
            span.end - span.start for span in spans if span.role == "context"
        ),
        "parents": len(result.parents),
        "linked_children": sum(chunk.parent_id is not None for chunk in chunks),
        "heading_context_spans": sum(
            span.role == "context" and span.field == "text" for span in spans
        ),
        "source_elements": len(doc.version.elements),
        "represented_elements": len(
            {span.element_id for span in primary}
            | {parent.element_id for parent in result.parents}
        ),
        "table_rows": len(
            {(span.element_id, span.row) for span in primary if span.row is not None}
        ),
        "table_cells": len(
            {
                (span.element_id, span.row, span.column)
                for span in primary
                if span.row is not None
            }
        ),
        "locator_reference": locator_hit,
        "header_reference": header_hit,
        "reconstructed": not result.blocking_errors,
        "artifact_bytes": len(stable_bytes(result)),
        "milliseconds": round(elapsed * 1000, 3),
    }


def experiment(root: Path, split: str, *, selected=None, after_publish=None):
    references = json.loads(Path("datasets/chunking/reference-v1.json").read_text())[
        split
    ]
    assets = Manifest.model_validate_json(
        Path("datasets/releases/v0.1.0/manifest.json").read_bytes()
    ).assets
    dsns = [
        os.environ[f"VERIDEX_TEST_{role}_DSN"] for role in ("ADMIN", "APP", "WORKER")
    ]
    if not all(local_database(dsn) for dsn in dsns) or any(
        os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE")
    ):
        raise ValueError("evaluation requires disposable local PostgreSQL")
    admin_dsn, app_dsn, worker_dsn = dsns
    encoder = load_tokenizer(VOCAB_PATH)
    with (
        tempfile.TemporaryDirectory(prefix="veridex-chunk-eval-") as directory,
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as app,
        ConnectionPool(
            worker_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as worker,
    ):
        staging = Path(directory)
        originals = staging / "originals"
        originals.mkdir()
        extract = ExtractionQueue(worker)
        extract.original_root = originals
        normalizer = CanonicalQueue(worker)
        chunker = ChunkQueue(worker)
        chunker.encoder = encoder
        corpus, actor = uuid4(), uuid4()
        admin.execute(
            "INSERT INTO veridex.corpora VALUES (%s,'m6-evaluation','local')", (corpus,)
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true)", (corpus, actor)
        )
        for asset in assets:
            if asset.asset_id not in references or (
                selected is not None and asset.asset_id not in selected
            ):
                continue
            path = (root / asset.path).resolve(strict=True)
            if (
                not path.is_relative_to(root.resolve())
                or asset.rights.local_use != "approved"
                or asset.approval != "approved"
            ):
                raise ValueError("fixture is outside the approved corpus")
            with path.open("rb") as stream:
                upload = inspect_upload(
                    stream, path.name, FORMATS[path.suffix.lower()][0], 25 * 1024 * 1024
                )
                if upload.sha256 != asset.sha256:
                    raise ValueError("input checksum mismatch")
                receipt = Registry(app).receipt(
                    actor,
                    Target(corpus_id=corpus),
                    Metadata(title=asset.asset_id),
                    upload,
                    asset.asset_id,
                    "local",
                    "local",
                    LocalStore(originals),
                )

            def enqueue(stage, scope, revision):
                with admin.transaction():
                    job = admin.execute(
                        """INSERT INTO veridex.processing_jobs
                           (corpus_id,document_id,version_id,asset_id,sha256,stage)
                           VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                        (
                            corpus,
                            receipt.document_id,
                            receipt.version_id,
                            receipt.asset_id,
                            upload.sha256,
                            stage,
                        ),
                    ).fetchone()[0]
                    admin.execute(
                        """INSERT INTO veridex.development_clearances
                           (asset_id,sha256,stage,execution_scope,approval_reference,configuration_revision)
                           VALUES (%s,%s,%s,%s,'checksum-verified local M6 fixture',%s)""",
                        (receipt.asset_id, upload.sha256, stage, scope, revision),
                    )
                return job

            def process(queue, stage, scope, revision):
                job = enqueue(stage, scope, revision)
                queue.maintain()
                claim = queue.claim(150)
                if (
                    claim is None
                    or claim.job_id != job
                    or queue.process(claim, 120)[1] != "succeeded"
                ):
                    raise ValueError(f"fixture remains ineligible after {stage}")
                return job

            process(extract, "extract_document", "local_extraction", "m4-baseline-v1")
            job = process(
                normalizer, "normalize_document", "local_normalization", "m5-v1"
            )
            artifact, digest = admin.execute(
                "SELECT id,sha256 FROM veridex.canonical_artifacts WHERE job_id=%s",
                (job,),
            ).fetchone()
            admin.execute(
                "INSERT INTO veridex.canonical_approvals(artifact_id,artifact_sha256,actor_id) VALUES (%s,%s,%s)",
                (artifact, digest, actor),
            )
            job = process(
                normalizer, "publish_document", "local_normalization", "m5-v1"
            )
            publication = admin.execute(
                "SELECT id FROM veridex.canonical_publications WHERE job_id=%s", (job,)
            ).fetchone()[0]
            job = enqueue("chunk_document", "local_chunking", "m6-v1")
            default = ChunkingConfig()
            admin.execute(
                "INSERT INTO veridex.chunk_requests VALUES (%s,%s,%s,%s,%s)",
                (
                    job,
                    publication,
                    digest,
                    stable_bytes(default).decode(),
                    default.fingerprint,
                ),
            )
            chunker.maintain()
            claim = chunker.claim(150)
            if claim is None or claim.job_id != job:
                raise ValueError("approved chunk request could not be claimed")
            with worker.connection() as db:
                row = db.execute(
                    "SELECT * FROM veridex.chunk_input(%s,%s,%s)",
                    (claim.job_id, chunker.worker_id, claim.token),
                ).fetchone()
            pub, art, checksum, prior, approval, _, body, doc_id, ver = row
            publication_manifest = PublicationManifest(
                publication_id=pub,
                artifact_id=art,
                artifact_sha256=checksum,
                previous_publication=prior,
                approval_id=approval,
                document_id=doc_id,
                version_id=ver,
            )
            raw = body.encode()
            doc = CanonicalDocument.model_validate_json(raw)
            if after_publish is not None:
                assert chunker.process(claim, 60) == ("verified", "succeeded")
                chunk_set = admin.execute(
                    "SELECT id,sha256 FROM veridex.chunk_sets WHERE job_id=%s", (job,)
                ).fetchone()
                after_publish(
                    asset, receipt, upload, corpus, chunk_set, admin, worker, encoder
                )
                continue
            settings = (
                itertools.product(STRATEGIES, (256, 384, 512), (0, 32, 64))
                if split == "development"
                else (
                    (strategy, default.target, default.overlap)
                    for strategy in STRATEGIES
                )
            )
            for strategy, target, overlap in settings:
                config = ChunkingConfig(
                    strategy=strategy, target=target, overlap=overlap
                )
                start = time.perf_counter()
                result = build(raw, publication_manifest, config, encoder)
                elapsed = time.perf_counter() - start
                values = metrics(result, doc, references[asset.asset_id], elapsed)
                if target == default.target and overlap == default.overlap:
                    (staging / "publication.json").write_bytes(
                        stable_bytes(publication_manifest)
                    )
                    (staging / "source.json").write_bytes(raw)
                    (staging / "config.json").write_bytes(stable_bytes(config))
                    details = json.loads(
                        subprocess.check_output(
                            [sys.executable, __file__, "--fresh", str(staging)],
                            env={"PATH": os.defpath},
                        )
                    )
                    values["fresh_process_match"] = details["digest"] == result.digest
                    values["fresh_ms"] = round(details["ms"], 3)
                    values["fresh_peak_rss_bytes"] = details["peak_rss"]
                print(
                    json.dumps(
                        {
                            "split": split,
                            "asset": asset.asset_id,
                            "strategy": strategy,
                            "target": target,
                            "overlap": overlap,
                            **values,
                        }
                    ),
                    flush=True,
                )
            assert chunker.process(claim, 60) == ("verified", "succeeded")
    print(json.dumps({"split": split, "process_peak_rss_bytes": rss()}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("datasets/raw/v0.1.0"))
    parser.add_argument(
        "--split", choices=("development", "held_out"), default="development"
    )
    parser.add_argument("--fresh", type=Path)
    arguments = parser.parse_args()
    if arguments.fresh:
        fresh(arguments.fresh)
    else:
        experiment(arguments.root, arguments.split)
