"""Verify the current disposable operations drill, including raw samples."""

import json
from pathlib import Path
from typing import Any


def verify(data: dict[str, Any]) -> None:
    if not (
        0 < data["peak_process_mib"] <= 1536
        and 0 < data["registry_restore_seconds"] <= 60
        and data["restored_publications"] > 0
        and data["restored_points"] > 0
    ):
        raise ValueError("resource or recovery threshold")
    for workers, batch in zip((1, 4, 8), data["batches"], strict=True):
        rows = batch["samples"]
        summary = batch["summary"]
        if len(rows) != 40 or any(
            r["allowed"] is not (i % 4 != 3) or not 0 < r["ms"] <= 10000
            for i, r in enumerate(rows)
        ):
            raise ValueError("sample mismatch")
        times = sorted(r["ms"] for r in rows if r["allowed"])
        duration = batch["elapsed_seconds"]
        if (
            not 0 < duration <= 400
            or times[28] > 5000
            or summary
            != dict(
                requests=40,
                allowed=30,
                denied=10,
                concurrency=workers,
                failures=0,
                allowed_p50_ms=round(times[14], 2),
                allowed_p95_ms=round(times[28], 2),
                requests_per_second=round(40 / duration, 2),
            )
        ):
            raise ValueError("latency or summary mismatch")


def main() -> None:
    data = json.loads(Path(".veridex/m35.json").read_text())
    verify(data)
    print({k: v for k, v in data.items() if k != "batches"})
    for batch in data["batches"]:
        print(batch["summary"])
        batch["samples"][0]["allowed"] = False
        try:
            verify(data)
        except ValueError:
            batch["samples"][0]["allowed"] = True
        else:
            raise ValueError("corruption undetected")


if __name__ == "__main__":
    main()
