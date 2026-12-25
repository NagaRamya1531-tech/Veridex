"""Exercise the real cloud image's isolated workbook parser within free-tier limits."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cloud_seed import generated

# This executes the same bounded parser path, not an unisolated import/test mock.
CONTRACT = """
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from veridex.extraction.contracts import Extraction
from veridex.extraction.isolation import run_parser
from veridex.extraction.worker import valid_elements

with TemporaryDirectory() as name:
    root = Path(name)
    target = root / 'input.xlsx'
    target.write_bytes(Path('/fixture.xlsx').read_bytes())
    output = root / 'artifact.json'
    run_parser(
        [sys.executable, '-I', '-m', 'veridex.extraction', 'xlsx',
         str(target), str(output)], root, 30
    )
    artifact = Extraction.model_validate_json(output.read_bytes())
    assert artifact.format == 'xlsx'
    assert artifact.completeness == 'complete'
    assert artifact.expected == artifact.covered > 0
    assert valid_elements(artifact)
    print('Cloud workbook parser passed inside bounded non-root container')
"""


def main() -> None:
    with TemporaryDirectory(
        prefix="veridex-cloud-parser-", dir=Path(".veridex").resolve()
    ) as name:
        root = Path(name)
        fixture = next(
            f for f in generated(root) if f.path.name == "horizon-budget-revised.xlsx"
        )
        root.chmod(0o755)
        fixture.path.chmod(0o444)
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--memory",
                "512m",
                "--memory-swap",
                "512m",
                "--cpus",
                "1",
                "--pids-limit",
                "128",
                "--user",
                "65534:65534",
                "--read-only",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,mode=1777,size=64m",
                "--mount",
                f"type=bind,source={fixture.path.resolve()},target=/fixture.xlsx,readonly",
                "--entrypoint",
                "/app/.venv/bin/python",
                "veridex-cloud-m21-test",
                "-I",
                "-c",
                CONTRACT,
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
