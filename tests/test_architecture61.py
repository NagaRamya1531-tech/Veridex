"""Regression against accidental runtime imports of offline-only modules."""

import json
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "entry", ["veridex.api.app", "veridex.cloud_worker", "veridex.cloud"]
)
def test_runtime_import_closure(entry):
    modules = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-c",
                "import importlib,json,sys;importlib.import_module(sys.argv[1]);print(json.dumps(sorted(sys.modules)))",
                entry,
            ],
            text=True,
            timeout=45,
        )
    )
    assert entry in modules
    forbidden = (
        "veridex.approval53",
        "veridex.reader44",
        "veridex.recovery60",
        "veridex.provider_rag",
        "veridex.provider_fixtures",
        "veridex.benchmark37",
        "veridex.corpus31",
        "veridex.local_generation",
        "veridex.release58",
    )
    assert not [m for m in modules if m.startswith(forbidden)]
