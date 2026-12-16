# Modelo

The schedule optimizer (`schedule_opt.py`): given 24 hourly values of solar
energy and the machines to run, it chooses when each machine starts.

## How the platform uses it

The web API imports it and runs it inside the `backend` container
(`backend/app/optimizer.py`), so it needs no container of its own. For each
selected day the API reads the newest saved forecast from PostgreSQL's
`solar_forecast` table, subtracts the home's usual base load, optimizes the
user's selected appliances on the solar surplus that is left, and saves the
recommendations in the `recommendation` table, with the `forecast_run_at` they
used. They stay there across restarts.

## Stand-alone run

`run_forecast.py` runs the optimizer on its own, outside the platform: on a
forecast saved as Parquet in `data/forecasts/` (newest `forecast_run_at` for
`demo_coimbra`) and the demo machine load of `machines.json` (`power_kw`,
`duration_hours`, number of weekly `runs`). It prints a tab-separated schedule
through `Solution.to_textio()`. No pipeline writes Parquet files any more: the
one in `data/forecasts/` is from 27 November 2026.

In Docker, with its compose profile (it is not started with the platform):

```bash
docker compose --profile modelo run --build --rm modelo
```

For another installation, set `USER_ID` (in `.env`, or in the shell before the
command). `FORECAST_DIR` and `MACHINE_CONFIG` point to other forecast data or
machine configuration.

Without Docker, after installing `modelo/requirements.txt` (pandas, and
pyarrow to read Parquet):

```bash
pip install -r modelo/requirements.txt
python -m modelo.run_forecast
```
