"""Fills the demo account with recommendations already decided, without clicking.

For every day with a saved solar forecast, from START to the end of this week,
recommends the machines the home would run that day. The client accepts every
one that uses some sun; one with 0% sun is rejected, so the machine stays at its
usual hour. A change made in the app lasts until a restart.
"""
import os
from datetime import date, timedelta

from api.consumption.simulator import day_values, load_history

from . import dummy
from .optimizer import ForecastUnavailable, ScheduleUnavailable, optimize_day, solar_forecast_for_day

# TODO: these decisions are provisional, they use the demo appliances of dummy.py.
# When the appliances of each user come from the appliance catalogue, run this
# again from START with them (and do not overwrite decisions saved by then).
START = date(2026, 11, 13)  # first day of simulated consumption


def seed(username="demo"):
    """Returns how many days got recommendations."""
    if not os.getenv("DATABASE_URL"):
        return 0
    home = load_history()
    user_id = dummy.INSTALLATION["user_id"]
    appliances = [a for a in dummy.appliances_of(username) if a["schedulable"]]
    monday = dummy.week_start_of(dummy.today())
    seeded = 0
    week_start = dummy.week_start_of(START)
    while week_start <= monday:
        days = [day for day in dummy.week_days(week_start) if day >= START]
        chosen = {a["id"]: [] for a in appliances}  # the week's selection
        for day in days:
            usual = day_values(home, user_id, day)
            for a in appliances:
                machines = dummy.MACHINES_OF_TYPE[a["appliance_type"]]
                if any(hour[f"{m}_kwh"] > 0 for hour in usual for m in machines):
                    chosen[a["id"]].append(day.isoformat())
        selection = [{"user_appliance_id": i, "days": run} for i, run in chosen.items() if run]
        dummy.SELECTIONS[(username, week_start)] = selection
        for day in days:
            try:
                solar, _source = solar_forecast_for_day(day, user_id)
                recommendations = optimize_day(username, day, selection, solar)
            except (ForecastUnavailable, ScheduleUnavailable):
                continue
            for rec in recommendations:
                rec["status"] = "accepted" if rec["solar_share"] > 0 else "rejected"
            dummy.replace_day_recommendations(username, day, recommendations)
            seeded += bool(recommendations)
        week_start += timedelta(weeks=1)
    return seeded
