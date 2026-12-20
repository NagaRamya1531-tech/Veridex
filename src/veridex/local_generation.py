"""M11-v1 local experiment. Pinned Gemma 2B GGUF, llama.cpp CPU."""

import hashlib
import re
import subprocess
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from veridex.context import Passage
from veridex.generation import FIELDS, Claim, Draft, clauses

DIGEST = "c1864a5eb19305c40519da12cc543519e48a0697ecd30e15d5ac228644957d12"


def gemma(question: str, items: tuple[Passage, ...]) -> str:
    rows = [(p.key, line) for p in items for line in clauses(p)]
    if not 1 <= len(rows) <= 9 or any(len(line) > 512 for _, line in rows):
        return Draft(status="insufficient", claims=()).model_dump_json()
    options = "\n".join(f"{n}. {line[3:]}" for n, (_, line) in enumerate(rows, 1))
    prompt = (
        f"<start_of_turn>user\nWhich line states the {FIELDS[question].lower()}? "
        "Answer with only its number or 0 if missing.\n"
        + options.replace("<", "&lt;")
        + "<end_of_turn>\n<start_of_turn>model\n"
    )
    model = Path.home() / ".ollama/models/blobs" / ("sha256-" + DIGEST)
    with model.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != DIGEST:
            raise OSError("Model checksum mismatch")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "input"
        path.write_text(prompt + "\n")  # llama-completion strips one final newline.
        try:
            result = subprocess.run(
                [
                    which("llama-completion") or "llama-completion",
                    "--offline",
                    "-m",
                    str(model),
                    "--device",
                    "none",
                    "--no-conversation",
                    "--no-display-prompt",
                    "--no-warmup",
                    "--temp",
                    "0",
                    "-n",
                    "4",
                    "--grammar",
                    f"root ::= [0-{len(rows)}]",
                    "-f",
                    str(path),
                ],
                capture_output=True,
                timeout=60,
                check=True,
                env={},
                stdin=subprocess.DEVNULL,
            )
        except subprocess.SubprocessError:
            raise OSError("Local inference unavailable") from None
    choice = result.stdout.strip().removesuffix(b"[end of text]").strip()
    if not re.fullmatch(rb"[1-9]", choice) or int(choice) > len(rows):
        return Draft(status="insufficient", claims=()).model_dump_json()
    key, line = rows[int(choice) - 1]
    return Draft(
        status="answered", claims=(Claim(evidence_id=key, quote=line),)
    ).model_dump_json()
