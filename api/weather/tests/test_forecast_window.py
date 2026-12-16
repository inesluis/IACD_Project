from datetime import date

import pandas as pd
import pytest

from api.weather.solar_forecast import forecast_window, week_sunday

SUNDAY_END = pd.Timestamp("2026-11-01 23:00", tz="UTC")


# 2026-10-25 and 2026-11-01 are Sundays.
@pytest.mark.parametrize(
    "run_at, first",
    [
        ("2026-10-25 00:10", "2026-10-26 00:00"),  # Sunday: the whole next week
        ("2026-10-25 23:30", "2026-10-26 00:00"),  # late on Sunday: the same
        ("2026-10-26 09:00", "2026-10-27 00:00"),  # Monday: Tuesday to Sunday
        ("2026-10-27 15:00", "2026-10-28 00:00"),  # Tuesday: Wednesday to Sunday
        ("2026-10-31 10:00", "2026-11-01 00:00"),  # Saturday: only Sunday
    ],
)
def test_window_runs_from_the_next_day_to_sunday(run_at, first):
    window = forecast_window(pd.Timestamp(run_at, tz="UTC"))

    assert window == (pd.Timestamp(first, tz="UTC"), SUNDAY_END)


@pytest.mark.parametrize("day", [date(2026, 10, 26), date(2026, 10, 31), date(2026, 11, 1)])
def test_every_day_of_the_week_uses_the_sunday_before_it(day):
    assert week_sunday(day) == date(2026, 10, 25)


def test_a_sunday_belongs_to_the_week_that_ends_on_it():
    assert week_sunday(date(2026, 10, 25)) == date(2026, 10, 18)
