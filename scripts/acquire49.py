"""Explicit owner-only acquisition. No credentials, uploads or archive extraction to paths."""

import json
import struct
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path("datasets/raw/v0.4.0")
RELEASE = Path("datasets/releases/v0.4.0")
CUAD = "https://huggingface.co/datasets/theatticusproject/cuad/resolve/a3c393f5d103fd0c516374e4fdff676c8176dcb1/"
IBM = "https://codait-cos-dax.s3.us.cloud-object-storage.appdomain.cloud/dax-doclaynet/1.0.0/DocLayNet_core.zip"
OFFSET = 29999021762


def fetch(path: Path, url: str, length: int, start: int | None = None) -> bytes:
    if path.is_symlink():
        raise ValueError("Unsafe cache path")
    if path.exists():
        if path.stat().st_size != length:
            raise ValueError("Bad cache size")
        return path.read_bytes()
    if "--offline" in sys.argv:
        raise ValueError("Missing owner cache")
    if not 0 < length <= 14000000:
        raise ValueError("Invalid download length")
    headers = {} if start is None else {"Range": f"bytes={start}-{start + length - 1}"}
    for delay in (0, 3, 10):
        time.sleep(delay)
        try:
            with urlopen(Request(url, headers=headers), timeout=40) as response:
                if (
                    start is not None
                    and response.headers.get("Content-Range")
                    != f"bytes {start}-{start + length - 1}/30012083650"
                ):
                    raise ValueError("Unexpected range")
                data: bytes = response.read(length + 1)
                if len(data) != length:
                    raise ValueError("Unexpected size")
            with path.open("xb") as out:
                out.write(data)
            return data
        except OSError:
            if delay == 10:
                raise
    raise RuntimeError("Download failed")


def contract(item: tuple[int, str]) -> None:
    index, line = item
    blob, size, name = line.split("|")
    data = fetch(ROOT / f"contract-{index}.pdf", CUAD + name, int(size))
    if (
        not data.startswith(b"%PDF-")
        or sha1(b"blob " + size.encode() + b"\0" + data).hexdigest() != blob
    ):
        raise ValueError(f"Invalid CUAD Git blob {index}")


def member(chunk: bytes, crc: int, size: int, limit: int) -> bytes:
    if not chunk.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid local header")
    method = struct.unpack_from("<H", chunk, 8)[0]
    offset = 30 + sum(struct.unpack_from("<HH", chunk, 26))
    packed = chunk[offset : offset + size]
    raw = (
        zlib.decompressobj(-15).decompress(packed, limit + 1) if method == 8 else packed
    )
    if method not in (0, 8) or len(raw) > limit or zlib.crc32(raw) != crc:
        raise ValueError("Bad archive member")
    return raw


def save(path: Path, data: bytes) -> None:
    if path.is_symlink() or (path.exists() and path.read_bytes() != data):
        raise ValueError("Conflicting archive file")
    if not path.exists():
        with path.open("xb") as out:
            out.write(data)


def layout() -> None:
    directory = ROOT / "directory.zip"
    if (
        sha256(fetch(directory, IBM, 13061888, OFFSET)).hexdigest()
        != "bddbccee4a734d131ff92d86e26d20ef616e8b33ab7f8c1433cafb7e683c7b6f"
    ):
        raise ValueError("IBM directory changed")
    with ZipFile(directory) as archive:
        info = archive.getinfo("COCO/test.json")
        labels = fetch(ROOT / "annotations.zipfrag", IBM, 5793036, 0)
        if (
            sha256(labels).hexdigest()
            != "3d03ee7ff896a1b0af9b10a54a55e74861b5cfd944face09da1e6f899c6344cc"
        ):
            raise ValueError("IBM annotations changed")
        coco = json.loads(
            member(
                labels[info.header_offset + OFFSET :],
                info.CRC,
                info.compress_size,
                80000000,
            )
        )
        ids = {
            a["image_id"] for a in coco["annotations"] if a["bbox"] and a["category_id"]
        }
        docs = set()
        pages = []
        for image in coco["images"]:
            if (
                image["precedence"] == 0
                and image["id"] in ids
                and image["doc_name"] not in docs
            ):
                docs.add(image["doc_name"])
                pages.append(image)
                if len(pages) == 100:
                    break

        def page(image: dict[str, object]) -> None:
            entry = archive.getinfo("PNG/" + str(image["file_name"]))
            pos = OFFSET + entry.header_offset
            data = fetch(
                ROOT / f"page-{image['id']}.zipfrag",
                IBM,
                entry.compress_size + 256,
                pos,
            )
            png = member(data, entry.CRC, entry.compress_size, 8000000)
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid PNG")
            save(ROOT / str(image["file_name"]), png)

        with ThreadPoolExecutor(3) as pool:
            list(pool.map(page, pages))
        save(ROOT / "pages.json", json.dumps(pages, sort_keys=True).encode())


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(
            pool.map(
                contract,
                enumerate((RELEASE / "contracts.psv").read_text().splitlines()),
            )
        )
    print("CUAD verified")
    layout()
    print("DocLayNet verified")


if __name__ == "__main__":
    main()
