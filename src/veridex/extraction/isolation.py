"""Run one bounded parser process and stop its OCR descendants on failure."""

import os
import signal
import subprocess
from pathlib import Path

PARSER_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"


def run_parser(
    command: list[str], root: Path, deadline: float, *, measure: bool = False
) -> bytes:
    with subprocess.Popen(
        command,
        cwd=root,
        start_new_session=True,
        env={
            "PATH": PARSER_PATH,
            "HOME": str(root),
            "TMPDIR": str(root),
            # Optional numerical libraries imported by spreadsheet parsers may
            # size native thread pools from the host rather than the container.
            # Bound them before imports, without relaxing parser memory limits.
            "OMP_THREAD_LIMIT": "1",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "BLIS_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE if measure else subprocess.DEVNULL,
    ) as process:
        try:
            _, details = process.communicate(timeout=deadline)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)
        return details or b""
