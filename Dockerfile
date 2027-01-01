# --- Stage 1: install the locked dependencies -----------------------------
FROM python:3.12.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /bin/uv
WORKDIR /app
# Outside /app, so that mounting the source over /app in development keeps it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

# --- Stage 2: only what is needed to run, as an unprivileged user ---------
FROM python:3.12.12-slim-bookworm
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# A new named volume mounted here takes over this directory's owner.
RUN useradd --uid 10001 --create-home app \
    && install -d -o app -g app /data/uploads
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER app
ENV STORAGE_DIR=/data/uploads
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
