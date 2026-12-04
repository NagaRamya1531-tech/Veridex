"""Optional offline CPU experiment on the annotated Horizon development table."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("--root", type=Path, default=Path("datasets/raw/v0.1.0"))
    args = parser.parse_args()
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    # Docling deliberately lives outside the worker's locked environment.
    from docling.datamodel.accelerator_options import (
        AcceleratorDevice,
        AcceleratorOptions,
    )
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption

    manifest = json.loads(Path("datasets/releases/v0.1.0/manifest.json").read_text())
    asset = next(a for a in manifest["assets"] if a["asset_id"] == "horizon-report")
    source = args.root / asset["path"]
    with source.open("rb") as stream:
        if (
            asset["rights"]["local_use"] != "approved"
            or hashlib.file_digest(stream, "sha256").hexdigest() != asset["sha256"]
        ):
            raise ValueError("fixture is not the approved local source")
    annotations = json.loads(Path("datasets/extraction/reference-v1.json").read_text())
    reference = next(
        r for r in annotations["references"] if r["asset"] == "horizon-report"
    )
    options = PdfPipelineOptions(
        artifacts_path=args.models.resolve(strict=True),
        do_ocr=False,
        enable_remote_services=False,
        accelerator_options=AcceleratorOptions(
            num_threads=1, device=AcceleratorDevice.CPU
        ),
        document_timeout=60,
    )
    options.table_structure_options.mode = TableFormerMode.FAST
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )
    for run in ("cold", "warm"):
        start = time.monotonic()
        result = converter.convert(source, page_range=(2, 2), raises_on_error=False)
        tables = result.document.tables
        actual = {}
        if tables:
            actual = {
                (cell.start_row_offset_idx, cell.start_col_offset_idx): cell.text
                for cell in tables[0].data.table_cells
            }
        expected = reference["cells"]
        matched = sum(
            actual.get((i, j)) == value
            for i, row in enumerate(expected)
            for j, value in enumerate(row)
        )
        print(
            json.dumps(
                {
                    "run": run,
                    "status": str(result.status),
                    "seconds": round(time.monotonic() - start, 3),
                    "tables": len(tables),
                    "cell_matches": matched,
                    "cell_total": sum(map(len, expected)),
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
