FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY api/pyproject.toml ./api/pyproject.toml
RUN cd api && uv sync --no-dev

COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY api/src/models.py ./api/src/models.py

CMD ["uv", "run", "--project", "api", "alembic", "upgrade", "head"]
