# Build context: the project root. No build argument and no secret is needed.
FROM ghcr.io/astral-sh/uv:0.12.1 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
# Dependencies first, so that a code change does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY kit ./kit
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim
RUN useradd --system --uid 10001 --home-dir /app app \
    && install -d -o app /app/var
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# What the command line reads from its working directory.
COPY pyproject.toml flows.yaml ./
COPY mappings ./mappings
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
CMD ["python", "-m", "kit", "scheduler"]
