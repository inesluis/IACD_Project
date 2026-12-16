"""Numbers Prometheus reads from the API at /metrics, for the Grafana screen."""
import os
import time

import psycopg
from fastapi import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

REQUESTS = Counter("solarcast_requests", "API requests", ["path", "status"])
DURATION = Histogram("solarcast_request_seconds", "API response time", ["path"])
DB_UP = Gauge("solarcast_db_up", "1 if the database answers")


def database_up():
    url = os.getenv("DATABASE_URL")
    if not url:
        return 0
    try:
        with psycopg.connect(url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return 1
    except psycopg.Error:
        return 0


DB_UP.set_function(database_up)  # checked each time Prometheus reads


def install(app):
    @app.middleware("http")
    async def measure(request, call_next):
        start = time.perf_counter()
        status = 500  # what an unhandled error becomes
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            # The route template, not the raw URL, so ids do not multiply series.
            route = request.scope.get("route")
            path = getattr(route, "path", "other")
            # Prometheus (/metrics) and the Docker healthcheck (/api/health) call these
            # every few seconds: counting them would hide the users' requests and latency.
            if path not in ("/metrics", "/api/health"):
                REQUESTS.labels(path, str(status)).inc()
                DURATION.labels(path).observe(time.perf_counter() - start)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
