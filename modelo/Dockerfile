FROM python:3.12-slim

WORKDIR /app

COPY requirements.lock /tmp/requirements.lock
COPY modelo/requirements.txt /app/modelo/requirements.txt
RUN pip install --no-cache-dir -c /tmp/requirements.lock -r /app/modelo/requirements.txt

COPY modelo /app/modelo

ENV PYTHONUNBUFFERED=1 \
    FORECAST_DIR=/data/forecasts \
    MACHINE_CONFIG=/app/modelo/machines.json

CMD ["python", "-m", "modelo.run_forecast"]
