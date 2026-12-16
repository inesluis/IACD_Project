from datetime import date

import pandas as pd
import pytest

from api.weather import forecast_check
from api.weather.forecast_check import (
    check_day_is_over,
    check_replay_sunday,
    fetch_actual_weather,
    fetch_replay_weather,
    forecast_in_force,
    hours_of,
    pick_lead_columns,
    summary_line,
)
from api.weather.solar_forecast import estimate_energy
from api.weather.store import insert_forecast, replace_replay_forecast, upsert_actual

from api.weather.tests.conftest import CONSTANTS, KWP

VARIABLES = ["temperature_2m", "global_tilted_irradiance", "wind_speed_10m"]

CONFIG = {
    "hourly": VARIABLES,
    "check": {
        "satellite_url": "satellite",
        "satellite_model": "satellite_radiation_seamless",
        "archive_url": "archive",
        "previous_runs_url": "previous-runs",
    },
}


def fake_api(calls):
    """A stand-in for fetch_hourly that records each request and answers 1.0 everywhere."""
    def fake_fetch_hourly(client, url, installation, names, first_day, last_day, **params):
        calls.append({"url": url, "names": names, "first": first_day, "last": last_day, **params})
        time = pd.date_range(pd.Timestamp(first_day, tz="UTC"),
                             pd.Timestamp(last_day, tz="UTC") + pd.Timedelta(hours=23),
                             freq="h", name="time")
        frame = pd.DataFrame({name: 1.0 for name in names}, index=time)
        return frame.rename(columns=forecast_check.RENAMED)
    return fake_fetch_hourly


# --- Plan: which days -------------------------------------------------------


def test_today_is_not_over():
    with pytest.raises(ValueError, match="not over yet"):
        check_day_is_over(date(2026, 10, 27), date(2026, 10, 27))

    check_day_is_over(date(2026, 10, 26), date(2026, 10, 27))


def test_replay_needs_a_sunday():
    with pytest.raises(ValueError, match="not a Sunday"):
        check_replay_sunday(date(2026, 10, 12), date(2026, 10, 30))


def test_replay_needs_the_week_to_be_over():
    with pytest.raises(ValueError, match="2026-10-25 is not over"):
        check_replay_sunday(date(2026, 10, 18), date(2026, 10, 25))

    check_replay_sunday(date(2026, 10, 18), date(2026, 10, 26))


# --- Extract: what was produced, what was forecast ---------------------------


def test_irradiance_comes_from_the_satellite_and_the_rest_from_the_archive(monkeypatch):
    calls = []
    monkeypatch.setattr(forecast_check, "fetch_hourly", fake_api(calls))

    weather = fetch_actual_weather(None, CONFIG, {}, date(2026, 10, 26), date(2026, 10, 26))

    satellite, archive = calls
    assert satellite["url"] == "satellite"
    assert satellite["names"] == ["global_tilted_irradiance"]
    # Without the model the satellite API answers with model values.
    assert satellite["models"] == "satellite_radiation_seamless"
    assert archive["url"] == "archive"
    assert archive["names"] == ["temperature_2m", "wind_speed_10m"]
    assert list(weather.columns) == ["gti", "temperature_2m", "wind_speed_10m"]
    assert len(weather) == 24


def test_replay_asks_previous_runs_for_monday_to_sunday(monkeypatch):
    calls = []
    monkeypatch.setattr(forecast_check, "fetch_hourly", fake_api(calls))

    weather = fetch_replay_weather(None, CONFIG, {}, date(2026, 10, 11))

    (call,) = calls
    assert call["url"] == "previous-runs"
    assert (call["first"], call["last"]) == (date(2026, 10, 12), date(2026, 10, 18))
    assert len(call["names"]) == 3 * 7
    assert list(weather.columns) == ["temperature_2m", "gti", "wind_speed_10m"]
    assert len(weather) == 7 * 24


def test_pick_lead_columns_uses_k_days_ahead_for_day_k():
    time = pd.date_range(
        "2026-10-12", periods=7 * 24, freq=pd.Timedelta(hours=1), tz="UTC", name="time"
    )
    raw = pd.DataFrame(
        {f"{name}_previous_day{n}": float(n) for name in VARIABLES for n in range(1, 8)},
        index=time,
    )

    picked = pick_lead_columns(raw, date(2026, 10, 11), VARIABLES)

    assert list(picked.columns) == ["temperature_2m", "gti", "wind_speed_10m"]
    assert (picked.loc["2026-10-12"] == 1.0).all().all()
    assert (picked.loc["2026-10-15"] == 4.0).all().all()
    assert (picked.loc["2026-10-18"] == 7.0).all().all()


def test_hours_of_keeps_one_utc_day():
    time = pd.date_range("2026-10-12", periods=3 * 24, freq="h", tz="UTC", name="time")
    frame = pd.DataFrame({"energy_kwh": 1.0}, index=time)

    day = hours_of(frame, date(2026, 10, 13))

    assert len(day) == 24
    assert set(day.index.date) == {date(2026, 10, 13)}


# --- Report -------------------------------------------------------------------


def test_summary_line():
    line = summary_line("demo_coimbra", date(2026, 10, 26), 14.2, 12.9, "data/plots/x.png")

    assert line == (
        "demo_coimbra 2026-10-26: forecast 14.2 kWh, produced 12.9 kWh (-9%), "
        "chart data/plots/x.png"
    )


def test_summary_line_without_forecast_energy():
    line = summary_line("demo_coimbra", date(2026, 10, 26), 0.0, 0.3, "x.png")

    assert "(n/a)" in line


# --- Load: database (skipped without TEST_DATABASE_URL) ---------------------


def hours(start, end):
    """Weather plus energy for every hour from ``start`` to ``end`` (UTC), sunny at noon."""
    time = pd.date_range(start, end, freq=pd.Timedelta(hours=1), tz="UTC", name="time")
    weather = pd.DataFrame(
        {
            "temperature_2m": 18.0,
            "gti": [500.0 if 10 <= t.hour <= 15 else 0.0 for t in time],
            "wind_speed_10m": 10.0,
        },
        index=time,
    )
    return estimate_energy(weather, KWP, CONSTANTS)


def count(conn, query):
    return conn.execute(query).fetchone()[0]


def test_upsert_actual_twice_leaves_no_duplicates_and_newer_values_win(db_conn):
    day = hours("2026-10-26 00:00", "2026-10-26 23:00")
    fetched_at = pd.Timestamp("2026-10-27 08:00", tz="UTC")
    upsert_actual(db_conn, day, "demo", "physical-v1", "open-meteo-satellite", fetched_at)

    day["energy_kwh"] = 1.0
    rows = upsert_actual(db_conn, day, "demo", "physical-v1", "open-meteo-satellite", fetched_at)

    assert rows == 24
    assert count(db_conn, "SELECT count(*) FROM solar_actual WHERE user_id = 'demo'") == 24
    assert count(db_conn, "SELECT max(energy_kwh) FROM solar_actual WHERE user_id = 'demo'") == 1.0


# 2026-10-11 is a Sunday; its week runs Monday 12 to Sunday 18 October.
SUNDAY_RUN = pd.Timestamp("2026-10-11 18:00", tz="UTC")


def save_run(conn, run_at, first):
    """Save a live run made at ``run_at``, covering ``first`` 00:00 to Sunday 18 Oct 23:00."""
    insert_forecast(conn, hours(f"{first} 00:00", "2026-10-18 23:00"),
                    "demo", "physical-v1", run_at)


def test_forecast_in_force_returns_the_24_hours_of_the_day(db_conn):
    save_run(db_conn, SUNDAY_RUN, "2026-10-12")

    run_at, source, energy = forecast_in_force(db_conn, "demo", date(2026, 10, 13))

    assert run_at == SUNDAY_RUN
    assert source == "live"
    assert len(energy) == 24
    assert set(energy.index.date) == {date(2026, 10, 13)}
    assert energy.max() > 0


# A replay is saved as a run at the Sunday's 00:00 UTC.
REPLAY_RUN = pd.Timestamp("2026-10-11 00:00", tz="UTC")


def save_replay(conn):
    """Save a replayed Sunday 11 October, covering Monday 12 to Sunday 18."""
    return replace_replay_forecast(conn, hours("2026-10-12 00:00", "2026-10-18 23:00"),
                                   "demo", "physical-v1", REPLAY_RUN)


def test_a_replay_is_in_force_when_the_week_has_no_live_run(db_conn):
    save_replay(db_conn)

    run_at, source, energy = forecast_in_force(db_conn, "demo", date(2026, 10, 13))

    assert (run_at, source) == (REPLAY_RUN, "replay")
    assert len(energy) == 24


def test_a_live_run_wins_over_a_replay(db_conn):
    save_replay(db_conn)
    save_run(db_conn, SUNDAY_RUN, "2026-10-12")

    run_at, source, _ = forecast_in_force(db_conn, "demo", date(2026, 10, 13))

    assert (run_at, source) == (SUNDAY_RUN, "live")


def test_replaying_a_sunday_again_replaces_the_replay_and_keeps_live_runs(db_conn):
    save_run(db_conn, SUNDAY_RUN, "2026-10-12")
    save_replay(db_conn)

    rows = save_replay(db_conn)

    counts = dict(db_conn.execute(
        "SELECT source, count(*) FROM solar_forecast WHERE user_id = 'demo' GROUP BY source"
    ).fetchall())
    assert rows == 7 * 24
    assert counts == {"live": 7 * 24, "replay": 7 * 24}
    (leads,) = db_conn.execute(
        "SELECT array_agg(DISTINCT lead_days ORDER BY lead_days) FROM solar_forecast"
        " WHERE user_id = 'demo' AND source = 'replay'"
    ).fetchone()
    assert leads == [1, 2, 3, 4, 5, 6, 7]


def test_a_mid_week_update_is_in_force_from_the_next_day(db_conn):
    save_run(db_conn, SUNDAY_RUN, "2026-10-12")
    update = pd.Timestamp("2026-10-13 15:00", tz="UTC")  # Tuesday: Wednesday to Sunday
    save_run(db_conn, update, "2026-10-14")

    # Monday and Tuesday keep the Sunday run; the update starts the day after it.
    assert forecast_in_force(db_conn, "demo", date(2026, 10, 12))[0] == SUNDAY_RUN
    assert forecast_in_force(db_conn, "demo", date(2026, 10, 13))[0] == SUNDAY_RUN
    assert forecast_in_force(db_conn, "demo", date(2026, 10, 14))[0] == update
    assert forecast_in_force(db_conn, "demo", date(2026, 10, 18))[0] == update


def test_the_latest_of_several_updates_wins(db_conn):
    first_update = pd.Timestamp("2026-10-13 09:00", tz="UTC")  # Tuesday: Wednesday to Sunday
    latest = pd.Timestamp("2026-10-15 20:00", tz="UTC")  # Thursday: Friday to Sunday
    save_run(db_conn, SUNDAY_RUN, "2026-10-12")
    save_run(db_conn, first_update, "2026-10-14")
    save_run(db_conn, latest, "2026-10-16")

    assert forecast_in_force(db_conn, "demo", date(2026, 10, 15))[0] == first_update
    assert forecast_in_force(db_conn, "demo", date(2026, 10, 17))[0] == latest


def test_a_run_from_the_week_before_is_not_in_force(db_conn):
    # A Saturday update of the week before covers only Sunday 11 October.
    insert_forecast(db_conn, hours("2026-10-11 00:00", "2026-10-11 23:00"),
                    "demo", "physical-v1", pd.Timestamp("2026-10-10 12:00", tz="UTC"))

    with pytest.raises(ValueError, match="no forecast in force for 2026-10-12: "
                                         "none made from Sunday 2026-10-11 to 2026-10-11"):
        forecast_in_force(db_conn, "demo", date(2026, 10, 12))


def test_partial_day_is_rejected(db_conn):
    insert_forecast(db_conn, hours("2026-10-12 00:00", "2026-10-18 17:00"),
                    "demo", "physical-v1", SUNDAY_RUN)

    with pytest.raises(ValueError, match="covers only 18 of the 24 hours"):
        forecast_in_force(db_conn, "demo", date(2026, 10, 18))
