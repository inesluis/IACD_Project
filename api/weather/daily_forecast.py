"""Run the solar forecast pipeline at startup and once each UTC day."""

from __future__ import annotations

import time
from datetime import datetime, time as day_time, timedelta, timezone

from api.weather.solar_forecast import main as run_forecast


RUN_HOUR_UTC = 5
RETRY_SECONDS = 60 * 60


def seconds_until_next_run(now: datetime) -> float:
    """Seconds until the next 05:00 UTC forecast run."""
    next_run = datetime.combine(now.date(), day_time(RUN_HOUR_UTC), tzinfo=timezone.utc)
    if next_run <= now:
        next_run += timedelta(days=1)
    return (next_run - now).total_seconds()


def main() -> None:
    while True:
        try:
            exit_code = run_forecast()
        except Exception as error:
            print(f"Daily forecast failed: {error}", flush=True)
            exit_code = 1

        if exit_code:
            print(f"Forecast failed; retrying in {RETRY_SECONDS // 60} minutes.", flush=True)
            time.sleep(RETRY_SECONDS)
            continue

        wait_seconds = seconds_until_next_run(datetime.now(timezone.utc))
        print(f"Next solar forecast in {wait_seconds / 3600:.1f} hours (05:00 UTC schedule).", flush=True)
        time.sleep(wait_seconds)


if __name__ == "__main__":
    main()
