"""Bounded, single-process admission controls for the production API."""

from collections.abc import Callable
from threading import Lock
from time import monotonic


class WindowLimiter:
    """Fixed-window counter. Never evict active keys to admit new identities."""

    def __init__(
        self,
        limit: int,
        *,
        global_limit: int,
        max_keys: int = 4096,
        seconds: int = 60,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if min(limit, global_limit, max_keys, seconds) < 1:
            raise ValueError("invalid capacity")
        self.limit = limit
        self.global_limit = global_limit
        self.max_keys = max_keys
        self.seconds = seconds
        self.clock = clock
        self.window = -1
        self.counts: dict[str, int] = {}
        self.total = 0
        self.lock = Lock()

    def admit(self, key: str) -> bool:
        with self.lock:
            window = int(self.clock() // self.seconds)
            if window > self.window:
                self.counts.clear()
                self.total = 0
                self.window = window
            if self.total >= self.global_limit:
                return False
            if key not in self.counts and len(self.counts) >= self.max_keys:
                return False
            count = self.counts.get(key, 0)
            if count >= self.limit:
                return False
            self.counts[key] = count + 1
            self.total += 1
            return True


CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
)
