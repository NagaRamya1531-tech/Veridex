"""Private parser subprocess entry point."""

import argparse
import resource
import sys
from pathlib import Path

from veridex.ingestion.files import inspect_upload

from .parsers import MAX_INPUT, MAX_OUTPUT, PARSERS, pdf


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("format", choices=PARSERS)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--aligned", action="store_true")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT, MAX_OUTPUT))
    if sys.platform.startswith("linux"):
        cap = 768 * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    if args.source.stat().st_size > MAX_INPUT:
        return 2
    try:
        if args.format != "pdf":
            with args.source.open("rb") as stream:
                inspect_upload(
                    stream, args.source.name, "application/octet-stream", MAX_INPUT
                )
        if args.aligned and args.format != "pdf":
            return 2
        artifact = (
            pdf(args.source, aligned=True)
            if args.aligned
            else PARSERS[args.format](args.source)
        )
        payload = artifact.model_dump_json().encode()
        if len(payload) > MAX_OUTPUT:
            return 2
        with args.output.open("xb") as stream:
            stream.write(payload)
    except MemoryError:
        return 3
    except ImportError:
        return 4
    except Exception:
        # Parser exceptions can include original text, filenames, or internal data.
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
