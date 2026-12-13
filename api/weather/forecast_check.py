"""Forecast check: compare the forecast in force with what the panels "produced".

There is no meter. "Produced" is the energy the panel model (estimate_energy,
the same formula and constants as the forecast) gives for the weather that
actually happened: irradiance measured by satellite (Open-Meteo Satellite
Radiation API, available about an hour later), temperature and wind from the
Open-Meteo archive (model values). So the two curves differ only because the
forecast weather differs from the real weather.

Each day (UTC) is compared with the forecast in force for it: the Sunday run
or a later mid-week update (see forecast_in_force).

Run from the repository root, with the database up (docker compose up -d db):

    python -m api.weather.forecast_check                      # yesterday (UTC)
    python -m api.weather.forecast_check --date 2026-10-26    # a chosen day
    python -m api.weather.forecast_check --replay 2026-10-11  # a past Sunday: whole week

--replay rebuilds the forecast of a past Sunday from Open-Meteo's previous
runs (what the forecast said k days before each day), saves it in
solar_forecast with source 'replay' (so the web app has a forecast for past
weeks) and compares the 7 days that follow with it.
"""

import argparse
import sys
from datetime import date, timedelta

import matplotlib.pyplot as plt
import pandas as pd
from dotenv import load_dotenv

from api.weather.charts import percent_difference, plot_check, save_chart
from api.weather.db import open_database
from api.weather.solar_forecast import (
    CONFIG_DIR,
    RENAMED,
    build_client,
    day_hours,
    estimate_energy,
    fetch_hourly,
    forecast_window,
    load_yaml,
    validate,
    week_sunday,
)
from api.weather.store import (
    ACTUAL_COLUMNS,
    forecast_energy,
    latest_run,
    replace_replay_forecast,
    upsert_actual,
)


# --- Plan: which days -------------------------------------------------------


def check_day_is_over(day, today):
    """Raise ValueError unless ``day`` (UTC) is over, so its data is complete."""
    if day >= today:
        raise ValueError(f"{day} is not over yet")


def check_replay_sunday(sunday, today):
    """Raise ValueError unless ``sunday`` is a Sunday whose whole next week is over."""
    if sunday.weekday() != 6:
        raise ValueError(f"{sunday} is not a Sunday")
    last_day = sunday + timedelta(days=7)
    if last_day >= today:
        raise ValueError(f"the week ending {last_day} is not over yet")


# --- Extract + Transform: what was produced, what was forecast --------------


def fetch_actual_weather(client, config, installation, first_day, last_day):
    """The weather that happened from ``first_day`` 00:00 to ``last_day`` 23:00 UTC.

    gti from the satellite (check.satellite_model), temperature_2m and
    wind_speed_10m from the archive: the satellite does not measure them.
    """
    check = config["check"]
    radiation = fetch_hourly(client, check["satellite_url"], installation,
                             ["global_tilted_irradiance"], first_day, last_day,
                             models=check["satellite_model"])
    air = fetch_hourly(client, check["archive_url"], installation,
                       ["temperature_2m", "wind_speed_10m"], first_day, last_day)
    return radiation.join(air)[ACTUAL_COLUMNS]


def fetch_replay_weather(client, config, installation, sunday):
    """The forecast weather of ``sunday`` for Monday 00:00 to Sunday 23:00, from previous runs."""
    names = [f"{name}_previous_day{k}" for name in config["hourly"] for k in range(1, 8)]
    raw = fetch_hourly(client, config["check"]["previous_runs_url"], installation, names,
                       sunday + timedelta(days=1), sunday + timedelta(days=7))
    return pick_lead_columns(raw, sunday, config["hourly"])


def pick_lead_columns(raw, sunday, variables):
    """Turn a Previous Runs response into the forecast made on ``sunday``.

    raw has columns "<variable>_previous_day1" to "_previous_day7" for Monday
    to Sunday. For the day sunday + k it keeps the "_previous_dayk" values:
    what the forecast said k days before. Returns one column per variable,
    named as in solar_forecast (global_tilted_irradiance as gti).
    """
    days_ahead = (raw.index.normalize() - pd.Timestamp(sunday, tz="UTC")).days
    picked = pd.DataFrame(index=raw.index)
    for name in variables:
        picked[name] = [raw.at[time, f"{name}_previous_day{k}"]
                        for time, k in zip(raw.index, days_ahead)]
    return picked.rename(columns=RENAMED)


def hours_of(frame, day):
    """The rows of ``frame`` that fall on ``day`` (UTC)."""
    return frame[frame.index.date == day]


# --- The forecast in force (read with store.py) -----------------------------


def forecast_in_force(conn, user_id, day):
    """Return (run_at, source, energy) of the forecast in force for ``day``.

    That is the latest run made from the Sunday that starts the week of
    ``day`` up to the day before ``day``: the Sunday run, or a later mid-week
    update. A run made on ``day`` itself does not count, since it starts the
    day after. Live runs come first; a replay (a Sunday rebuilt by --replay)
    is used only when that week has no live run (see store.latest_run).
    ``energy`` is the energy_kwh of the 24 hours of ``day``, indexed by UTC time.
    """
    sunday = pd.Timestamp(week_sunday(day), tz="UTC")
    first, last = day_hours(day)
    found = latest_run(conn, user_id, sunday, first)
    if found is None:
        raise ValueError(
            f"no forecast in force for {day}: none made from Sunday {sunday.date()} "
            f"to {day - timedelta(days=1)}"
        )
    run_at, source = found
    energy = forecast_energy(conn, user_id, run_at, source, first, last)
    if len(energy) != 24:
        raise ValueError(
            f"the forecast of {run_at:%Y-%m-%d %H:%M} covers only {len(energy)} "
            f"of the 24 hours of {day}"
        )
    return run_at, source, energy


# --- Report: chart (charts.plot_check) and line for each day ----------------


def summary_line(user_id, day, forecast_kwh, produced_kwh, chart_path):
    """One line comparing the daily totals, e.g. "... (-9%), chart <path>"."""
    return (
        f"{user_id} {day}: forecast {forecast_kwh:.1f} kWh, "
        f"produced {produced_kwh:.1f} kWh "
        f"({percent_difference(forecast_kwh, produced_kwh)}), chart {chart_path}"
    )


def report_day(installation, day, forecast_kwh, produced_kwh, run_at, replay):
    """Save the chart of one installation and day; return the summary line."""
    user_id = installation["user_id"]
    both = pd.DataFrame({"forecast_kwh": forecast_kwh, "produced_kwh": produced_kwh})

    fig = plot_check(both, user_id, installation["kwp"], run_at, replay)
    path = save_chart(fig, f"{user_id}_{day:%Y-%m-%d}_check.png")
    plt.close(fig)

    return summary_line(user_id, day, both["forecast_kwh"].sum(),
                        both["produced_kwh"].sum(), path)


# --- Pipeline: run the stages for every installation ------------------------


def check_installation(conn, client, config, installation, days, fetched_at, sunday=None):
    """Check ``days`` for one installation; return the number of days that failed.

    What was produced is fetched once for all the days, validated and saved.
    Each day is then compared with the forecast in force (from solar_forecast)
    or, with ``sunday`` (replay), with the forecast of that Sunday rebuilt
    from previous runs, which is saved first with source 'replay'.
    """
    user_id = installation["user_id"]
    kwp = installation["kwp"]

    weather = fetch_actual_weather(client, config, installation, days[0], days[-1])
    actual = estimate_energy(weather, kwp, config["constants"])
    validate(actual, kwp, day_hours(days[0])[0], day_hours(days[-1])[1])
    upsert_actual(conn, actual, user_id, config["model_version"],
                  config["check"]["source"], fetched_at)

    if sunday is not None:
        run_at = pd.Timestamp(sunday, tz="UTC")
        old = estimate_energy(fetch_replay_weather(client, config, installation, sunday),
                              kwp, config["constants"])
        # Old forecasts can come back with gaps (e.g. 7 days ahead): rejected, never saved.
        validate(old, kwp, *forecast_window(run_at))
        rows = replace_replay_forecast(conn, old, user_id, config["model_version"], run_at)
        print(f"{user_id}: forecast of Sunday {sunday} rebuilt, {rows} rows saved")

    failed = 0
    for day in days:
        try:
            if sunday is None:
                run_at, source, forecast_kwh = forecast_in_force(conn, user_id, day)
            else:
                source, forecast_kwh = "replay", hours_of(old, day)["energy_kwh"]
            produced_kwh = hours_of(actual, day)["energy_kwh"]
            print(report_day(installation, day, forecast_kwh, produced_kwh, run_at,
                             replay=source == "replay"))
        except Exception as error:
            # One day failing must not stop the others.
            print(f"{user_id} {day}: FAILED - {error}")
            failed += 1
    return failed


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Compare the solar forecast in force with what the panels produced."
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                       help="day to check, UTC (default: yesterday)")
    which.add_argument("--replay", type=date.fromisoformat, metavar="YYYY-MM-DD",
                       help="a past Sunday: rebuild and save its forecast, check its whole week")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    load_dotenv()
    config = load_yaml(CONFIG_DIR / "open_meteo.yaml")
    installations = load_yaml(CONFIG_DIR / "installations.yaml")["installations"]
    today = pd.Timestamp.now(tz="UTC").date()

    # Check the dates before touching the database or the API.
    try:
        if args.replay:
            check_replay_sunday(args.replay, today)
            days = [args.replay + timedelta(days=k) for k in range(1, 8)]
        else:
            day = args.date or today - timedelta(days=1)
            check_day_is_over(day, today)
            days = [day]
    except ValueError as error:
        print(f"FAILED - {error}")
        return 1

    conn = open_database("solar_actual", [*ACTUAL_COLUMNS, "energy_kwh", "source"])
    if conn is None:
        return 1

    client = build_client()
    fetched_at = pd.Timestamp.now(tz="UTC")  # same timestamp for every installation

    failed = 0
    for installation in installations:
        # One installation failing must not stop the others.
        try:
            failed += check_installation(conn, client, config, installation, days,
                                         fetched_at, sunday=args.replay)
        except Exception as error:
            print(f"{installation['user_id']}: FAILED - {error}")
            failed += 1

    conn.close()

    # A non-zero exit code lets a scheduler notice that something failed.
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
