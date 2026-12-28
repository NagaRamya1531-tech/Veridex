# Cloud build uses only checked-in source; no local/raw data, env files or tokens.
FROM node:22.22.0-bookworm-slim AS frontend
WORKDIR /build
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.11-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src/veridex src/veridex
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git build-essential pkg-config libjpeg-dev zlib1g-dev libtiff-dev libfreetype6-dev liblcms2-dev libwebp-dev && rm -rf /var/lib/apt/lists/*
RUN uv sync --locked --no-dev --group dataset --no-editable --no-cache
RUN .venv/bin/python -m veridex.api.semantic
RUN mkdir -p .veridex/tokenizers && curl --fail --location --silent --show-error --retry 3 https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken --output .veridex/tokenizers/cl100k_base.tiktoken
RUN .venv/bin/python -c "from veridex.chunking.tokenizer import VOCAB_PATH,load_tokenizer; load_tokenizer(VOCAB_PATH)"

FROM python:3.11-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates util-linux libjpeg62-turbo zlib1g libtiff6 libfreetype6 liblcms2-2 libwebp7 libwebpmux3 libwebpdemux2 && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/.venv .venv
COPY --from=build /app/.veridex/potion .veridex/potion
COPY --from=build /app/.veridex/tokenizers .veridex/tokenizers
COPY --from=frontend /build/dist apps/web/dist
COPY ops/cloud-entrypoint.sh /usr/local/bin/cloud-entrypoint
RUN chmod -R a+rX .venv .veridex apps/web && chmod 755 /usr/local/bin/cloud-entrypoint
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["/usr/local/bin/cloud-entrypoint"]
