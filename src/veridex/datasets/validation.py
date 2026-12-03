import hashlib
from collections import Counter
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from .contracts import Asset, Benchmark, Locator, Manifest
from .inspection import inspect_anchors

RELEASE_COUNTS = {
    ("public", "financial"): 3,
    ("public", "contract"): 5,
    ("public", "budget"): 2,
    ("synthetic", "financial"): 1,
    ("synthetic", "contract"): 1,
    ("synthetic", "budget"): 1,
    ("synthetic", "presentation"): 2,
    ("synthetic", "scan"): 2,
    ("synthetic", "policy"): 1,
    ("synthetic", "revision"): 2,
}
OFFICE_PARTS = {
    "xlsx": "xl/workbook.xml",
    "pptx": "ppt/presentation.xml",
    "docx": "word/document.xml",
}


def artifact_path(root: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or "\\" in name:
        raise ValueError("expected a safe relative artifact path")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("artifact resolves outside the corpus")
    return path


def validate_file(asset: Asset, root: Path) -> None:
    path = artifact_path(root, asset.path)
    extension = "pdf" if asset.format == "scan" else asset.format
    if path.suffix.lower() != f".{extension}":
        raise ValueError("filename format mismatch")
    if not path.is_file():
        raise ValueError("artifact is missing")
    if path.stat().st_size != asset.size:
        raise ValueError("byte size mismatch")
    with path.open("rb") as stream:
        header = stream.read(5)
        stream.seek(0)
        if hashlib.file_digest(stream, "sha256").hexdigest() != asset.sha256:
            raise ValueError("SHA-256 mismatch")
    if extension == "pdf":
        if header != b"%PDF-":
            raise ValueError("invalid PDF header")
    else:
        with ZipFile(path) as archive:
            if OFFICE_PARTS[extension] not in archive.namelist():
                raise ValueError("invalid Office package format")


def validate_locator(asset: Asset, locator: Locator) -> bool:
    kind = "pdf" if asset.format == "scan" else asset.format
    return locator.kind == kind


def validate(
    manifest: Manifest,
    benchmark: Benchmark,
    root: Path | None,
    *,
    release: bool = False,
    inspect: bool = False,
) -> list[str]:
    errors: list[str] = []
    assets = {asset.asset_id: asset for asset in manifest.assets}
    if manifest.dataset_version != benchmark.dataset_version:
        errors.append("dataset versions differ")
    if len(assets) != len(manifest.assets):
        errors.append("duplicate asset ID")
    if len({asset.path for asset in manifest.assets}) != len(manifest.assets):
        errors.append("duplicate artifact path")
    versions: dict[tuple[str, str], str] = {}
    parents: dict[str, str] = {}
    for asset in manifest.assets:
        prefix = asset.asset_id
        key = (asset.corpus_id, asset.version_id)
        if versions.setdefault(key, asset.document_id) != asset.document_id:
            errors.append(f"{prefix}: version ID reused for another document")
        try:
            artifact_path(root or Path.cwd(), asset.path)
            if root is not None:
                validate_file(asset, root)
                if release or inspect:
                    errors.extend(
                        f"{prefix}: {error}"
                        for error in inspect_anchors(
                            asset, artifact_path(root, asset.path)
                        )
                    )
        except (ValueError, OSError, BadZipFile, ImportError) as error:
            errors.append(f"{prefix}: {error}")
        if asset.rights.local_use != "approved":
            errors.append(f"{prefix}: local use requires approval")
        if (asset.provenance.kind == "public") != (asset.corpus_id != "meridian"):
            errors.append(f"{prefix}: provenance does not match corpus")
        if asset.provenance.kind == "public" and asset.provenance.retrieved_on is None:
            errors.append(f"{prefix}: public provenance requires retrieval date")
        if (
            asset.provenance.kind == "generated"
            and asset.provenance.generator_revision is None
        ):
            errors.append(f"{prefix}: generated provenance requires generator revision")
        if any(
            not validate_locator(asset, locator) for locator in asset.expected_locators
        ):
            errors.append(f"{prefix}: locator format mismatch")
        for link in asset.relationships:
            target = assets.get(link.asset_id)
            if (
                target is None
                or target.asset_id == prefix
                or target.corpus_id != asset.corpus_id
            ):
                errors.append(f"{prefix}: invalid {link.kind} target")
                continue
            if link.kind in {"supersedes", "amends"}:
                if (
                    prefix in parents
                    or asset.document_id != target.document_id
                    or asset.version_id == target.version_id
                    or (link.kind == "supersedes" and asset.approval == "draft")
                ):
                    errors.append(f"{prefix}: invalid revision parent")
                parents[prefix] = target.asset_id
            if link.kind == "scan_of" and (
                asset.format != "scan"
                or target.format != "pdf"
                or asset.document_id != target.document_id
                or asset.version_id != target.version_id
            ):
                errors.append(f"{prefix}: invalid scan source")
    for start in parents:
        seen: set[str] = set()
        current = start
        while current in parents:
            if current in seen:
                errors.append(f"{start}: revision cycle")
                break
            seen.add(current)
            current = parents[current]

    question_ids: set[str] = set()
    families: dict[str, str] = {}
    for question in benchmark.questions:
        prefix = question.question_id
        if prefix in question_ids:
            errors.append(f"{prefix}: duplicate question ID")
        question_ids.add(prefix)
        if families.setdefault(question.family, question.split) != question.split:
            errors.append(f"{prefix}: question family crosses splits")
        if question.outcome == "answerable":
            if (
                not question.answer
                or not question.evidence
                or question.restricted_assets
            ):
                errors.append(f"{prefix}: answer and evidence required")
        elif (
            question.answer
            or question.evidence
            or question.variants
            or question.calculation
        ):
            errors.append(f"{prefix}: abstention must not include an answer")
        if (question.outcome == "access_denied") != bool(question.restricted_assets):
            errors.append(
                f"{prefix}: restricted assets required only for access denial"
            )
        for evidence in question.evidence:
            linked_asset = assets.get(evidence.asset_id)
            if (
                linked_asset is None
                or linked_asset.corpus_id != question.corpus_id
                or linked_asset.access_group not in question.access_groups
                or evidence.locator not in linked_asset.expected_locators
                or (
                    question.version_scope == "current"
                    and linked_asset.approval in {"superseded", "draft"}
                )
                or (
                    question.as_of
                    and linked_asset.effective_date
                    and linked_asset.effective_date > question.as_of
                )
            ):
                errors.append(
                    f"{prefix}: evidence is outside the declared scope or anchors"
                )
        for asset_id in question.restricted_assets:
            linked_asset = assets.get(asset_id)
            if (
                linked_asset is None
                or linked_asset.corpus_id != question.corpus_id
                or (linked_asset.access_group in question.access_groups)
            ):
                errors.append(f"{prefix}: invalid restricted asset")
    if release:
        counts = Counter(
            (
                "public" if asset.provenance.kind == "public" else "synthetic",
                asset.category,
            )
            for asset in manifest.assets
        )
        if counts != RELEASE_COUNTS:
            errors.append(
                "release requires the specified 10 public and 10 synthetic files"
            )
        if Counter(question.outcome for question in benchmark.questions) != {
            "answerable": 24,
            "insufficient_evidence": 3,
            "access_denied": 3,
        }:
            errors.append(
                "release requires 24 answerable, 3 insufficient and 3 denied questions"
            )
        if set(families.values()) != {"held_out", "development"}:
            errors.append("release requires development and held-out families")
    return errors
