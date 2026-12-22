FROM node:26-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5 AS web
WORKDIR /web
COPY web/package.json web/package-lock.json web/.npmrc ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/dorskfr/base-python:3.14@sha256:7057070fdacd7737a3d9077969533ac2ff474576d23e508615dadcea30b35dd3 AS builder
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

FROM ghcr.io/dorskfr/base-python:3.14@sha256:7057070fdacd7737a3d9077969533ac2ff474576d23e508615dadcea30b35dd3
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
