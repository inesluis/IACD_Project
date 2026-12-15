"""Solar production forecast pipeline: extract, transform, validate, load.

For each installation in configs/installations.yaml, fetch the hourly weather
forecast from Open-Meteo, estimate the energy the panels will produce each
hour, check the result and save it in the solar_forecast table (PostgreSQL).
The days a run covers depend on the day it runs: see forecast_window.

Run from the repository root, with the database up (docker compose up -d db):

    python -m api.weather.solar_forecast
"""

import sys
from pathlib import Path

import openmeteo_requests
import pandas as pd
import requests_cache
import yaml
from dotenv import load_dotenv
from retry_requests import retry

from api.weather.db import open_database, write_rows

CONFIG_DIR = Path(__file__).parent / "configs"

# Each Open-Meteo variable is saved in the column of the same name, except
# global_tilted_irradiance, which is saved as "gti".
RENAMED = {"global_tilted_irradiance": "gti"}

# Weather columns that are a percentage (0 to 100) or that can be negative;
# every other weather column (radiation, wind, precipitation) must be >= 0.
PERCENT_COLUMNS = {"relative_humidity_2m", "cloud_cover", "cloud_cover_low",
                   "cloud_cover_mid", "cloud_cover_high"}
SIGNED_COLUMNS = {"temperature_2m"}


def column_names(variables: list[str]) -> list[str]: 
    """The solar_forecast columns of the Open-Meteo ``variables``, in the same order."""
    return [RENAMED.get(name, name) for name in variables]


# --- Extract: fetch the hourly weather forecast from Open-Meteo -------------

def build_client() -> openmeteo_requests.Client:
    """Open-Meteo client with a one-hour cache and retry on error."""
    cache_session = requests_cache.CachedSession(".cache", expire_after=3600)
    retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
    return openmeteo_requests.Client(session=retry_session)


def fetch_forecast(client, config, installation, forecast_days, variables=None): 
    """Return a DataFrame with one row per hour and one column per variable.

    The forecast starts at 00:00 UTC today and covers ``forecast_days`` days.
    The variables are ``variables`` (default: config["hourly"]), with
    global_tilted_irradiance renamed "gti": the irradiance on the panel
    (W/m2), already adjusted for the panel's tilt and azimuth.
    """
    variables = variables or config["hourly"]
    weather = fetch_hourly(client, config["url"], installation, variables,
                           forecast_days=forecast_days)
    return weather.rename(columns=RENAMED)


def fetch_hourly(client, url, installation, variables, **params):
    """Ask an Open-Meteo API for ``variables`` at the installation; return hourly_to_frame.

    The location, tilt and azimuth come from ``installation``; ``params`` adds
    the rest of the request (forecast_days, start_date, models, ...).
    """
    params = {
        "latitude": installation["latitude"],
        "longitude": installation["longitude"],
        "tilt": installation["tilt"],
        "azimuth": installation["azimuth"],
        "hourly": variables,
        **params,
    }
    responses = client.weather_api(url, params=params)
    return hourly_to_frame(responses[0].Hourly(), variables)


def days_to_sunday(run_at: pd.Timestamp) -> int:
    """Days from the day of ``run_at`` (UTC) to the Sunday its forecast ends on.

    7 on Sunday (the next Sunday); otherwise the Sunday of the same week:
    6 on Monday, ..., 1 on Saturday.
    """
    weekday = run_at.weekday()  # Monday = 0, Sunday = 6
    return 7 if weekday == 6 else 6 - weekday


def forecast_window(run_at: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """First and last hour (UTC) a run at ``run_at`` covers.

    Weeks run Monday to Sunday. A run on Sunday forecasts the whole next week,
    Monday 00:00 to Sunday 23:00. A run on any other day updates the rest of
    the week, from 00:00 the next day to Sunday 23:00: a run on Tuesday covers
    Wednesday to Sunday, a run on Saturday covers only Sunday.
    """
    day = run_at.normalize()
    first = day + pd.Timedelta(days=1)
    last = day + pd.Timedelta(days=days_to_sunday(run_at), hours=23)
    return first, last


def in_window(weather: pd.DataFrame, run_at: pd.Timestamp) -> pd.DataFrame:
    """Keep the hours of ``weather`` inside forecast_window(run_at)."""
    first, last = forecast_window(run_at)
    return weather[(weather.index >= first) & (weather.index <= last)]


def live_forecast_window(run_at: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Today's 00:00 UTC through the end of Sunday for a live daily update."""
    _, last = forecast_window(run_at)
    return run_at.normalize(), last


def live_in_window(weather: pd.DataFrame, run_at: pd.Timestamp) -> pd.DataFrame:
    """Keep today and the remaining days of the week for the daily live run."""
    first, last = live_forecast_window(run_at)
    return weather[(weather.index >= first) & (weather.index <= last)]


def hourly_to_frame(hourly, variables):
    """Turn the hourly block of an Open-Meteo response into a DataFrame.

    One row per hour, indexed by time in UTC, one column per variable.
    """
    time = pd.date_range(
        start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
        end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
        freq=pd.Timedelta(seconds=hourly.Interval()),
        inclusive="left",
        name="time",
    )

    # The API returns the variables in the same order they were requested.
    data = {}
    for position, name in enumerate(variables):
        data[name] = hourly.Variables(position).ValuesAsNumpy().astype("float64")

    return pd.DataFrame(data, index=time)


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


# --- Validate: sanity checks on a forecast before it is saved ---------------


def validate(
    forecast: pd.DataFrame,
    kwp: float,
    run_at: pd.Timestamp,
    include_today: bool = False,
) -> None:
    """Raise ValueError describing the first problem found in ``forecast``.

    The forecast must cover exactly forecast_window(run_at).
    """
    check_values(forecast, kwp)

    first, last = live_forecast_window(run_at) if include_today else forecast_window(run_at)
    if forecast.index[0] != first or forecast.index[-1] != last:
        raise ValueError(
            f"the forecast does not cover {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC"
        )



def check_values(frame: pd.DataFrame, kwp: float) -> None:
    """Checks shared by the forecast and the forecast check.

    Hours continuous, no missing values, weather values in range (see
    check_ranges), energy_kwh in range.
    """
    check_continuous(frame.index)

    for column in frame.columns:
        missing = int(frame[column].isna().sum())
        if missing > 0:
            raise ValueError(f"{missing} missing values in {column}")

    check_ranges(frame)

    # Output can pass the rated peak slightly on cold, very bright hours.
    max_energy = 1.2 * kwp
    energy = frame["energy_kwh"]
    if (energy < 0).any() or (energy > max_energy).any():
        raise ValueError(f"energy_kwh outside 0 to {max_energy:.2f} kWh")


def check_ranges(frame: pd.DataFrame) -> None:
    """Raise ValueError if a weather column of ``frame`` is outside its range.

    PERCENT_COLUMNS must be 0 to 100, SIGNED_COLUMNS can be anything, and
    every other weather column must be >= 0. energy_kwh is checked apart.
    """
    for column in frame.columns.drop("energy_kwh", errors="ignore"):
        values = frame[column]
        if column in PERCENT_COLUMNS:
            if ((values < 0) | (values > 100)).any():
                raise ValueError(f"{column} outside 0 to 100")
        elif column not in SIGNED_COLUMNS:
            if (values < 0).any():
                raise ValueError(f"negative {column}")


def check_continuous(index: pd.DatetimeIndex) -> None:
    """Raise ValueError unless ``index`` goes up one hour at a time."""
    steps = index.to_series().diff().dropna()
    if not (steps == pd.Timedelta(hours=1)).all():
        raise ValueError("the hours are not continuous")


# --- Load: save a forecast in the solar_forecast table ---------------------

def lead_days(times: pd.DatetimeIndex, run_at: pd.Timestamp) -> pd.Series:
    """Days between the UTC date of ``run_at`` and the UTC date of each time.

    0 for the hours of the day of the run, 1 for the next day, and so on.
    """
    return (times.normalize() - run_at.normalize()).days


def insert_forecast(conn, forecast, user_id, model_version, run_at, source="live"):
    """Insert the forecast of one installation and return the number of rows.

    All rows go in one transaction: either the whole forecast is saved or
    nothing is. Earlier runs are kept, since the run time is in the key.
    ``source`` is "live" or "replay".

    Every column of ``forecast`` is saved (the weather variables and
    energy_kwh); a weather column it does not have is left NULL.
    """
    data_columns = list(forecast.columns)
    columns = ["user_id", "forecast_run_at", "time", "lead_days",
               *data_columns, "model_version", "source"]
    leads = lead_days(forecast.index, run_at).tolist()
    values = float_rows(forecast, data_columns)
    rows = [
        (user_id, run_at, time, lead, *row, model_version, source)
        for time, lead, row in zip(forecast.index, leads, values)
    ]
    return write_rows(conn, "solar_forecast", columns, rows)



def float_rows(frame: pd.DataFrame, columns: list) -> list[list[float]]:
    """The values of ``columns``, one list of plain Python floats per row."""
    return frame[columns].astype("float64").to_numpy().tolist()


# --- Pipeline: run the stages for every installation -------------------


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def main():
    load_dotenv()
    config = load_yaml(CONFIG_DIR / "open_meteo.yaml")
    installations = load_yaml(CONFIG_DIR / "installations.yaml")["installations"]

    # Check the database before asking the API for anything.
    conn = open_database("solar_forecast", column_names(config["hourly"]))
    if conn is None:
        return 1

    client = build_client()
    run_at = pd.Timestamp.now(tz="UTC")  # same timestamp for every installation

    failed = []
    for installation in installations:
        user_id = installation["user_id"]
        kwp = installation["kwp"]
        try:
            # Include today's revised hourly forecast and the shrinking rest of the week.
            weather = fetch_forecast(client, config, installation, days_to_sunday(run_at) + 1)
            weather = live_in_window(weather, run_at)
            forecast = estimate_energy(weather, kwp, config["constants"])
            validate(forecast, kwp, run_at, include_today=True)
            rows = insert_forecast(
                conn, forecast, user_id, config["model_version"], run_at
            )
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
