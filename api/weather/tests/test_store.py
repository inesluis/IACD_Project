import pandas as pd
import psycopg
import pytest

from api.weather.solar_forecast import estimate_energy
from api.weather.store import insert_forecast

from api.weather.tests.conftest import CONSTANTS, KWP

# The day before the fixture day (2026-06-01), so every hour is 1 day ahead.
RUN_AT = pd.Timestamp("2026-05-31 06:30", tz="UTC")


@pytest.fixture
def forecast(weather):
    return estimate_energy(weather, KWP, CONSTANTS)


def test_insert_forecast_writes_one_row_per_hour(db_conn, forecast):
    rows = insert_forecast(db_conn, forecast, "demo", "physical-v1", RUN_AT)

    count, leads, max_energy = db_conn.execute(
        "SELECT count(*), array_agg(DISTINCT lead_days), max(energy_kwh)"
        " FROM solar_forecast WHERE user_id = 'demo'"
    ).fetchone()
    assert rows == 24
    assert count == 24
    assert leads == [1]
    assert max_energy == pytest.approx(forecast["energy_kwh"].max())


def test_two_runs_on_the_same_day_are_both_kept(db_conn, forecast):
    insert_forecast(db_conn, forecast, "demo", "physical-v1", RUN_AT)
    later = RUN_AT + pd.Timedelta(hours=3)
    insert_forecast(db_conn, forecast, "demo", "physical-v1", later)

    (runs,) = db_conn.execute(
        "SELECT count(DISTINCT forecast_run_at) FROM solar_forecast WHERE user_id = 'demo'"
    ).fetchone()
    assert runs == 2


def test_negative_energy_is_rejected_by_the_database(db_conn, forecast):
    forecast.iloc[12, forecast.columns.get_loc("energy_kwh")] = -1.0

    with pytest.raises(psycopg.errors.CheckViolation):
        insert_forecast(db_conn, forecast, "demo", "physical-v1", RUN_AT)


def test_insert_forecast_saves_live_by_default(db_conn, forecast):
    insert_forecast(db_conn, forecast, "demo", "physical-v1", RUN_AT)

    sources = db_conn.execute(
        "SELECT DISTINCT source FROM solar_forecast WHERE user_id = 'demo'"
    ).fetchall()
    assert sources == [("live",)]


def test_insert_forecast_can_save_a_replay(db_conn, forecast):
    insert_forecast(db_conn, forecast, "demo", "physical-v1", RUN_AT, source="replay")

    sources = db_conn.execute(
        "SELECT DISTINCT source FROM solar_forecast WHERE user_id = 'demo'"
    ).fetchall()
    assert sources == [("replay",)]
