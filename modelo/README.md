# Modelo

Run the optimizer in Docker against the latest saved solar forecast:

```bash
docker compose run --build --rm modelo
```

The container reads Parquet files from `data/forecasts/`, selects the newest
`forecast_run_at` for `demo_coimbra`, and uses the hourly `energy_kwh` values as
the production profile. It prints a tab-separated schedule to standard output
through `Solution.to_textio()`.

To select another installation:

```bash
USER_ID=another_installation docker compose run --build --rm modelo
```

Edit `machines.json` to configure the standalone demo machine load: `power_kw`,
`duration_hours`, and number of weekly runs. The web API instead uses the
appliances selected by the user in the app. It reads daily PV production from
PostgreSQL's `solar_forecast` table, schedules each selected day with
`modelo.schedule_opt`, and returns the existing recommendation JSON shape. The
recommendations and their accepted/rejected decisions are stored in PostgreSQL,
so they remain available after the backend is restarted. Generating again uses
the latest saved forecast and reallocates pending machines that have not started;
started schedules and user-decided recommendations are kept. Other demo user
state still lives in memory.

Before generating recommendations in the app, configure `.env`, start the DB,
and save a forecast:

```bash
docker compose up -d db
uv run python -m api.weather.solar_forecast
```

The same runner can be started without Docker after installing
`modelo/requirements.txt`:

```bash
uv pip install -r modelo/requirements.txt
uv run python -m modelo.run_forecast
```

Override `FORECAST_DIR`, `USER_ID`, or `MACHINE_CONFIG` to point to other
forecast data, installation, or machine configuration.
