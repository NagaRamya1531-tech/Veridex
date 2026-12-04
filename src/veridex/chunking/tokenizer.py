"""Load the pinned cl100k_base vocabulary without an encoding registry or network."""

import base64
import hashlib
from pathlib import Path

from tiktoken import Encoding

VOCAB_SHA256 = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
VOCAB_PATH = Path(".veridex/tokenizers/cl100k_base.tiktoken")
PATTERN = (
    r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+"
    r"| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s"
)


def load_tokenizer(path: Path) -> Encoding:
    with path.open("rb") as source:
        vocabulary = source.read(2 * 1024 * 1024)
    if hashlib.sha256(vocabulary).hexdigest() != VOCAB_SHA256:
        raise ValueError("incorrect cl100k_base vocabulary checksum")
    ranks = {}
    for line in vocabulary.splitlines():
        token, rank = line.split()
        ranks[base64.b64decode(token, validate=True)] = int(rank)
    return Encoding(
        "cl100k_base", pat_str=PATTERN, mergeable_ranks=ranks, special_tokens={}
    )
