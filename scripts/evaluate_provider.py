"""Owner-host only paid gate. CI exercises the same code without network."""

import argparse
import json
import os
import subprocess
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import httpx2
from openai import OpenAI

from veridex.chunking.tokenizer import VOCAB_PATH, load_tokenizer
from veridex.embeddings.openai_adapter import safe_diagnostic
from veridex.embeddings.provider import ProviderError
from veridex.provider_budget import reserve
from veridex.provider_rag import (
    CHAT_MODEL,
    EMBED_MODEL,
    RUN_RESERVATION,
    ProviderFailure,
    RealProvider,
    benchmark_digest,
    check_model_access,
    evaluate,
    metrics,
    passed,
)

LEDGER = Path.home() / ".veridex" / "m19-budget-v1.jsonl"
EVIDENCE = Path(".veridex/m19-live-evidence.json")


def preflight(key: str) -> None:
    print("M19 PREFLIGHT: model metadata only; no inference or budget reservation")
    with httpx2.Client(trust_env=False, timeout=15.0) as transport:
        with OpenAI(
            api_key=key,
            base_url="https://api.openai.com/v1",
            max_retries=0,
            http_client=transport,
        ) as client:
            results = check_model_access(client)
    for model, status in results:
        print(f"{model}: {status}")
    if any(status != "available" for _, status in results):
        raise SystemExit(
            "M19 PREFLIGHT NOT VERIFIED: check key permissions and model access"
        )
    print(
        "M19 PREFLIGHT PASSED: metadata access only; billing and live inference remain unverified"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("M19 LIVE BLOCKED: set OPENAI_API_KEY on the owner host")
    if args.preflight:
        preflight(key)
        return
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise SystemExit("M19 LIVE BLOCKED: verify a clean candidate checkout")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    encoder = load_tokenizer(VOCAB_PATH)
    try:
        run_id, reserved_total = reserve(LEDGER, commit)
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError) as exc:
        raise SystemExit(f"M19 LIVE BLOCKED: {type(exc).__name__}") from None
    print(
        f"M19 LIVE run {run_id}: USD {RUN_RESERVATION} reserved; cumulative USD {reserved_total}",
        flush=True,
    )
    provider: RealProvider | None = None
    try:
        # Do not honor arbitrary base-URL or proxy overrides for approved inputs.
        with httpx2.Client(trust_env=False, timeout=15.0) as transport:
            with OpenAI(
                api_key=key,
                base_url="https://api.openai.com/v1",
                max_retries=0,
                http_client=transport,
            ) as client:
                provider = RealProvider(client)
                rows, index_cost = evaluate(provider.embed, provider.generate, encoder)
                if provider.embedding_calls != len(
                    rows
                ) + 1 or provider.generation_calls != len(rows):
                    raise ValueError("incomplete live dispatch")
        result = metrics(rows)
        cost = index_cost + sum((Decimal(r.cost_usd) for r in rows), Decimal(0))
        report = {
            "revision": "m19-live-v1",
            "commit": commit,
            "run_id": run_id,
            "fixture_sha256": benchmark_digest(),
            "provider": "openai",
            "embedding_model": EMBED_MODEL,
            "generation_model": CHAT_MODEL,
            "estimated_usd": str(cost),
            "reserved_usd": str(RUN_RESERVATION),
            "cumulative_reserved_usd": str(reserved_total),
            "metrics": result,
            "passed": passed(result) and cost <= RUN_RESERVATION,
            "rows": [asdict(r) for r in rows],
        }
        EVIDENCE.parent.mkdir(mode=0o700, exist_ok=True)
        # Unique report path avoids stale evidence after a failed run.
        report_path = EVIDENCE.with_name(f"m19-live-{run_id}.json")
        fd = os.open(report_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(report, output, indent=2, allow_nan=False)
            output.write("\n")
        print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
        print(f"M19 live evidence: {report_path}")
        if not report["passed"]:
            raise SystemExit("M19 LIVE FAILED: metrics or reservation gate")
        print("M19 LIVE PASSED")
    except (
        ProviderError,
        ProviderFailure,
        ValueError,
        OSError,
        httpx2.HTTPError,
        ArithmeticError,
        TypeError,
    ) as exc:
        detail = (
            safe_diagnostic(exc.args[0] if exc.args else None)
            if isinstance(exc, (ProviderError, ProviderFailure))
            else type(exc).__name__
        )
        embeds = provider.embedding_calls if provider else 0
        generations = provider.generation_calls if provider else 0
        raise SystemExit(
            f"M19 LIVE FAILED: {detail}; attempted embedding={embeds}, "
            f"generation={generations}; reservation retained"
        ) from None


if __name__ == "__main__":
    main()
