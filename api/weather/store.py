"""Reading and writing the solar tables: solar_forecast and solar_actual.

All the SQL of the weather pipelines is here; db.py opens the connection and
writes the rows. The tables are defined in database/schema.sql.
"""

import pandas as pd

from api.weather.db import write_rows

# Columns of solar_actual next to energy_kwh.
ACTUAL_COLUMNS = ["gti", "temperature_2m", "wind_speed_10m"]


def float_rows(frame: pd.DataFrame, columns: list) -> list[list[float]]:
    """The values of ``columns``, one list of plain Python floats per row."""
    return frame[columns].astype("float64").to_numpy().tolist()


# --- solar_forecast ----------------------------------------------------------


def insert_forecast(conn, forecast, user_id, model_version, run_at, source="live"):
    """Insert the forecast of one installation and return the number of rows.

    All rows go in one transaction: either the whole forecast is saved or
    nothing is. Earlier runs are kept, since the run time is in the key.
    lead_days is the number of days between the run and each hour (UTC
    dates): 1 for the day after the run, and so on. ``source`` is "live" for
    a run of solar_forecast.py, "replay" for a past Sunday rebuilt by
    forecast_check.py --replay.
    """
    data_columns = list(forecast.columns)
    columns = ["user_id", "forecast_run_at", "time", "lead_days", *data_columns,
               "model_version", "source"]
    leads = (forecast.index.normalize() - run_at.normalize()).days.tolist()
    rows = [
        (user_id, run_at, time, lead, *values, model_version, source)
        for time, lead, values in zip(forecast.index, leads, float_rows(forecast, data_columns))
    ]
    return write_rows(conn, "solar_forecast", columns, rows)


def replace_replay_forecast(conn, forecast, user_id, model_version, run_at):
    """Save a rebuilt Sunday forecast, replacing an earlier replay of that Sunday.

    ``run_at`` is the Sunday at 00:00 UTC; the rows get source 'replay'.
    Live runs are never touched. Returns the number of rows saved.
    """
    with conn.transaction():
        conn.execute(
            "DELETE FROM solar_forecast"
            " WHERE user_id = %s AND forecast_run_at = %s AND source = 'replay'",
            (user_id, run_at),
        )
        return insert_forecast(conn, forecast, user_id, model_version, run_at, source="replay")


def latest_run(conn, user_id, since, before):
    """(run_at, source) of the latest run made from ``since`` up to ``before`` (excluded).

    Live runs come first: a replay is returned only when there is no live run
    in that time, like the web API's optimizer (backend/app/optimizer.py).
    None when there is no run at all.
    """
    found = conn.execute(
        "SELECT forecast_run_at, source FROM solar_forecast"
        " WHERE user_id = %s AND forecast_run_at >= %s AND forecast_run_at < %s"
        " ORDER BY (source = 'live') DESC, forecast_run_at DESC LIMIT 1",
        (user_id, since, before),
    ).fetchone()
    if found is None:
        return None
    run_at, source = found
    return pd.Timestamp(run_at).tz_convert("UTC"), source


def forecast_energy(conn, user_id, run_at, source, first, last):
    """energy_kwh of one run from ``first`` to ``last`` (UTC, both included), indexed by time."""
    rows = conn.execute(
        "SELECT time, energy_kwh FROM solar_forecast"
        " WHERE user_id = %s AND source = %s AND forecast_run_at = %s"
        " AND time >= %s AND time <= %s ORDER BY time",
        (user_id, source, run_at, first, last),
    ).fetchall()
    frame = pd.DataFrame(rows, columns=["time", "energy_kwh"])
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    return frame.set_index("time")["energy_kwh"].astype("float64")


# --- solar_actual ------------------------------------------------------------


def upsert_actual(conn, actual, user_id, model_version, source, fetched_at):
    """Insert or update the "produced" rows of one installation; return the number of rows.

    An hour already stored is overwritten, so checking the same day twice
    leaves no duplicates. All rows go in one transaction.
    """
    columns = ["user_id", "time", *ACTUAL_COLUMNS, "energy_kwh",
               "model_version", "source", "fetched_at"]
    values = float_rows(actual, [*ACTUAL_COLUMNS, "energy_kwh"])
    rows = [
        (user_id, time, *row, model_version, source, fetched_at)
        for time, row in zip(actual.index, values)
    ]
    return write_rows(conn, "solar_actual", columns, rows, conflict=("user_id", "time"))
