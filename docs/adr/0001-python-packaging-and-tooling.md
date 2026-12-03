# ADR 0001 · Python packaging and tooling

Accepted for M0.

Use Python 3.11, an installable package under `src/veridex`, and setuptools
as the build backend. `pyproject.toml` limits the supported interpreter to
the 3.11 series. Pin the build backend explicitly because the isolated build
environment is separate from the application dependency graph.

Use uv to resolve development dependencies into `uv.lock` and recreate
`.venv`. CI pins the uv version exercised during M0. The lockfile records
Python package resolutions. The operating system and the Python patch
release may differ between a developer machine and CI.

A flat layout is easy to run from the repository root, where Python may
import source even if installation is broken. The `src/` layout requires an
installation step and lets us check the installed package from elsewhere.
Using `venv` and pip would also isolate packages, with separate work to
maintain a shared dependency resolution.

Use Ruff for linting and formatting, mypy in strict mode for typed source,
and pytest for behavior checks. GitHub Actions runs the same checks from the
lockfile on Linux. Keep application dependencies at zero until a feature
requires one.
