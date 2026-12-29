import importlib
from pathlib import Path

import pytest


def test_projects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend("scripts")
    groups = importlib.import_module("inventory49").records()
    assert (
        len({g.record for g in groups})
        == len({g.project for g in groups})
        == len(groups)
        == 20
    )
    assert len({d for g in groups for d in (g.prior_notice, g.current_notice)}) == 40
    assert sum(g.split == "development" for g in groups) == 10


def test_count_and_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend("scripts")
    validate = importlib.import_module("inventory49").validate
    rows = [
        dict(corpus_id=c, asset_id=f"{c}-{i}", sha256=f"{c}-{i}")
        for c, n in (
            ("public", 100),
            ("meridian", 10),
            ("generated", 140),
            ("layout", 100),
        )
        for i in range(n)
    ]
    validate(rows)
    with pytest.raises(ValueError, match="Unexpected"):
        validate(rows[:-1])
    for field in ("asset_id", "sha256"):
        with pytest.raises(ValueError, match="Duplicate"):
            validate(rows[:-1] + [{**rows[-1], field: rows[0][field]}])


def test_bounded_member_and_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend("scripts")
    module = importlib.import_module("acquire49")
    with pytest.raises(ValueError):
        module.member(b"abc", 0, 3, 2)
    path = tmp_path / "sample"
    module.save(path, b"ok")
    module.save(path, b"ok")
    with pytest.raises(ValueError):
        module.save(path, b"bad")
    link = tmp_path / "other"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        module.save(link, b"ok")
    assert path.read_bytes() == b"ok"
