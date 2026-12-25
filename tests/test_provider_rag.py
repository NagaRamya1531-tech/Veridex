import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import httpx2 as httpx
import pytest
from openai import OpenAI

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.context import Passage
from veridex.provider_budget import CAP, reserve
from veridex.provider_fixtures import CASES, DOCUMENTS
from veridex.provider_rag import (
    CHAT_MODEL,
    DIMENSIONS,
    EMBED_MODEL,
    RUN_RESERVATION,
    ModelResult,
    RealProvider,
    Usage,
    allowed_embeddings,
    allowed_generation,
    benchmark_digest,
    evaluate,
    metrics,
    passed,
    validate_selection,
)


def selection(status, *sources):
    return json.dumps(
        {
            "status": status,
            "claims": [{"evidence_id": s.key, "quote": s.text} for s in sources],
        }
    )


def test_frozen_fixture():
    assert len(DOCUMENTS) == 16
    assert len(CASES) == 24
    assert len({p.key for p in DOCUMENTS}) == len(DOCUMENTS)
    assert len({q.question for q in CASES}) == len(CASES)
    assert all(set(q.evidence) <= {p.key for p in DOCUMENTS} for q in CASES)
    assert (
        benchmark_digest()
        == "831d9a8d4cd4c3eeaebf3bf4f45225aebb8e96f7cda10e3bfe8cea546cb12372"
    )


@pytest.mark.parametrize(
    "raw",
    [
        '{"status":"answered","claims":[]}',
        '{"status":"insufficient","claims":[{"evidence_id":"S01","quote":"unknown"}]}',
        '{"status":"answered","claims":[{"evidence_id":"S02","quote":"unknown"}]}',
        '{"status":"answered","claims":[{"evidence_id":"S01","quote":"Oriole Fabrication"}]}',
        '{"status":"conflict","claims":[]}',
        '{"status":"answered","claims":[],"extra":true}',
        "invalid",
    ],
)
def test_rejects_invalid_generation(raw):
    with pytest.raises(ValueError):
        validate_selection(raw, DOCUMENTS[:1])


def test_citation_validation():
    assert (
        validate_selection(selection("answered", DOCUMENTS[0]), DOCUMENTS[:1])
        .claims[0]
        .quote
        == DOCUMENTS[0].text
    )
    assert validate_selection(selection("insufficient"), DOCUMENTS[:1]).claims == []
    with pytest.raises(ValueError):
        validate_selection(selection("conflict", DOCUMENTS[0], DOCUMENTS[0]), DOCUMENTS)
    with pytest.raises(ValueError):
        validate_selection(selection("answered", DOCUMENTS[1]), DOCUMENTS[:1])


def test_dispatch_scope():
    assert allowed_embeddings(tuple(p.text for p in DOCUMENTS))
    assert allowed_embeddings((CASES[0].question,))
    assert not allowed_embeddings(("private text",))
    assert not allowed_embeddings((DOCUMENTS[0].text,))
    assert not allowed_generation("custom question", DOCUMENTS[:1])
    assert not allowed_generation(
        CASES[0].question, (Passage("S01", "S01", "mutated"),)
    )
    assert not allowed_generation(CASES[0].question, DOCUMENTS[:7])
    assert not allowed_generation(CASES[0].question, (DOCUMENTS[0], DOCUMENTS[0]))


def test_real_sdk_wire_adapter_no_network():
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.host == "api.openai.com"
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={
                    "model": EMBED_MODEL,
                    "data": [{"index": 0, "embedding": [1.0] * DIMENSIONS}],
                    "usage": {"prompt_tokens": 10},
                },
            )
        assert body["model"] == CHAT_MODEL
        assert body["max_completion_tokens"] == 512
        assert body["store"] is False
        assert body["response_format"]["json_schema"]["strict"] is True
        assert body["reasoning_effort"] == "none"
        assert body["service_tier"] == "default"
        return httpx.Response(
            200,
            json={
                "model": CHAT_MODEL,
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": selection("answered", DOCUMENTS[0]),
                            "refusal": None,
                        },
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        with OpenAI(
            api_key="test-only",
            base_url="https://api.openai.com/v1",
            http_client=transport,
        ) as client:
            adapter = RealProvider(client)
            with pytest.raises(PermissionError):
                adapter.embed(("private",))
            vectors, usage = adapter.embed((CASES[0].question,))
            assert len(vectors[0]) == DIMENSIONS and usage.input_tokens == 10
            result = adapter.generate(CASES[0].question, DOCUMENTS[:1])
            assert validate_selection(result.raw, DOCUMENTS[:1]).status == "answered"
            with pytest.raises(PermissionError):
                adapter.generate("private", DOCUMENTS[:1])
            assert len(requests) == 2
            adapter.embedding_calls = 1 + len(CASES)
            with pytest.raises(PermissionError):
                adapter.embed((CASES[0].question,))


def test_spend_reservation_is_durable_and_bounded(tmp_path: Path):
    path = tmp_path / "ledger"
    total = Decimal(0)
    count = 0
    while total + RUN_RESERVATION <= CAP:
        _, total = reserve(path, "candidate")
        count += 1
    with pytest.raises(PermissionError):
        reserve(path, "candidate2")
    assert len(path.read_text().splitlines()) == count
    assert Decimal("0") < total <= CAP
    path.write_text('{"reserved_usd":"NaN"}\n')
    with pytest.raises(ValueError):
        reserve(path, "candidate3")


def test_scoring_and_rank_pipeline_offline():
    # Oracle vectors/selection exercise contracts only, never score as live.
    ids = {p.key: i for i, p in enumerate(DOCUMENTS)}
    lookup = {p.text: (p.key,) for p in DOCUMENTS}
    lookup.update({q.question: q.evidence for q in CASES})
    questions = {q.question: q for q in CASES}

    def embed(inputs):
        vectors = []
        for value in inputs:
            vector = [0.0] * DIMENSIONS
            for key in lookup[value]:
                vector[ids[key]] = 1.0
            if not any(vector):
                vector[-1] = 1.0
            vectors.append(tuple(vector))
        return vectors, Usage(10)

    def generate(question, evidence):
        q = questions[question]
        chosen = [p for p in evidence if p.key in q.evidence]
        return ModelResult(CHAT_MODEL, selection(q.status, *chosen), Usage(100, 20))

    rows, cost = evaluate(embed, generate, load_tokenizer(VOCAB_PATH))
    result = metrics(rows)
    assert cost > 0
    assert result["hybrid_recall_at_10"] == 1
    assert passed(result)
    rows[-1] = replace(rows[-1], status="answered", selected=("S01",))
    assert not passed(metrics(rows))
    with pytest.raises(ValueError):
        metrics(rows[:-1])


def test_provider_errors_do_not_retry():
    from veridex.embeddings.provider import ProviderError
    from veridex.provider_rag import ProviderFailure

    calls = []

    def fail(request):
        calls.append(request.url.path)
        return httpx.Response(
            429, json={"error": {"message": "test", "code": "rate_limit_exceeded"}}
        )

    with httpx.Client(transport=httpx.MockTransport(fail)) as transport:
        with OpenAI(
            api_key="test-only",
            http_client=transport,
            base_url="https://api.openai.com/v1",
        ) as client:
            adapter = RealProvider(client)
            with pytest.raises(ProviderError):
                adapter.embed((CASES[0].question,))
            with pytest.raises(ProviderFailure):
                adapter.generate(CASES[0].question, DOCUMENTS[:1])
    assert len(calls) == 2


@pytest.mark.parametrize("bad", ["wrong_model", "index", "bool", "zero", "usage"])
def test_embedding_wire_fail_closed(bad):
    def handler(request):
        body = {
            "model": EMBED_MODEL,
            "data": [{"index": 0, "embedding": [1.0] * DIMENSIONS}],
            "usage": {"prompt_tokens": 10},
        }
        if bad == "wrong_model":
            body["model"] = "wrong"
        elif bad == "index":
            body["data"][0]["index"] = 1
        elif bad == "bool":
            body["data"][0]["embedding"][0] = True
        elif bad == "zero":
            body["data"][0]["embedding"] = [0.0] * DIMENSIONS
        else:
            body["usage"]["prompt_tokens"] = 999999
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        with OpenAI(
            api_key="test-only",
            base_url="https://api.openai.com/v1",
            http_client=transport,
        ) as client:
            with pytest.raises(ValueError):
                RealProvider(client).embed((CASES[0].question,))


def test_adapter_rejects_non_openai_destination():
    def forbidden(request):
        raise AssertionError("no dispatch allowed")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as transport:
        with OpenAI(
            api_key="test-only",
            base_url="https://example.invalid/v1",
            http_client=transport,
        ) as client:
            with pytest.raises(PermissionError):
                RealProvider(client)


@pytest.mark.parametrize(
    "status_code, remote_code, expected",
    [
        (401, "invalid_api_key", "invalid_api_key"),
        (429, "insufficient_quota", "insufficient_quota"),
        (429, "credit_balance_exhausted", "credit_balance_exhausted"),
        (429, "project_spend_limit_exceeded", "project_spend_limit_exceeded"),
        (429, "rate_limit_exceeded", "rate_limit_exceeded"),
        (403, "untrusted remote detail", "http_403"),
    ],
)
def test_sanitized_diagnostic_categories(status_code, remote_code, expected):
    from veridex.embeddings.openai_adapter import safe_diagnostic
    from veridex.embeddings.provider import ProviderError
    from veridex.provider_rag import ProviderFailure, check_model_access

    calls = []

    def fail(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(
            status_code,
            json={"error": {"message": "untrusted detail", "code": remote_code}},
        )

    with httpx.Client(transport=httpx.MockTransport(fail)) as transport:
        with OpenAI(
            api_key="test-only",
            base_url="https://api.openai.com/v1",
            http_client=transport,
        ) as client:
            assert check_model_access(client) == (
                (EMBED_MODEL, expected),
                (CHAT_MODEL, expected),
            )
            assert calls == [
                ("GET", f"/v1/models/{EMBED_MODEL}"),
                ("GET", f"/v1/models/{CHAT_MODEL}"),
            ]
            adapter = RealProvider(client)
            with pytest.raises(ProviderError) as error:
                adapter.embed((CASES[0].question,))
            assert safe_diagnostic(str(error.value)) == expected
            with pytest.raises(ProviderFailure) as error2:
                adapter.generate(CASES[0].question, DOCUMENTS[:1])
            assert safe_diagnostic(str(error2.value)) == expected
            assert len(calls) == 4
    assert safe_diagnostic("untrusted remote detail") == "provider_error"


def test_model_preflight_only_fetches_metadata():
    from veridex.provider_rag import check_model_access

    calls = []

    def metadata(request):
        assert request.method == "GET"
        assert request.content == b""
        model = request.url.path.rsplit("/", 1)[-1]
        calls.append(model)
        return httpx.Response(
            200,
            json={"id": model, "object": "model", "created": 1, "owned_by": "openai"},
        )

    with httpx.Client(transport=httpx.MockTransport(metadata)) as transport:
        with OpenAI(
            api_key="test-only",
            base_url="https://api.openai.com/v1",
            http_client=transport,
        ) as client:
            assert check_model_access(client) == (
                (EMBED_MODEL, "available"),
                (CHAT_MODEL, "available"),
            )
    assert calls == [EMBED_MODEL, CHAT_MODEL]
