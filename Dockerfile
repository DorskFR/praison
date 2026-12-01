FROM ghcr.io/dorskfr/base-python:3.14@sha256:e463b2b8b796e8d0f5892df546770d974b5fd4277afa2a23e8a5913794f1cfb4 AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /usr/local/bin/uv

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.14

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-editable
COPY praison ./praison
RUN uv sync --frozen --no-dev --no-editable

FROM ghcr.io/dorskfr/base-python:3.14@sha256:e463b2b8b796e8d0f5892df546770d974b5fd4277afa2a23e8a5913794f1cfb4

COPY --from=builder /app/.venv /app/.venv

ENV PATH=/app/.venv/bin:$PATH \
    XDG_CONFIG_HOME=/data

WORKDIR /app

EXPOSE 24601

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:24601/health')"]

CMD ["python", "-m", "praison"]
