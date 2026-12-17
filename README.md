# IACD-project

SolarCast forecasts how much energy each home's solar panels will produce over
the week, and recommends when to run household appliances to use more of it.

## Project structure

| Folder | What it holds |
|---|---|
| `api/weather/` | solar production forecast and forecast check pipelines |
| `api/appliances/` | EPREL appliance catalogue: download and model matching |
| `backend/app/` | web API (FastAPI) used by the frontend |
| `frontend/` | web app (React + Vite) |
| `database/` | PostgreSQL schema (`schema.sql`) |
| `data/raw/` | input datasets (historical weather; the UCI household dataset is not versioned) |
| `data/baseline/` | simulated consumption profiles, described in `explicacao.txt` |
| `data/plots/` | charts written by the pipelines (not versioned) |
| `notebooks/` | exploration and dataset creation notebooks |
| `monitoring/` | Prometheus and Grafana configuration (dashboard and alerts) |
| `docs/` | architecture diagrams, screen designs and simulation notes |

## Running the whole platform (Docker)

Everything runs in containers, started by `docker compose` from the
repository root. Only Docker Desktop is needed: no Python or Node.js.

The first time, copy the example settings and fill them in (see
[Database](#database)):

    copy .env.example .env

Then, with the shared database (Supabase), the default:

    docker compose up -d --build

or with the local database (offline, or plan B for the demo; in `.env`,
uncomment `COMPOSE_DATABASE_URL`):

    docker compose --profile local-db --profile simulator up -d --build

| What | Where |
|---|---|
| Web app | http://localhost:8080 (log in with `demo` / `demo`) |
| API documentation | http://localhost:8000/docs |
| API state | http://localhost:8000/api/health |
| Grafana | http://localhost:3000 (see [Monitoring](#monitoring)) |
| Prometheus | http://localhost:9090 (`/targets`: is it reading the API?) |

Every port is published on `127.0.0.1` only: reachable from this computer,
not from the rest of the network.

`docker compose ps` shows each service and whether it is `healthy`. The
services start in order, each waiting until the one it needs answers its
healthcheck, not only until it has started:

    db (local only) -> backend -> frontend
                    -> simulator, grafana

| Service | Image | What it does |
|---|---|---|
| `frontend` | `frontend/Dockerfile`: nginx with the built React app | serves the web app; passes `/api` on to `backend:8000` (`frontend/nginx.conf`) |
| `backend` | `backend/Dockerfile`: Python 3.12 and the API | web API with the schedule optimizer inside; healthcheck `GET /api/health` |
| `prometheus`, `grafana` | official images | monitoring, see [Monitoring](#monitoring) |
| `simulator` | `api/consumption/Dockerfile` | simulated smart meter, profile `simulator` |
| `db` | `postgres:16` | local database, profile `local-db` |
| `modelo` | `modelo/Dockerfile` | stand-alone optimizer run, profile `modelo`, not part of the platform |

Useful commands:

    docker compose logs -f backend        # follow a service's log
    docker compose up -d --build backend  # rebuild and restart after a code change
    docker compose restart backend        # restart; data stays in the database
    docker compose down                   # stop and remove the containers

`down` keeps the local database (volume `pgdata`); `down -v` would delete it.
Commands for a service of a profile need that profile too (e.g.
`docker compose --profile local-db logs db`).

How the images are built:

- **No secrets in the images.** The database address and passwords are passed
  at run time from `.env` (the `environment:` lines of `docker-compose.yml`),
  so the same image works with Supabase and with the local database.
  `.dockerignore` and `frontend/.dockerignore` are allow-lists: only the
  folders the images copy can enter a build, so `.env`, `*.dump`,
  `docs/private/` and `.venv/` never do.
- **Fixed versions.** Python packages come from `requirements.lock` and the
  frontend's from `package-lock.json` (`npm ci`), so a rebuild gives the same
  image (see [Setup](#setup)).
- **Unprivileged.** The API and nginx do not run as root.
- **Inside the compose network** the containers find each other by service
  name (`backend:8000`, `db:5432`, `prometheus:9090`). That is why a container
  needs `COMPOSE_DATABASE_URL` (`db:5432`) for the local database:
  `localhost` inside a container is the container itself.

To work on the code without rebuilding (API with `--reload`, frontend with
Vite), see [Setup](#setup) and [Web app](#web-app).

## Setup

For development on this computer, without Docker. Python 3.11 or newer
(the images and GitHub Actions use 3.12). From the repository root, ideally
in a virtual environment:

    pip install -r requirements.txt

The frontend also needs Node.js (see [Web app](#web-app)).

Python versions are pinned in two files:

| File | What it holds | Used by |
|---|---|---|
| `requirements.txt` | the packages the code imports, each at an exact version | this computer (any system) |
| `requirements.lock` | every package of the backend image, including the ones those need, for Linux and Python 3.12 | the Docker images and GitHub Actions |

To change a version, edit `requirements.txt` and rebuild `requirements.lock`
with the command at the top of `requirements.txt`. Only list a package there
if the code imports it: pinning one of its dependencies can ask for a version
that does not exist for every Python (numpy 2.5 needs Python 3.12). With
Python 3.11 a few of those dependencies differ from the images (numpy 2.4):
the images are the reference.

## Database

All the data is stored in PostgreSQL, which can run in two modes. The code is
the same in both: only the connection settings in `.env` change.

| Mode | Where the database is | Use it for |
|---|---|---|
| Shared (default) | Supabase: managed PostgreSQL 17, one database for the whole team | everyday work, Grafana, the demo |
| Local | the `db` container (PostgreSQL 16, Docker volume `pgdata`), profile `local-db` | working offline, the tests, plan B for the demo |

The first time, copy the example settings:

    copy .env.example .env

**Shared database.** Fill in `DATABASE_URL` and the `GRAFANA_DB_*` lines with
the Supabase *Session pooler* address (Supabase -> Connect, port 5432). Do not
use the direct connection (IPv6 only) or the transaction pooler on port 6543
(no prepared statements). The passwords are in the team's password manager:
never put them in the repository or in a chat. Nothing has to be started; the
pipelines, the web API and Grafana connect over the internet (SSL).

Since the three of us write to the same database:

- The tests always use the local database (`TEST_DATABASE_URL`). A test keeps
  its tables locked until it rolls back, which would block the others.
- Schema changes are additive only (`ADD COLUMN IF NOT EXISTS`, new tables):
  the first pipeline to start applies `schema.sql` for everyone. Agree on any
  `DROP` or `RENAME` first.
- Only one member runs the simulator (see
  [Household consumption](#household-consumption-simulated)).
- The free plan has no backups and pauses the project after a week without
  activity (restore it in the Supabase dashboard). Make a backup every week,
  kept out of git (`*.dump` is ignored):

      docker run --rm --env-file .env -v "${PWD}:/w" postgres:17 sh -c 'pg_dump "$DATABASE_URL" -Fc --no-owner --no-privileges -f /w/solarcast.dump'

**Local database.** In `.env`, set `DATABASE_URL` to `localhost`, uncomment
`COMPOSE_DATABASE_URL` and comment out the `GRAFANA_DB_*` lines (see
`.env.example`). Then start the database (from the repository root):

    docker compose --profile local-db up -d db

Commands for this container (`exec`, `logs`, `down`) also need
`--profile local-db`. To load a backup of the shared database into it (plan B
for the demo), with the PostgreSQL 17 client:

    docker run --rm -e PGPASSWORD=solarcast --add-host=host.docker.internal:host-gateway -v "${PWD}:/w" postgres:17 pg_restore -h host.docker.internal -U solarcast -d solarcast --clean --if-exists --no-owner --no-privileges /w/solarcast.dump

An error about `transaction_timeout` can be ignored (the local server is
PostgreSQL 16, the backup comes from 17).

The tables are defined in `database/schema.sql`, and drawn as an ER model in
`docs/architecture/database_er.drawio`. The pipelines create any table
that is missing when they start, and read the connection from `DATABASE_URL`
in `.env`. All timestamps are stored in UTC.

| Tables | What they hold |
|---|---|
| `app_user`, `user_session`, `installation` | accounts, logged-in sessions and each user's solar panels |
| `solar_forecast`, `solar_actual`, `consumption_actual` | energy hour by hour: forecast, produced and consumed |
| `appliance_type`, `appliance_model`, `user_appliance` | appliance types, the EPREL catalogue and each user's appliances (a removed one is kept, with `removed_at`, so past days still count) |
| `appliance_selection`, `recommendation` | the days each appliance should run, and when (the optimizer's answer) |

Every row of a user points to `app_user` (or to their `installation`), so a
user must exist before anything is saved for them. The schema creates the demo
account, `demo_coimbra` (log in with `demo` / `demo`), with the installation of
`api/weather/configs/installations.yaml`. To save data for another user, add
them to `app_user` and `installation` first. On a database created before
December 2026, the foreign keys only check new rows.

## Solar production forecast

Forecasts the hourly energy (kWh) each solar installation will produce, from
the Open-Meteo weather forecast and a physical panel model.

Each run fetches and saves 3 hourly weather variables (the `hourly` list in
`api/weather/configs/open_meteo.yaml`): the irradiance on the panel plane
(`gti`) and the temperature, which the panel model uses, and the wind at 10 m.

The code is in `api/weather/solar_forecast.py`, in one section per stage:

| Section | Function | What it does |
|---|---|---|
| Extract | `fetch_hourly` | fetch the hourly weather forecast from Open-Meteo |
| Transform | `estimate_energy` | turn irradiance and temperature into energy (kWh) |
| Validate | `validate` | sanity checks before saving |
| Load | `insert_forecast` (in `store.py`, with the rest of the SQL) | save the forecast in the `solar_forecast` table |
| Pipeline | `main` | run the stages for every installation |

Run it from the repository root:

    python -m api.weather.solar_forecast

Weeks run Monday to Sunday (UTC). A run on Sunday forecasts the whole next
week, Monday 00:00 to Sunday 23:00. A run on any other day updates the rest
of the week, from 00:00 the next day to Sunday 23:00 (e.g. a run on Tuesday
covers Wednesday to Sunday), in case the weather has changed.

Every run is kept, identified by `forecast_run_at`. The column `lead_days`
says how far ahead each hour is: 1 for the day after the run (D+1), and so
on, up to 7. The column `source` is `live` for these runs and `replay` for
past Sundays rebuilt by the forecast check (below).

## Forecast check

Compares each day with the forecast in force for it: the latest run made
from the Sunday that starts its week up to the day before (the Sunday run,
or a later mid-week update). This shows whether the updates improve the
recommendations. Run it the day after:

    python -m api.weather.forecast_check                      # yesterday (UTC)
    python -m api.weather.forecast_check --date 2026-10-26    # a chosen day
    python -m api.weather.forecast_check --replay 2026-10-11  # a past Sunday: whole week

For each installation it saves what the panels "produced" in the table
`solar_actual` (one row per hour; a re-run overwrites it; run it after 02:00
UTC, so the satellite has the last hour of the day) and draws
`data/plots/<user_id>_<YYYY-MM-DD>_check.png` with both curves.

- **"Produced"** is not metered: it is the panel model (the same formula and
  constants as the forecast) applied to the weather that actually happened.
  The irradiance is measured by satellite (Open-Meteo Satellite Radiation API,
  model `satellite_radiation_seamless`, about an hour late); temperature and
  wind come from the Open-Meteo archive (model values). So the two curves
  differ only because the forecast weather differs from the real weather.
  Without the `models` parameter the satellite API answers with model values,
  not satellite data.
- **No forecast in force** (no run from that Sunday to the day before, or one
  that does not cover the whole day): that installation fails with a
  message; nothing is filled in.
- **`--replay`** shows a whole past week without waiting for it. It rebuilds
  the Sunday forecast from Open-Meteo's Previous Runs API: for the day Sunday + k
  it takes what the forecast said k days before. That is close to, but not
  exactly, the run of that Sunday. It is saved with `source = 'replay'`
  (run time: that Sunday 00:00 UTC), replacing an earlier replay of the same
  Sunday; live runs are never touched. What was produced is saved as usual.
  The daily check and the web API use a replay only when that week has no
  live run.

To plot tomorrow's forecast for each installation (fetched live, not read
from the database):

    python -m api.weather.plot_tomorrow

Installations are listed in `api/weather/configs/installations.yaml`. Azimuth
follows the Open-Meteo convention, not compass degrees: 0 = south, -90 = east,
90 = west. Model constants and the forecast length are in
`api/weather/configs/open_meteo.yaml`.

## Household consumption (simulated)

There is no smart meter, so `api/consumption/simulator.py` writes the home's
hourly consumption into `consumption_actual`. Each day copies a real day of the
profile `Perfil_2_Escritorio` (`data/baseline/`) with the same month and
weekday, with +-5% noise on the base load. It is in the compose profile
`simulator`. With the shared database only one member runs it:

    docker compose --profile simulator up -d --build simulator

With the local database, start it with the database:

    docker compose --profile local-db --profile simulator up -d --build db simulator

It fills the last 30 days, then updates the running hour every minute. After a
stop it fills the gap. Nothing is written for the future.

The web API reads this table (when `DATABASE_URL` is set). The optimizer takes
the usual base load of each hour from the last 30 days, weekdays and weekends
apart, and gives no recommendation without that history. An accepted
recommendation runs at the recommended hours; a rejected or undecided one runs
at the machine's usual hour (washer 18h, dishwasher 20h, dryer 7h, UTC); one
marked "Não vou usar" does not run at all.

A tumble dryer is only placed after the day's wash has ended. Rejecting or not
using the wash does the same to that day's dryer.

### Sun and numbers

There is no meter, so these are estimates. Days that are over use the satellite
"produced" energy (`solar_actual`, filled by `forecast_check`); today and later
use the newest saved forecast. "Energy from the sun" counts, hour by hour, never
more than the home consumed, so on a rainy day or a weekend with a high base
load a recommendation may change nothing.

Each machine can have a limit of times per week (page "Máquinas"). Once a
recommended hour has started, its decision can no longer change.

### Demo history

When the API starts, the demo account gets recommendations already decided
(accepted when they use some sun, rejected at 0% sun) for every past day from
1 December to yesterday that has a saved solar forecast, for one machine of each
type that the home ran that day. Before 1 December there are no recommendations:
it is the home without SolarCast. A day that already has a selection or a
recommendation is never changed. To have a past week, rebuild its forecast with
the Sunday that precedes it, then restart the API:

    python -m api.weather.forecast_check --replay 2026-12-06

## Keeping the data fresh

"Atualizar previsão" fetches a new forecast (from tomorrow to Sunday). The saved
recommendations only change if the client accepts the better hours it offers.
`.github/workflows/atualizar-dados.yml` fills the simulated consumption every
hour and fetches the forecast every 6 hours; it needs that file on `main` and the repository
secret `DATABASE_URL`. It runs the code of `main`, with Python 3.12 and
`requirements.lock`, like the Docker images. One run at a time, stopped after
10 minutes (a normal one takes under a minute). Requests to Open-Meteo give up
after 10 s without connecting or 30 s without an answer (`HTTP_TIMEOUT` in
`api/weather/solar_forecast.py`), so a stalled connection fails with its
cause instead of hanging.

## Monitoring

Prometheus and Grafana start with the rest of the platform (see
[Running the whole platform](#running-the-whole-platform-docker)). To start
only them:

    docker compose up -d prometheus grafana

Grafana reads the database with the `GRAFANA_DB_*` settings of `.env`: on
Supabase, the read-only user `grafana_ro` over SSL; without them, the local
`db` container. Every member can run their own Grafana on the shared database
and sees the same data. The simulator panel shows it running as long as one
member runs it.

Grafana is at http://localhost:3000 (user `admin`, password `GRAFANA_PASSWORD`,
by default `solarcast`). The screen "SolarCast - Monitorização da Plataforma" shows
whether the API, the database and the simulator are running, how old the last
consumption reading and solar forecast are, and the API's requests, errors and
response time (95th percentile), the solar energy used each day with and
without the recommendations, and how the recommendations were answered. It raises an alert when no consumption was
written for 2 hours, when tomorrow has no solar forecast, or when the API is down.

Prometheus reads the API container's `/metrics` every 15 s, at `backend:8000`
inside the compose network (`monitoring/prometheus.yml`); the rest Grafana
reads from the database. An API started by hand with `uvicorn` is therefore
not monitored: the "API indisponível" alert fires while the `backend`
container is stopped. The files are in `monitoring/`.

## Appliance catalogue

The catalogue of household appliances comes from EPREL, the EU energy label
database. It covers 13 appliance types in 19 EPREL groups: washing machines
(`maq_lavar`), tumble dryers (`maq_secar`), dishwashers (`maq_loica`),
washer-dryers, fridges, ovens, range hoods, TVs and monitors, air
conditioners, water heaters, hot water tanks, space heaters and lamps. Light
sources are left out. The types, groups and the fields read from each record
are in `api/appliances/configs/eprel.yaml`.

The download needs an EPREL API key. Put it in `.env`:

    EPREL_API_KEY=<your key>

Then download the catalogue into the table `appliance_model`:

    python -m api.appliances.eprel_sync                   # all 19 groups, about 40 minutes
    python -m api.appliances.eprel_sync --type maq_lavar  # one appliance type
    python -m api.appliances.eprel_sync --group ovens     # one EPREL group

Each model is saved with a few searchable columns (brand, model, energy
class, kWh per cycle or per year, power, size) and its full EPREL record in
`raw`. Every page is saved as it arrives, so an interrupted run keeps what it
saved; running again updates the stored models. At the end, each group lists
how many records lacked each field.

To find the catalogue model closest to an appliance, and optionally store it
for a user in the table `user_appliance`:

    python -m api.appliances.match --type maq_lavar --brand "LG Electronics" --model "F4WV308S4"
    python -m api.appliances.match --user demo_coimbra --type ecra --brand "Samsung" --model "UE55TU7172" --add

The brand and model are compared ignoring case, accents, spaces, punctuation
and company words such as "Inc." or "GmbH". The result says how far to trust
it:

| Result | Meaning |
|---|---|
| `exact` | the same model |
| `close` | a very similar name (score at least 0.8), e.g. without a suffix like `/S3` |
| `weak` | the most similar model of that brand, but not very similar |
| `none` | no models of that brand and type; similar brand names are suggested (e.g. "LG" suggests "LG Electronics") |

## Tests

From the repository root:

    python -m pytest api/weather/tests api/appliances/tests api/consumption/tests

The tests that need the database are skipped unless `TEST_DATABASE_URL` is
set (see `.env.example`). They roll back everything they write. Point it at
the local database (`docker compose --profile local-db up -d db`), never at
the shared one.

## Validation of the non-functional requirements

`docs/validacao/` holds the scripts that measure the NFRs of the project
workbook, and their results. None of them changes data.

| NFR | Script | How to run it | Results |
|---|---|---|---|
| NFR-01, NFR-02, NFR-06 | `validar_nfr.py` | `python -m docs.validacao.validar_nfr`, with the API on port 8000 | `resultados_nfr.txt` |
| NFR-03 | `validar_nfr03.py` | `python -m docs.validacao.validar_nfr03`, with the local database | `resultados_nfr03.txt` |
| NFR-05 | `validar_nfr05.ps1` | on a second machine, following `nfr05_procedimento.md` | `nfr05/<date>_<computer>.txt` |

`validar_nfr05.ps1` needs only Docker and Git: it builds and starts the whole
platform, checks it end to end over HTTP (12 checks), measures build, start-up
and recovery times, and writes a run log.

## Web app

The web app has two parts:

- `backend/`: the web API (FastAPI). Everything a user saves is in
  PostgreSQL: accounts, sessions, the profile (tariff, installation),
  appliances, the days chosen for each appliance, the recommendations and the
  decisions. `backend/app/db.py` opens one connection per request and
  `backend/app/repo.py` holds the queries. Passwords are stored as scrypt
  hashes and a session lasts 30 days. "New appliance" searches the EPREL
  catalogue (`appliance_model`, see [Appliance catalogue](#appliance-catalogue)),
  so download it first; an appliance's name is optional and, when not given,
  the app shows the brand and model. At start-up the demo account gets a
  washing machine, a dishwasher and a fridge from the catalogue if it has no
  appliances. Saving the days of the week replaces only the days still to
  come; asking for recommendations replaces those of every selected day still
  to come, all or none (if one day has no forecast, nothing changes).
  Recommendations use the `modelo` optimizer and saved `solar_forecast` rows,
  and keep the `forecast_run_at` they used. The solar curve of past days and
  the consumption still come from `backend/app/dummy.py` (demo values and the
  simulated meter of the demo home). A new account has no
  installation, so it gets no forecast or recommendations until one is added
  to the `installation` table.
- `frontend/`: the screens from `docs/design/` (React + Vite, MUI components,
  Recharts charts, TanStack Query for the API calls). Every API call goes
  through `frontend/src/api/client.js`. Forgot password is out of scope.

The backend needs PostgreSQL even to log in: without it the API starts, but
every endpoint answers 503. Weekly recommendations also need a saved solar
forecast. Start the database and run the weather forecast pipeline first.

`docker compose up` already runs both parts (web app on port 8080, see
[Running the whole platform](#running-the-whole-platform-docker)). To change
the code and see it at once, run them on this computer instead. Stop their
containers first, which hold the same port 8000:

    docker compose stop frontend backend

Start the API (from the repository root):

    uvicorn backend.app.main:app --reload

Its documentation, where each endpoint can be tried, is at
http://localhost:8000/docs.

`GET /api/health` needs no login and says whether the API is running and
whether it reaches the database: `{"status": "ok", "database": "up"}` (or
`"down"`). It answers 200 even with the database down, because the API still
runs then (its other endpoints answer 503). Docker uses it to know that the
API container is ready. Neither it nor `/metrics` is counted in the request
metrics.

The first time, install the frontend packages (needs Node.js):

    cd frontend
    npm install

Then, in another terminal, start the frontend:

    cd frontend
    npm run dev

Open http://localhost:5173 and log in with `demo` / `demo`, or create an
account. Vite passes every request to `/api` on to the API on port 8000. If
the API runs elsewhere, set `API_URL` before `npm run dev` (e.g.
`API_URL=http://localhost:9000`).

To build the static files for production (written to `frontend/dist/`, not
versioned):

    npm run build

The `frontend` image does this itself and serves the files with nginx, which
also does the job of Vite's `/api` pass-through (`frontend/nginx.conf`).

| Screen | Path | Endpoints |
|---|---|---|
| Login / sign-up | `/login`, `/registo` | `POST /api/auth/login`, `POST /api/auth/signup` |
| Every screen (session, log out) | | `GET /api/me`, `POST /api/auth/logout` |
| Home | `/` | `GET /api/dashboard` |
| My appliances | `/maquinas`, `/maquinas/nova` | `GET`/`POST /api/me/appliances`, `GET /api/appliances/search` |
| Weekly forecast: appliances and days | `/previsoes` | `GET /api/weeks/current`, `GET`/`PUT /api/weeks/{week_start}/selection`, `POST /api/weeks/{week_start}/recommendations` |
| Weekly forecast: decisions, daily view | `/previsoes/decisoes?dia=` | `GET /api/weeks/current`, `GET /api/weeks/{week_start}/recommendations`, `GET /api/days/{day}`, `POST /api/days/{day}/refresh`, `POST /api/recommendations/{id}/decision` |
| History | `/historico` | `GET /api/history`, `GET /api/history/{day}` |
| Profile (tariff, installation) | `/perfil` | `PUT /api/me` |
