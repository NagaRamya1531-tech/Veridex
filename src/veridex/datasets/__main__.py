import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from .contracts import Benchmark, Manifest
from .validation import validate


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a local Veridex dataset.")
    commands = parser.add_subparsers(dest="command", required=True)
    validate_command = commands.add_parser("validate")
    validate_command.add_argument("--manifest", required=True, type=Path)
    validate_command.add_argument("--questions", required=True, type=Path)
    validate_command.add_argument("--root", type=Path)
    validate_command.add_argument("--release", action="store_true")
    validate_command.add_argument("--inspect", action="store_true")
    args = parser.parse_args()
    if (args.release or args.inspect) and args.root is None:
        parser.error("--release and --inspect require --root")
    try:
        manifest = Manifest.model_validate_json(args.manifest.read_bytes())
        benchmark = Benchmark.model_validate_json(args.questions.read_bytes())
        errors = validate(
            manifest, benchmark, args.root, release=args.release, inspect=args.inspect
        )
    except (OSError, ValidationError) as error:
        print(error, file=sys.stderr)
        return 1
    if errors:
        for error_message in errors:
            print(error_message, file=sys.stderr)
        return 1
    item = "files" if args.root is not None else "manifest records"
    print(
        f"Validated {len(manifest.assets)} {item} and {len(benchmark.questions)} questions"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
