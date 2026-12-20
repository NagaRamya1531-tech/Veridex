import subprocess
import sys
from importlib import metadata
from pathlib import Path


def test_distribution_declares_authorized_runtime_dependencies() -> None:
    requirements = metadata.requires("veridex") or []
    names = {
        requirement.split(">=", maxsplit=1)[0]
        .split("==", maxsplit=1)[0]
        .split("[", maxsplit=1)[0]
        for requirement in requirements
    }
    assert "tiktoken==0.12.0" in requirements
    assert "qdrant-client==1.20.1" in requirements
    assert names == {
        "pydantic",
        "fastapi",
        "uvicorn",
        "python-multipart",
        "psycopg",
        "httpx",
        "pypdf",
        "tiktoken",
        "qdrant-client",
    }


def test_installed_package_imports_outside_checkout(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, "-I", "-c", "import veridex"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
