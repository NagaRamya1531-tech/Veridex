"""Bounded English static embeddings for verified public passages only."""

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np

from veridex import retrieval

ROOT = Path(".veridex/potion")
REVISION = "389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da"
FILES = {
    "model.safetensors": (
        7559256,
        "f95ffde02ad06f63ae38eb9d400038cd5ccaf8411ec3cb650c6025113f96cbb8",
    ),
    "tokenizer.json": (
        683666,
        "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
    ),
}


def verified(name: str, data: bytes) -> bytes:
    size, digest = FILES[name]
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError("Static embedding artifact mismatch")
    return data


def load(name: str) -> bytes:
    try:
        with (ROOT / name).open("rb") as f:
            return verified(name, f.read(FILES[name][0] + 1))
    except OSError as exc:
        raise ValueError("Missing verified embedding artifacts") from exc


def prepare() -> None:
    import httpx

    ROOT.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if (ROOT / name).exists():
            load(name)
            continue
        url = (
            f"https://huggingface.co/minishlab/potion-base-2M/resolve/{REVISION}/{name}"
        )
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            if response.status_code != 200:
                raise ValueError(f"Model download failed ({response.status_code})")
            data = bytearray()
            for part in response.iter_bytes(65536):
                data.extend(part)
                if len(data) > FILES[name][0]:
                    raise ValueError("Oversized artifact")
        (ROOT / name).write_bytes(verified(name, bytes(data)))
    model()


class Static:
    def __init__(self) -> None:
        self.vocab: dict[str, int] = json.loads(load("tokenizer.json"))["model"][
            "vocab"
        ]
        # Only the byte-identical pinned F32 artifact is accepted. No pickle or remote code.
        data = load("model.safetensors")
        offset = int.from_bytes(data[:8], "little") + 8
        self.weights = np.frombuffer(data, dtype="<f4", offset=offset).reshape(
            len(self.vocab), 64
        )

    def pieces(self, word: str) -> list[int]:
        if len(word) > 100:
            return []
        start = 0
        ids = []
        while start < len(word):
            for end in range(len(word), start, -1):
                key = ("##" if start else "") + word[start:end]
                if key in self.vocab:
                    ids.append(self.vocab[key])
                    start = end
                    break
            else:
                return []
        return ids

    def encode(self, text: str) -> tuple[float, ...]:
        clean = (
            unicodedata.normalize("NFKD", text[:8192].casefold())
            .encode("ascii", "ignore")
            .decode()
        )
        ids = []
        for word in re.findall(r"[a-z0-9]+", clean):
            ids.extend(self.pieces(word))
            if len(ids) >= 512:
                break
        if not ids:
            return ()
        pooled = self.weights[ids[:512]].mean(axis=0, dtype=np.float64)
        norm = float(np.linalg.norm(pooled))
        if not norm:
            return ()
        return tuple(float(x) for x in pooled / norm)


@lru_cache(maxsize=1)
def model() -> Static:
    return Static()


def rank(
    rows: Sequence[retrieval.Candidate],
    texts: Mapping[str, str],
    question: str,
    mode: retrieval.Mode,
) -> list[retrieval.Hit]:
    if mode == "bm25":
        return retrieval.bm25(rows, question)[:20]
    encoder = model()
    query = encoder.encode(question)
    dense = []
    if query:
        for row in rows:
            vector = encoder.encode(texts[row.key])
            if vector:
                dense.append(retrieval.Candidate(row.key, vector, row.terms))
    neighbors = retrieval.dense(dense, query)[:20] if dense else []
    if mode == "dense":
        return neighbors
    if mode != "hybrid":
        raise ValueError("unsupported mode")
    return retrieval.rrf(retrieval.bm25(rows, question)[:20], neighbors, k=60)[:20]


if __name__ == "__main__":
    prepare()
