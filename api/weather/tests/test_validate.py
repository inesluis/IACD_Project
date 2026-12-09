import numpy as np
import pandas as pd
import pytest

from api.weather.solar_forecast import estimate_energy, validate

from api.weather.tests.conftest import CONSTANTS, KWP

# A run on Saturday covers only Sunday: 2026-05-31 00:00 to 23:00.
RUN_AT = pd.Timestamp("2026-05-30 12:00", tz="UTC")


@pytest.fixture
def forecast(weather):
    """The fixture day moved to Sunday 2026-05-31, the window of RUN_AT."""
    forecast = estimate_energy(weather, KWP, CONSTANTS)
    forecast.index = forecast.index - pd.Timedelta(days=1)
    return forecast


def test_good_forecast_passes(forecast):
    validate(forecast, KWP, RUN_AT)


def test_forecast_ending_early_is_rejected(forecast):
    with pytest.raises(ValueError, match="does not cover"):
        validate(forecast.iloc[:-1], KWP, RUN_AT)


def test_forecast_starting_late_is_rejected(forecast):
    with pytest.raises(ValueError, match="does not cover"):
        validate(forecast.iloc[1:], KWP, RUN_AT)


def test_gap_between_hours_is_rejected(forecast):
    # Still 24 rows, but the last one is two hours after the one before it.
    last_hour_late = forecast.index[-1:] + pd.Timedelta(hours=1)
    forecast.index = forecast.index[:-1].append(last_hour_late)

    with pytest.raises(ValueError, match="not continuous"):
        validate(forecast, KWP, RUN_AT)


def test_missing_values_are_rejected(forecast):
    forecast.loc[forecast.index[-3:], "temperature_2m"] = np.nan

    with pytest.raises(ValueError, match="3 missing values in temperature_2m"):
        validate(forecast, KWP, RUN_AT)


def test_negative_irradiance_is_rejected(forecast):
    forecast.loc[forecast.index[0], "gti"] = -1.0

    with pytest.raises(ValueError, match="negative gti"):
        validate(forecast, KWP, RUN_AT)


def test_energy_far_above_peak_power_is_rejected(forecast):
    forecast.loc[forecast.index[12], "energy_kwh"] = 10.0

    with pytest.raises(ValueError, match="energy_kwh outside"):
        validate(forecast, KWP, RUN_AT)


def test_cloud_cover_above_100_is_rejected(forecast):
    forecast["cloud_cover"] = 50.0
    forecast.loc[forecast.index[5], "cloud_cover"] = 101.0

    with pytest.raises(ValueError, match="cloud_cover outside 0 to 100"):
        validate(forecast, KWP, RUN_AT)


def test_negative_precipitation_is_rejected(forecast):
    forecast["precipitation"] = 0.0
    forecast.loc[forecast.index[5], "precipitation"] = -0.1

    with pytest.raises(ValueError, match="negative precipitation"):
        validate(forecast, KWP, RUN_AT)


def test_extra_weather_columns_in_range_pass(forecast):
    forecast["relative_humidity_2m"] = 80.0
    forecast["shortwave_radiation"] = forecast["gti"] * 0.9
    forecast["wind_speed_100m"] = 20.0

    validate(forecast, KWP, RUN_AT)


def test_a_sunday_run_must_cover_the_whole_next_week(forecast):
    sunday_run = pd.Timestamp("2026-05-31 10:00", tz="UTC")

    with pytest.raises(ValueError, match="2026-06-01 00:00 to 2026-06-07 23:00"):
        validate(forecast, KWP, sunday_run)
