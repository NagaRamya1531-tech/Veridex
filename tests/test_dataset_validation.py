import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from veridex.datasets.contracts import Benchmark, Manifest, PDFLocator, Relationship
from veridex.datasets.validation import validate

RELEASE = Path(__file__).resolve().parents[1] / "datasets/releases/v0.1.0"


@pytest.fixture
def sample():
    manifest = Manifest.model_validate_json((RELEASE / "manifest.json").read_bytes())
    benchmark = Benchmark.model_validate_json((RELEASE / "questions.json").read_bytes())
    manifest.assets = [a for a in manifest.assets if a.asset_id == "horizon-report"]
    manifest.assets[0].relationships = []
    benchmark.questions = [
        q for q in benchmark.questions if q.question_id == "remaining"
    ]
    return manifest, benchmark


def test_committed_contracts_validate_offline():
    subprocess.run(
        [
            sys.executable,
            "-m",
            "veridex.datasets",
            "validate",
            "--manifest",
            str(RELEASE / "manifest.json"),
            "--questions",
            str(RELEASE / "questions.json"),
        ],
        check=True,
    )


def test_malformed_manifest():
    with pytest.raises(ValidationError):
        Manifest.model_validate({"schema_version": 2, "dataset_version": "v0.1.0"})


def test_invalid_page():
    with pytest.raises(ValidationError):
        PDFLocator(kind="pdf", page=0)


def test_missing_file_and_hash_mismatch(sample, tmp_path):
    manifest, benchmark = sample
    asset = manifest.assets[0]
    assert any("missing" in error for error in validate(manifest, benchmark, tmp_path))
    path = tmp_path / asset.path
    path.parent.mkdir()
    path.write_bytes(b"%PDF-controlled test bytes")
    asset.size = path.stat().st_size
    assert any(
        "SHA-256 mismatch" in error for error in validate(manifest, benchmark, tmp_path)
    )
    asset.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    assert validate(manifest, benchmark, tmp_path) == []


@pytest.mark.parametrize(
    "unsafe", ["../report.pdf", "/tmp/report.pdf", "meridian\\report.pdf"]
)
def test_unsafe_path(sample, tmp_path, unsafe):
    manifest, benchmark = sample
    manifest.assets[0].path = unsafe
    assert any(
        "safe relative" in error for error in validate(manifest, benchmark, tmp_path)
    )


def test_symlink_escape(sample, tmp_path):
    manifest, benchmark = sample
    root = tmp_path / "root"
    root.mkdir()
    (root / "meridian").symlink_to(tmp_path, target_is_directory=True)
    assert any(
        "outside the corpus" in error for error in validate(manifest, benchmark, root)
    )


def test_duplicate_asset_and_missing_relationship(sample):
    manifest, benchmark = sample
    asset = manifest.assets[0]
    asset.relationships = [Relationship(kind="references", asset_id="missing")]
    manifest.assets.append(asset.model_copy())
    errors = validate(manifest, benchmark, None)
    assert "duplicate asset ID" in errors
    assert any("invalid references target" in error for error in errors)


def test_revision_cycle(sample):
    manifest, benchmark = sample
    original = manifest.assets[0]
    revised = original.model_copy(
        update={
            "asset_id": "revised",
            "version_id": "revision-v2",
            "path": "meridian/revised.pdf",
            "relationships": [
                Relationship(kind="supersedes", asset_id=original.asset_id)
            ],
        }
    )
    original.relationships = [Relationship(kind="supersedes", asset_id="revised")]
    manifest.assets.append(revised)
    assert any(
        "revision cycle" in error for error in validate(manifest, benchmark, None)
    )


def test_invalid_evidence_and_family_split(sample):
    manifest, benchmark = sample
    question = benchmark.questions[0]
    question.evidence[0].locator = PDFLocator(kind="pdf", page=99)
    repeated = question.model_copy(
        update={"question_id": "another", "split": "development"}
    )
    benchmark.questions.append(repeated)
    errors = validate(manifest, benchmark, None)
    assert any("scope or anchors" in error for error in errors)
    assert any("crosses splits" in error for error in errors)


def test_denied_label_cannot_disclose_answer(sample):
    manifest, benchmark = sample
    question = benchmark.questions[0]
    question.outcome = "access_denied"
    question.restricted_assets = [manifest.assets[0].asset_id]
    errors = validate(manifest, benchmark, None)
    assert any("must not include an answer" in error for error in errors)
    assert any("invalid restricted asset" in error for error in errors)


def test_pdf_inspection_rejects_out_of_bounds_anchor(sample, tmp_path):
    pdf = pytest.importorskip("reportlab.pdfgen.canvas")
    manifest, benchmark = sample
    asset = manifest.assets[0]
    path = tmp_path / asset.path
    path.parent.mkdir()
    canvas = pdf.Canvas(str(path), invariant=True)
    canvas.drawString(50, 700, "Controlled one-page fixture")
    canvas.save()
    asset.size = path.stat().st_size
    asset.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    assert validate(manifest, benchmark, tmp_path, inspect=True) == []
    asset.expected_locators.append(PDFLocator(kind="pdf", page=2))
    assert any(
        "outside the PDF" in error
        for error in validate(manifest, benchmark, tmp_path, inspect=True)
    )
