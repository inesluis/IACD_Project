FROM python:3.12-slim

WORKDIR /app

COPY Modelo/requirements.txt /app/Modelo/requirements.txt
RUN pip install --no-cache-dir -r /app/Modelo/requirements.txt

COPY Modelo /app/Modelo

ENV PYTHONUNBUFFERED=1 \
    FORECAST_DIR=/data/forecasts \
    MACHINE_CONFIG=/app/Modelo/machines.json

CMD ["python", "-m", "Modelo.run_forecast"]
