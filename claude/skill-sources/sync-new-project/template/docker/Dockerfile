# Build context: the project root. No build argument and no secret is needed.
FROM ghcr.io/astral-sh/uv:0.12.1 AS uv

FROM python:3.13-slim
COPY --from=uv /uv /bin/uv
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# The exchange folders exist in the image, so that the volume starts owned by the app user.
RUN useradd --system --uid 10001 --home-dir /app app \
    && install -d -o app /app/var /app/var/incoming /app/var/outgoing /app/var/processed /app/var/failed /app/var/state /app/var/rejects
WORKDIR /app
# Dependencies first, so that a code change does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY scheduler.py ./
COPY lib ./lib
COPY flows ./flows
COPY mappings ./mappings
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
CMD ["python", "scheduler.py"]
