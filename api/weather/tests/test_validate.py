import numpy as np
import pandas as pd
import pytest

from api.weather.solar_forecast import estimate_energy, validate

from api.weather.tests.conftest import CONSTANTS, KWP

# The 24 hours of the fixture day.
FIRST = pd.Timestamp("2026-06-01 00:00", tz="UTC")
LAST = pd.Timestamp("2026-06-01 23:00", tz="UTC")


@pytest.fixture
def forecast(weather):
    return estimate_energy(weather, KWP, CONSTANTS)


def test_good_forecast_passes(forecast):
    validate(forecast, KWP, FIRST, LAST)


def test_forecast_ending_early_is_rejected(forecast):
    with pytest.raises(ValueError, match="does not cover .* \\(23 of 24 hours\\)"):
        validate(forecast.iloc[:-1], KWP, FIRST, LAST)


def test_forecast_starting_late_is_rejected(forecast):
    with pytest.raises(ValueError, match="does not cover"):
        validate(forecast.iloc[1:], KWP, FIRST, LAST)


def test_gap_between_hours_is_rejected(forecast):
    # Still 24 rows, but the last one is two hours after the one before it.
    last_hour_late = forecast.index[-1:] + pd.Timedelta(hours=1)
    forecast.index = forecast.index[:-1].append(last_hour_late)

    with pytest.raises(ValueError, match="hour by hour"):
        validate(forecast, KWP, FIRST, LAST)


def test_missing_values_are_rejected(forecast):
    forecast.loc[forecast.index[-3:], "temperature_2m"] = np.nan

    with pytest.raises(ValueError, match="3 missing values in temperature_2m"):
        validate(forecast, KWP, FIRST, LAST)


def test_negative_irradiance_is_rejected(forecast):
    forecast.loc[forecast.index[0], "gti"] = -1.0

    with pytest.raises(ValueError, match="negative gti"):
        validate(forecast, KWP, FIRST, LAST)


def test_negative_wind_is_rejected(forecast):
    forecast.loc[forecast.index[0], "wind_speed_10m"] = -1.0

    with pytest.raises(ValueError, match="negative wind_speed_10m"):
        validate(forecast, KWP, FIRST, LAST)


def test_energy_far_above_peak_power_is_rejected(forecast):
    forecast.loc[forecast.index[12], "energy_kwh"] = 10.0

    with pytest.raises(ValueError, match="energy_kwh outside"):
        validate(forecast, KWP, FIRST, LAST)


def test_the_message_names_the_expected_hours(forecast):
    with pytest.raises(ValueError, match="2026-06-02 00:00 to 2026-06-08 23:00"):
        validate(forecast, KWP, pd.Timestamp("2026-06-02", tz="UTC"),
                 pd.Timestamp("2026-06-08 23:00", tz="UTC"))
