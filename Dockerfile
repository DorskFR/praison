FROM ghcr.io/dorskfr/base-python:3.14@sha256:40f4fa44d7b1ed3969c1c21f000e8279173d3c61374e08d4749f43142c165567 AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /usr/local/bin/uv

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.14

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --no-editable
COPY praison ./praison
RUN uv sync --frozen --no-dev --no-editable

FROM ghcr.io/dorskfr/base-python:3.14@sha256:40f4fa44d7b1ed3969c1c21f000e8279173d3c61374e08d4749f43142c165567

COPY --from=builder /app/.venv /app/.venv
RUN mkdir /data && chown 65532:65532 /data

ENV PATH=/app/.venv/bin:$PATH \
    XDG_CONFIG_HOME=/data

WORKDIR /app

USER 65532:65532

EXPOSE 24601

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:24601/healthz')"]

CMD ["python", "-m", "praison"]
