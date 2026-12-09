"""Optimize the configured machines against the newest saved solar forecast."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

from Modelo.schedule_opt import Machine, Problem


def load_forecast(forecast_dir: Path, user_id: str) -> tuple[list[float], str]:
    paths = sorted(forecast_dir.glob("**/*.parquet"))
    if not paths:
        raise FileNotFoundError(f"No forecast Parquet files found under {forecast_dir}")

    frames = [pd.read_parquet(path) for path in paths]
    frame = pd.concat(frames, ignore_index=True)
    required = {"user_id", "forecast_run_at", "time", "energy_kwh"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Forecast data is missing columns: {', '.join(sorted(missing))}")

    frame = frame.loc[frame["user_id"] == user_id].copy()
    if frame.empty:
        raise ValueError(f"No forecast rows found for user_id={user_id!r}")

    frame["forecast_run_at"] = pd.to_datetime(frame["forecast_run_at"], utc=True)
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    latest_run = frame["forecast_run_at"].max()
    frame = frame.loc[frame["forecast_run_at"] == latest_run].sort_values("time")
    if frame["time"].duplicated().any():
        raise ValueError(f"Forecast run {latest_run} has duplicate hourly timestamps")

    production = frame["energy_kwh"].astype(float).tolist()
    if not production or any(value < 0 for value in production):
        raise ValueError("The selected forecast has no rows or contains negative production")
    time_range = f"{frame['time'].iloc[0].isoformat()} to {frame['time'].iloc[-1].isoformat()}"
    return production, f"{user_id} · run {latest_run.isoformat()} · {time_range}"


def load_machines(path: Path) -> list[Machine]:
    raw_machines = json.loads(path.read_text(encoding="utf-8"))
    machines = []
    for index, item in enumerate(raw_machines, start=1):
        try:
            power = float(item["power_kw"])
            duration = int(item["duration_hours"])
            runs = int(item["runs"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Invalid machine entry #{index} in {path}") from error
        if power <= 0 or duration <= 0 or runs <= 0:
            raise ValueError(f"Machine entry #{index} values must be positive")
        machines.append(Machine(power, duration, runs))
    if not machines:
        raise ValueError(f"No machines configured in {path}")
    return machines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast-dir", type=Path, default=Path(os.getenv("FORECAST_DIR", "data/forecasts")))
    parser.add_argument("--user-id", default=os.getenv("USER_ID", "demo_coimbra"))
    parser.add_argument("--machines", type=Path, default=Path(os.getenv("MACHINE_CONFIG", "Modelo/machines.json")))
    args = parser.parse_args()

    production, source = load_forecast(args.forecast_dir, args.user_id)
    problem = Problem(production, load_machines(args.machines))
    solution = problem.heuristic_solution()
    print(f"# {source}")
    print(f"# feasible={solution.is_feasible()} objective_kwh={solution.objective_value()}")
    solution.to_textio(sys.stdout)


if __name__ == "__main__":
    main()
