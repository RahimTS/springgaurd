# Build: docker build -t springguard-ai .
# Run:   docker run -d -p 8000:8000 --env-file .env springguard-ai

# Canonical uv image (Debian bookworm-slim) for reproducible, fast Python builds.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

# uv runtime optimizations:
# - UV_COMPILE_BYTECODE: pre-compiles pyc for faster startup
# - UV_LINK_MODE=copy: avoids symlink edge cases in containers
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=0 \
    PYTHONUNBUFFERED=1

# Dependency layer (cache-friendly): only invalidates when lock/deps change.
COPY pyproject.toml uv.lock* README.md ./
RUN uv sync --frozen --no-install-project --no-dev

# Application source
COPY app/ ./app/
COPY static/ ./static/

# Project install layer (reruns on source changes)
RUN uv sync --frozen --no-dev

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["uv", "run", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]

