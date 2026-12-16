"""Demo data for the web API, and the hourly consumption of the demo home.

Numbers are generated from fixed seeds, so the same day always gives the same
values. Nothing the user changes is kept here any more: accounts, appliances,
selections and recommendations are in the database (repo.py). What is left is
the demo base load used without a database and the simulated meter of the
demo home. The sun is in energy.py.

All energy is in kWh per hour. Hours are 0-23, UTC, like the pipelines.
"""
import os
import random
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import psycopg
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

_reader = None


def read(query):
    """Run ``query(conn)`` on one connection kept open for the meter and the sun.

    Opening one to the shared database takes ~0.3 s, and a page reads many days.
    """
    global _reader
    for attempt in (1, 2):
        if _reader is None or _reader.closed:
            _reader = connect()
        try:
            return query(_reader)
        except psycopg.OperationalError:  # dropped while idle: open another once
            _reader.close()
            if attempt == 2:
                raise


# Simulated machine columns replaced by an accepted cycle of each appliance type.
MACHINES_OF_TYPE = {"maq_lavar": ("lavar",), "maq_loica": ("loica",), "maq_secar": ("secar",),
                    "maq_lavar_secar": ("lavar", "secar")}

# Most common start hour of each machine in the household data (tests check it).
USUAL_HOUR = {"lavar": 18, "loica": 20, "secar": 7}


@lru_cache(maxsize=128)
def _measured(day, tick):
    """The simulated meter of one day; ``tick`` expires the cache."""
    return read(lambda conn: read_day(conn, INSTALLATION["user_id"], day))


def baseline_kwh(day):
    """The home's usual base load for each hour, or None without history."""
    if not os.getenv("DATABASE_URL"):
        return BASELINE_KWH  # no database: demo numbers
    means = read(lambda conn: read_baseline(conn, INSTALLATION["user_id"], day, today()))
    return means and round_kwh(means)


def usual_cycle(rec):
    """Start and end hour of ``rec``'s cycle when it is not moved: the household's usual hour."""
    duration = rec["end_hour"] - rec["start_hour"]
    start = min(USUAL_HOUR[MACHINES_OF_TYPE[rec["appliance_type"]][0]], 24 - duration)
    return start, start + duration


def consumption_kwh(user_id, day, recs, planned=False):
    """(regular, scheduled) hourly use of the home on ``day``.

    ``recs``: the recommendations of ``day``. An accepted cycle runs at the
    recommended hours (scheduled); a skipped one does not run; any other stays at
    the usual hour (regular).
    ``planned``: a day still to come, so the usual base load stands in for the meter.
    """
    scheduled = [0.0] * 24
    if not os.getenv("DATABASE_URL"):  # no database: demo numbers
        rng = _rng("consumption", user_id, day)
        regular = [b * rng.uniform(0.8, 1.25) for b in BASELINE_KWH]
    elif planned:
        regular = list(baseline_kwh(day) or [0.0] * 24)
    else:
        measured = _measured(day, int(time.monotonic() // 30))
        machines = {m: list(measured[f"{m}_kwh"]) for m in MACHINES}
        for rec in recs:  # the cycle below replaces the meter's one
            for machine in MACHINES_OF_TYPE[rec["appliance_type"]]:
                machines[machine] = [0.0] * 24
        regular = [sum(values) for values in zip(measured["base_kwh"], *machines.values())]
    for rec in recs:
        if rec.get("status") == "skipped":  # did not run at all
            continue
        accepted = rec.get("status", "accepted") == "accepted"
        start, end = (rec["start_hour"], rec["end_hour"]) if accepted else usual_cycle(rec)
        target = scheduled if accepted else regular
        for hour in range(start, end):
            target[hour] += rec["energy_kwh"] / (end - start)
    return round_kwh(regular), round_kwh(scheduled)


def last_hours(n):
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [now - timedelta(hours=n - 1 - i) for i in range(n)]
