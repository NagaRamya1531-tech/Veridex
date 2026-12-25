"""Durable local reservation ledger for the explicitly approved M19 run."""

import fcntl
import json
import os
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from veridex.provider_rag import RUN_RESERVATION

CAP = Decimal("5")


def reserve(path: Path, commit: str) -> tuple[str, Decimal]:
    """Charge worst-case before dispatch, even for interrupted/failed runs.

    The owner must preserve this ledger across reruns. This is local, not an
    account-wide provider-enforced cap.
    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as journal:
        fcntl.flock(journal, fcntl.LOCK_EX)
        total = Decimal(0)
        for line in journal:
            row = json.loads(line)
            raw = row["reserved_usd"]
            amount = Decimal(raw)
            if not amount.is_finite() or amount <= 0:
                raise ValueError("invalid spend ledger")
            total += amount
        if total + RUN_RESERVATION > CAP:
            raise PermissionError("remaining authorized M19 budget insufficient")
        run_id = str(uuid4())
        journal.write(
            json.dumps(
                {
                    "run_id": run_id,
                    "commit": commit,
                    "reserved_usd": str(RUN_RESERVATION),
                }
            )
            + "\n"
        )
        journal.flush()
        os.fsync(journal.fileno())
        return run_id, total + RUN_RESERVATION
