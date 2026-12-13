"""Simulated household consumption, standing in for the smart meter (FR-08).

    python -m api.consumption.simulator            # fill the history, then keep writing
    python -m api.consumption.simulator --once     # fill up to now and stop

Each calendar day copies one real day of the household (data/baseline) with the
same month and weekday, with a little noise on the base load. Nothing is written
for the future, and the same day always gives the same values, so running it
again after a stop fills the gap without changing the past.
"""
import argparse
import os
import random
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

from api.weather.db import connect, ensure_schema

DATA_DIR = Path(__file__).parents[2] / "data" / "baseline"
PROFILE = "Perfil_2_Escritorio"   # away from home 9h-18h on weekdays
MACHINES = ("lavar", "loica", "secar")
COLUMNS = ("base_kwh",) + tuple(f"{m}_kwh" for m in MACHINES)
NOISE = 0.05                      # on the base load, +-5%
HOUR = timedelta(hours=1)


def load_history(profile=PROFILE, data_dir=DATA_DIR):
    """The household's real days as {date: [24 x {column: kWh}]}."""
    base = pd.read_csv(data_dir / "carga_base.csv", parse_dates=["Datetime"],
                       index_col="Datetime")[profile]
    events = pd.read_csv(data_dir / "eventos.csv", parse_dates=["inicio"])
    events = events[events["perfil"] == profile]
    curves = pd.read_csv(data_dir / "ciclos_curvas.csv")

    # Lay each cycle's minute curve at its start time, then add up by hour.
    minutes = curves.merge(events[["ciclo_id", "maquina", "inicio"]], on="ciclo_id")
    hour = (minutes["inicio"] + pd.to_timedelta(minutes["minuto"], unit="min")).dt.floor("h")
    machines = (minutes["kw"] / 60).groupby([hour, minutes["maquina"]]).sum().unstack(fill_value=0.0)
    machines = machines.reindex(index=base.index, columns=[f"maq_{m}" for m in MACHINES],
                                fill_value=0.0).fillna(0.0)
    machines.columns = list(COLUMNS[1:])

    table = pd.concat([base.rename("base_kwh"), machines], axis=1).sort_index()
    return {day: rows.to_dict("records")
            for day, rows in table.groupby(table.index.date) if len(rows) == 24}


def source_day(history, user_id, day: date) -> date:
    """The real day that ``day`` copies: same month and weekday."""
    candidates = sorted(d for d in history
                        if (d.month, d.weekday()) == (day.month, day.weekday()))
    return random.Random(f"{user_id}|{day}").choice(candidates)


def day_values(history, user_id, day: date) -> list[dict]:
    """The 24 hours of consumption of one day (hour 0 = 00:00 to 01:00 UTC)."""
    rng = random.Random(f"{user_id}|{day}|noise")
    return [{**values, "base_kwh": values["base_kwh"] * rng.uniform(1 - NOISE, 1 + NOISE)}
            for values in history[source_day(history, user_id, day)]]


def rows_between(history, user_id, since: datetime, now: datetime) -> list[tuple]:
    """(time, *COLUMNS) for every hour from ``since`` up to ``now``.

    ``time`` is the end of the hour, like the solar tables.
    """
    start = since.replace(minute=0, second=0, microsecond=0)
    rows, days = [], {}
    while start < now:
        day = start.date()
        if day not in days:
            days[day] = day_values(history, user_id, day)
        # shortcut: the running hour is filled in proportion to the time elapsed,
        # not minute by minute along the cycle curve; enough for hourly charts.
        elapsed = min((now - start) / HOUR, 1.0)
        rows.append((start + HOUR, *(days[day][start.hour][c] * elapsed for c in COLUMNS)))
        start += HOUR
    return rows


def write_rows(conn, user_id, rows, now):
    names = ", ".join(COLUMNS)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS + ("updated_at",))
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO consumption_actual (user_id, time, {names}, source, updated_at) "
            f"VALUES (%s, %s, %s, %s, %s, %s, 'simulated', %s) "
            f"ON CONFLICT (user_id, time) DO UPDATE SET {updates}",
            [(user_id, *row, now) for row in rows],
        )


def read_day(conn, user_id, day: date) -> dict[str, list[float]]:
    """One list of 24 values per column; hours not simulated are 0."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    result = {column: [0.0] * 24 for column in COLUMNS}
    rows = conn.execute(
        f"SELECT time, {', '.join(COLUMNS)} FROM consumption_actual "
        "WHERE user_id = %s AND time > %s AND time <= %s",
        (user_id, start, start + timedelta(days=1)),
    ).fetchall()
    for row in rows:
        hour = (row[0] - start) // HOUR - 1
        for column, value in zip(COLUMNS, row[1:]):
            result[column][hour] = value
    return result


def read_baseline(conn, user_id, day: date, today: date, days=30) -> list[float] | None:
    """Usual base load of each hour (R-06): the mean of the last ``days`` full days.

    Weekdays and weekends are apart. None when some hour has no history.
    """
    end = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    hour_start = "(time - interval '1 hour') AT TIME ZONE 'UTC'"
    rows = conn.execute(
        f"SELECT extract(hour FROM {hour_start})::int, avg(base_kwh) FROM consumption_actual "
        "WHERE user_id = %s AND time > %s AND time <= %s "
        f"AND (extract(isodow FROM {hour_start}) >= 6) = %s GROUP BY 1",
        (user_id, end - timedelta(days=days), end, day.weekday() >= 5),
    ).fetchall()
    means = dict(rows)
    return [means[h] for h in range(24)] if len(means) == 24 else None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=30, help="days of history to fill")
    parser.add_argument("--interval", type=int, default=60, help="seconds between writes")
    parser.add_argument("--once", action="store_true", help="fill up to now and stop")
    args = parser.parse_args()

    load_dotenv()
    user_id = os.getenv("USER_ID", "demo_coimbra")
    history = load_history()
    since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    since -= timedelta(days=args.days)
    schema_ready = False
    while True:
        now = datetime.now(timezone.utc)
        try:
            with connect() as conn:
                if not schema_ready:
                    ensure_schema(conn)
                    schema_ready = True
                rows = rows_between(history, user_id, since, now)
                write_rows(conn, user_id, rows, now)
            print(f"{now:%Y-%m-%d %H:%M:%S}Z wrote {len(rows)} hour(s) for {user_id}", flush=True)
            # Next time: only the running hour, plus whatever was missed.
            since = now.replace(minute=0, second=0, microsecond=0)
        except psycopg.Error as error:
            print(f"FAILED - {str(error).strip().splitlines()[0]}", flush=True)
            if args.once:
                raise SystemExit(1)
        if args.once:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
