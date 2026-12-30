"""Capture only reviewed synthetic questions at the fixed public origin."""

import json
import re
import sys
from pathlib import Path
from time import monotonic, sleep

import httpx

from veridex.cloud_reliability import source_id
from veridex.release58 import ORIGIN

# M21 public Horizon records. The first two questions are exposed M66 failures.
CASES = (
    (
        "Under CTR-044, who supplies the equipment and how many days of notice are required for termination?",
        ("Harborline Ride Systems", "30 calendar days"),
    ),
    (
        "Does CTR-044 say that the supplier must give 60 calendar days of termination notice?",
        ("30 calendar days",),
    ),
    (
        "How far ahead of termination must notice be provided under the supplier agreement?",
        ("30 calendar days",),
    ),
    ("Which day was set aside for the LANTERN-905 inspection?", ("November 23, 2026",)),
    ("What did Facilities confirm about ZEPHYR-427?", ("preparatory work",)),
    (
        "Which vendor is listed on CTR-044 and what is its ceiling?",
        ("Harborline Ride Systems", "900000"),
    ),
    (
        "For PRJ-001 in 2026-Q3, how much was unspent and what percentage was used?",
        ("1800000", "64%"),
    ),
    ("Which mediator is named in contract CTR-044?", ()),
)


def capture(revision: str, dest: Path, *, resume: bool = False) -> None:
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected commit")
    offset = 0
    if resume:
        records = dest.read_text()
        if not records.endswith("\n"):
            raise ValueError("partial line")
        for offset, line in enumerate(records.splitlines(), 1):
            route_number, index = divmod(offset - 1, len(CASES))
            if route_number > 1 or json.loads(line)[:4] != [
                revision,
                ("answer", "generate")[route_number],
                index,
                CASES[index][0],
            ]:
                raise ValueError("different baseline")
    with (
        httpx.Client(base_url=ORIGIN, timeout=40) as h,
        dest.open("a" if resume else "x") as out,
    ):
        for route in ("answer", "generate"):
            for i, (q, _) in enumerate(CASES):
                if offset:
                    offset -= 1
                    continue
                if route == "generate":
                    sleep(63)
                if (
                    h.get("/healthz")
                    .raise_for_status()
                    .headers.get("x-veridex-revision")
                    != revision
                ):
                    raise ValueError("release changed")
                payload: dict[str, object] = {"question": q}
                if route == "generate":
                    payload["synthetic_only"] = True
                start = monotonic()
                r = h.post("/v1/showcase/" + route, json=payload)
                elapsed = round(monotonic() - start, 3)
                d = r.json() if r.status_code == 200 else {}
                previews = {
                    s["id"]: h.get("/v1/showcase/sources/" + source_id(s["id"]))
                    .raise_for_status()
                    .json()["text"]
                    for s in d.get("sources", [])
                }
                print(
                    json.dumps(
                        [revision, route, i, q, r.status_code, elapsed, d, previews]
                    ),
                    file=out,
                    flush=True,
                )
                print(
                    route,
                    i,
                    r.status_code,
                    elapsed,
                    d.get("method"),
                    d.get("reason"),
                    d.get("status"),
                    flush=True,
                )
                if d.get("reason") == "quota":
                    raise RuntimeError("Shared quota unavailable")


if __name__ == "__main__":
    capture(sys.argv[1], Path(sys.argv[2]), resume=sys.argv[3:] == ["--resume"])
