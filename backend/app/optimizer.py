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


def solar_forecast_for_day(day: date, user_id: str) -> tuple[list[float], str]:
    """Read the newest saved forecast that covers all 24 UTC hours of a day."""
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
    return [float(row[1]) for row in rows], f"{source} forecast run {forecast_run_at.isoformat()}"


def optimize_day(
    username: str,
    day: date,
    selection: list[dict],
    solar: list[float],
    fixed_recommendations: list[dict] | None = None,
    earliest_hour: int = 0,
) -> list[dict]:
    """Return app-shaped recommendations for selected appliances on a day."""
    day_key = day.isoformat()
    fixed_recommendations = fixed_recommendations or []
    fixed_ids = {rec["user_appliance_id"] for rec in fixed_recommendations}
    selected = [(index, item) for index, item in enumerate(selection)
                if day_key in item["days"] and item["user_appliance_id"] not in fixed_ids]
    appliances = []
    machines = []
    for selection_index, item in selected:
        appliance = dummy.appliance_by_id(username, item["user_appliance_id"])
        if appliance is None or not appliance["schedulable"]:
            continue
        duration = max(1, (appliance["programme_minutes"] or 60) + 59) // 60
        energy = float(appliance["energy_kwh_cycle"] or 1.0)
        appliances.append((selection_index, appliance, duration, energy))
        machines.append(Machine(energy / duration, duration))

    if not machines:
        return []

    # Reserve the home's usual non-shiftable load before optimizing appliance use.
    fixed_load = [0.0] * 24
    blocked_hours = set(range(max(0, min(earliest_hour, 24))))
    for rec in fixed_recommendations:
        start = rec["start_hour"]
        end = rec["end_hour"]
        duration = end - start
        if duration <= 0:
            continue
        power = float(rec["energy_kwh"]) / duration
        for hour in range(start, end):
            fixed_load[hour] += power
            blocked_hours.add(hour)

    solar_surplus = [max(production - baseline - fixed_load[hour], 0.0)
                     for hour, (production, baseline) in enumerate(zip(solar, dummy.BASELINE_KWH))]
    problem = Problem(solar_surplus, machines, blocked_hours=blocked_hours)
    solution = problem.heuristic_solution()
    if not solution.is_feasible():
        raise ScheduleUnavailable(f"The selected machines cannot all fit on {day.isoformat()}.")

    recommendations = []
    for index, (selection_index, appliance, duration, energy) in enumerate(appliances):
        start_hour = solution.positions[index][0]
        power = machines[index].power
        covered = sum(
            min(power, solar_surplus[hour])
            for hour in range(start_hour, start_hour + duration)
        )
        recommendations.append({
            "date": day_key,
            "user_appliance_id": appliance["id"],
            "letter": chr(ord("A") + selection_index),
            "appliance": appliance["name"],
            "type_label": appliance["type_label"],
            "start_hour": start_hour,
            "end_hour": start_hour + duration,
            "energy_kwh": round(energy, 3),
            "solar_share": round(min(covered / energy, 1.0), 2),
            "status": "pending",
        })
    return recommendations
