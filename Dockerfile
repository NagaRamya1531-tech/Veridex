FROM postgres:16-bookworm AS database
COPY --chmod=644 migrations/*.sql /migrations/
RUN chmod 755 /migrations
COPY --chmod=644 ops/bootstrap.sh /docker-entrypoint-initdb.d/10-bootstrap.sh

FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.11-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src/veridex src/veridex
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM python:3.11-slim-bookworm
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY apps/web/dist apps/web/dist
COPY .veridex/tokenizers/cl100k_base.tiktoken .veridex/tokenizers/
RUN chmod -R a+rX .venv apps/web/dist && chmod 644 .veridex/tokenizers/* && test -s apps/web/dist/index.html && mkdir /data && chown 65534:65534 /data
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
RUN python -I -c "from veridex.api.app import create_app; create_app()"
CMD ["uvicorn","veridex.api.app:local_server","--factory","--host","0.0.0.0","--no-access-log","--no-proxy-headers","--no-server-header"]
