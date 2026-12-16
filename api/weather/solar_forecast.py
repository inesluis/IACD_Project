"""Solar production forecast pipeline: extract, transform, validate, load.

For each installation in configs/installations.yaml, fetch the hourly weather
forecast from Open-Meteo, estimate the energy the panels will produce each
hour, check the result and save it in the solar_forecast table (PostgreSQL).
The days a run covers depend on the day it runs: see forecast_window.

Run from the repository root, with the database up (docker compose up -d db):

    python -m api.weather.solar_forecast
"""

import sys
from datetime import date, timedelta
from pathlib import Path

import openmeteo_requests
import pandas as pd
import requests_cache
import yaml
from dotenv import load_dotenv
from retry_requests import retry

from api.weather.db import open_database
from api.weather.store import insert_forecast

CONFIG_DIR = Path(__file__).parent / "configs"

# Each Open-Meteo variable is saved in the column of the same name, except
# global_tilted_irradiance, which is saved as "gti".
RENAMED = {"global_tilted_irradiance": "gti"}

# Weather columns that can never be negative.
NON_NEGATIVE = ["gti", "wind_speed_10m"]


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


# --- Week: which hours a run covers ------------------------------------------


def week_sunday(day: date) -> date:
    """The Sunday that starts the week of ``day``.

    Weeks run Monday to Sunday; this is the Sunday before the Monday on or
    before ``day``. So a Sunday belongs to the week that ends on it.
    """
    monday = day - timedelta(days=day.weekday())
    return monday - timedelta(days=1)


def forecast_window(run_at: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """First and last hour (UTC) a run at ``run_at`` covers.

    From 00:00 the day after the run to 23:00 on the Sunday that ends that
    day's week. A run on Sunday forecasts the whole next week, Monday to
    Sunday; a run on Tuesday covers Wednesday to Sunday; a run on Saturday
    covers only Sunday.
    """
    first = run_at.normalize() + pd.Timedelta(days=1)
    last_sunday = week_sunday(first.date()) + timedelta(days=7)
    return first, day_hours(last_sunday)[1]


def day_hours(day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """First and last hour (UTC) of ``day``: 00:00 and 23:00."""
    first = pd.Timestamp(day, tz="UTC")
    return first, first + pd.Timedelta(hours=23)


# --- Extract: hourly weather from Open-Meteo ---------------------------------


# Seconds to wait for Open-Meteo: to connect, then for each part of the answer.
# Without it a stalled connection waits forever: on 16/12/2026 a GitHub Actions
# run hung for over 11 minutes in this request. A timeout is retried like
# any connection error (build_client), then the installation fails with its
# cause, which the pipeline reports (NFR-03).
HTTP_TIMEOUT = (10, 30)


def build_client() -> openmeteo_requests.Client:
    # Open-Meteo client with a one-hour cache and retry on error 
    cache_session = requests_cache.CachedSession(".cache", expire_after=3600)
    retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
    return openmeteo_requests.Client(session=retry_session)


def fetch_hourly(client, url, installation, variables, first_day, last_day, **params):
    """Ask an Open-Meteo API for ``variables`` from ``first_day`` 00:00 to ``last_day`` 23:00 UTC.

    The location, tilt and azimuth come from ``installation``; ``params``
    adds the rest of the request (e.g. models). Returns one row per hour,
    indexed by UTC time, one column per variable, with
    global_tilted_irradiance renamed "gti": the irradiance on the panel
    (W/m2), already adjusted for the panel's tilt and azimuth.
    """
    params = {
        "latitude": installation["latitude"],
        "longitude": installation["longitude"],
        "tilt": installation["tilt"],
        "azimuth": installation["azimuth"],
        "hourly": variables,
        "start_date": first_day.isoformat(),
        "end_date": last_day.isoformat(),
        **params,
    }
    hourly = client.weather_api(url, params=params, timeout=HTTP_TIMEOUT)[0].Hourly()

    time = pd.date_range(
        start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
        end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
        freq=pd.Timedelta(seconds=hourly.Interval()),
        inclusive="left",
        name="time",
    )
    # The API returns the variables in the same order they were requested.
    data = {name: hourly.Variables(position).ValuesAsNumpy().astype("float64")
            for position, name in enumerate(variables)}
    return pd.DataFrame(data, index=time).rename(columns=RENAMED)


# --- Transform: turn hourly weather into hourly solar energy ----------------


def estimate_energy(weather: pd.DataFrame, kwp: float, constants: dict) -> pd.DataFrame:
    """Return a copy of ``weather`` with a new column "energy_kwh".

    weather:   DataFrame with columns "gti" (W/m2) and "temperature_2m" (C)
    kwp:       installed peak power of the panels, in kW
    constants: dict with "noct", "gamma" and "pr" (see open_meteo.yaml)

    "gti" is the mean irradiance over the hour, so the mean power in kW over
    that hour is also the energy in kWh.
    """
    gti = weather["gti"]

    # Panels get hotter than the air when the sun shines on them.
    cell_temperature = weather["temperature_2m"] + (constants["noct"] - 20) / 800 * gti

    # Hot cells produce less: gamma is negative.
    temperature_factor = 1 + constants["gamma"] * (cell_temperature - 25)

    power_kw = kwp * (gti / 1000) * temperature_factor * constants["pr"]

    result = weather.copy()
    result["energy_kwh"] = power_kw.clip(lower=0)
    return result


# --- Validate: sanity checks before saving ----------------------------------


def validate(frame: pd.DataFrame, kwp: float, first: pd.Timestamp, last: pd.Timestamp) -> None:
    """Raise ValueError describing the first problem found in ``frame``.

    It must have every hour from ``first`` to ``last`` (UTC), one hour at a
    time, no missing values, no negative irradiance or wind, and energy_kwh
    from 0 to 1.2 x kwp (output can pass the rated peak slightly on cold,
    very bright hours). Used for forecasts and for what was produced.
    """
    expected = pd.date_range(first, last, freq="h")
    if not frame.index.equals(expected):
        raise ValueError(
            f"the data does not cover {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC "
            f"hour by hour ({len(frame)} of {len(expected)} hours)"
        )

    for column in frame.columns:
        missing = int(frame[column].isna().sum())
        if missing > 0:
            raise ValueError(f"{missing} missing values in {column}")

    for column in NON_NEGATIVE:
        if column in frame and (frame[column] < 0).any():
            raise ValueError(f"negative {column}")

    max_energy = 1.2 * kwp
    energy = frame["energy_kwh"]
    if (energy < 0).any() or (energy > max_energy).any():
        raise ValueError(f"energy_kwh outside 0 to {max_energy:.2f} kWh")


# --- Load: store.insert_forecast saves it in the solar_forecast table --------


# --- Pipeline: run the stages for every installation -------------------


def main():
    load_dotenv()
    config = load_yaml(CONFIG_DIR / "open_meteo.yaml")
    installations = load_yaml(CONFIG_DIR / "installations.yaml")["installations"]

    # Check the database before asking the API for anything.
    columns = [RENAMED.get(name, name) for name in config["hourly"]]
    conn = open_database("solar_forecast", columns)
    if conn is None:
        return 1

    client = build_client()
    run_at = pd.Timestamp.now(tz="UTC")  # same timestamp for every installation
    first, last = forecast_window(run_at)

    failed = []
    for installation in installations:
        user_id = installation["user_id"]
        kwp = installation["kwp"]
        try:
            weather = fetch_hourly(client, config["url"], installation, config["hourly"],
                                   first.date(), last.date())
            forecast = estimate_energy(weather, kwp, config["constants"])
            validate(forecast, kwp, first, last)
            rows = insert_forecast(conn, forecast, user_id, config["model_version"], run_at)
            total = forecast["energy_kwh"].sum()
            print(f"{user_id}: {total:.1f} kWh forecast, {rows} rows saved to solar_forecast")
        except Exception as error:
            # One installation failing must not stop the others.
            print(f"{user_id}: FAILED - {error}")
            failed.append(user_id)

    conn.close()

    # A non-zero exit code lets a scheduler notice that something failed.
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
