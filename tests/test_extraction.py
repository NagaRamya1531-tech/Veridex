import hashlib
import json
import os
import shutil
from uuid import uuid4

import psycopg
import pytest
from psycopg_pool import ConnectionPool
from pypdf import PdfReader, PdfWriter

from veridex.extraction.parsers import PARSERS
from veridex.extraction.worker import ExtractionQueue, local_database
from veridex.ingestion.contracts import Metadata, Target
from veridex.ingestion.files import inspect_upload
from veridex.ingestion.registry import Registry
from veridex.ingestion.storage import LocalStore


@pytest.fixture
def digital(tmp_path):
    canvas_type = pytest.importorskip("reportlab.pdfgen.canvas").Canvas
    path = tmp_path / "table.pdf"
    canvas = canvas_type(str(path), invariant=True)
    canvas.drawString(50, 740, "1. Capital budget")
    for y in (640, 665, 690):
        canvas.line(50, y, 300, y)
    for x in (50, 180, 300):
        canvas.line(x, 640, x, 690)
    canvas.drawString(60, 675, "Category")
    canvas.drawString(190, 675, "USD")
    canvas.drawString(60, 650, "Construction")
    canvas.drawString(190, 650, "1500.25")
    canvas.save()
    return path


def test_digital_pdf_table_and_page_anchors(digital):
    result = PARSERS["pdf"](digital)
    assert result.expected == result.covered == 1
    cells = next(
        element.cells for element in result.elements if element.kind == "table"
    )
    assert [(c.row, c.column, c.value) for c in cells] == [
        (1, 1, "Category"),
        (1, 2, "USD"),
        (2, 1, "Construction"),
        (2, 2, "1500.25"),
    ]
    assert all(c.box is not None for c in cells)
    assert any(
        element.kind == "heading" and element.text == "1. Capital budget"
        for element in result.elements
    )
    assert all(element.locator.page == 1 for element in result.elements)


def test_mixed_pdf_runs_ocr_only_for_scan(digital, tmp_path):
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract is not installed")
    pdfium = pytest.importorskip("pypdfium2")
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    utils = pytest.importorskip("reportlab.lib.utils")
    with pdfium.PdfDocument(digital) as pdf:
        bitmap = pdf[0].render(scale=2)
        image = bitmap.to_pil().copy()
        bitmap.close()
    scan = tmp_path / "scan.pdf"
    canvas = reportlab.Canvas(str(scan), invariant=True)
    canvas.drawImage(utils.ImageReader(image), 0, 0, 595, 842)
    canvas.save()
    combined = tmp_path / "mixed.pdf"
    writer = PdfWriter()
    for path in (digital, scan):
        writer.add_page(PdfReader(path).pages[0])
    writer.write(combined)
    result = PARSERS["pdf"](combined)
    assert result.covered == 2
    assert any(
        e.method == "native_layout" and e.locator.page == 1 for e in result.elements
    )
    assert any(
        e.method == "ocr" and e.locator.page == 2 and "Capital" in e.text
        for e in result.elements
    )
    assert not any(e.method == "ocr" and e.locator.page == 1 for e in result.elements)


def test_excel_preserves_merges_formula_and_hidden_policy(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    path = tmp_path / "book.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet["A1"] = "Capital budget"
    sheet.merge_cells("A1:B1")
    sheet["A2"] = 10
    sheet["B2"] = "=A2*2"
    sheet["A3"] = "hidden"
    sheet.row_dimensions[3].hidden = True
    book.create_sheet("Extra").append(["Detail"])
    book.save(path)
    result = PARSERS["xlsx"](path)
    cells = {
        c.address: c
        for e in result.elements
        if e.locator.sheet == sheet.title
        for c in e.cells
    }
    assert cells["A1"].column_span == 2
    assert cells["B2"].formula == "=A2*2" and cells["B2"].cached is None
    assert cells["A2"].value == 10 and "A3" not in cells and result.covered == 2


def test_powerpoint_shapes_and_table(tmp_path):
    pptx = pytest.importorskip("pptx")
    path = tmp_path / "deck.pptx"
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Investment"
    table = slide.shapes.add_table(1, 2, 100, 100, 10000, 10000).table
    table.cell(0, 0).text = "Scope"
    table.cell(0, 1).text = "USD"
    deck.save(path)
    result = PARSERS["pptx"](path)
    assert result.elements[0].text == "Investment"
    assert next(e.cells for e in result.elements if e.kind == "table")[1].value == "USD"


def test_word_hierarchy_and_interleaved_table(tmp_path):
    docx = pytest.importorskip("docx")
    path = tmp_path / "guide.docx"
    doc = docx.Document()
    doc.add_heading("Capital", 1)
    doc.add_paragraph("Approval required")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "USD"
    doc.save(path)
    result = PARSERS["docx"](path)
    assert [e.kind for e in result.elements] == ["heading", "paragraph", "table"]
    assert result.elements[-1].locator.heading == ("Capital",)
    assert result.elements[-1].cells[0].value == "USD"


def test_local_database_is_fail_closed():
    assert local_database("host=/tmp/veridex")
    assert not local_database("host=db.example.com sslmode=verify-full")
    assert not local_database("host=127.0.0.1 hostaddr=10.0.0.1")


@pytest.mark.parametrize("scenario", ["success", "stale", "revoked", "tampered", "cli"])
def test_fenced_publication(digital, tmp_path, scenario):
    dsns = [
        os.getenv(f"VERIDEX_TEST_{role}_DSN") for role in ("ADMIN", "APP", "WORKER")
    ]
    if not all(dsns):
        pytest.skip("disposable PostgreSQL configuration is missing")
    admin_dsn, app_dsn, worker_dsn = dsns
    root = tmp_path / "originals"
    root.mkdir()
    with (
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as app,
        ConnectionPool(
            worker_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as worker,
    ):
        corpus, actor = uuid4(), uuid4()
        admin.execute(
            "INSERT INTO veridex.corpora VALUES (%s,'extract','local')", (corpus,)
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true)", (corpus, actor)
        )
        with digital.open("rb") as stream:
            upload = inspect_upload(stream, "table.pdf", "application/pdf", 4096)
            receipt = Registry(app).receipt(
                actor,
                Target(corpus_id=corpus),
                Metadata(title="Extract"),
                upload,
                "test",
                "local",
                "local",
                LocalStore(root),
            )
        row = admin.execute(
            """INSERT INTO veridex.processing_jobs (corpus_id,document_id,version_id,
            asset_id,sha256,stage) VALUES (%s,%s,%s,%s,%s,'extract_document') RETURNING id""",
            (
                corpus,
                receipt.document_id,
                receipt.version_id,
                receipt.asset_id,
                upload.sha256,
            ),
        ).fetchone()
        queue = ExtractionQueue(worker)
        queue.original_root = root
        assert queue.claim(30) is None
        admin.execute(
            """INSERT INTO veridex.development_clearances
            (asset_id,sha256,stage,execution_scope,approval_reference,configuration_revision)
            VALUES (%s,%s,'extract_document','local_extraction','controlled test','m4-baseline-v1')""",
            (receipt.asset_id, upload.sha256),
        )
        if scenario == "cli":
            import subprocess
            import sys
            import time

            with subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "veridex.processing",
                    "--extract-local",
                    str(root),
                    "--lease-seconds",
                    "30",
                    "--deadline-seconds",
                    "15",
                ],
                env={**os.environ, "VERIDEX_WORKER_DATABASE_URL": worker_dsn},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            ) as process:
                try:
                    end = time.monotonic() + 10
                    while time.monotonic() < end:
                        assert process.poll() is None
                        status = admin.execute(
                            "SELECT status FROM veridex.processing_jobs WHERE id=%s",
                            row,
                        ).fetchone()[0]
                        if status == "succeeded":
                            break
                        time.sleep(0.05)
                    assert status == "succeeded"
                finally:
                    process.terminate()
                    process.communicate(timeout=6)
                assert process.returncode == 0
            assert admin.execute(
                "SELECT count(*) FROM veridex.extraction_artifacts WHERE job_id=%s", row
            ).fetchone() == (1,)
            return
        queue.maintain()
        claim = queue.claim(30)
        assert claim.job_id == row[0]
        assert queue.finish(claim, "verified") == "invalid"
        if scenario == "stale":
            admin.execute(
                "UPDATE veridex.processing_jobs SET lease_expires_at=clock_timestamp() WHERE id=%s",
                (claim.job_id,),
            )
        elif scenario == "revoked":
            admin.execute(
                "UPDATE veridex.development_clearances SET revoked_at=now() WHERE asset_id=%s",
                (receipt.asset_id,),
            )
        elif scenario == "tampered":
            next(root.iterdir()).write_bytes(b"tampered")
        if scenario in {"stale", "revoked"}:
            with worker.connection() as db:
                assert db.execute(
                    "SELECT veridex.publish_extraction(%s,%s,%s,%s,%s)",
                    (claim.job_id, queue.worker_id, claim.token, "0" * 64, "{}"),
                ).fetchone() == ("stale",)
        outcome, status = queue.process(claim, 15)
        if scenario == "success":
            assert (outcome, status) == ("verified", "succeeded")
            body, checksum = admin.execute(
                "SELECT payload,artifact_sha256 FROM veridex.extraction_artifacts WHERE job_id=%s",
                (claim.job_id,),
            ).fetchone()
            assert hashlib.sha256(body.encode()).hexdigest() == checksum
            assert json.loads(body)["source_sha256"] == upload.sha256
            with worker.connection() as db:
                assert db.execute(
                    "SELECT veridex.publish_extraction(%s,%s,%s,%s,%s)",
                    (claim.job_id, queue.worker_id, claim.token, checksum, body),
                ).fetchone() == ("succeeded",)
        else:
            assert (
                outcome in {"clearance_denied", "permanent_failure"} and status is None
            )
            assert admin.execute(
                "SELECT count(*) FROM veridex.extraction_artifacts WHERE job_id=%s",
                (claim.job_id,),
            ).fetchone() == (0,)
            queue.finish(claim, outcome)
            queue.maintain()
            admin.execute(
                """UPDATE veridex.processing_jobs SET status='rejected',
                lease_expires_at=NULL, completed_at=clock_timestamp() WHERE id=%s
                AND status IN ('blocked','queued','running')""",
                (claim.job_id,),
            )


def test_parser_deadline_terminates_process(tmp_path):
    import subprocess
    import sys
    import time

    from veridex.extraction.isolation import run_parser

    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_parser([sys.executable, "-c", "import time; time.sleep(20)"], tmp_path, 0.1)
    assert time.monotonic() - start < 5


def test_parser_rejects_corrupt_input_and_oversize_resource(tmp_path):
    import subprocess
    import sys

    from veridex.extraction.isolation import run_parser
    from veridex.extraction.parsers import MAX_INPUT

    source, artifact = tmp_path / "test.pdf", tmp_path / "result.json"
    source.write_bytes(b"%PDF-broken")
    command = [
        sys.executable,
        "-I",
        "-m",
        "veridex.extraction",
        "pdf",
        str(source),
        str(artifact),
    ]
    with pytest.raises(subprocess.CalledProcessError):
        run_parser(command, tmp_path, 5)
    assert not artifact.exists()
    with source.open("wb") as oversized:
        oversized.truncate(MAX_INPUT + 1)
    with pytest.raises(subprocess.CalledProcessError):
        run_parser(command, tmp_path, 5)
    assert not artifact.exists()


def test_locator_validation_rejects_out_of_bounds():
    from veridex.extraction.contracts import Element, Extraction, Page
    from veridex.extraction.worker import valid_elements

    assert not valid_elements(
        Extraction(
            format="pdf",
            toolchain={},
            expected=1,
            covered=1,
            elements=[Element(kind="text", method="native", locator=Page(page=2))],
        )
    )


def test_canonical_pipeline(digital, tmp_path):
    import hashlib
    from concurrent.futures import ThreadPoolExecutor

    from veridex.normalization.worker import CanonicalQueue

    dsns = [
        os.getenv(f"VERIDEX_TEST_{role}_DSN") for role in ("ADMIN", "APP", "WORKER")
    ]
    if not all(dsns):
        pytest.skip("disposable PostgreSQL configuration is missing")
    admin_dsn, app_dsn, worker_dsn = dsns
    root = tmp_path / "originals"
    root.mkdir()
    with (
        psycopg.connect(admin_dsn, autocommit=True) as admin,
        ConnectionPool(
            app_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as app,
        ConnectionPool(
            worker_dsn, min_size=0, max_size=1, kwargs={"autocommit": True}
        ) as worker,
    ):
        corpus, actor = uuid4(), uuid4()
        admin.execute(
            "INSERT INTO veridex.corpora VALUES (%s,'canonical','local')", (corpus,)
        )
        admin.execute(
            "INSERT INTO veridex.corpus_grants VALUES (%s,%s,true)", (corpus, actor)
        )
        with digital.open("rb") as stream:
            upload = inspect_upload(stream, "table.pdf", "application/pdf", 4096)
            receipt = Registry(app).receipt(
                actor,
                Target(corpus_id=corpus),
                Metadata(title="Canonical"),
                upload,
                "canonical",
                "local",
                "local",
                LocalStore(root),
            )

        def enqueue(stage, scope, revision):
            admin.execute(
                """INSERT INTO veridex.processing_jobs
                (corpus_id,document_id,version_id,asset_id,sha256,stage)
                VALUES (%s,%s,%s,%s,%s,%s)""",
                (
                    corpus,
                    receipt.document_id,
                    receipt.version_id,
                    receipt.asset_id,
                    upload.sha256,
                    stage,
                ),
            )
            admin.execute(
                """INSERT INTO veridex.development_clearances
                (asset_id,sha256,stage,execution_scope,approval_reference,configuration_revision)
                VALUES (%s,%s,%s,%s,'controlled test',%s)""",
                (receipt.asset_id, upload.sha256, stage, scope, revision),
            )

        extractor = ExtractionQueue(worker)
        extractor.original_root = root
        enqueue("extract_document", "local_extraction", "m4-baseline-v1")
        extractor.maintain()
        extraction = extractor.claim(30)
        assert extraction is not None
        assert extractor.process(extraction, 10) == ("verified", "succeeded")

        queue = CanonicalQueue(worker)
        enqueue("normalize_document", "local_normalization", "m5-v1")
        queue.maintain()
        normalization = queue.claim(30)
        assert normalization is not None
        assert queue.process(normalization, 10) == ("verified", "succeeded")
        artifact, digest, body = admin.execute(
            "SELECT id,sha256,payload FROM veridex.canonical_artifacts WHERE job_id=%s",
            (normalization.job_id,),
        ).fetchone()
        assert hashlib.sha256(body.encode()).hexdigest() == digest
        assert admin.execute(
            "SELECT count(*) FROM veridex.current_canonical_publications WHERE document_id=%s",
            (receipt.document_id,),
        ).fetchone() == (0,)

        enqueue("publish_document", "local_normalization", "m5-v1")
        queue.maintain()
        publication = queue.claim(30)
        assert publication is not None
        assert queue.process(publication, 10) == ("permanent_failure", None)
        admin.execute(
            """INSERT INTO veridex.canonical_approvals(artifact_id,artifact_sha256,actor_id)
            VALUES (%s,%s,%s)""",
            (artifact, digest, actor),
        )
        sql = "SELECT veridex.activate_canonical(%s,%s,%s)"
        params = (publication.job_id, queue.worker_id, publication.token)
        with worker.connection() as db:
            assert db.execute(sql, (*params[:2], uuid4())).fetchone() == ("stale",)
            with db.transaction(force_rollback=True):
                assert db.execute(sql, params).fetchone() == ("succeeded",)
        assert admin.execute(
            "SELECT count(*) FROM veridex.canonical_publications WHERE job_id=%s",
            (publication.job_id,),
        ).fetchone() == (0,)

        def activate():
            with psycopg.connect(worker_dsn, autocommit=True) as db:
                return db.execute(sql, params).fetchone()

        with ThreadPoolExecutor(max_workers=2) as executor:
            assert list(executor.map(lambda _: activate(), range(2))) == [
                ("succeeded",),
                ("succeeded",),
            ]
        previous = admin.execute(
            "SELECT id FROM veridex.canonical_publications WHERE job_id=%s",
            (publication.job_id,),
        ).fetchone()[0]
        original_version = receipt.version_id

        with digital.open("rb") as stream:
            receipt = Registry(app).receipt(
                actor,
                Target(corpus_id=corpus, document_id=receipt.document_id),
                Metadata(title="Revision"),
                inspect_upload(stream, "revision.pdf", "application/pdf", 4096),
                "revision",
                "local",
                "local",
                LocalStore(root),
            )
        enqueue("extract_document", "local_extraction", "m4-baseline-v1")
        extractor.maintain()
        claim = extractor.claim(30)
        assert claim is not None
        assert extractor.process(claim, 10) == ("verified", "succeeded")
        enqueue("normalize_document", "local_normalization", "m5-v1")
        queue.maintain()
        claim = queue.claim(30)
        assert claim is not None
        assert queue.process(claim, 10) == ("verified", "succeeded")
        revised_artifact, revised_digest = admin.execute(
            "SELECT id,sha256 FROM veridex.canonical_artifacts WHERE job_id=%s",
            (claim.job_id,),
        ).fetchone()
        wrong_approval = admin.execute(
            """INSERT INTO veridex.canonical_approvals (artifact_id,artifact_sha256,actor_id)
            VALUES (%s,%s,%s) RETURNING id""",
            (revised_artifact, revised_digest, actor),
        ).fetchone()[0]
        enqueue("publish_document", "local_normalization", "m5-v1")
        queue.maintain()
        claim = queue.claim(30)
        assert claim is not None
        assert queue.process(claim, 10) == ("permanent_failure", None)
        assert admin.execute(
            "SELECT publication_id FROM veridex.current_canonical_publications WHERE document_id=%s",
            (receipt.document_id,),
        ).fetchone() == (previous,)
        admin.execute(
            "UPDATE veridex.canonical_approvals SET revoked_at=clock_timestamp() WHERE id=%s",
            (wrong_approval,),
        )
        admin.execute(
            """INSERT INTO veridex.canonical_approvals
            (artifact_id,artifact_sha256,actor_id,previous_publication)
            VALUES (%s,%s,%s,%s)""",
            (revised_artifact, revised_digest, actor, previous),
        )
        assert queue.process(claim, 10) == ("verified", "succeeded")
        assert dict(
            admin.execute(
                "SELECT version_id,state FROM veridex.canonical_version_states WHERE version_id IN (%s,%s)",
                (original_version, receipt.version_id),
            ).fetchall()
        ) == {original_version: "superseded", receipt.version_id: "published"}

        print(
            "canonical PostgreSQL payload storage",
            admin.execute(
                """SELECT count(*),sum(octet_length(payload)),sum(pg_column_size(payload))
                   FROM veridex.canonical_artifacts WHERE document_id=%s""",
                (receipt.document_id,),
            ).fetchone(),
        )
        with worker.connection() as db:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute("UPDATE veridex.canonical_artifacts SET sha256=sha256")

        for reader, expected in [(actor, 1), (uuid4(), 0)]:
            with app.connection() as db, db.transaction():
                db.execute("SET LOCAL ROLE veridex_app")
                db.execute("SELECT set_config('veridex.actor',%s,true)", (str(reader),))
                assert db.execute(
                    "SELECT count(*) FROM veridex.canonical_artifacts WHERE id=%s",
                    (artifact,),
                ).fetchone() == (expected,)
