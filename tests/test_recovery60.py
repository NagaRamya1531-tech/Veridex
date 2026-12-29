from hashlib import sha256
from uuid import uuid4

import pytest

from veridex.recovery60 import copy_verified, quota_drill


def test_restore_requires_independent_hash_and_complete_inventory(tmp_path):
    key = uuid4()
    data = b"verified"
    records = [(key, sha256(data).hexdigest(), len(data))]
    original = tmp_path / str(key)
    with pytest.raises(FileNotFoundError):
        copy_verified(tmp_path, tmp_path / "missing", records)
    original.write_bytes(data)
    assert copy_verified(tmp_path, tmp_path / "clean", records) == 1
    original.write_bytes(b"modified")
    with pytest.raises(ValueError, match="Corrupt"):
        copy_verified(tmp_path, tmp_path / "corrupt", records)
    with pytest.raises(FileExistsError):
        copy_verified(tmp_path, tmp_path / "clean", records)
    assert (tmp_path / "clean" / str(key)).read_bytes() == data


def test_quota_survives_restore(tmp_path):
    quota_drill(tmp_path)
