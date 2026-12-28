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


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("current_notice", "0 calendar days"),
        ("prior_notice", "5 calendar days"),
        ("inspection", "March 12, 202"),
        ("handover", "April 16, 202"),
        ("budget", 1),
        ("status", "Pending"),
        ("record", "ALD-418"),
    ],
)
def test_release_rejects_mislabeled_source(
    tmp_path: Path, field: str, bad_value: str | int
) -> None:
    copy_release(tmp_path)
    path = tmp_path / "extraction-labels.json"
    data = json.loads(path.read_text())
    data["groups"][0][field] = bad_value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="source and label mismatch"):
        load_release(tmp_path)


@pytest.mark.parametrize(
    "kind,field,bad_value,check",
    [
        ("current-contract", "current_notice", "0 calendar days", "notice_page"),
        ("prior-contract", "prior_notice", "5 calendar days", "notice_page"),
        ("inspection-deck", "inspection", "March 12, 202", "inspection_slide"),
        ("handover-report", "handover", "April 16, 202", "handover_paragraph"),
        ("inspection-mail", "inspection", "March 12, 202", "message_body"),
        ("inspection-mail", "current_notice", "0 calendar days", "attachment_page"),
    ],
)
def test_complete_field_not_substring(
    tmp_path: Path, kind: str, field: str, bad_value: str, check: str
) -> None:
    records, labels = load_release()
    record = records[0]
    asset = next(a for a in build_assets(record, tmp_path) if a.kind == kind)
    result = PARSERS[asset.format](asset.path)
    label = labels[record.id]
    assert all(checks(asset, result, label).values())
    assert not checks(asset, result, label.model_copy(update={field: bad_value}))[check]


@pytest.mark.parametrize(
    "mutation", ["range", "coordinate", "duplicate", "hidden", "wrong_sheet"]
)
def test_sheet_invalid_source_coordinates(tmp_path: Path, mutation: str) -> None:
    from veridex.extraction.contracts import Sheet

    records, labels = load_release()
    record = records[0]
    asset = next(
        a for a in build_assets(record, tmp_path) if a.kind == "approval-sheet"
    )
    result = PARSERS[asset.format](asset.path)
    assert all(checks(asset, result, labels[record.id]).values())
    element = next(e for e in result.elements if e.cells)
    assert isinstance(element.locator, Sheet)
    if mutation == "range":
        element.locator.range = "Z99:Z100"
    elif mutation == "coordinate":
        element.cells[0].row = 2
    elif mutation == "duplicate":
        element.cells.append(element.cells[0].model_copy())
    elif mutation == "hidden":
        element.cells[0].address = "A3"
        element.cells[0].row = 3
    else:
        element.locator.sheet = "Other"
    assert not checks(asset, result, labels[record.id])["locator_kind"]


@pytest.mark.parametrize(
    "part,field,bad_value",
    [
        ("1.1", "message_id", "<other-inspection@meridian.example.invalid>"),
        ("1.1", "thread_id", "<other-inspection@meridian.example.invalid>"),
        ("1.1", "part", "1.99"),
        ("1.2", "message_id", "<other-inspection@meridian.example.invalid>"),
        ("1.2", "thread_id", "<other-inspection@meridian.example.invalid>"),
        ("1.2", "part", "1.98"),
        ("1.2", "filename", "other.pdf"),
        ("headers", "thread_id", "<other-inspection@meridian.example.invalid>"),
    ],
)
def test_email_invalid_source_identity(
    tmp_path: Path, part: str, field: str, bad_value: str
) -> None:
    from veridex.extraction.contracts import Email

    records, labels = load_release()
    record = records[0]
    asset = next(
        a for a in build_assets(record, tmp_path) if a.kind == "inspection-mail"
    )
    result = PARSERS[asset.format](asset.path)
    assert all(checks(asset, result, labels[record.id]).values())
    for element in result.elements:
        if isinstance(element.locator, Email) and element.locator.part == part:
            setattr(element.locator, field, bad_value)
    outcome = checks(asset, result, labels[record.id])
    assert not outcome["locator_kind"]
    assert not outcome[
        {"headers": "message_header", "1.1": "message_body", "1.2": "attachment_page"}[
            part
        ]
    ]


def test_generated_authorship_and_mixed_versions(tmp_path: Path) -> None:
    from zipfile import ZipFile

    records, labels = load_release()
    record = records[0]
    assets = {item.kind: item for item in build_assets(record, tmp_path)}
    with ZipFile(assets["inspection-deck"].path) as deck:
        metadata = deck.read("docProps/core.xml")
        assert b"<dc:creator>Veridex</dc:creator>" in metadata
        assert b"<cp:lastModifiedBy>Veridex</cp:lastModifiedBy>" in metadata
    asset = assets["current-contract"]
    result = PARSERS[asset.format](asset.path)
    label = labels[record.id]
    result.elements.append(
        result.elements[-1].model_copy(
            update={"text": f"Superseded term: {label.prior_notice}."}
        )
    )
    assert not checks(asset, result, label)["other_version_absent"]


def test_recalculation_unit_drift_and_contradictory_attachment(tmp_path: Path) -> None:
    records, labels = load_release()
    record = records[0]
    assets = {item.kind: item for item in build_assets(record, tmp_path)}
    label = labels[record.id]
    sheet = assets["approval-sheet"]
    for address, value in (("D2", label.budget * 2), ("B1", "Amount EUR")):
        result = PARSERS[sheet.format](sheet.path)
        cell = next(c for e in result.elements for c in e.cells if c.address == address)
        cell.value = value
        assert not all(checks(sheet, result, label).values())
    mail = assets["inspection-mail"]
    result = PARSERS[mail.format](mail.path)
    result.elements[-1].text = f"Termination notice: {label.prior_notice}."
    assert not checks(mail, result, label)["attachment_page"]
