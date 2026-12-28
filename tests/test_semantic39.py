import math
from uuid import uuid4

import pytest
from pydantic import ValidationError

from veridex.api import cloud_query, public_showcase, semantic, workspace
from veridex.ingestion.contracts import Problem

from . import test_cloud_query, test_embeddings
from .test_cloud_query import mocked

loaded = test_cloud_query.loaded
encoder = test_embeddings.encoder
source = test_embeddings.source


def test_artifacts_and_semantics():
    encoder = semantic.model()
    car = encoder.encode("car")
    assert len(car) == 64 and math.isclose(math.hypot(*car), 1)
    assert encoder.encode("!!!") == ()
    assert sum(
        a * b for a, b in zip(car, encoder.encode("automobile"), strict=True)
    ) > sum(a * b for a, b in zip(car, encoder.encode("banana"), strict=True))
    for file in semantic.FILES:
        raw = semantic.load(file)
        with pytest.raises(ValueError):
            semantic.verified(file, raw[:-1] + bytes([raw[-1] ^ 1]))


def test_option_only_on_search():
    q = {"question": "example", "ranking": "hybrid"}
    assert public_showcase.EvidenceSearch.model_validate(q).ranking == "hybrid"
    with pytest.raises(ValidationError):
        public_showcase.Search.model_validate(q)
    with pytest.raises(ValidationError):
        public_showcase.Generate.model_validate(dict(q, synthetic_only=True))


def test_hybrid_requires_verified_public_scope(loaded, source, encoder):
    index, p = loaded
    pin = cloud_query.scope_sha256((p,))
    q = workspace.Question(corpus_id=source.corpus_id, mode="search", question="budget")

    def run(scope, answer=False):
        _, registry = mocked(p, source.corpus_id)
        registry.production = True
        return cloud_query.query(
            registry,
            uuid4(),
            q,
            index,
            encoder,
            uuid4(),
            pinned_scope=scope,
            hybrid=True,
            public_answer=answer,
        )

    result = run(pin)
    assert result.sources and all(
        s.id.startswith(str(p.document)) for s in result.sources
    )
    for bad in [None, "0" * 64]:
        with pytest.raises(Problem):
            run(bad)
    with pytest.raises(Problem):
        run(pin, True)
