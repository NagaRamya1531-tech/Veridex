"""Run M07 checks in a new local, Unix-socket-only PostgreSQL cluster."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

import psycopg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=["test", "evaluate", "browser", "operations", "scale"]
    )
    mode = parser.parse_args().mode
    for key in list(os.environ):
        if key.startswith(("PG", "PYTEST_")) or key == "PYTHONOPTIMIZE":
            del os.environ[key]
    with TemporaryDirectory(prefix="m07-", dir="/tmp") as directory:
        data = directory + "/data"
        subprocess.run(
            [
                "initdb",
                "-D",
                data,
                "-U",
                "postgres",
                "-A",
                "trust",
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        ctl = ["pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [
                *ctl,
                "-o",
                f"-k {directory} -h ''",
                "-l",
                directory + "/server.log",
                "start",
            ],
            check=True,
        )
        try:
            run_checks(directory, mode)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


def run_checks(directory: str, mode: str) -> None:
    for role, user in (
        ("ADMIN", "postgres"),
        ("APP", "m2_api"),
        ("WORKER", "m3_worker"),
    ):
        os.environ[f"VERIDEX_TEST_{role}_DSN"] = (
            f"host={directory} user={user} dbname=postgres"
        )
    with psycopg.connect(os.environ["VERIDEX_TEST_ADMIN_DSN"], autocommit=True) as db:
        for migration in sorted(Path("migrations").glob("*.sql")):
            db.execute(migration.read_text())
        db.execute("CREATE ROLE m2_api LOGIN NOINHERIT")
        db.execute("GRANT veridex_app TO m2_api")
        db.execute("CREATE ROLE m3_worker LOGIN")
        db.execute("GRANT veridex_worker TO m3_worker")
    if mode == "scale":
        subprocess.run([sys.executable, "scripts/scale57.py", directory], check=True)
        return
    if mode == "evaluate":
        subprocess.run([sys.executable, "scripts/evaluate_embeddings.py"], check=True)
        return
    os.environ.pop("VERIDEX_DRILL", None)
    if mode == "operations":
        os.environ["VERIDEX_DRILL"] = directory
    report = directory + "/results.xml"
    targets = []
    marker = Path(directory) / "browser.ok"
    if mode in {"browser", "operations"}:
        os.environ["VERIDEX_BROWSER_MARKER"] = str(marker)
        targets = ["-s", "tests/test_extraction.py::test_canonical_pipeline"]
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "--junitxml", report, *targets],
        check=True,
    )
    if ElementTree.parse(report).find(".//skipped") is not None:
        raise SystemExit("M07 requires the entire suite without skips")

    if mode == "operations" and not (Path(directory) / "drill.ok").exists():
        raise SystemExit("M14 requires load and restore execution")
    if mode in {"browser", "operations"} and not marker.exists():
        raise SystemExit("M13 requires browser execution")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        command = Path(error.cmd[0]).name
        raise SystemExit(f"M07 failed at {command} (exit {error.returncode})") from None
