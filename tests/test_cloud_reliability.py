import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from veridex import cloud_reliability as gate


def test_reproducible_baseline_and_percentile(tmp_path: Path):
    ids = [f"{uuid4()}.{uuid4()}"]
    data = [
        {"case": case, "code": 200, "ms": 25000, "sources": ids}
        for case in gate.QUERIES
    ]
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(data))
    assert gate.baseline(path) == {case: tuple(ids) for case in gate.QUERIES}
    data[0]["sources"] = ids * 2
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        gate.baseline(path)
    assert gate.percentile(list(range(1, 21)), 0.95) == 19
    with pytest.raises(ValueError):
        gate.origin("http://example.invalid")


def test_qualification_load_and_security_contract():
    source = f"{uuid4()}.{uuid4()}"
    restricted = f"{uuid4()}.{uuid4()}"
    stale = f"{uuid4()}.{uuid4()}"

    def handle(request: httpx.Request) -> httpx.Response:
        identity = request.headers.get("authorization")
        if identity is None:
            return httpx.Response(401)
        if identity == "Bearer independent-outsider":
            return httpx.Response(403)
        if request.method == "GET":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"x-trace-id": str(uuid4())},
            json={"status": "retrieval_only", "sources": [{"id": source}]},
        )

    with httpx.Client(
        base_url="https://showcase.example.invalid",
        transport=httpx.MockTransport(handle),
    ) as http:
        report = gate.run(
            http,
            uuid4(),
            "authorized-reader",
            "independent-outsider",
            {case: (source,) for case in gate.QUERIES},
            restricted,
            stale,
        )
    assert report["requests"] == 24 and report["passed"]
    assert len(report["authorization"]) == 5
    assert "authorized-reader" not in json.dumps(report)
