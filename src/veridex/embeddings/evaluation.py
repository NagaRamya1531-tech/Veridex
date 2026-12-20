import math
import struct


def cosine(left: bytes, right: bytes) -> float:
    """Compare two nonzero float32 vectors from a single configured model."""
    if not left or len(left) != len(right) or len(left) % 4:
        raise ValueError("incompatible vector lengths")
    pairs = tuple(
        zip(
            struct.iter_unpack("<f", left), struct.iter_unpack("<f", right), strict=True
        )
    )
    product = math.fsum(a[0] * b[0] for a, b in pairs)
    left_norm = math.fsum(a[0] ** 2 for a, _ in pairs)
    right_norm = math.fsum(b[0] ** 2 for _, b in pairs)
    denominator = math.sqrt(left_norm * right_norm)
    if not denominator or not math.isfinite(denominator) or not math.isfinite(product):
        raise ValueError("vectors must have finite nonzero norms")
    return max(-1.0, min(1.0, product / denominator))
