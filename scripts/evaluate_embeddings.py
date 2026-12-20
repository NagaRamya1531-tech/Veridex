"""Measure fake embeddings on the proposed live assets using disposable PostgreSQL."""

import argparse
import json
import math
import struct
import time
from pathlib import Path

from evaluate_chunking import experiment, rss

from veridex.chunking.contracts import ChunkSet, stable_bytes
from veridex.embeddings.contracts import EmbeddingConfiguration, EmbeddingSet
from veridex.embeddings.engine import Usage, build_embeddings, digest
from veridex.embeddings.provider import FakeProvider
from veridex.embeddings.worker import EmbeddingQueue

ASSETS = {"horizon-report", "budget-revised", "policy"}


def evaluate(asset, receipt, upload, corpus, chunk_set, admin, worker, encoder):
    verified: list[tuple[str, int]] = []
    queue = EmbeddingQueue(worker)
    queue.encoder = encoder
    for dimensions in (1536, 3072):
        config = EmbeddingConfiguration(dimensions=dimensions)
        with admin.transaction():
            job = admin.execute(
                """INSERT INTO veridex.processing_jobs
                   (corpus_id,document_id,version_id,asset_id,sha256,stage)
                   VALUES (%s,%s,%s,%s,%s,'embed_chunk_set') RETURNING id""",
                (
                    corpus,
                    receipt.document_id,
                    receipt.version_id,
                    receipt.asset_id,
                    upload.sha256,
                ),
            ).fetchone()[0]
            admin.execute(
                """INSERT INTO veridex.development_clearances
                   (asset_id,sha256,stage,execution_scope,approval_reference,configuration_revision)
                   VALUES (%s,%s,'embed_chunk_set','local_fake_embeddings','offline M7 fixture','m7-v1')
                   ON CONFLICT DO NOTHING""",
                (receipt.asset_id, upload.sha256),
            )
            admin.execute(
                "INSERT INTO veridex.embedding_requests VALUES (%s,%s,%s,%s,%s)",
                (job, *chunk_set, stable_bytes(config).decode(), config.fingerprint),
            )
        queue.maintain()
        claim = queue.claim(90)
        assert claim is not None and claim.job_id == job
        keys = (job, queue.worker_id, claim.token)
        with worker.connection() as db:
            checksum, _, raw = db.execute(
                "SELECT * FROM veridex.embedding_input(%s,%s,%s)", keys
            ).fetchone()

        def eligible(_fingerprint, _tokens):
            with worker.connection() as db:
                return bool(
                    db.execute(
                        "SELECT veridex.job_dispatch(%s,%s,%s)", keys
                    ).fetchone()[0]
                )

        usage = Usage()
        started = time.perf_counter()
        first, vectors = build_embeddings(
            raw.encode(),
            checksum,
            config,
            encoder,
            FakeProvider(),
            deadline=time.monotonic() + 60,
            authorize=eligible,
            usage=usage,
        )
        build_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        assert queue.process(claim, 60) == ("verified", "succeeded")
        worker_ms = (time.perf_counter() - started) * 1000
        artifact_digest, manifest, persisted, storage_bytes = admin.execute(
            """SELECT sha256,manifest,vectors,pg_column_size(manifest)+pg_column_size(vectors)
               FROM veridex.embedding_sets WHERE job_id=%s""",
            (job,),
        ).fetchone()
        assert manifest.encode() == stable_bytes(first)
        assert EmbeddingSet.model_validate_json(manifest) == first
        assert persisted == vectors and artifact_digest == digest(
            manifest.encode() + vectors
        )
        source = ChunkSet.model_validate_json(raw)
        assert len(first.chunks) == len(source.chunks)
        assert len(persisted) == len(source.chunks) * dimensions * 4
        finite = sum(math.isfinite(v) for (v,) in struct.iter_unpack("<f", persisted))
        assert finite == len(source.chunks) * dimensions
        print(
            json.dumps(
                {
                    "asset": asset.asset_id,
                    "asset_sha256": asset.sha256,
                    "provider": "fake",
                    "dimensions": dimensions,
                    "vectors": len(first.chunks),
                    "finite_values": finite,
                    "input_tokens": sum(chunk.tokens for chunk in source.chunks),
                    "batches": usage.attempts,
                    "reported_tokens": usage.reported_tokens,
                    "unconfirmed_tokens": usage.unconfirmed_tokens,
                    "build_ms": round(build_ms, 3),
                    "worker_ms": round(worker_ms, 3),
                    "vector_bytes": len(vectors),
                    "manifest_bytes": len(manifest.encode()),
                    "postgres_payload_bytes": storage_bytes,
                    "repeat_exact": True,
                }
            ),
            flush=True,
        )
        verified.append((asset.asset_id, dimensions))
    return verified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("datasets/raw/v0.1.0"))
    args = parser.parse_args()
    completed: list[tuple[str, int]] = []

    def measure(asset, *inputs):
        completed.extend(evaluate(asset, *inputs))

    experiment(args.root, "development", selected=ASSETS, after_publish=measure)
    expected = {(asset, size) for asset in ASSETS for size in (1536, 3072)}
    if set(completed) != expected or len(completed) != len(expected):
        raise RuntimeError("incomplete M07 fixture coverage")
    print(json.dumps({"peak_rss_bytes": rss()}))
