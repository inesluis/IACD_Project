"""Fills the demo account with past recommendations already decided, without clicking.

For every past day with a saved solar forecast, from START to yesterday,
selects the machines the home ran that day (one of each type) and asks the
optimizer when they should have run. The client accepted every one that used some sun; one with 0%
sun was rejected, so the machine stayed at its usual hour.

Everything is saved in the database (appliance_selection, recommendation). A
day that already has a selection or a recommendation is left alone, so running
this again at every start-up never overwrites what was saved, by the app or by
an earlier run. Days still to come are left for the client to plan in the app.
"""
from datetime import date, timedelta

from api.appliances.match import normalize_brand, normalize_model
from api.consumption.simulator import day_values, load_history

from . import dummy, repo
from .optimizer import ForecastUnavailable, ScheduleUnavailable, optimize_day, solar_forecast_for_day

DEMO_USER = dummy.INSTALLATION["user_id"]  # demo_coimbra: log in with demo / demo
START = date(2026, 12, 1)  # before it: the home without SolarCast

# The demo account's appliances, given when it has none: (type, brand, model).
# The same models as the demo catalogue the app used before the database.
DEMO_APPLIANCES = [
    ("maq_lavar", "LG Electronics", "F4WV308S4"),
    ("maq_loica", "Bosch", "SMS4HTI45E"),
    ("frigorifico", "Samsung", "RB34T600EBN"),
]


def demo_model(conn, appliance_type, brand, model):
    """The catalogue model for a DEMO_APPLIANCES entry, or the closest stand-in.

    That exact model; else the newest of that brand and type; else any of that
    type. None when the catalogue has nothing of that type (not downloaded).
    """
    for condition, params in ((" AND model_key = %s", (normalize_model(model),)),
                              (" AND brand_key = %s", (normalize_brand(brand),)),
                              ("", ())):
        row = conn.execute(
            "SELECT registration_number FROM appliance_model WHERE appliance_type = %s"
            + condition
            + " ORDER BY on_market_start DESC NULLS LAST, registration_number LIMIT 1",
            (appliance_type, *params),
        ).fetchone()
        if row:
            return row["registration_number"]
    return None


def ensure_demo_appliances(conn, user_id):
    """Give the demo account its appliances if it has none. Returns how many were added."""
    if repo.list_appliances(conn, user_id):
        return 0
    added = 0
    for appliance_type, brand, model in DEMO_APPLIANCES:
        registration_number = demo_model(conn, appliance_type, brand, model)
        if registration_number is not None:
            repo.add_appliance(conn, user_id, registration_number)
            added += 1
    return added


def seed(conn, user_id=DEMO_USER):
    """Plan and decide the past days of ``user_id`` that have nothing saved yet.

    ``conn``: a connection whose rows are dicts (db.connect_dict). Returns how
    many days got recommendations.
    """
    yesterday = dummy.today() - timedelta(days=1)
    if yesterday < START:
        return 0
    taken = {rec["date"] for rec in repo.get_recommendations(conn, user_id, START, yesterday)}
    taken |= {date.fromisoformat(day) for item in repo.get_selection(conn, user_id, START, yesterday)
              for day in item["days"]}
    days = [START + timedelta(days=n) for n in range((yesterday - START).days + 1)]
    days = [day for day in days if day not in taken]
    user_appliances = {a["id"]: a for a in repo.list_appliances(conn, user_id)}
    # One machine of each type: the home's meter has one column per type.
    by_type = {}
    for a in user_appliances.values():
        if a["schedulable"]:
            by_type.setdefault(a["appliance_type"], a)
    appliances = list(by_type.values())
    if not days or not appliances:
        return 0

    home = load_history()
    seeded = 0
    for day in days:
        # The machines the home ran that day, at their usual hours.
        usual = day_values(home, user_id, day)
        ran = [a for a in appliances
               if any(hour[f"{m}_kwh"] > 0 for hour in usual
                      for m in dummy.MACHINES_OF_TYPE[a["appliance_type"]])]
        if not ran:
            continue
        selection = [{"user_appliance_id": a["id"], "days": [day.isoformat()]} for a in ran]
        try:
            solar, forecast_run_at = solar_forecast_for_day(day, user_id)
            recommendations = optimize_day(user_appliances, day, selection, solar)
        except (ForecastUnavailable, ScheduleUnavailable):
            continue
        for rec in recommendations:
            rec["status"] = "accepted" if rec["solar_share"] > 0 else "rejected"
        if any(r["appliance_type"] == "maq_lavar" and r["status"] == "rejected" for r in recommendations):
            for rec in recommendations:
                if rec["appliance_type"] == "maq_secar":
                    rec["status"] = "rejected"
        with conn.transaction():
            repo.set_selection(conn, user_id, day, day,
                               [{"user_appliance_id": a["id"], "days": [day]} for a in ran])
            repo.replace_day_recommendations(conn, user_id, day, recommendations, forecast_run_at)
        seeded += bool(recommendations)
    return seeded
