FROM node:26-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS web
WORKDIR /web
COPY web/package.json web/package-lock.json web/.npmrc ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/dorskfr/base-python:3.14@sha256:2103153e9cbba42fa5f4f09629baced205813cd8859a7c24e1acad6877b29ce2 AS builder
# The base defaults to 65532; build steps write /app and chown /data as root.
USER root

COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /usr/local/bin/uv

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.14

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-editable
COPY praison ./praison
RUN uv sync --frozen --no-dev --no-editable

FROM ghcr.io/dorskfr/base-python:3.14@sha256:2103153e9cbba42fa5f4f09629baced205813cd8859a7c24e1acad6877b29ce2
USER root

COPY --from=builder /app/.venv /app/.venv
COPY --from=web /web/build /app/web
RUN mkdir /data && chown 65532:65532 /data

ENV PATH=/app/.venv/bin:$PATH \
    XDG_CONFIG_HOME=/data \
    PRAISON_WEB_DIR=/app/web

WORKDIR /app

USER 65532:65532

EXPOSE 24601

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:24601/healthz')"]

CMD ["python", "-m", "praison"]
