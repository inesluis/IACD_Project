# Data inventory (CON-02)

SolarCast uses only public or synthetic data. No data from a real user of the system is collected.
Licences checked on 16/12/2026.

## Public sources

| Source | Used for | Period | Licence |
|---|---|---|---|
| [UCI Individual Household Electric Power Consumption](https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption) (one house in Sceaux, France) | base load and washer, dryer and dishwasher cycles | 12/2006 to 11/2010 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| [Open-Meteo](https://open-meteo.com/) (forecast, archive, satellite radiation and previous runs APIs) | weather for the solar forecast and for the forecast check | fetched while the system runs | [CC BY 4.0](https://open-meteo.com/en/licence); free API for [non-commercial use only](https://open-meteo.com/en/terms) |
| [EPREL](https://eprel.ec.europa.eu/), European Product Registry for Energy Labelling | appliance models, cycle duration and energy per cycle | downloaded from the public API; each row keeps `fetched_at` | **not confirmed**: no licence statement found for EPREL itself |

Attribution:

- Hebrail, G. & Berard, A. (2006). Individual Household Electric Power Consumption [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C58K54
- Weather data by [Open-Meteo.com](https://open-meteo.com/)

`data/raw/meteorologia/` holds an Open-Meteo export for Coimbra used during exploration.

## Synthetic data

| Data | How it is generated | Code |
|---|---|---|
| PV production | physical panel model (`physical-v1`) applied to Open-Meteo weather: one installation in Coimbra, 3.5 kWp, tilt 30°, facing south. Not metered. | `api/weather/` |
| Consumption profiles | derived from the UCI house: non-shiftable load and machine cycles separated; other profiles change the routine | `notebooks/dataset_creation.ipynb`, `data/baseline/explicacao.txt` |
| Household consumption in the database | profile `Perfil_2_Escritorio`: each day copies a real day with the same month and weekday, ±5% noise on the base load; deterministic, nothing is written for the future | `api/consumption/simulator.py` |
| Demo history of decisions | generated from 01/12/2026 to show the history views; not decisions of a real person | `backend/app/history.py` |

The demo account, its appliances and its tariff were entered by the team for testing.
