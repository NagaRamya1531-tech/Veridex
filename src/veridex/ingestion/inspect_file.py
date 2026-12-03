"""Isolated inspection subprocess for bounded, untrusted uploads."""

import json
import resource
import sys
from pathlib import Path

from .contracts import Problem
from .files import inspect_upload


def main() -> None:
    path, name, mime, limit = sys.argv[1:]
    if sys.platform.startswith("linux"):
        cap = 256 * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    try:
        with Path(path).open("rb") as stream:
            result = inspect_upload(stream, name, mime, int(limit))
    except Problem as error:
        print(json.dumps({"status": error.status, "code": error.code}))
    else:
        print(
            json.dumps(
                {
                    "sha256": result.sha256,
                    "size": result.size,
                    "media_type": result.media_type,
                }
            )
        )


if __name__ == "__main__":
    main()
