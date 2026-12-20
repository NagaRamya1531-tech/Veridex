import time
from uuid import uuid4

import pytest

from veridex.chunking.contracts import (
    Chunk,
    ChunkingConfig,
    ChunkSet,
    EvidenceSpan,
    stable_bytes,
)
from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.embeddings.contracts import EmbeddingConfiguration
from veridex.embeddings.engine import Usage, build_embeddings, digest
from veridex.embeddings.provider import FakeProvider, ProviderError
from veridex.extraction.contracts import Page
from veridex.normalization.contracts import SourceLocator


@pytest.fixture(scope="module")
def encoder():
    return load_tokenizer(VOCAB_PATH)


@pytest.fixture
def source(encoder):
    evidence = EvidenceSpan(
        element_id=uuid4(),
        locator=SourceLocator(
            extraction_id=uuid4(), element_index=0, anchor=Page(page=1)
        ),
        field="text",
        start=0,
        end=5,
    )
    text = "Horizon budget"
    chunks = [
        Chunk(
            id=uuid4(),
            ordinal=i,
            kind="prose",
            parent_id=None,
            text=text,
            tokens=len(encoder.encode_ordinary(text)),
            evidence=[evidence],
        )
        for i in range(4)
    ]
    return ChunkSet(
        id=uuid4(),
        corpus_id=uuid4(),
        document_id=uuid4(),
        version_id=uuid4(),
        asset_id=uuid4(),
        publication_id=uuid4(),
        artifact_id=uuid4(),
        artifact_sha256="a" * 64,
        config=ChunkingConfig(),
        parents=[],
        chunks=chunks,
    )


def test_fake_reproducible_and_chunk_tokens_checked(source, encoder):
    raw = stable_bytes(source)
    config = EmbeddingConfiguration(batch_items=2)
    checks = []

    def run():
        return build_embeddings(
            raw,
            digest(raw),
            config,
            encoder,
            FakeProvider(),
            deadline=time.monotonic() + 10,
            authorize=lambda fingerprint, tokens: (
                not checks.append((fingerprint, tokens))
            ),
            usage=Usage(),
        )

    manifest, vectors = run()
    assert run() == (manifest, vectors)
    assert len(checks) == 4 and checks[:2] == checks[2:]
    assert len(vectors) == 4 * 1536 * 4
    assert manifest.vector_payload_sha256 == digest(vectors)
    source.chunks[0].tokens += 1
    raw = stable_bytes(source)
    with pytest.raises(ValueError, match="token count"):
        run()


@pytest.mark.parametrize(
    "case",
    [
        "shuffled",
        "duplicate",
        "boolean_coordinate",
        "string_coordinate",
        "boolean_index",
        "boolean_usage",
        "string_vector",
        "missing_usage",
        "negative_usage",
        "missing_data",
        "missing",
        "short",
        "nonfinite",
        "wrong_model",
        "rate",
        "quota",
        "timeout",
    ],
)
def test_sdk_mock(case, source, encoder):
    httpx2 = pytest.importorskip("httpx2")
    openai = pytest.importorskip("openai")
    from veridex.embeddings.openai_adapter import OpenAIProvider

    calls = []
    config = EmbeddingConfiguration(
        provider="openai",
        model="text-embedding-3-small",
        destination="mock",
    )

    def transport(request):
        calls.append(request)
        assert request.url.host == "embeddings.invalid"
        if case == "timeout" and len(calls) == 1:
            raise httpx2.ReadTimeout("untrusted payload", request=request)
        if case in ("rate", "quota") and len(calls) == 1:
            return httpx2.Response(
                429,
                json={
                    "error": {
                        "code": "insufficient_quota"
                        if case == "quota"
                        else "rate_limit",
                        "message": "untrusted payload",
                    }
                },
            )
        model = "wrong" if case == "wrong_model" else config.model
        data = [
            {"object": "embedding", "index": i, "embedding": [float(i)] * 1536}
            for i in reversed(range(4))
        ]
        if case == "boolean_coordinate":
            data[0]["embedding"][-1] = True
        if case == "string_coordinate":
            data[0]["embedding"][-1] = "1.0"
        if case == "boolean_index":
            data[-1]["index"] = False
        if case == "string_vector":
            data[0]["embedding"] = "1" * 1536
        if case == "duplicate":
            data[0]["index"] = 0
        if case == "missing":
            data.pop()
        if case == "short":
            data[0]["embedding"] = [1.0]
        if case == "nonfinite":
            data[0]["embedding"] = [1e308] * 1536
        return httpx2.Response(
            200,
            json={
                "object": "list",
                "data": None if case == "missing_data" else data,
                "model": model,
                "usage": None
                if case == "missing_usage"
                else {
                    "prompt_tokens": {"negative_usage": -1, "boolean_usage": True}.get(
                        case, 8
                    ),
                    "total_tokens": 8,
                },
            },
        )

    raw = stable_bytes(source)
    usage = Usage()
    with openai.OpenAI(
        api_key="fixture",
        base_url="https://embeddings.invalid",
        http_client=httpx2.Client(transport=httpx2.MockTransport(transport)),
    ) as sdk:

        def run():
            return build_embeddings(
                raw,
                digest(raw),
                config,
                encoder,
                OpenAIProvider(sdk),
                deadline=time.monotonic() + 5,
                authorize=lambda *_: True,
                usage=usage,
            )

        if case in {"shuffled", "rate", "timeout"}:
            manifest, payload = run()
            assert payload[:6144] == b"\0" * 6144
            for i, record in enumerate(manifest.chunks):
                assert record.ordinal == i and record.offset == i * 6144
                expected = (
                    bytes.fromhex(("00000000", "0000803f", "00000040", "00004040")[i])
                    * 1536
                )
                assert payload[record.offset : record.offset + 6144] == expected
                assert record.vector_sha256 == digest(expected)
            assert usage.reported_tokens == 8
            assert usage.attempts == (1 if case == "shuffled" else 2)
        else:
            with pytest.raises((ProviderError, ValueError)) as failure:
                run()
            assert "untrusted payload" not in str(failure.value)
            assert len(calls) == 1
            if case in {"missing_usage", "negative_usage", "boolean_usage"}:
                assert usage.unconfirmed_tokens == usage.planned_tokens > 0
                assert usage.reported_tokens == 0


def test_cosine_evaluation_checks_norm_and_alignment():
    import struct

    from veridex.embeddings.evaluation import cosine

    first = struct.pack("<2f", 1.0, 0.0)
    assert cosine(first, first) == 1.0
    assert cosine(first, struct.pack("<2f", 0.0, 1.0)) == 0.0
    with pytest.raises(ValueError, match="norm"):
        cosine(first, b"\0" * 8)


def test_revocation_prevents_provider_dispatch(source, encoder):
    class UnreachableProvider(FakeProvider):
        def embed(self, *args):
            pytest.fail("provider called without authorization")

    raw = stable_bytes(source)
    with pytest.raises(PermissionError):
        build_embeddings(
            raw,
            digest(raw),
            EmbeddingConfiguration(),
            encoder,
            UnreachableProvider(),
            deadline=time.monotonic() + 5,
            authorize=lambda *_: False,
            usage=Usage(),
        )


def test_batching_enforces_aggregate_token_limit(source):
    from veridex.embeddings.engine import batches

    chunks = [
        source.chunks[0].model_copy(update={"ordinal": i, "tokens": 768})
        for i in range(40)
    ]
    assert [len(batch) for batch in batches(chunks, EmbeddingConfiguration())] == [
        21,
        19,
    ]


@pytest.mark.parametrize(
    "index,value",
    [
        (False, 1.0),
        (0.0, 1.0),
        (0, True),
        (0, "1"),
        (0, float("nan")),
        (0, float("inf")),
        (0, 10**500),
    ],
)
def test_invalid_numeric_response(source, encoder, index, value):
    from veridex.embeddings.provider import BatchResult

    class InvalidProvider:
        def embed(self, inputs, model, dimensions, timeout):
            return BatchResult(model, ((index, (value,) * dimensions),), 0)

    raw = stable_bytes(source)
    with pytest.raises(ValueError, match="provider"):
        build_embeddings(
            raw,
            digest(raw),
            EmbeddingConfiguration(batch_items=1),
            encoder,
            InvalidProvider(),
            deadline=time.monotonic() + 5,
            authorize=lambda *_: True,
            usage=Usage(),
        )


@pytest.mark.parametrize("revoke", [True, False])
def test_retry_budget_and_clearance(source, encoder, revoke, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _: None)
    usage = Usage()
    checks = []

    class Unavailable:
        def embed(self, *args):
            raise ProviderError("temporary", retryable=True)

    def authorize(fingerprint, tokens):
        checks.append((fingerprint, tokens))
        return not revoke or len(checks) == 1

    raw = stable_bytes(source)
    with pytest.raises(PermissionError if revoke else ProviderError):
        build_embeddings(
            raw,
            digest(raw),
            EmbeddingConfiguration(),
            encoder,
            Unavailable(),
            deadline=time.monotonic() + 5,
            authorize=authorize,
            usage=usage,
        )
    assert len(set(checks)) == 1
    assert len(checks) == (2 if revoke else 3)
    assert usage.attempts == (1 if revoke else 3)
    assert (
        usage.planned_tokens
        == usage.unconfirmed_tokens
        == usage.attempts * checks[0][1]
    )
