FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /uvx /bin/

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PYTHONPATH=/app:/app/backend \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed

COPY pyproject.toml uv.lock README.md ./
COPY backend/pyproject.toml ./backend/pyproject.toml

RUN mkdir -p config pipeline backend/app && \
    touch config/__init__.py pipeline/__init__.py backend/app/__init__.py && \
    uv sync --locked --package talentpulse-api --no-dev

COPY config ./config
COPY pipeline/__init__.py ./pipeline/__init__.py
COPY pipeline/ingestion/__init__.py ./pipeline/ingestion/__init__.py
COPY pipeline/ingestion/state_store.py ./pipeline/ingestion/state_store.py
COPY pipeline/ml ./pipeline/ml
COPY backend/app ./backend/app
COPY frontend/public/data ./frontend/public/data
COPY frontend/public/demo ./frontend/public/demo

EXPOSE 7860

CMD ["sh", "-c", "uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
