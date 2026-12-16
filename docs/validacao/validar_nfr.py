"""Quantitative validation of NFR-01, NFR-02 and NFR-06. Writes nothing to the database.

    python -m docs.validacao.validar_nfr     (with the API running on port 8000)

Acceptance criteria: the Requirements sheet of the project workbook.
"""
import os
from datetime import date, datetime, timezone

import pandas as pd
import psycopg
import requests
from dotenv import load_dotenv

from api.weather.solar_forecast import validate
from backend.app import dummy, main, optimizer
from backend.app.db import connect_dict

API = "http://127.0.0.1:8000"
DAY = date(2026, 12, 18)


def refused(action) -> tuple[bool, str]:
    """True and the message when ``action`` raises instead of giving a result."""
    try:
        action()
    except Exception as error:
        return True, f"{type(error).__name__}: {str(error).splitlines()[0][:110]}"
    return False, "produced a result"


class Rows:
    """Stands in for the database connection, answering with a given forecast."""

    def __init__(self, hours):
        self.hours = hours

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        run = datetime(2026, 12, 16, tzinfo=timezone.utc)
        rows = [(datetime(2026, 12, 18, h, tzinfo=timezone.utc), 0.5) for h in range(self.hours)]
        return type("R", (), {"fetchone": lambda s: (run, "live"), "fetchall": lambda s: rows})()


def nfr02():
    """Missing or invalid inputs must give an explicit error, never a schedule."""
    results = []
    machine = {"id": 1, "name": "M", "type_label": "M", "appliance_type": "maq_lavar", "schedulable": True,
               "programme_minutes": 300, "energy_kwh_cycle": 1.0}
    selection = [{"user_appliance_id": 1, "days": [DAY.isoformat()]}]
    sun = [0.0] * 9 + [1.0] * 8 + [0.0] * 7
    real_connect, real_url, real_base = psycopg.connect, os.environ["DATABASE_URL"], dummy.baseline_kwh

    results.append(("no forecast saved for the day",
                    *refused(lambda: optimizer.solar_forecast_for_day(date(2027, 3, 1), "demo_coimbra"))))
    psycopg.connect = lambda *a, **k: Rows(23)
    results.append(("forecast with 23 of 24 hours",
                    *refused(lambda: optimizer.solar_forecast_for_day(DAY, "demo_coimbra"))))
    psycopg.connect = real_connect
    os.environ["DATABASE_URL"] = "postgresql://x:x@127.0.0.1:1/none?connect_timeout=3"
    results.append(("database unreachable",
                    *refused(lambda: optimizer.solar_forecast_for_day(DAY, "demo_coimbra"))))
    os.environ["DATABASE_URL"] = real_url
    dummy.baseline_kwh = lambda day: None
    results.append(("no consumption history",
                    *refused(lambda: optimizer.optimize_day({1: machine}, DAY, selection, sun))))
    dummy.baseline_kwh = lambda day: [0.0] * 24
    results.append(("machine does not fit in the hours left",
                    *refused(lambda: optimizer.optimize_day({1: machine}, DAY, selection, sun, first_hour=22))))
    dummy.baseline_kwh = real_base

    first, last = pd.Timestamp("2026-12-18", tz="UTC"), pd.Timestamp("2026-12-18 23:00", tz="UTC")
    good = pd.DataFrame({"energy_kwh": 1.0}, index=pd.date_range(first, last, freq="h"))
    for name, frame in (
        ("weather data with an hour missing", good.iloc[:-1]),
        ("weather data with an empty value", good.where(good.index.to_series().ne(first), axis=0)),
        ("negative energy", good.assign(energy_kwh=-1.0)),
        ("energy above what the panels can give", good.assign(energy_kwh=99.0)),
    ):
        results.append((name, *refused(lambda frame=frame: validate(frame, 3.5, first, last))))
    return results


def nfr06():
    """Every household route must refuse a request without a valid session."""
    # Public on purpose: logging in, and the liveness check used by Docker (no household data).
    public = {"/api/auth/login", "/api/auth/signup", "/api/auth/logout", "/api/health"}
    results = []
    for route in main.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or path in public:
            continue
        url = API + (path.replace("{week_start}", "2026-12-14").replace("{day}", "2026-12-18")
                     .replace("{appliance_id}", "20").replace("{rec_id}", "1"))
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            for label, headers in (("no token", {}), ("false token", {"Authorization": "Bearer false"})):
                status = requests.request(method, url, headers=headers, json={}, timeout=20).status_code
                results.append((f"{method} {path} ({label})", status == 401, f"HTTP {status}"))
    return results


def nfr01():
    """Each stored recommendation must lead back to its forecast and model version."""
    with connect_dict() as conn:
        conn.read_only = True
        row = conn.execute(
            "SELECT count(*) AS total, count(*) FILTER (WHERE EXISTS ("
            "  SELECT 1 FROM solar_forecast f WHERE f.user_id = u.user_id AND f.forecast_run_at = r.forecast_run_at"
            "  AND f.time > r.day::timestamp AT TIME ZONE 'UTC'"
            "  AND f.time <= (r.day + 1)::timestamp AT TIME ZONE 'UTC' AND f.model_version IS NOT NULL)) AS traced "
            "FROM recommendation r JOIN user_appliance u ON u.id = r.user_appliance_id").fetchone()
    return row["traced"], row["total"]


def report(title, results):
    print(f"\n{title}: {sum(ok for _, ok, _ in results)} of {len(results)} as required")
    for name, ok, detail in results:
        print(f"  {'OK  ' if ok else 'FAIL'} {name} -> {detail}")


if __name__ == "__main__":
    load_dotenv()
    print(f"Measured {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC, API at {API}")
    report("NFR-02 no recommendation from missing or invalid data", nfr02())
    report("NFR-06 only the authenticated owner", nfr06())
    traced, total = nfr01()
    print(f"\nNFR-01 traceability: {traced} of {total} recommendations lead to their forecast and model version")
    print("  (the time range of the consumption history used is not stored: criterion only partly met)")
