import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from veridex.corpus31 import RELEASE, build_assets, checks, load_release
from veridex.corpus31_review import verify
from veridex.extraction.parsers import PARSERS


def copy_release(root: Path) -> None:
    for name in ("synthetic-records.json", "extraction-labels.json"):
        (root / name).write_bytes((RELEASE / name).read_bytes())


def test_grouped_split_and_deterministic_generated_bytes(tmp_path: Path) -> None:
    records, labels = load_release()
    assert {item.id for item in records if item.split == "development"}.isdisjoint(
        item.id for item in records if item.split == "heldout"
    )
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    for record in records:
        first, second = build_assets(record, left), build_assets(record, right)
        assert len(first) == len(second) == 7
        assert len({item.id for item in first}) == 7
        assert all(
            a.path.read_bytes() == b.path.read_bytes()
            for a, b in zip(first, second, strict=True)
        )
        by_kind = {a.kind: a for a in first}
        assert (
            by_kind["contract-scan"].logical_version
            == by_kind["current-contract"].logical_version
        )
        assert (
            by_kind["prior-contract"].logical_version
            != by_kind["current-contract"].logical_version
        )
        assert all(a.split == labels[record.id].split for a in first)


@pytest.mark.parametrize("mutation", ["split", "identity", "duplicate", "missing"])
def test_rejects_invalid_split(tmp_path: Path, mutation: str) -> None:
    copy_release(tmp_path)
    path = tmp_path / "synthetic-records.json"
    data = json.loads(path.read_text())
    if mutation == "split":
        data["groups"][0]["split"] = "heldout"
    elif mutation == "identity":
        data["groups"][1]["record"] = data["groups"][0]["record"]
    elif mutation == "duplicate":
        data["groups"][1] = data["groups"][0]
    else:
        data["groups"].pop()
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_release(tmp_path)


def test_source_specific_labels_detect_wrong_value_and_version(tmp_path: Path) -> None:
    records, labels = load_release()
    record = records[0]
    assets = {item.kind: item for item in build_assets(record, tmp_path)}
    sheet = assets["approval-sheet"]
    report = PARSERS[sheet.format](sheet.path)
    label = labels[record.id]
    assert all(checks(sheet, report, label).values())
    assert not checks(sheet, report, label.model_copy(update={"budget": 1}))[
        "amount_and_format"
    ]
    current = assets["current-contract"]
    result = PARSERS[current.format](current.path)
    assert all(checks(current, result, label).values())
    assert not checks(assets["prior-contract"], result, label)["notice_page"]


def test_review_record_binds_exact_versions(tmp_path: Path) -> None:
    copy_release(tmp_path)
    review = tmp_path / "review.json"
    with pytest.raises(FileNotFoundError):
        verify(review, tmp_path)
    # Deliberately fictitious unit-test attestation; never release evidence.
    data = {
        "revision": "m31-independent-review-v1",
        "reviewer": "Synthetic unit test reviewer",
        "reviewed_on": date.today().isoformat(),
        "sources_sha256": hashlib.sha256(
            (tmp_path / "synthetic-records.json").read_bytes()
        ).hexdigest(),
        "labels_sha256": hashlib.sha256(
            (tmp_path / "extraction-labels.json").read_bytes()
        ).hexdigest(),
        "project_group_isolation": True,
        "version_and_scan_relationships": True,
        "exact_labels_and_locators": True,
        "privacy_and_provenance": True,
    }
    review.write_text(json.dumps(data))
    verify(review, tmp_path)
    (tmp_path / "extraction-labels.json").write_text("changed")
    with pytest.raises(ValueError):
        verify(review, tmp_path)
