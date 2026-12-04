import hashlib
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class BatchResult:
    model: str
    vectors: tuple[tuple[int, tuple[float, ...]], ...]
    tokens: int
    request_id: str | None = None


class ProviderError(Exception):
    def __init__(
        self, code: str, *, retryable: bool = False, retry_after: float = 0
    ) -> None:
        super().__init__(code)
        self.retryable = retryable
        self.retry_after = retry_after


class Provider(Protocol):
    def embed(
        self, inputs: tuple[str, ...], model: str, dimensions: int, timeout: float
    ) -> BatchResult: ...


class FakeProvider:
    """Deterministic float32-compatible vectors for testing the pipeline."""

    def embed(
        self, inputs: tuple[str, ...], model: str, dimensions: int, timeout: float
    ) -> BatchResult:
        return BatchResult(
            model,
            tuple(
                (
                    index,
                    tuple(
                        (value - 128) / 128
                        for value in hashlib.shake_256(
                            b"veridex-fake-v1\0" + text.encode()
                        ).digest(dimensions)
                    ),
                )
                for index, text in enumerate(inputs)
            ),
            0,
        )
