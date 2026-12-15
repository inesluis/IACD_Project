"""Bridge saved solar forecasts and user appliances to the schedule optimizer."""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone
import psycopg
from dotenv import load_dotenv
from modelo.schedule_opt import Machine, Problem
from . import dummy


class ForecastUnavailable(Exception):
    pass


class ScheduleUnavailable(Exception):
    pass


def solar_forecast_for_day(day: date, user_id: str) -> tuple[list[float], datetime]:
    """Read the newest saved forecast that covers all 24 UTC hours of a day.

    Returns the 24 hourly values (kWh) and the forecast_run_at of the run they
    come from, which is saved with the recommendations made from them.
    """
    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ForecastUnavailable("DATABASE_URL is not set; configure .env and run the weather forecast pipeline.")

    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    try:
        with psycopg.connect(database_url) as conn:
            run = conn.execute(
                "SELECT forecast_run_at, source FROM solar_forecast "
                "WHERE user_id = %s AND time >= %s AND time < %s "
                "ORDER BY (source = 'live') DESC, forecast_run_at DESC LIMIT 1",
                (user_id, start, end),
            ).fetchone()
            if run is None:
                raise ForecastUnavailable(f"No saved solar forecast covers {day.isoformat()} for {user_id}.")
            forecast_run_at, source = run
            rows = conn.execute(
                "SELECT time, energy_kwh FROM solar_forecast "
                "WHERE user_id = %s AND forecast_run_at = %s AND source = %s "
                "AND time >= %s AND time < %s ORDER BY time",
                (user_id, forecast_run_at, source, start, end),
            ).fetchall()
    except psycopg.Error as error:
        raise ForecastUnavailable(f"Could not read the solar forecast database: {error}") from error

    if len(rows) != 24 or [row[0].astimezone(timezone.utc).hour for row in rows] != list(range(24)):
        raise ForecastUnavailable(f"The saved solar forecast for {day.isoformat()} does not contain 24 consecutive UTC hours.")
    # A row's time is the END of its hour (database/schema.sql): the row of 12:00
    # is hour 11. Hour 23 would be the next day's 00:00 row, always dark here.
    return [float(row[1]) for row in rows[1:]] + [0.0], forecast_run_at


def optimize_day(user_appliances: dict[int, dict], day: date, selection: list[dict],
                 solar: list[float]) -> list[dict]:
    """Return app-shaped recommendations for selected appliances on a day.

    ``user_appliances``: the user's appliances by id, as repo.list_appliances gives them.
    """
    day_key = day.isoformat()
    selected = [
        item for item in selection
        if day_key in item["days"]
    ]
    appliances = []
    machines = []
    for item in selected:
        appliance = user_appliances.get(item["user_appliance_id"])
        if appliance is None or not appliance["schedulable"]:
            continue
        duration = max(1, (appliance["programme_minutes"] or 60) + 59) // 60
        energy = float(appliance["energy_kwh_cycle"] or 1.0)
        appliances.append((appliance, duration, energy))
        machines.append(Machine(energy / duration, duration))

    if not machines:
        return []

    # Reserve the home's usual non-shiftable load before optimizing appliance use.
    usual_load = dummy.baseline_kwh(day)
    if usual_load is None:
        raise ForecastUnavailable("No consumption history yet; start the simulator.")
    solar_surplus = [max(production - baseline, 0.0)
                     for production, baseline in zip(solar, usual_load)]
    # Hours with equal surplus (often none) would all tie and the first, midnight,
    # would win: a negligible weight on the raw sun breaks the tie towards daylight.
    problem = Problem([spare + 1e-6 * sun for spare, sun in zip(solar_surplus, solar)], machines)
    solution = problem.heuristic_solution()
    if not solution.is_feasible():
        raise ScheduleUnavailable(f"The selected machines cannot all fit on {day.isoformat()}.")

    recommendations = []
    for index, (appliance, duration, energy) in enumerate(appliances):
        start_hour = solution.positions[index][0]
        power = machines[index].power
        covered = sum(
            min(power, solar_surplus[hour])
            for hour in range(start_hour, start_hour + duration)
        )
        recommendations.append({
            "date": day_key,
            "user_appliance_id": appliance["id"],
            "letter": chr(ord("A") + index),
            "appliance": appliance["name"],
            "type_label": appliance["type_label"],
            # Which simulated meter column this cycle replaces (dummy.consumption_kwh).
            "appliance_type": appliance["appliance_type"],
            "start_hour": start_hour,
            "end_hour": start_hour + duration,
            "energy_kwh": round(energy, 3),
            "solar_share": round(min(covered / energy, 1.0), 2),
            "status": "pending",
        })
    return recommendations
