# Reproducible environment for aozora-zim.
# Python, uv and every dependency are pinned (uv.lock); the mirror and the
# outputs live in the mounted project directory, not in the image.
#
#   docker build -t aozora-zim .
#   docker run --rm -v "$PWD:/data" aozora-zim sync
#   docker run --rm -v "$PWD:/data" aozora-zim build
FROM python:3.13-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"
WORKDIR /data
ENTRYPOINT ["aozora-zim"]
CMD ["--help"]
