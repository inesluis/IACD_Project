import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from psycopg.rows import dict_row

from api.consumption import simulator
from api.weather.tests.conftest import db_conn  # noqa: F401 (fixture)
from backend.app import dummy, history as demo_history, main, optimizer, repo
from backend.app.optimizer import optimize_day

DAY = date(2026, 12, 17)
DEMO = dummy.INSTALLATION["user_id"]  # the demo account's user_id

# One appliance as repo.list_appliances gives it (the database is not needed).
WASHER = {"id": 1, "name": "Máquina de lavar", "type_label": "Máquina de lavar roupa",
          "appliance_type": "maq_lavar", "schedulable": True,
          "programme_minutes": 228, "energy_kwh_cycle": 0.48}


@pytest.fixture
def washer_owner(db_conn):
    """test_user owning one washing machine (not matched to the catalogue).

    Returns the connection, with rows as dicts like the web API's. Rolled back
    after the test, like everything db_conn writes.
    """
    db_conn.row_factory = dict_row
    db_conn.execute(
        "INSERT INTO user_appliance (user_id, appliance_type, input_brand, input_model, "
        "match_kind, matched_at) VALUES ('test_user', 'maq_lavar', 'Test', 'W1', 'none', now())"
    )
    return db_conn


@pytest.fixture(scope="module")
def history():
    return simulator.load_history()


def test_history_matches_the_dataset_totals(history):
    total = pd.read_csv(simulator.DATA_DIR / "baseline_total.csv", parse_dates=["Datetime"],
                        index_col="Datetime")[simulator.PROFILE]
    for day in sorted(history)[::100]:
        ours = [sum(hour.values()) for hour in history[day]]
        assert ours == pytest.approx(total[str(day)].tolist(), abs=0.01)


def test_day_copies_same_month_and_weekday_and_is_repeatable(history):
    source = simulator.source_day(history, "u", DAY)
    assert (source.month, source.weekday()) == (DAY.month, DAY.weekday())
    assert simulator.day_values(history, "u", DAY) == simulator.day_values(history, "u", DAY)


def test_nothing_in_the_future_and_running_hour_is_partial(history):
    midnight = datetime(2026, 12, 17, tzinfo=timezone.utc)
    rows = simulator.rows_between(history, "u", midnight, midnight + timedelta(hours=2, minutes=30))
    assert [row[0].hour for row in rows] == [1, 2, 3]
    full = simulator.day_values(history, "u", DAY)[2]["base_kwh"]
    assert rows[-1][1] == pytest.approx(full / 2)


def test_write_and_read_back(history, db_conn):
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    rows = simulator.rows_between(history, "test_user", now - timedelta(days=1), now)
    simulator.write_rows(db_conn, "test_user", rows, now)
    simulator.write_rows(db_conn, "test_user", rows, now)  # a second run changes nothing
    read = simulator.read_day(db_conn, "test_user", DAY)
    assert read["base_kwh"] == pytest.approx([row[1] for row in rows])


def test_baseline_keeps_weekdays_and_weekends_apart(history, db_conn):
    today = date(2026, 12, 14)  # Monday
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    rows = simulator.rows_between(history, "test_user", now - timedelta(days=7), now)
    simulator.write_rows(db_conn, "test_user", rows, now)
    weekend = simulator.read_baseline(db_conn, "test_user", date(2026, 12, 19), today)
    saturday, sunday = [row for row in rows if (row[0] - timedelta(hours=1)).weekday() >= 5][12::24]
    assert weekend[12] == pytest.approx((saturday[1] + sunday[1]) / 2)
    assert simulator.read_baseline(db_conn, "nobody", today, today) is None


def test_without_surplus_machines_still_go_to_the_sunny_hours(monkeypatch):
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [10.0] * 24)  # no spare sun
    solar = [0.0] * 9 + [1.0] * 8 + [0.0] * 7
    selection = [{"user_appliance_id": WASHER["id"], "days": [DAY.isoformat()]}]
    rec = optimize_day({WASHER["id"]: WASHER}, DAY, selection, solar)[0]
    assert 9 <= rec["start_hour"] and rec["end_hour"] <= 17 and rec["solar_share"] == 0.0


def test_forecast_row_time_is_the_end_of_its_hour(monkeypatch):
    start = datetime(2026, 12, 17, tzinfo=timezone.utc)
    rows = [(start + timedelta(hours=h), float(h)) for h in range(24)]

    class Fake:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, sql, params):
            self.sql = sql
            return self
        def fetchone(self): return (start, "live")
        def fetchall(self): return rows

    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(optimizer.psycopg, "connect", lambda url: Fake())
    solar, _source = optimizer.solar_forecast_for_day(DAY, "u")
    assert solar[11] == 12.0 and solar[23] == 0.0 and len(solar) == 24


def test_history_is_seeded_already_decided_and_never_overwritten(monkeypatch, washer_owner):
    conn = washer_owner
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [0.3] * 24)
    monkeypatch.setattr(demo_history, "solar_forecast_for_day", lambda day, user: ([1.0] * 24, None))
    assert demo_history.seed(conn, "test_user") > 0
    yesterday = dummy.today() - timedelta(days=1)
    recs = repo.get_recommendations(conn, "test_user", demo_history.START, dummy.today() + timedelta(days=7))
    assert {r["status"] for r in recs} == {"accepted"}  # all have sun
    assert demo_history.START <= min(r["date"] for r in recs) and max(r["date"] for r in recs) <= yesterday

    # A past decision can still change, and running again changes nothing.
    changed = main.decide(recs[0]["id"], main.DecisionIn(decision="rejected"), "test_user", conn)
    assert changed["status"] == "rejected"
    assert demo_history.seed(conn, "test_user") == 0
    again = repo.get_recommendations(conn, "test_user", recs[0]["date"], recs[0]["date"])
    assert again[0]["status"] == "rejected"


def test_recommendation_without_sun_is_never_accepted(monkeypatch, washer_owner):
    conn = washer_owner
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [10.0] * 24)  # no spare sun
    monkeypatch.setattr(demo_history, "solar_forecast_for_day", lambda day, user: ([1.0] * 24, None))
    assert demo_history.seed(conn, "test_user") > 0
    recs = repo.get_recommendations(conn, "test_user", demo_history.START, dummy.today())
    assert {r["status"] for r in recs} == {"rejected"}


def test_accepted_recommendation_moves_the_machine(monkeypatch):
    washer = [0.0] * 24
    washer[20] = 0.5
    measured = {"base_kwh": [1.0] * 24, "lavar_kwh": washer,
                "loica_kwh": [0.0] * 24, "secar_kwh": [0.0] * 24}
    monkeypatch.setenv("DATABASE_URL", os.getenv("DATABASE_URL", "postgresql://unused"))
    monkeypatch.setattr(dummy, "_measured", lambda day, tick: measured)
    regular, scheduled = dummy.consumption_kwh(DEMO, DAY, [])
    assert (regular[20], sum(scheduled)) == (1.5, 0.0)  # usual hour, nothing scheduled

    accepted = {"date": DAY, "status": "accepted", "user_appliance_id": WASHER["id"],
                "appliance_type": "maq_lavar", "start_hour": 11, "end_hour": 13, "energy_kwh": 0.4}
    regular, scheduled = dummy.consumption_kwh(DEMO, DAY, [accepted])
    assert (regular[20], scheduled[20]) == (1.0, 0.0)
    assert scheduled[11:13] == [0.2, 0.2]
