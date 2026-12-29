"""Build and verify an owner-local evaluation inventory, without network access."""

import json
import tempfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any

from acquire49 import CUAD, IBM, RELEASE, ROOT, save

from veridex.corpus31 import Record, build_assets, load_release


def records() -> list[Record]:
    groups = load_release()[0]
    names = "fir grove hazel ivy juniper kapok larch maple oak pine quince rowan spruce teak willow yew".split()
    for i, name in enumerate(names):
        groups.append(
            Record(
                id=name,
                project=f"{name.title()} Station",
                record=f"{name[:3].upper()}-{700 + i}",
                split="development" if i < 8 else "heldout",
                prior_notice=31 + i if i < 14 else 47 + i,
                current_notice=65 + i,
                budget=514000 + i * 12500,
                status="Approved" if i % 2 else "Pending",
                handover=f"October {i + 1}, 2027",
                inspection=f"September {i + 1}, 2027",
            )
        )
    return groups


def describe(
    path: Path,
    key: str,
    corpus: str,
    source: str,
    terms: str,
    locator: str,
    project: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    data = path.read_bytes()
    if not data:
        raise ValueError("Empty input")
    return dict(
        asset_id=key,
        document_id=version.split("-v")[0] if version else key,
        version_id=version or key + "-v1",
        corpus_id=corpus,
        path=str(path.relative_to(path.parent.parent) if project else path.name),
        format=path.suffix[1:],
        sha256=sha256(data).hexdigest(),
        size=len(data),
        project=project,
        period=None,
        approval="unknown",
        status="local-only",
        access_group="evaluation",
        provenance=source,
        rights=terms,
        expected_locators=[locator],
    )


def validate(rows: list[dict[str, Any]]) -> None:
    if Counter(r["corpus_id"] for r in rows) != {
        "public": 100,
        "meridian": 10,
        "generated": 140,
        "layout": 100,
    }:
        raise ValueError("Unexpected inventory")
    for field in ("asset_id", "sha256"):
        if len({r[field] for r in rows}) != 350:
            raise ValueError(f"Duplicate {field}")


def inventory() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(
        Path("datasets/releases/v0.1.0/manifest.json").read_text()
    )["assets"]
    for row in rows:
        source = Path("datasets/raw/v0.1.0") / row["path"]
        if (
            sha256(source.read_bytes()).hexdigest() != row["sha256"]
            or source.stat().st_size != row["size"]
        ):
            raise ValueError("Original changed")
        row["status"] = "original"
    for idx, line in enumerate((RELEASE / "contracts.psv").read_text().splitlines()):
        _, _, name = line.split("|")
        key = f"contract-{idx}"
        rows.append(
            describe(
                ROOT / f"{key}.pdf",
                key,
                "public",
                CUAD + name,
                "CUAD v1, The Atticus Project, CC BY 4.0. Underlying contract rights unknown. Local only.",
                "page 1",
            )
        )
    for image in json.loads((ROOT / "pages.json").read_text()):
        rows.append(
            describe(
                ROOT / image["file_name"],
                f"layout-{image['id']}",
                "layout",
                IBM + "#PNG/" + image["file_name"],
                "IBM DocLayNet, CDLA Permissive 1.0. Local only.",
                f"COCO/test.json image {image['id']}",
            )
        )
    with tempfile.TemporaryDirectory() as tmp:
        for group in records():
            for asset in build_assets(group, Path(tmp)):
                locator = {
                    "xlsx": "Approvals!B2",
                    "pptx": "slide 1",
                    "docx": "paragraph 2",
                    "eml": "body",
                    "pdf": "page 1",
                }[asset.format]
                row = describe(
                    asset.path,
                    asset.id,
                    "generated",
                    "Veridex M31 generator and M49 records",
                    "Original synthetic fixture",
                    locator,
                    group.project,
                    asset.logical_version,
                )
                row["split"] = group.split
                rows.append(row)
    validate(rows)
    return rows


def main() -> None:
    rows = inventory()
    payload = json.dumps(rows, sort_keys=True, indent=2).encode()
    if (
        sha256(payload).hexdigest()
        != (RELEASE / "inventory.sha256").read_text().strip()
    ):
        raise ValueError("Inventory changed")
    with tempfile.TemporaryDirectory() as tmp:
        for group in records():
            folder = ROOT / group.id
            if folder.is_symlink():
                raise ValueError("Unsafe project folder")
            folder.mkdir(exist_ok=True)
            for asset in build_assets(group, Path(tmp)):
                data = asset.path.read_bytes()
                if sha256(data).hexdigest() != next(
                    row["sha256"] for row in rows if row["asset_id"] == asset.id
                ):
                    raise ValueError("Non-reproducible fixture")
                save(folder / asset.path.name, data)
    save(ROOT / "inventory.json", payload)
    print(Counter(r["corpus_id"] for r in rows), sum(r["size"] for r in rows), "bytes")


if __name__ == "__main__":
    main()
