FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first so the layer caches between code changes.
COPY pyproject.toml README.md ./
RUN pip install --upgrade pip && pip install .

COPY . .

RUN mkdir -p data/runtime

EXPOSE 8000
# Migrations run on start so a fresh deploy always has a schema.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
