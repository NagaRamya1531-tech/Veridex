import subprocess
import sys
from importlib import metadata
from pathlib import Path


def test_distribution_declares_only_validation_runtime_dependency() -> None:
    requirements = metadata.requires("veridex") or []
    assert len(requirements) == 1
    assert requirements[0].split(">=", maxsplit=1)[0] == "pydantic"


def test_installed_package_imports_outside_checkout(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, "-I", "-c", "import veridex"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
