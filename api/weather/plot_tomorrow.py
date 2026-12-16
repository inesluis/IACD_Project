"""Plot tomorrow's (D+1) hourly solar production for each installation.

Reuses the Extract and Transform stages of solar_forecast.py: fetch the
Open-Meteo forecast, estimate the energy per hour, then keep only the hours
of tomorrow in local time and draw them as a bar chart (charts.plot_day).

Run from the repository root:

    python -m api.weather.plot_tomorrow

Each run writes data/plots/<user_id>_<YYYY-MM-DD>.png and opens the chart.
"""

import sys
from datetime import timedelta

import matplotlib.pyplot as plt
import pandas as pd

from api.weather.charts import plot_day, save_chart
from api.weather.solar_forecast import (
    CONFIG_DIR,
    build_client,
    estimate_energy,
    fetch_hourly,
    load_yaml,
)

TIMEZONE = "Europe/Lisbon"


def tomorrow_only(forecast, timezone=TIMEZONE, today=None):
    """Return the rows of ``forecast`` that fall on tomorrow, in local time.

    The forecast index is in UTC; it is converted to ``timezone`` first so
    that "tomorrow" means 00:00 to 23:00 on the local clock. ``today`` is the
    local date (default: now). Dates are compared, not "midnight + 24 hours",
    which misses tomorrow on the days the clocks change (23 or 25 hours).
    """
    local = forecast.tz_convert(timezone)
    today = today or pd.Timestamp.now(tz=timezone).date()
    tomorrow = today + timedelta(days=1)
    return local[local.index.date == tomorrow]


def main():
    config = load_yaml(CONFIG_DIR / "open_meteo.yaml")
    installations = load_yaml(CONFIG_DIR / "installations.yaml")["installations"]
    client = build_client()
    # Three UTC days from today always contain tomorrow on the Lisbon clock.
    today_utc = pd.Timestamp.now(tz="UTC").date()

    failed = []
    for installation in installations:
        user_id = installation["user_id"]
        kwp = installation["kwp"]
        try:
            weather = fetch_hourly(client, config["url"], installation, config["hourly"],
                                   today_utc, today_utc + timedelta(days=2))
            forecast = estimate_energy(weather, kwp, config["constants"])
            day = tomorrow_only(forecast)
            # 23 or 25 hours on the days the clocks change.
            if len(day) < 23:
                raise ValueError(f"only {len(day)} hours of tomorrow in the forecast")

            fig = plot_day(day, user_id, kwp)
            path = save_chart(fig, f"{user_id}_{day.index[0]:%Y-%m-%d}.png")
            print(f"{user_id}: {day['energy_kwh'].sum():.1f} kWh tomorrow, chart saved to {path}")
        except Exception as error:
            print(f"{user_id}: FAILED - {error}")
            failed.append(user_id)

    plt.show()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
