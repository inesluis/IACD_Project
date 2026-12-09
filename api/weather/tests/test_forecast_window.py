import pandas as pd
import pytest

from api.weather.solar_forecast import in_window

SUNDAY_END = pd.Timestamp("2026-11-01 23:00", tz="UTC")


def eight_days_from(run_at):
    """Open-Meteo hours from 00:00 UTC on the day of ``run_at``, for 8 days."""
    time = pd.date_range(run_at.normalize(), periods=8 * 24, freq="h", name="time")
    return pd.DataFrame({"gti": 0.0}, index=time)


# 2026-10-25 and 2026-11-01 are Sundays.
@pytest.mark.parametrize(
    "run_at, first, days",
    [
        ("2026-10-25 00:10", "2026-10-26 00:00", 7),  # Sunday: the whole next week
        ("2026-10-25 23:30", "2026-10-26 00:00", 7),  # late on Sunday: the same
        ("2026-10-26 09:00", "2026-10-27 00:00", 6),  # Monday: Tuesday to Sunday
        ("2026-10-27 15:00", "2026-10-28 00:00", 5),  # Tuesday: Wednesday to Sunday
        ("2026-10-31 10:00", "2026-11-01 00:00", 1),  # Saturday: only Sunday
    ],
)
def test_window_runs_from_the_next_day_to_sunday(run_at, first, days):
    run_at = pd.Timestamp(run_at, tz="UTC")

    kept = in_window(eight_days_from(run_at), run_at)

    assert kept.index[0] == pd.Timestamp(first, tz="UTC")
    assert kept.index[-1] == SUNDAY_END
    assert len(kept) == days * 24
