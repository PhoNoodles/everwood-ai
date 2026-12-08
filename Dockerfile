# Base images are pinned to multi-platform index digests (linux/amd64 and arm64).
# Pinned images get no automatic security fixes, so refresh them regularly:
#   docker buildx imagetools inspect <image>:<tag>
# Keep the Python version in step with .python-version and pyproject.toml.
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

FROM python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604 AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
# --locked fails the build if uv.lock no longer matches pyproject.toml.
RUN uv sync --locked --no-dev --no-install-project

FROM python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EVERWOOD_ENVIRONMENT=production \
    EVERWOOD_HOST=0.0.0.0 \
    EVERWOOD_PORT=8000
RUN groupadd --gid 10001 everwood \
    && useradd --uid 10001 --gid everwood --no-create-home everwood
WORKDIR /app
# Files stay owned by root, so the application cannot modify its own code.
COPY --from=builder /app/.venv /app/.venv
COPY LICENSE ./
COPY app ./app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ['EVERWOOD_PORT']}/health/ready\", timeout=3)"]
# Exec form: the server is PID 1 and receives SIGTERM directly.
CMD ["python", "-m", "app"]
