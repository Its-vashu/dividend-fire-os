# Optional LOCAL containerized run of the FastAPI dashboard. The PRIMARY path is
# the local launcher (scripts/RUN_DASHBOARD.bat) + the GitHub Actions workflow — this image
# is a convenience, not the supported deployment. Rule #10: do NOT host private
# portfolio data on a third-party cloud; mount data at runtime, keep it local.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps for some Python packages
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# Install web app deps first (smaller layer)
COPY requirements-web.txt ./
RUN pip install -r requirements-web.txt

# Then existing engine deps
COPY requirements.txt ./
RUN pip install -r requirements.txt || true

# App + engine code. shared/ and engines/ are REQUIRED: app boots via
# app/security.py -> shared.local_auth, and the scheduler/routes run engines/*.
# (There are 0 root-level *.py files and root *.json is private portfolio data —
# neither is copied; the .dockerignore keeps secrets/DB/private data out entirely.
# Mount data at runtime, never bake it into an image layer — Rule #10.)
COPY app/        ./app/
COPY shared/     ./shared/
COPY engines/    ./engines/
COPY alembic/    ./alembic/
COPY alembic.ini ./

EXPOSE 8001

# Healthcheck honours the platform-injected $PORT (defaults to the repo's 8001).
HEALTHCHECK --interval=60s --timeout=10s --start-period=20s --retries=3 \
  CMD sh -c 'curl -fsS http://localhost:${PORT:-8001}/ping || exit 1'

# Shell form so ${PORT} is honoured (default 8001, matching app/config.py).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8001}"]
