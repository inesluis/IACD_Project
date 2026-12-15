"""Demo data for the web API, and the hourly consumption of the demo home.

Numbers are generated from fixed seeds, so the same day always gives the same
values. Nothing the user changes is kept here any more: accounts, appliances,
selections and recommendations are in the database (repo.py). What is left is
the demo solar curve for past days, the demo base load used without a
database, and the simulated meter of the demo home.

All energy is in kWh per hour. Hours are 0-23, UTC, like the pipelines.
"""
import math
import os
import random
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from dotenv import load_dotenv

from api.consumption.simulator import MACHINES, read_baseline, read_day
from api.weather.db import connect

load_dotenv()

# The solar installation, kept constant for now (copied from
# api/weather/configs/installations.yaml).
INSTALLATION = {
    "user_id": "demo_coimbra",
    "latitude": 40.2069,
    "longitude": -8.42,
    "tilt": 30,
    "azimuth": 0,
    "kwp": 3.5,
}

# Typical household use for each hour of the day (the baseline profile).
BASELINE_KWH = [
    0.25, 0.22, 0.20, 0.20, 0.20, 0.22, 0.30, 0.45, 0.50, 0.40, 0.35, 0.35,
    0.40, 0.40, 0.35, 0.35, 0.40, 0.50, 0.65, 0.75, 0.70, 0.60, 0.45, 0.32,
]

# ---------------------------------------------------------------- dates

def _rng(*key):
    return random.Random("|".join(str(k) for k in key))


def today():
    return datetime.now(timezone.utc).date()


def week_start_of(day):
    return day - timedelta(days=day.weekday())


def week_days(week_start):
    return [week_start + timedelta(days=i) for i in range(7)]


def round_kwh(values):
    return [round(v, 3) for v in values]


# ---------------------------------------------------------------- energy

def solar_kwh(day):
    """Hourly forecast of the panels for one day (changes when updated)."""
    rng = _rng("solar", day, 0)
    season = math.cos(2 * math.pi * (day.timetuple().tm_yday - 172) / 365)  # 1 in June, -1 in December
    half_day = 6.0 + 1.5 * season      # hours from solar noon to sunset
    peak = INSTALLATION["kwp"] * (0.65 + 0.15 * season)
    clearness = rng.uniform(0.35, 1.0)
    values = []
    for hour in range(24):
        x = (hour + 0.5 - 12.6) / half_day
        shape = math.cos(x * math.pi / 2) ** 1.5 if abs(x) < 1 else 0.0
        values.append(peak * shape * clearness * rng.uniform(0.85, 1.0))
    return round_kwh(values)


# Simulated machine columns replaced by an accepted cycle of each appliance type.
MACHINES_OF_TYPE = {"maq_lavar": ("lavar",), "maq_loica": ("loica",), "maq_secar": ("secar",),
                    "maq_lavar_secar": ("lavar", "secar")}


@lru_cache(maxsize=128)
def _measured(day, tick):
    """The simulated meter of one day; ``tick`` expires the cache."""
    with connect() as conn:
        return read_day(conn, INSTALLATION["user_id"], day)


def baseline_kwh(day):
    """The home's usual base load for each hour, or None without history."""
    if not os.getenv("DATABASE_URL"):
        return BASELINE_KWH  # no database: demo numbers
    with connect() as conn:
        means = read_baseline(conn, INSTALLATION["user_id"], day, today())
    return means and round_kwh(means)


def consumption_kwh(user_id, day, accepted):
    """What the home used: regular use plus the appliance cycles that ran.

    ``accepted``: the user's accepted recommendations of ``day``
    (repo.get_recommendations with status 'accepted').
    """
    if os.getenv("DATABASE_URL"):
        measured = _measured(day, int(time.monotonic() // 30))
        machines = {m: list(measured[f"{m}_kwh"]) for m in MACHINES}
        for rec in accepted:  # it ran at the recommended hours, not the usual ones
            for machine in MACHINES_OF_TYPE[rec["appliance_type"]]:
                machines[machine] = [0.0] * 24
        # Machines at their usual hours are regular use; only accepted cycles are scheduled.
        regular = [sum(values) for values in zip(measured["base_kwh"], *machines.values())]
        scheduled = [0.0] * 24
    else:  # no database: demo numbers
        rng = _rng("consumption", user_id, day)
        regular = [b * rng.uniform(0.8, 1.25) for b in BASELINE_KWH]
        scheduled = [0.0] * 24
    for rec in accepted:
        per_hour = rec["energy_kwh"] / (rec["end_hour"] - rec["start_hour"])
        for hour in range(rec["start_hour"], rec["end_hour"]):
            scheduled[hour] += per_hour
    return round_kwh(regular), round_kwh(scheduled)


def savings_eur(user_id, hours, tariff, accepted_by_day):
    """Money saved by solar over the given (day, hour) pairs, if there is a tariff (EUR/kWh).

    ``accepted_by_day``: {day: accepted recommendations} covering those days.
    """
    if tariff is None:
        return None
    self_used = 0.0
    cache = {}
    for day, hour in hours:
        if day not in cache:
            regular, scheduled = consumption_kwh(user_id, day, accepted_by_day.get(day, []))
            cache[day] = (solar_kwh(day), regular, scheduled)
        solar, regular, scheduled = cache[day]
        self_used += min(solar[hour], regular[hour] + scheduled[hour])
    return round(self_used * tariff, 2)


def last_hours(n):
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [now - timedelta(hours=n - 1 - i) for i in range(n)]
