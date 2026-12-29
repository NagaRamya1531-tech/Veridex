"""Fail-closed synthetic readback for a pinned release or restored image."""

import argparse
import re
from uuid import UUID

import httpx

ORIGIN = "https://workspace-showcase.up.railway.app"


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("Release mismatch")


def verify(client: httpx.Client, expected: str) -> None:
    require(bool(re.fullmatch("[0-9a-f]{40}", expected)))

    def check_revision() -> None:
        health = client.get("/healthz")
        require(
            health.status_code == 200
            and health.headers.get("x-veridex-revision") == expected
            and health.json() == {"status": "ok"}
        )

    check_revision()
    require(client.get("/readyz").raise_for_status().json() == {"status": "ready"})
    require(client.get("/v1/workspace").status_code == 401)
    require(client.get("/showcase").status_code == 200)
    overview = client.get("/v1/showcase").raise_for_status().json()
    require(
        len(overview["documents"]) == 11
        and overview["passage_count"] == 21
        and overview["ai_available"] is True
    )
    q = "Does the approved contract ceiling for CTR-044 match Amendment A?"
    answer = (
        client.post("/v1/showcase/answer", json={"question": q})
        .raise_for_status()
        .json()
    )
    require(answer["status"] == "answered" and len(answer["sources"]) == 2)
    require(
        answer["text"]
        == "CTR-044 matches. The approved ceiling and Amendment A both show USD 900,000.00. Amendment A increased the ceiling from USD 850,000.00 by USD 50,000.00."
    )
    docs = set()
    evidence = set()
    for source in answer["sources"]:
        doc, chunk = source["id"].split(".")
        require(str(UUID(doc)) == doc and str(UUID(chunk)) == chunk)
        docs.add(doc)
        preview = (
            client.get("/v1/showcase/sources/" + source["id"]).raise_for_status().json()
        )
        require(
            preview["id"] == source["id"]
            and "CTR-044" in preview["text"]
            and "900,000" in preview["text"]
        )
        if (
            "Contract CTR-044 | Project PRJ-001 | Approved" in preview["text"]
            and "Contract ceiling: USD 900,000.00" in preview["text"]
        ):
            evidence.add("agreement")
        elif (
            "CTR-044 amendment A increases the ceiling from USD 850,000 to USD 900,000."
            in preview["text"]
        ):
            evidence.add("amendment")
    require(len(docs) == 2 and len(evidence) == 2)
    refusal = (
        client.post(
            "/v1/showcase/answer",
            json={"question": q.replace("Amendment A", "Amendment B")},
        )
        .raise_for_status()
        .json()
    )
    require(
        refusal["status"] == "insufficient"
        and refusal["sources"] == []
        and refusal.get("text") == "Insufficient verified evidence"
    )
    check_revision()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    args = parser.parse_args()
    try:
        with httpx.Client(
            base_url=ORIGIN, timeout=45, follow_redirects=False, trust_env=False
        ) as client:
            verify(client, args.revision)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise SystemExit(
            "Release verification failed. Hold promotion and verify the prior healthy pin."
        ) from None
    print("Verified release", args.revision)


if __name__ == "__main__":
    main()
