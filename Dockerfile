# Twiggy Genie — FastAPI Commerce API + mounted Streamable HTTP MCP server (/mcp)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install pinned Python dependencies first for better layer caching.
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy application code, migrations, and seed data (never copy .env — excluded via .dockerignore).
COPY alembic.ini ./
COPY alembic ./alembic
COPY backend ./backend
COPY mcp_server ./mcp_server
COPY agent ./agent
COPY data ./data

# Run as non-root user.
RUN useradd --create-home --shell /bin/bash appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Render/Railway inject PORT; default to 8000 locally.
CMD ["sh", "-c", "alembic upgrade head && python -m data.seed --if-empty && uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
