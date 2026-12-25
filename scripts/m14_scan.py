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
    expected = (
        37820655429389925670306890923356248461983928845248266090599253630592462675063
    )
    if int.from_bytes(sha256(json.dumps(actual).encode()).digest()) != expected:
        raise SystemExit("Secret findings changed. Review locally.")
    print(f"Matched {len(actual)} reviewed findings")
