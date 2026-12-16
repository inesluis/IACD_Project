import os
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest
from psycopg.rows import dict_row

from api.consumption import simulator
from api.weather.tests.conftest import db_conn  # noqa: F401 (fixture)
from backend.app import dummy, energy, history as demo_history, main, optimizer, repo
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

    # A past decision cannot change any more, and running again changes nothing.
    with pytest.raises(main.HTTPException):
        main.decide(recs[0]["id"], main.DecisionIn(decision="rejected"), "test_user", conn)
    repo.decide(conn, "test_user", recs[0]["id"], "rejected")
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


def test_rejected_recommendation_runs_at_the_usual_hour(monkeypatch):
    washer = [0.0] * 24
    washer[9] = 0.5  # the meter's own cycle is replaced by the planned one
    measured = {"base_kwh": [1.0] * 24, "lavar_kwh": washer,
                "loica_kwh": [0.0] * 24, "secar_kwh": [0.0] * 24}
    monkeypatch.setenv("DATABASE_URL", os.getenv("DATABASE_URL", "postgresql://unused"))
    monkeypatch.setattr(dummy, "_measured", lambda day, tick: measured)
    rec = {"status": "rejected", "appliance_type": "maq_lavar",
           "start_hour": 11, "end_hour": 13, "energy_kwh": 0.4}
    regular, scheduled = dummy.consumption_kwh(DEMO, DAY, [rec])
    assert (regular[9], regular[11], sum(scheduled)) == (1.0, 1.0, 0.0)
    assert regular[18:20] == [1.2, 1.2]


def test_accepting_a_sunny_hour_uses_more_sun():
    solar = [0.0] * 11 + [2.0, 2.0] + [0.0] * 11
    usual = [0.5] * 24
    moved = list(usual)
    moved[11] += 1.0
    summary = energy.day_summary(solar, moved, usual, 0.2)
    assert (summary["from_sun_kwh"], summary["gain_kwh"], summary["gain_eur"]) == (2.0, 1.0, 0.2)
    assert summary["from_grid_kwh"] == 11.0
    assert summary["usual_from_sun_kwh"] == 1.0
    assert summary["from_sun_share"] == pytest.approx(2.0 / sum(solar))
    assert summary["usual_from_sun_share"] == pytest.approx(1.0 / sum(solar))
    assert energy.day_summary([0.0] * 24, moved, usual, 0.2)["from_sun_share"] is None


def test_an_hour_that_has_started_is_locked():
    now = datetime(2026, 12, 17, 14, 30, tzinfo=timezone.utc)
    assert energy.is_locked({"date": DAY - timedelta(days=1), "start_hour": 20}, now)
    assert energy.is_locked({"date": DAY, "start_hour": 14}, now)
    assert not energy.is_locked({"date": DAY, "start_hour": 15}, now)
    assert not energy.is_locked({"date": DAY + timedelta(days=1), "start_hour": 0}, now)


def test_optimizer_skips_the_hours_already_gone(monkeypatch):
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [0.0] * 24)
    solar = [0.0] * 9 + [2.0] * 8 + [0.0] * 7
    selection = [{"user_appliance_id": WASHER["id"], "days": [DAY.isoformat()]}]
    rec = optimize_day({WASHER["id"]: WASHER}, DAY, selection, solar, first_hour=13)[0]
    assert rec["start_hour"] == 13


def test_usual_hours_are_the_most_common_in_the_data(history):
    for machine, expected in dummy.USUAL_HOUR.items():
        starts = Counter(next(h for h, v in enumerate(rows) if v[f"{machine}_kwh"] > 0)
                         for rows in history.values() if any(v[f"{machine}_kwh"] > 0 for v in rows))
        assert starts.most_common(1)[0][0] == expected


def test_weekly_limit_counts_the_past_days_too(monkeypatch, washer_owner):
    conn = washer_owner
    monday = date(2026, 12, 14)
    monkeypatch.setattr(dummy, "today", lambda: monday + timedelta(days=2))
    washer = repo.list_appliances(conn, "test_user")[0]["id"]
    repo.set_uses_per_week(conn, "test_user", washer, 3)
    repo.set_selection(conn, "test_user", monday, monday,
                       [{"user_appliance_id": washer, "days": [monday]}])

    def choose(*offsets):
        item = main.SelectionItem(user_appliance_id=washer, days=[monday + timedelta(days=n) for n in offsets])
        return main.put_selection(monday, main.SelectionIn(items=[item]), "test_user", conn)

    assert len(choose(2, 5)["items"][0]["days"]) == 3  # Monday, Wednesday, Saturday
    with pytest.raises(main.HTTPException):
        choose(2, 5, 6)


def test_removed_appliance_keeps_the_past(monkeypatch, washer_owner):
    conn = washer_owner
    monday, today = date(2026, 12, 14), date(2026, 12, 16)
    friday = today + timedelta(days=2)
    washer = repo.list_appliances(conn, "test_user")[0]["id"]
    rec = {"user_appliance_id": washer, "letter": "A", "start_hour": 9, "end_hour": 12,
           "energy_kwh": 1.0, "solar_share": 1.0, "status": "accepted"}
    for day in (monday, friday):
        repo.set_selection(conn, "test_user", day, day, [{"user_appliance_id": washer, "days": [day]}])
        repo.replace_day_recommendations(conn, "test_user", day, [rec])

    assert repo.remove_appliance(conn, "test_user", washer, today, 10)
    assert repo.list_appliances(conn, "test_user") == []
    assert [r["date"] for r in repo.get_recommendations(conn, "test_user", monday, friday)] == [monday]
    assert repo.get_selection(conn, "test_user", today, friday) == []
    assert not repo.remove_appliance(conn, "test_user", washer, today, 10)


def test_search_browses_a_type_and_hides_machines_without_consumption(washer_owner):
    conn = washer_owner
    for number, model, energy_kwh in ((-1, "QZX1", 1.2), (-2, "QZX2", None)):
        conn.execute(
            "INSERT INTO appliance_model (registration_number, product_group, appliance_type, brand, "
            "brand_key, model_identifier, model_key, energy_kwh_cycle, programme_minutes, raw, fetched_at) "
            "VALUES (%s, 'tumbledriers', 'maq_secar', 'Zzz', 'ZZZ', %s, %s, %s, 200, '{}', now())",
            (number, model, model, energy_kwh),
        )
    found = repo.search_catalogue(conn, "zzz qzx", "maq_secar")
    assert [m["model_identifier"] for m in found] == ["QZX1"]
    assert repo.search_catalogue(conn, "", "maq_secar", limit=1)
    assert repo.search_catalogue(conn, "") == []


def test_dryer_starts_after_the_wash(monkeypatch):
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [0.0] * 24)
    dryer = {**WASHER, "id": 2, "appliance_type": "maq_secar", "energy_kwh_cycle": 2.0}
    solar = [0.0] * 9 + [2.0] * 8 + [0.0] * 7
    selection = [{"user_appliance_id": i, "days": [DAY.isoformat()]} for i in (2, 1)]
    recs = {r["user_appliance_id"]: r for r in optimize_day({1: WASHER, 2: dryer}, DAY, selection, solar)}
    assert recs[2]["start_hour"] >= recs[1]["end_hour"]
    with pytest.raises(optimizer.ScheduleUnavailable):
        optimize_day({2: dryer}, DAY, selection[:1], solar, washed_by=22)


def test_skipped_machine_uses_nothing_and_frees_the_week(monkeypatch, washer_owner):
    conn = washer_owner
    monday = date(2026, 12, 14)
    monkeypatch.setattr(dummy, "today", lambda: monday)
    monkeypatch.setattr(energy, "is_locked", lambda rec, now=None: False)
    washer = repo.list_appliances(conn, "test_user")[0]["id"]
    dryer = conn.execute(
        "INSERT INTO user_appliance (user_id, appliance_type, input_brand, input_model, match_kind, matched_at) "
        "VALUES ('test_user', 'maq_secar', 'Test', 'D1', 'none', now()) RETURNING id").fetchone()["id"]
    rec = {"letter": "A", "start_hour": 9, "end_hour": 12, "energy_kwh": 1.0, "solar_share": 1.0, "status": "pending"}
    repo.replace_day_recommendations(conn, "test_user", monday, [
        {**rec, "user_appliance_id": washer},
        {**rec, "user_appliance_id": dryer, "letter": "B", "start_hour": 13, "end_hour": 16}])

    def day_recs():
        return {r["user_appliance_id"]: r for r in repo.get_recommendations(conn, "test_user", monday, monday)}

    def decide(appliance, decision):
        main.decide(day_recs()[appliance]["id"], main.DecisionIn(decision=decision), "test_user", conn)

    decide(washer, "rejected")
    assert day_recs()[dryer]["status"] == "rejected"
    with pytest.raises(main.HTTPException):
        decide(dryer, "accepted")

    decide(washer, "skipped")
    recs = list(day_recs().values())
    assert {r["status"] for r in recs} == {"skipped"}
    for each in (recs, main.usual_hours(recs)):
        assert sum(map(sum, dummy.consumption_kwh("test_user", monday, each, planned=True))) == pytest.approx(
            sum(dummy.consumption_kwh("test_user", monday, [], planned=True)[0]))

    repo.replace_day_recommendations(conn, "test_user", monday, [])
    assert len(day_recs()) == 2  # a recompute keeps what was skipped

    repo.set_uses_per_week(conn, "test_user", washer, 1)
    item = main.SelectionItem(user_appliance_id=washer, days=[monday, monday + timedelta(days=2)])
    assert main.put_selection(monday, main.SelectionIn(items=[item]), "test_user", conn)


def test_newer_forecast_is_offered_and_only_changes_if_accepted(monkeypatch, washer_owner):
    conn = washer_owner
    monday = date(2026, 12, 14)
    old_run, new_run = (datetime(2026, 12, d, tzinfo=timezone.utc) for d in (12, 13))
    sun = [0.0] * 13 + [3.0] * 3 + [0.0] * 8
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [0.0] * 24)
    monkeypatch.setattr(energy, "is_locked", lambda rec, now=None: False)
    monkeypatch.setattr(energy, "first_open_hour", lambda day, now=None: 0)
    monkeypatch.setattr(main, "solar_forecast_for_day", lambda day, user: (sun, new_run))
    washer = repo.list_appliances(conn, "test_user")[0]["id"]
    repo.replace_day_recommendations(conn, "test_user", monday, [
        {"user_appliance_id": washer, "letter": "A", "start_hour": 9, "end_hour": 10,
         "energy_kwh": 1.0, "solar_share": 1.0, "status": "accepted"}], old_run)

    def saved():
        return repo.get_recommendations(conn, "test_user", monday, monday)

    offer = main.suggestion(conn, "test_user", monday, saved())
    assert 13 <= offer["changes"][0]["new"]["start_hour"] <= 15 and offer["gain_kwh"] == 1.0
    assert saved()[0]["start_hour"] == 9  # nothing moved yet

    repo.follow_forecast(conn, saved()[0]["id"], new_run)  # "Manter"
    assert main.suggestion(conn, "test_user", monday, saved()) is None
    assert saved()[0]["forecast_run_at"] == old_run  # the hours still come from the old run

    repo.follow_forecast(conn, saved()[0]["id"], old_run)
    repo.follow_forecast(conn, saved()[0]["id"], new_run, offer["changes"][0]["new"])  # "Mudar"
    assert saved()[0]["start_hour"] >= 13 and saved()[0]["status"] == "accepted"
    assert saved()[0]["forecast_run_at"] == new_run


def test_open_recommendation_shows_the_share_of_the_newest_forecast(monkeypatch):
    rec = {"date": DAY, "start_hour": 10, "end_hour": 12, "energy_kwh": 1.0, "solar_share": 1.0}
    monkeypatch.setattr(energy, "is_locked", lambda r, now=None: False)
    monkeypatch.setattr(energy, "solar_for_day", lambda day, user: ([0.25] * 24, "forecast"))
    monkeypatch.setattr(dummy, "baseline_kwh", lambda day: [0.0] * 24)
    assert main.with_locks("test_user", [rec])[0]["solar_share"] == 0.5
