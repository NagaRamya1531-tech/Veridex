from collections import Counter
from pathlib import Path

import pytest

from veridex import benchmark37 as b


def test_freeze_and_scopes() -> None:
    rows = b.frozen()
    assert Counter(r.disposition for r in rows) == {
        "answered": 175,
        "denied": 10,
        "insufficient": 15,
    }
    for row in rows:
        assert (row.corpus in {"alder", "birch"}) == (row.split == "development")
        assert (row.role == "outsider") == (row.disposition == "denied")
        assert bool(row.answers) == bool(row.anchors) == (row.disposition == "answered")
        assert all(a.startswith(row.corpus + "/") for a in row.anchors)
        assert (row.scope == "archive+current") == any(
            "/prior-contract#" in a for a in row.anchors
        )
        if row.category == "multi-document":
            assert len({a.split("#")[0] for a in row.anchors}) == 2
        if row.category == "numerical":
            assert row.calculation
    for project in {r.corpus for r in rows}:
        assert {
            k
            for r in rows
            if r.corpus == project and r.category == "legal"
            for k in r.answers
        } == {"notice", "attachment"}


def test_reject_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("questions.psv", "cases.sha256"):
        (tmp_path / name).write_bytes((b.ROOT / name).read_bytes())
    path = tmp_path / "questions.psv"
    path.write_text(path.read_text().replace("When", "Why", 1))
    monkeypatch.setattr(b, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="drift"):
        b.frozen()
