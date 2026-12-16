# SolarCast web API (FastAPI): the Application Runtime (R-12, R-13), with the
# schedule optimizer (modelo/) running inside it.
#
# Build from the REPOSITORY ROOT, because the API imports code from api/ and
# modelo/ and reads database/schema.sql (what may enter: .dockerignore):
#
#     docker build -f backend/Dockerfile -t solarcast-backend .
#
# Configuration comes only from environment variables (DATABASE_URL), set by
# docker-compose.yml: the image holds no .env and no password.

# Same Python as the simulator and modelo images and the GitHub Actions workflow.
FROM python:3.12-slim

# Logs straight to `docker logs` (no buffering); no .pyc files; a smaller pip layer.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# The API does not need to run as root: an unprivileged user limits what a
# flaw in the API could do inside the container.
RUN useradd --create-home --uid 1000 solarcast

WORKDIR /app

# Dependencies first, in their own layer: they change rarely, so Docker reuses
# this layer and a code change rebuilds in seconds instead of reinstalling.
# requirements.lock, not requirements.txt: every package at the exact version
# that was tested, including the packages the direct ones need.
COPY requirements.lock .
RUN pip install -r requirements.lock

# Then the code, from what changes least to what changes most (same reason).
COPY database/schema.sql database/
COPY data/baseline data/baseline
COPY modelo modelo
COPY api api
COPY backend backend

# The code stays owned by root (read-only for the API). Only /app itself is
# given to the API user: the weather pipeline writes its HTTP cache
# (.cache.sqlite) there when the user asks for a new forecast.
RUN chown solarcast:solarcast /app
USER solarcast

EXPOSE 8000

# Docker asks the API every 30 s whether it is serving (GET /api/health, which
# answers 200 even with the database down). Until it answers, the container is
# "starting": at start-up the API applies the schema and fills the demo
# history, which on the shared database can take a while, so failures during
# the first 60 s do not count, and Docker asks every 5 s meanwhile.
# python, not curl: the slim image has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health', timeout=4)"]

# 0.0.0.0: listen on the container's network, not only inside it (127.0.0.1).
# One process and no --reload: the start-up fills the demo history, which
# several workers would do at the same time, and --reload is for development.
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
