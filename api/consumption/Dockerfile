FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir pandas "psycopg[binary]" python-dotenv

COPY api/weather/__init__.py api/weather/db.py /app/api/weather/
COPY api/consumption /app/api/consumption
COPY database/schema.sql /app/database/
COPY data/baseline /app/data/baseline

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "api.consumption.simulator"]
