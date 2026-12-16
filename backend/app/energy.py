"""The sun of each day, how much of it the home used and what can still be decided.

There is no meter, so both numbers are estimates:
- days that are over use the satellite "produced" energy (solar_actual);
- today and later use the newest saved forecast.
"""
import time as clock
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache

from . import dummy
from .optimizer import ForecastUnavailable, solar_forecast_for_day


def _actual_solar(day: date, user_id: str) -> list[float] | None:
    """The 24 hours of solar_actual for ``day``, or None if it is not complete."""
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    rows = dummy.read(lambda conn: conn.execute(
        "SELECT energy_kwh FROM solar_actual "
        "WHERE user_id = %s AND time >= %s AND time < %s ORDER BY time",
        (user_id, start, start + timedelta(days=1)),
    ).fetchall())
    if len(rows) != 24:
        return None
    # "time" is the end of the hour, as in solar_forecast_for_day.
    return [float(row[0]) for row in rows[1:]] + [0.0]


@lru_cache(maxsize=128)
def _solar(day, user_id, today, tick):
    """``tick`` expires the cache, so a new forecast shows within half a minute."""
    if day < today:
        actual = _actual_solar(day, user_id)
        if actual:
            return actual, "satellite", None
    try:
        values, run_at = solar_forecast_for_day(day, user_id)
        return values, "forecast", run_at
    except ForecastUnavailable:
        return [0.0] * 24, None, None


def solar_for_day(day: date, user_id: str) -> tuple[list[float], str | None]:
    """(24 hourly kWh, "satellite" | "forecast" | None when nothing is saved)."""
    return _solar(day, user_id, dummy.today(), int(clock.monotonic() // 30))[:2]


def forecast_made_at(day: date, user_id: str) -> datetime | None:
    """When the forecast shown for ``day`` was made; None if it shows no forecast."""
    return _solar(day, user_id, dummy.today(), int(clock.monotonic() // 30))[2]


def forget_solar() -> None:
    """A new forecast was saved: read it at once."""
    _solar.cache_clear()


def self_used(solar, consumption) -> float:
    """kWh of the sun that the home used: hour by hour, never more than it consumed."""
    return sum(min(s, c) for s, c in zip(solar, consumption))


def day_summary(solar, consumption, usual, tariff) -> dict:
    """What a day's numbers show.

    ``consumption``: hourly kWh with the accepted recommendations.
    ``usual``: the same day with every cycle at its usual hour.
    """
    from_sun = self_used(solar, consumption)
    usual_from_sun = self_used(solar, usual)
    gain = from_sun - usual_from_sun
    total = sum(consumption)
    produced = sum(solar)
    return {
        "consumed_kwh": round(total, 2),
        "from_sun_kwh": round(from_sun, 2),
        "from_grid_kwh": round(total - from_sun, 2),
        "gain_kwh": round(gain, 2),
        # Self-consumption as a share of what the panels produce: with the
        # recommendations and, "usual_", without them.
        "from_sun_share": from_sun / produced if produced else None,
        "usual_from_sun_kwh": round(usual_from_sun, 2),
        "usual_from_sun_share": usual_from_sun / produced if produced else None,
        "saved_eur": None if tariff is None else round(from_sun * tariff, 2),
        "gain_eur": None if tariff is None else round(gain * tariff, 2),
    }


def first_open_hour(day: date, now: datetime | None = None) -> int:
    """The first start hour (UTC) still to come on ``day``: 24 when the day is over."""
    now = now or datetime.now(timezone.utc)
    if day < now.date():
        return 24
    return now.hour + 1 if day == now.date() else 0


def is_locked(rec: dict, now: datetime | None = None) -> bool:
    """True when the recommended hour has started: the decision can no longer change."""
    return rec["start_hour"] < first_open_hour(rec["date"], now)
