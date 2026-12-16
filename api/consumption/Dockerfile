FROM python:3.12-slim

WORKDIR /app

# Only the three packages the simulator needs (a smaller image), at the
# versions of requirements.lock: -c constrains versions without installing the
# rest of the lock.
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -c /tmp/requirements.lock pandas "psycopg[binary]" python-dotenv

COPY api/weather/__init__.py api/weather/db.py /app/api/weather/
COPY api/consumption /app/api/consumption
COPY database/schema.sql /app/database/
COPY data/baseline /app/data/baseline

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "api.consumption.simulator"]
