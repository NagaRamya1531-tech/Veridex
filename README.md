# Veridex

Veridex is a planned document intelligence platform for Finance, Legal, and Project
Management. It will retrieve authorized evidence from approved document versions
and cite its sources. See [the specification](VERIDEX_SPEC.md) for product requirements.

M0 provides the installable Python package and quality checks. M1 adds a locally
assembled 20-file dataset, 30 reviewed benchmark labels, and a validation CLI.
M2 adds a local document ingestion API and PostgreSQL registry. Managed integration
was verified in a dedicated development project. Retrieval and a user interface are planned. The M1 validator requires
no credentials. See the [ingestion guide](docs/ingestion.md).

## Local setup

Use Git, Python 3.11, and uv. From the repository root, run:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

uv creates the project environment in `.venv`. The lockfile records the package
versions used by developers and CI. Tests cover installation and offline dataset validation. Install the optional
dataset tooling with `uv sync --locked --group dataset` to run the document
inspection test and the full local corpus checks. See the [dataset guide](datasets/README.md).

See the [roadmap](docs/ROADMAP.md), [packaging decision](docs/adr/0001-python-packaging-and-tooling.md),
and [M0 report](docs/milestones/M0.md).

M3 adds a durable PostgreSQL job registry and an independent metadata verification
worker. Verified locally and against managed development PostgreSQL. See the
[worker guide](docs/workers.md).

M4 adds local provenance-preserving extraction for PDF, scans, Excel,
PowerPoint, and Word. See the [extraction guide](docs/extraction.md).
