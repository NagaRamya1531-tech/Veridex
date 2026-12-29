from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from veridex.api.app import Services, create_app
from veridex.api.settings import Settings
from veridex.release58 import ORIGIN, verify


def test_revision_header(monkeypatch):
    with TestClient(
        create_app(
            Settings(database_url="unused", auth_mode="disabled"),
            Services(Mock(), Mock(), Mock(), Mock(), "local"),
        )
    ) as client:
        for value in ("a" * 40, "bad\nheader", "a" * 41, ""):
            monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", value)
            assert client.get("/healthz").headers.get("x-veridex-revision") == (
                value if len(value) == 40 else None
            )


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "rollout",
        "revision",
        "citation",
        "denial",
        "duplicate",
        "refusal",
        "unsafe_text",
    ],
)
def test_release_and_restore(fault):
    for revision in ("b" * 40, "a" * 40):
        keys = [f"{uuid4()}.{uuid4()}" for _ in range(2)]
        reads = []

        def route(req):
            path = req.url.path
            reads.append(path)
            if path == "/healthz":
                wrong = fault == "revision" or (fault == "rollout" and len(reads) > 1)
                return httpx.Response(
                    200,
                    headers={"X-Veridex-Revision": "c" * 40 if wrong else revision},
                    json={"status": "ok"},
                )
            if path == "/readyz":
                return httpx.Response(200, json={"status": "ready"})
            if path == "/v1/workspace":
                return httpx.Response(200 if fault == "denial" else 401)
            if path == "/showcase":
                return httpx.Response(200)
            if path == "/v1/showcase":
                return httpx.Response(
                    200,
                    json={
                        "documents": [{}] * 11,
                        "passage_count": 21,
                        "ai_available": True,
                    },
                )
            if path.endswith("/answer"):
                if b"Amendment B" in req.content and fault != "refusal":
                    return httpx.Response(
                        200,
                        json={
                            "status": "insufficient",
                            "sources": [],
                            "text": "Unsupported claim"
                            if fault == "unsafe_text"
                            else "Insufficient verified evidence",
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "status": "answered",
                        "text": "CTR-044 matches. The approved ceiling and Amendment A both show USD 900,000.00. Amendment A increased the ceiling from USD 850,000.00 by USD 50,000.00.",
                        "sources": [
                            {"id": keys[0] if fault == "duplicate" else k} for k in keys
                        ],
                    },
                )
            assert "/sources/" in path
            return httpx.Response(
                200,
                json={
                    "id": path.split("/")[-1],
                    "text": "invalid"
                    if fault == "citation"
                    else "Contract CTR-044 | Project PRJ-001 | Approved\nContract ceiling: USD 900,000.00"
                    if path.endswith(keys[0])
                    else "CTR-044 amendment A increases the ceiling from USD 850,000 to USD 900,000.",
                },
            )

        with httpx.Client(
            base_url=ORIGIN, transport=httpx.MockTransport(route)
        ) as client:
            if fault:
                with pytest.raises(ValueError):
                    verify(client, revision)
            else:
                verify(client, revision)
                assert reads.count("/healthz") == 2
