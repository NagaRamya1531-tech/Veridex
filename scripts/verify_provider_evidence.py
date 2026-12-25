"""Require the accepted M19 source and full owner-host evidence, no paid calls."""

import json
import subprocess
from pathlib import Path

from veridex.provider_evidence import (
    ACCEPTED_COMMIT,
    ACCEPTED_RUN,
    PROTECTED,
    verify_report,
)


def main() -> None:
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise SystemExit("M19 replay blocked: clean exact candidate required")
    if subprocess.run(
        ["git", "merge-base", "--is-ancestor", ACCEPTED_COMMIT, "HEAD"]
    ).returncode:
        raise SystemExit("M19 replay blocked: accepted candidate not ancestral")
    if subprocess.run(
        ["git", "diff", "--quiet", ACCEPTED_COMMIT, "HEAD", "--", *PROTECTED]
    ).returncode:
        raise SystemExit(
            "M19 replay blocked: protected provider sources changed; requalify with new authorization"
        )
    path = Path(f".veridex/m19-live-{ACCEPTED_RUN}.json")
    try:
        with path.open("rb") as source:
            raw = source.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("oversized evidence")
        result = verify_report(json.loads(raw))
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        raise SystemExit(f"M19 replay blocked: {type(exc).__name__}") from None
    print(json.dumps(result, indent=2))
    print("M19 ACCEPTED LIVE EVIDENCE REPLAY PASSED (no new API calls)")


if __name__ == "__main__":
    main()
