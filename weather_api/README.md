# Weather API & Solar Production Forecast

A modular ETL pipeline for downloading weather forecasts from Open-Meteo, estimating solar photovoltaic (PV) generation using a physical model, running sanity validations, and storing partition-structured Parquet files.

---

## Table of Contents

- [Overview](#overview)
- [Pipeline Architecture](#pipeline-architecture)
- [How to Run](#how-to-run)
  - [Prerequisites & Dependency Installation](#prerequisites--dependency-installation)
  - [Running the Forecast Pipeline](#running-the-forecast-pipeline)
  - [Running the Test Suite](#running-the-test-suite)
- [Where Does the Data Go?](#where-does-the-data-go)
  - [Output Directory Structure](#output-directory-structure)
  - [Parquet Schema & Columns](#parquet-schema--columns)
  - [How to Load and Query the Data](#how-to-load-and-query-the-data)
- [Configuration](#configuration)
  - [Adding / Modifying Installations](#adding--modifying-installations)
  - [Model Parameters & Constants](#model-parameters--constants)

---

## Overview

The `weather_api` module automates the extraction of weather forecast metrics and computes the expected hourly electrical generation (`energy_kwh`) for one or multiple solar PV installations over a 7-day horizon.

### Key Features
- **Hourly Forecast**: Queries Open-Meteo for ambient temperature, tilted solar irradiance (GTI), and wind speed.
- **Physical PV Modeling**: Considers panel tilt, orientation (azimuth), cell heating based on irradiance, and temperature power loss coefficients.
- **Quality Checks & Validation**: Ensures continuity of hourly data, absence of NaN/null values, and physical feasibility of generated values before writing to disk.
- **Historical Partitioning**: Saves results partitioned by execution date (`run_date=YYYY-MM-DD`) in columnar Apache Parquet format.

---

## Pipeline Architecture

The ETL workflow is organized into single-responsibility modules:

```mermaid
flowchart LR
    A[configs/installations.yaml] --> B[extract.py\nFetch Open-Meteo API]
    C[configs/open_meteo.yaml] --> B
    B --> D[pv_model.py\nCalculate Energy kWh]
    D --> E[validate.py\nData Integrity Checks]
    E --> F[store.py\nWrite Parquet]
    F --> G[(data/forecasts/run_date=YYYY-MM-DD/)]
```

| File | Stage | Description |
|---|---|---|
| [`extract.py`](file:///home/luis/Desktop/IACD_Project/weather_api/extract.py) | **Extract** | Builds an Open-Meteo client with caching (1 hour) and retries. Requests hourly weather and plane-of-array irradiance (`global_tilted_irradiance`). |
| [`pv_model.py`](file:///home/luis/Desktop/IACD_Project/weather_api/pv_model.py) | **Transform** | Applies physical solar modeling: calculates cell temperature and temperature derating factor to estimate power and energy output in kWh. |
| [`validate.py`](file:///home/luis/Desktop/IACD_Project/weather_api/validate.py) | **Validate** | Verifies row counts (e.g. $7 \times 24 = 168$ rows), 1-hour continuous step intervals, absence of nulls, non-negative irradiance, and energy within upper physical limits ($1.2 \times kWp$). |
| [`store.py`](file:///home/luis/Desktop/IACD_Project/weather_api/store.py) | **Load** | Appends metadata (`user_id`, `forecast_run_at`, `model_version`) and writes out partition directories as Parquet. |
| [`pipeline.py`](file:///home/luis/Desktop/IACD_Project/weather_api/pipeline.py) | **Orchestrator** | Coordinates the entire pipeline across all installations configured in `installations.yaml`. |

---

## How to Run

> **Important**: Always execute commands from the **repository root** (`IACD_Project`), using `uv run`.

### Prerequisites & Dependency Installation

Install all required dependencies into your environment:

```bash
uv pip install -r requirements.txt
```

### Running the Forecast Pipeline

Run the pipeline module:

```bash
uv run python -m weather_api.pipeline
```

**Sample Output:**
```text
demo_coimbra: 53.1 kWh forecast, saved to data/forecasts/run_date=2026-11-27/demo_coimbra.parquet
```

If multiple installations are configured, each will run sequentially. If an error occurs on one installation, the pipeline prints the error and continues processing the remaining installations.

### Running the Test Suite

Run the unit test suite with `pytest`:

```bash
uv run python -m pytest weather_api/tests
```

All 14 unit tests in `test_pv_model.py`, `test_store.py`, and `test_validate.py` will execute.

---

## Where Does the Data Go?

### Output Directory Structure

Forecast results are written under `data/forecasts/` in the project root:

```text
IACD_Project/
└── data/
    └── forecasts/
        └── run_date=2026-11-27/
            ├── demo_coimbra.parquet
            └── <user_id>.parquet
```

- **Partitioning format**: Hive-style directory partitioning (`run_date=YYYY-MM-DD`).
- **File naming**: One `.parquet` file per `user_id`.
- **Traceability**: Each daily execution creates or updates its own date directory, preserving historical predictions over time.

### Parquet Schema & Columns

Each Parquet file contains hourly forecasts with the following schema:

| Column | Type | Unit / Format | Description |
|---|---|---|---|
| `user_id` | `string` | identifier | Installation identifier (e.g., `demo_coimbra`). |
| `forecast_run_at` | `timestamp[us, UTC]` | UTC timestamp | Precise timestamp when the pipeline was executed. |
| `time` | `timestamp[us, UTC]` | UTC timestamp | The specific hourly interval forecasted. |
| `temperature_2m` | `float64` | °C | Ambient 2-meter air temperature. |
| `gti` | `float64` | W/m² | Global Tilted Irradiance on the panel surface. |
| `wind_speed_10m` | `float64` | m/s | Wind speed at 10 meters height. |
| `energy_kwh` | `float64` | kWh | Expected electricity produced in that hour. |
| `model_version` | `string` | version label | Model identifier (e.g., `physical-v1`). |

### How to Load and Query the Data

#### Using Python & Pandas

```python
import pandas as pd

# 1. Read a specific run for an installation
df_single = pd.read_parquet("data/forecasts/run_date=2026-11-27/demo_coimbra.parquet")
print(df_single.head())

# 2. Read all historical runs across all installations
df_all = pd.read_parquet("data/forecasts/")
print(f"Total forecast records: {len(df_all)}")
```

#### Using Python & Polars

```python
import polars as pl

df = pl.scan_parquet("data/forecasts/*/*.parquet")
print(df.collect())
```

---

## Configuration

All configuration is managed through YAML files in [`weather_api/configs/`](file:///home/luis/Desktop/IACD_Project/weather_api/configs):

### Adding / Modifying Installations

Edit [`weather_api/configs/installations.yaml`](file:///home/luis/Desktop/IACD_Project/weather_api/configs/installations.yaml):

```yaml
installations:
  - user_id: demo_coimbra
    latitude: 40.2069
    longitude: -8.42
    tilt: 30        # degrees from horizontal (0 = flat, 90 = vertical)
    azimuth: 0      # Open-Meteo convention: 0 = south, -90 = east, 90 = west
    kwp: 3.5        # installed peak power in kW
```

> [!NOTE]
> Azimuth follows the Open-Meteo convention: `0°` is facing South, `-90°` is facing East, and `90°` is facing West (not compass bearing 0–360°).

### Model Parameters & Constants

Edit [`weather_api/configs/open_meteo.yaml`](file:///home/luis/Desktop/IACD_Project/weather_api/configs/open_meteo.yaml):

- `forecast_days`: Number of forecast days to pull (default: `7`).
- `constants`:
  - `noct`: Nominal operating cell temperature in °C (default: `45.0`).
  - `gamma`: Temperature power coefficient in 1/°C (default: `-0.004`, or -0.4%/°C).
  - `pr`: System performance ratio accounting for inverter, wire, and dust/soiling losses (default: `0.80`).
- `model_version`: Identifier string tagged to each forecast record for tracking model changes.
