"""Compare reviewed checksum and mock findings without printing secret values."""

import json
import subprocess
from hashlib import sha256
from pathlib import Path


def scan() -> list[list[str]]:
    paths = (
        subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"])
        .decode()
        .split("\0")
    )
    files = [p for p in paths if p and Path(p).is_file() and not Path(p).is_symlink()]
    if not files:
        raise SystemExit("Empty scan")
    result = json.loads(
        subprocess.check_output(
            ["detect-secrets", "scan", "--no-verify", "--all-files", *files]
        )
    )
    return sorted(
        [
            [name, item["type"], item["hashed_secret"]]
            for name, items in result["results"].items()
            for item in items
        ]
    )


if __name__ == "__main__":
    actual = scan()
    # Reviewed at 17490bd: 65 checksum findings plus the mock provider fixture.
    # M17.1 adds only the public full upstream Pillow revision in pyproject.toml.
    # M19 adds the frozen synthetic benchmark checksum and a mock-only SDK
    # credential in tests/test_provider_rag.py. The preceding 67 findings match.
    # M20 adds the public accepted Git commit ID for M19 evidence replay.
    # M21: add one exact-reviewed mock-only test value (test_cloud.py); all
    # previous 70 findings match unchanged. No new exclusions.
    # M27: one reviewed mock-only password used in an intercepted .invalid
    # browser sign-in test; all 71 previous findings match exactly.
    # M39 adds only the public Potion model commit and two artifact digests.
    # The prior 72 findings match without exclusions.
    # M44 adds two pinned synthetic challenge digests in qualify44.py.
    # The preceding 75 findings match exactly, with no exclusions.
    # M49 adds the IBM directory and annotation range SHA-256 values.
    # All preceding 77 reviewed findings match exactly.
    expected = (
        69162260323726870085742723941743066319810519308613840985497683372359983830367
    )
    if int.from_bytes(sha256(json.dumps(actual).encode()).digest()) != expected:
        raise SystemExit("Secret findings changed. Review locally.")
    print(f"Matched {len(actual)} reviewed findings")
