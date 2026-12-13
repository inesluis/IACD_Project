"""Temporary in-memory state and demo data for the web API.

Numbers are generated from fixed seeds, so the same day always gives the same
values. What the user changes (account, appliances, selections, decisions)
lives in memory and is lost when the server restarts.

All energy is in kWh per hour. Hours are 0-23, UTC, like the pipelines.
"""
import math
import os
import random
import secrets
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

TYPE_LABELS = {
    "maq_lavar": "Máquina de lavar roupa",
    "maq_secar": "Máquina de secar roupa",
    "maq_loica": "Máquina de lavar loiça",
    "maq_lavar_secar": "Máquina de lavar e secar",
    "frigorifico": "Frigorífico",
    "forno": "Forno",
    "exaustor": "Exaustor",
    "ecra": "Televisor / monitor",
    "ar_condicionado": "Ar condicionado",
    "termoacumulador": "Termoacumulador",
    "deposito_agua_quente": "Depósito de água quente",
    "aquecedor": "Aquecedor",
    "lampada": "Lâmpada",
}

# Appliances that run in cycles, so they can be moved to sunny hours.
SCHEDULABLE_TYPES = {"maq_lavar", "maq_secar", "maq_loica", "maq_lavar_secar"}

# A small stand-in for the appliance_model table (same column names).
CATALOGUE = [
    {"registration_number": 100001, "appliance_type": "maq_lavar", "brand": "LG Electronics", "model_identifier": "F4WV308S4", "energy_class": "A", "energy_kwh_cycle": 0.48, "programme_minutes": 228},
    {"registration_number": 100002, "appliance_type": "maq_lavar", "brand": "LG Electronics", "model_identifier": "F4WV309S6E", "energy_class": "A", "energy_kwh_cycle": 0.50, "programme_minutes": 230},
    {"registration_number": 100003, "appliance_type": "maq_lavar", "brand": "Bosch", "model_identifier": "WGG24400ES", "energy_class": "A", "energy_kwh_cycle": 0.47, "programme_minutes": 215},
    {"registration_number": 100004, "appliance_type": "maq_lavar", "brand": "Samsung", "model_identifier": "WW90T534DAW", "energy_class": "A", "energy_kwh_cycle": 0.52, "programme_minutes": 218},
    {"registration_number": 100005, "appliance_type": "maq_lavar", "brand": "Beko", "model_identifier": "B3WFT58220W", "energy_class": "B", "energy_kwh_cycle": 0.61, "programme_minutes": 210},
    {"registration_number": 100006, "appliance_type": "maq_secar", "brand": "Bosch", "model_identifier": "WQG24509ES", "energy_class": "A++", "energy_kwh_cycle": 1.55, "programme_minutes": 199},
    {"registration_number": 100007, "appliance_type": "maq_secar", "brand": "Samsung", "model_identifier": "DV90T5240AE", "energy_class": "A+++", "energy_kwh_cycle": 1.21, "programme_minutes": 185},
    {"registration_number": 100008, "appliance_type": "maq_secar", "brand": "Candy", "model_identifier": "CSOEH9A2DE", "energy_class": "A++", "energy_kwh_cycle": 1.70, "programme_minutes": 205},
    {"registration_number": 100009, "appliance_type": "maq_loica", "brand": "Bosch", "model_identifier": "SMS4HTI45E", "energy_class": "D", "energy_kwh_cycle": 0.85, "programme_minutes": 235},
    {"registration_number": 100010, "appliance_type": "maq_loica", "brand": "Siemens", "model_identifier": "SN23HI60AE", "energy_class": "D", "energy_kwh_cycle": 0.84, "programme_minutes": 230},
    {"registration_number": 100011, "appliance_type": "maq_loica", "brand": "Beko", "model_identifier": "BDFN26430X", "energy_class": "E", "energy_kwh_cycle": 0.92, "programme_minutes": 240},
    {"registration_number": 100012, "appliance_type": "maq_loica", "brand": "Teka", "model_identifier": "DFS 26650", "energy_class": "E", "energy_kwh_cycle": 0.93, "programme_minutes": 225},
    {"registration_number": 100013, "appliance_type": "maq_lavar_secar", "brand": "LG Electronics", "model_identifier": "F4DV509S0E", "energy_class": "E", "energy_kwh_cycle": 4.20, "programme_minutes": 420},
    {"registration_number": 100014, "appliance_type": "maq_lavar_secar", "brand": "Samsung", "model_identifier": "WD90T534DBW", "energy_class": "E", "energy_kwh_cycle": 4.05, "programme_minutes": 400},
    {"registration_number": 100015, "appliance_type": "frigorifico", "brand": "Samsung", "model_identifier": "RB34T600EBN", "energy_class": "E", "energy_kwh_cycle": None, "programme_minutes": None},
    {"registration_number": 100016, "appliance_type": "frigorifico", "brand": "Bosch", "model_identifier": "KGN39VWEQ", "energy_class": "E", "energy_kwh_cycle": None, "programme_minutes": None},
    {"registration_number": 100017, "appliance_type": "forno", "brand": "Teka", "model_identifier": "HLB 8400", "energy_class": "A+", "energy_kwh_cycle": 0.81, "programme_minutes": None},
    {"registration_number": 100018, "appliance_type": "ecra", "brand": "Samsung", "model_identifier": "UE55TU7172", "energy_class": "G", "energy_kwh_cycle": None, "programme_minutes": None},
    {"registration_number": 100019, "appliance_type": "ecra", "brand": "LG Electronics", "model_identifier": "55UQ75006LF", "energy_class": "G", "energy_kwh_cycle": None, "programme_minutes": None},
    {"registration_number": 100020, "appliance_type": "termoacumulador", "brand": "Ariston", "model_identifier": "PRO1 ECO 80 V", "energy_class": "C", "energy_kwh_cycle": None, "programme_minutes": None},
]

# Typical household use for each hour of the day (the baseline profile).
BASELINE_KWH = [
    0.25, 0.22, 0.20, 0.20, 0.20, 0.22, 0.30, 0.45, 0.50, 0.40, 0.35, 0.35,
    0.40, 0.40, 0.35, 0.35, 0.40, 0.50, 0.65, 0.75, 0.70, 0.60, 0.45, 0.32,
]

# ---------------------------------------------------------------- state

USERS = {"demo": {"username": "demo", "password": "demo", "name": "Demo", "tariff_eur_kwh": None}}
TOKENS = {}            # token -> username
USER_APPLIANCES = {}   # username -> list of appliances
SELECTIONS = {}        # (username, week_start) -> list of {user_appliance_id, days}
RECOMMENDATIONS = {}   # id -> recommendation
SOLAR_VERSION = {}     # day -> how many times its forecast was updated
_next_id = {"appliance": 1, "recommendation": 1}


def _new_id(kind):
    value = _next_id[kind]
    _next_id[kind] += 1
    return value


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


# ---------------------------------------------------------------- users

def create_user(username, password, name):
    USERS[username] = {"username": username, "password": password, "name": name, "tariff_eur_kwh": None}
    USER_APPLIANCES[username] = []


def login(username, password):
    user = USERS.get(username)
    if user is None or user["password"] != password:
        return None
    token = secrets.token_hex(16)
    TOKENS[token] = username
    return token


def public_user(username):
    user = USERS[username]
    return {
        "username": user["username"],
        "name": user["name"],
        "tariff_eur_kwh": user["tariff_eur_kwh"],
        "installation": INSTALLATION,
    }


# ---------------------------------------------------------------- appliances

def find_model(registration_number):
    return next((m for m in CATALOGUE if m["registration_number"] == registration_number), None)


def search_catalogue(query, limit=10):
    """Models whose brand + model contain every word of the query, in all types."""
    words = query.lower().split()
    if not words:
        return []
    hits = []
    for model in CATALOGUE:
        text = f'{model["brand"]} {model["model_identifier"]}'.lower()
        if all(w in text for w in words):
            hits.append(with_type_info(model))
    return hits[:limit]


def with_type_info(model):
    return {
        **model,
        "type_label": TYPE_LABELS[model["appliance_type"]],
        "schedulable": model["appliance_type"] in SCHEDULABLE_TYPES,
    }


def add_appliance(username, registration_number, name=None):
    model = find_model(registration_number)
    item = {
        "id": _new_id("appliance"),
        **with_type_info(model),
        "name": (name or f'{model["brand"]} {model["model_identifier"]}').strip(),
        "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    USER_APPLIANCES.setdefault(username, []).append(item)
    return item


def appliances_of(username):
    return USER_APPLIANCES.setdefault(username, [])


def appliance_by_id(username, appliance_id):
    return next((a for a in appliances_of(username) if a["id"] == appliance_id), None)


def rename_appliance(username, appliance_id, name):
    appliance = appliance_by_id(username, appliance_id)
    if appliance is None:
        return None
    appliance["name"] = name.strip()
    return appliance


# ---------------------------------------------------------------- energy

def solar_kwh(day):
    """Hourly forecast of the panels for one day (changes when updated)."""
    rng = _rng("solar", day, SOLAR_VERSION.get(day, 0))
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


def consumption_kwh(username, day):
    """What the home used: regular use plus the appliance cycles that ran."""
    accepted = [r for r in RECOMMENDATIONS.values()
                if r["username"] == username and r["date"] == day.isoformat() and r["status"] == "accepted"]
    if os.getenv("DATABASE_URL"):
        measured = _measured(day, int(time.monotonic() // 30))
        machines = {m: list(measured[f"{m}_kwh"]) for m in MACHINES}
        for rec in accepted:  # it ran at the recommended hours, not the usual ones
            appliance = appliance_by_id(username, rec["user_appliance_id"])
            for machine in MACHINES_OF_TYPE[appliance["appliance_type"]]:
                machines[machine] = [0.0] * 24
        # Machines at their usual hours are regular use; only accepted cycles are scheduled.
        regular = [sum(values) for values in zip(measured["base_kwh"], *machines.values())]
        scheduled = [0.0] * 24
    else:  # no database: demo numbers
        rng = _rng("consumption", username, day)
        regular = [b * rng.uniform(0.8, 1.25) for b in BASELINE_KWH]
        scheduled = [0.0] * 24
    for rec in accepted:
        per_hour = rec["energy_kwh"] / (rec["end_hour"] - rec["start_hour"])
        for hour in range(rec["start_hour"], rec["end_hour"]):
            scheduled[hour] += per_hour
    return round_kwh(regular), round_kwh(scheduled)


def savings_eur(username, hours):
    """Money saved by solar over the given (day, hour) pairs, if there is a tariff."""
    tariff = USERS[username]["tariff_eur_kwh"]
    if tariff is None:
        return None
    self_used = 0.0
    cache = {}
    for day, hour in hours:
        if day not in cache:
            regular, scheduled = consumption_kwh(username, day)
            cache[day] = (solar_kwh(day), regular, scheduled)
        solar, regular, scheduled = cache[day]
        self_used += min(solar[hour], regular[hour] + scheduled[hour])
    return round(self_used * tariff, 2)


def last_hours(n):
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return [now - timedelta(hours=n - 1 - i) for i in range(n)]


# ---------------------------------------------------------------- recommendations

def recommendations_for(username, day):
    return sorted(
        (r for r in RECOMMENDATIONS.values() if r["username"] == username and r["date"] == day.isoformat()),
        key=lambda r: (r["start_hour"], r["letter"]),
    )


def replace_day_recommendations(username, day, recommendations):
    for rec in recommendations_for(username, day):
        del RECOMMENDATIONS[rec["id"]]
    for recommendation in recommendations:
        rec_id = _new_id("recommendation")
        RECOMMENDATIONS[rec_id] = {
            "id": rec_id,
            "username": username,
            **recommendation,
        }


def public_recommendation(rec):
    return {k: v for k, v in rec.items() if k != "username"}


# ---------------------------------------------------------------- demo account

def _seed():
    USER_APPLIANCES["demo"] = []
    add_appliance("demo", 100001)
    add_appliance("demo", 100009)
    add_appliance("demo", 100015)


_seed()
