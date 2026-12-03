import subprocess
import sys
from importlib import metadata
from pathlib import Path


def test_distribution_declares_no_runtime_dependencies() -> None:
    assert not metadata.requires("veridex")


def test_installed_package_imports_outside_checkout(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, "-I", "-c", "import veridex"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
