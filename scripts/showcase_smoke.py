"""M23 anonymous HTTPS release gate against the reviewed synthetic baseline."""

import argparse
import json
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx

from veridex.cloud_reliability import QUERIES, baseline, origin, source_id


def run(
    http: httpx.Client,
    expected: dict[str, tuple[str, ...]],
    probes: dict[str, str],
    workbook: str,
) -> dict[str, object]:
    checks: dict[str, int] = {}

    def check(label: str, response: httpx.Response, status: int) -> httpx.Response:
        checks[label] = response.status_code
        if response.status_code != status:
            raise RuntimeError(
                f"{label}: expected {status}, got {response.status_code}"
            )
        if "/v1/" in response.request.url.path:
            if response.headers.get("cache-control") != "no-store":
                raise RuntimeError("Missing no-store on public API")
            UUID(response.headers["x-trace-id"])
        return response

    check("page", http.get("/showcase"), 200)
    check("readiness", http.get("/readyz"), 200)
    overview = check("overview", http.get("/v1/showcase"), 200).json()
    if len(overview["documents"]) != 11 or overview["passage_count"] != 21:
        raise RuntimeError("Published public scope count differs from M22 reader")
    samples = {}
    for case, question in QUERIES.items():
        start = monotonic()
        result = check(
            case, http.post("/v1/showcase/query", json={"question": question}), 200
        ).json()
        if (
            result["status"] != "retrieval_only"
            or tuple(source_id(row["id"]) for row in result["sources"])
            != expected[case]
        ):
            raise RuntimeError(f"{case}: ordered source parity failed")
        samples[case] = round((monotonic() - start) * 1000, 2)
    for label, identifier, terms in (
        ("workbook", workbook, ("CR-017", "Approved", "500000", "2026-10-28")),
        ("email_attachment", probes["email_attachment"], ("LANTERN-905",)),
        ("email_body", probes["email_body"], ("ZEPHYR-427",)),
        ("contract", expected["contract"][0], ("900,000",)),
    ):
        preview = check(
            label + "_preview",
            http.get("/v1/showcase/sources/" + source_id(identifier)),
            200,
        ).json()
        if preview["id"] != identifier or not all(
            term in preview["text"] for term in terms
        ):
            raise RuntimeError(f"{label}: cited excerpt differs")
    for label, identifier in (
        ("restricted", probes["restricted_email"]),
        ("stale", probes["contract_v1"]),
    ):
        check(label, http.get("/v1/showcase/sources/" + source_id(identifier)), 404)
    check("private_workspace", http.get("/v1/workspace"), 401)
    check("private_query", http.post("/v1/query", json={"question": "budget"}), 401)
    check("private_upload", http.post("/v1/documents"), 401)
    check(
        "origin",
        http.get("/v1/showcase", headers={"Origin": "https://outside.invalid"}),
        403,
    )
    check(
        "caller_identity",
        http.post(
            "/v1/showcase/query", json={"question": "budget", "actor": str(UUID(int=1))}
        ),
        422,
    )
    check(
        "caller_corpus",
        http.post(
            "/v1/showcase/query",
            json={"question": "budget", "corpus_id": str(UUID(int=1))},
        ),
        422,
    )
    check(
        "caller_mode",
        http.post("/v1/showcase/query", json={"question": "budget", "mode": "chat"}),
        422,
    )
    check(
        "body_limit",
        http.post(
            "/v1/showcase/query",
            content=b" " * 8193,
            headers={"Content-Type": "application/json"},
        ),
        413,
    )
    check(
        "bearer_rejected",
        http.get("/v1/showcase", headers={"Authorization": "Bearer test"}),
        404,
    )
    return {
        "passed": True,
        "checks": checks,
        "query_ms": samples,
        "documents": 11,
        "passages": 21,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, type=origin)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--probes", required=True, type=Path)
    parser.add_argument("--workbook-source", required=True, type=source_id)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    try:
        with httpx.Client(
            base_url=args.url, timeout=30, follow_redirects=False
        ) as http:
            report = run(
                http,
                baseline(args.baseline),
                json.loads(args.probes.read_text()),
                args.workbook_source,
            )
        args.report.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"M23 hosted gate failed: {type(exc).__name__}") from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
