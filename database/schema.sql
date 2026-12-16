-- SolarCast database schema. The ER model is in docs/architecture/database_er.drawio.
-- Every statement is IF NOT EXISTS (or checks first), so it is safe to run on an
-- existing database: the pipelines run this whole file every time they start.
-- All timestamps are UTC; "time" is the end of the hour the row describes.
-- The CHECKs repeat the Python validation, so no bad row gets in by another path.
-- Deleting a user deletes everything that belongs to them (ON DELETE CASCADE).


-- ============================================================ users

-- One row per account of the web app. user_id is the internal id that every
-- other table uses (e.g. demo_coimbra); username is only what the user types
-- to log in (e.g. demo).
-- password_hash: scrypt$<n>$<r>$<p>$<salt hex>$<hash hex> (hashlib.scrypt, 32-byte hash).
CREATE TABLE IF NOT EXISTS app_user (
    user_id         text        PRIMARY KEY,
    username        text        NOT NULL UNIQUE,
    name            text        NOT NULL,
    password_hash   text        NOT NULL,
    tariff_eur_kwh  double precision CHECK (tariff_eur_kwh > 0 AND tariff_eur_kwh < 5),  -- null = not set
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- A logged-in session: the API sends the token as "Authorization: Bearer <token>".
CREATE TABLE IF NOT EXISTS user_session (
    token       text        PRIMARY KEY,
    user_id     text        NOT NULL REFERENCES app_user ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL,
    CHECK (expires_at > created_at)
);
CREATE INDEX IF NOT EXISTS user_session_user ON user_session (user_id);

-- The solar panels of each user: one installation per user.
-- Azimuth follows the Open-Meteo convention: 0 = south, -90 = east, 90 = west.
CREATE TABLE IF NOT EXISTS installation (
    user_id     text             PRIMARY KEY REFERENCES app_user ON DELETE CASCADE,
    latitude    double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude   double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    tilt        double precision NOT NULL CHECK (tilt BETWEEN 0 AND 90),       -- 0 = flat
    azimuth     double precision NOT NULL CHECK (azimuth BETWEEN -180 AND 180),
    kwp         double precision NOT NULL CHECK (kwp > 0),                     -- peak power, kW
    updated_at  timestamptz      NOT NULL DEFAULT now()
);

-- The demo account (log in with demo / demo) and its installation, the one in
-- api/weather/configs/installations.yaml. The data saved before 2026-12 is
-- all for demo_coimbra, so the foreign keys below need it. Created again if
-- deleted. Keep it equal to the YAML while the pipelines still read the YAML.
INSERT INTO app_user (user_id, username, name, password_hash)
VALUES ('demo_coimbra', 'demo', 'Demo',
        'scrypt$16384$8$1$3ccf35593b8f64cbb0cd95ff5954566a$75f3645f87f7aa25aca0a485eff9f26bae10675002273624d1a88489f34e85fc')
ON CONFLICT DO NOTHING;

INSERT INTO installation (user_id, latitude, longitude, tilt, azimuth, kwp)
VALUES ('demo_coimbra', 40.2069, -8.42, 30, 0, 3.5)
ON CONFLICT DO NOTHING;


-- ============================================================ energy, hour by hour

-- Hourly solar production forecast. Every run is kept: the run time is in the key.
-- The days a run covers: see forecast_window in api/weather/solar_forecast.py.
CREATE TABLE IF NOT EXISTS solar_forecast (
    user_id          text        NOT NULL REFERENCES installation ON DELETE CASCADE,
    forecast_run_at  timestamptz NOT NULL,
    time             timestamptz NOT NULL,
    lead_days        smallint    NOT NULL CHECK (lead_days >= 0),  -- 0 = day of the run, 1 = next day, ...
    gti              double precision NOT NULL CHECK (gti >= 0),   -- W/m2 on the panel plane (global_tilted_irradiance)
    temperature_2m   double precision NOT NULL,                     -- C
    wind_speed_10m   double precision NOT NULL,                     -- km/h
    energy_kwh       double precision NOT NULL CHECK (energy_kwh >= 0),
    model_version    text        NOT NULL,
    PRIMARY KEY (user_id, forecast_run_at, time)
);

-- 'live' for a run of solar_forecast.py, 'replay' for a past Sunday rebuilt
-- from Open-Meteo's previous runs by forecast_check.py --replay (run at the
-- Sunday's 00:00 UTC). A replay is read only when its week has no live run.
ALTER TABLE solar_forecast ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'live';

-- Databases created before 2026-12 may also have 20 nullable weather columns
-- (humidity, other radiation, cloud cover, wind at height, precipitation)
-- from when every Open-Meteo variable was saved. They are no longer written.

-- "The newest forecast that covers this day" (backend/app/optimizer.py).
CREATE INDEX IF NOT EXISTS solar_forecast_by_time
    ON solar_forecast (user_id, time, forecast_run_at DESC);

-- Hourly "produced" energy: the panel model applied to the weather that
-- happened (satellite irradiance; see api/weather/forecast_check.py).
-- One row per installation and hour; a re-run overwrites it.
CREATE TABLE IF NOT EXISTS solar_actual (
    user_id         text        NOT NULL REFERENCES installation ON DELETE CASCADE,
    time            timestamptz NOT NULL,
    gti             double precision NOT NULL CHECK (gti >= 0),   -- W/m2 on the panel plane
    temperature_2m  double precision NOT NULL,
    wind_speed_10m  double precision NOT NULL,
    energy_kwh      double precision NOT NULL CHECK (energy_kwh >= 0),
    model_version   text        NOT NULL,
    source          text        NOT NULL,   -- e.g. 'open-meteo-satellite'
    fetched_at      timestamptz NOT NULL,
    PRIMARY KEY (user_id, time)
);

-- Hourly household consumption, simulated in place of a smart meter
-- (api/consumption/simulator.py). The machine columns are the cycles at the
-- household's usual hours; the web API moves them when a recommendation is
-- accepted. The hour still running holds only the part already elapsed.
CREATE TABLE IF NOT EXISTS consumption_actual (
    user_id     text             NOT NULL REFERENCES app_user ON DELETE CASCADE,
    time        timestamptz      NOT NULL,
    base_kwh    double precision NOT NULL CHECK (base_kwh >= 0),
    lavar_kwh   double precision NOT NULL CHECK (lavar_kwh >= 0),
    loica_kwh   double precision NOT NULL CHECK (loica_kwh >= 0),
    secar_kwh   double precision NOT NULL CHECK (secar_kwh >= 0),
    source      text             NOT NULL,   -- 'simulated'
    updated_at  timestamptz      NOT NULL,
    PRIMARY KEY (user_id, time)
);


-- ============================================================ appliances

-- The appliance types of the EPREL catalogue (api/appliances/configs/eprel.yaml).
-- schedulable: runs in cycles, so it can be moved to the sunny hours.
CREATE TABLE IF NOT EXISTS appliance_type (
    appliance_type  text    PRIMARY KEY,
    label           text    NOT NULL,   -- shown in the app
    schedulable     boolean NOT NULL
);

INSERT INTO appliance_type (appliance_type, label, schedulable) VALUES
    ('maq_lavar',            'Máquina de lavar roupa',   true),
    ('maq_secar',            'Máquina de secar roupa',   true),
    ('maq_loica',            'Máquina de lavar loiça',   true),
    ('maq_lavar_secar',      'Máquina de lavar e secar', true),
    ('frigorifico',          'Frigorífico',              false),
    ('forno',                'Forno',                    false),
    ('exaustor',             'Exaustor',                 false),
    ('ecra',                 'Televisor / monitor',      false),
    ('ar_condicionado',      'Ar condicionado',          false),
    ('termoacumulador',      'Termoacumulador',          false),
    ('deposito_agua_quente', 'Depósito de água quente',  false),
    ('aquecedor',            'Aquecedor',                false),
    ('lampada',              'Lâmpada',                  false)
ON CONFLICT DO NOTHING;

-- EPREL appliance catalogue, one row per registered model (api/appliances/eprel_sync.py).
-- Typed columns are filled where the group has them; raw keeps the full record.
CREATE TABLE IF NOT EXISTS appliance_model (
    registration_number  bigint PRIMARY KEY,   -- eprelRegistrationNumber
    product_group        text NOT NULL,        -- EPREL url_code, e.g. 'washingmachines2019'
    appliance_type       text NOT NULL REFERENCES appliance_type,
    brand                text NOT NULL,        -- supplierOrTrademark, as written
    brand_key            text NOT NULL,        -- normalised brand
    model_identifier     text NOT NULL,        -- modelIdentifier, as written
    model_key            text NOT NULL,        -- normalised model
    energy_class         text,
    energy_kwh_cycle     double precision CHECK (energy_kwh_cycle >= 0),
    programme_minutes    integer          CHECK (programme_minutes >= 0),
    energy_kwh_annual    double precision CHECK (energy_kwh_annual >= 0),
    power_on_w           double precision CHECK (power_on_w >= 0),
    capacity             double precision CHECK (capacity >= 0),
    capacity_unit        text CHECK (capacity_unit IN ('kg', 'place_settings', 'litres', 'inches', 'kw')),
    on_market_start      date,
    on_market_end        date,
    raw                  jsonb       NOT NULL,
    fetched_at           timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS appliance_model_search
    ON appliance_model (appliance_type, brand_key, model_key);

-- The appliances each user owns, matched to the catalogue (api/appliances/match.py).
-- Several rows per type are allowed (two TVs, a heater per room).
CREATE TABLE IF NOT EXISTS user_appliance (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id              text NOT NULL REFERENCES app_user ON DELETE CASCADE,
    appliance_type       text NOT NULL REFERENCES appliance_type,
    input_brand          text NOT NULL,        -- exactly what the user gave
    input_model          text NOT NULL,
    registration_number  bigint REFERENCES appliance_model,  -- null when nothing matched
    match_kind           text NOT NULL CHECK (match_kind IN ('exact', 'close', 'weak', 'none')),
    score                double precision CHECK (score BETWEEN 0 AND 1),
    quantity             smallint NOT NULL DEFAULT 1 CHECK (quantity >= 1),
    matched_at           timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS user_appliance_user ON user_appliance (user_id);

-- The name the user gives the appliance ("Máquina da cozinha").
-- Null = not named: the app shows the brand and model.
ALTER TABLE user_appliance ADD COLUMN IF NOT EXISTS name text CHECK (btrim(name) <> '');

-- How many times a week it runs; the weekly selection refuses more. Null = no limit.
-- A removed appliance is kept: its past recommendations still count.
ALTER TABLE user_appliance ADD COLUMN IF NOT EXISTS removed_at timestamptz;

ALTER TABLE user_appliance ADD COLUMN IF NOT EXISTS uses_per_week smallint
    CHECK (uses_per_week BETWEEN 1 AND 7);


-- ============================================================ weekly plan

-- The days of the week each appliance should run: one row per appliance and day.
-- The week is the Monday of "day".
CREATE TABLE IF NOT EXISTS appliance_selection (
    user_appliance_id  bigint      NOT NULL REFERENCES user_appliance ON DELETE CASCADE,
    day                date        NOT NULL,
    selected_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_appliance_id, day)
);

-- When each selected appliance should run on a day, from the optimizer
-- (backend/app/optimizer.py). Hours are UTC: the cycle runs from start_hour:00
-- to end_hour:00. The appliance name is read from user_appliance, so a rename
-- shows everywhere. decided_at is null exactly while the status is pending.
CREATE TABLE IF NOT EXISTS recommendation (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_appliance_id  bigint           NOT NULL REFERENCES user_appliance ON DELETE CASCADE,
    day                date             NOT NULL,
    letter             char(1)          NOT NULL CHECK (letter ~ '^[A-Z]$'),  -- A, B, ... on the chart
    start_hour         smallint         NOT NULL CHECK (start_hour BETWEEN 0 AND 23),
    end_hour           smallint         NOT NULL CHECK (end_hour > start_hour AND end_hour <= 24),
    energy_kwh         double precision NOT NULL CHECK (energy_kwh >= 0),
    solar_share        double precision NOT NULL CHECK (solar_share BETWEEN 0 AND 1),
    forecast_run_at    timestamptz,     -- the solar_forecast run it used
    status             text             NOT NULL DEFAULT 'pending'
                                        CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at         timestamptz      NOT NULL DEFAULT now(),
    decided_at         timestamptz,
    UNIQUE (user_appliance_id, day),
    CHECK ((status = 'pending') = (decided_at IS NULL))
);

-- 'skipped': the client did not run the machine that day.
ALTER TABLE recommendation DROP CONSTRAINT IF EXISTS recommendation_status_check;
ALTER TABLE recommendation ADD CONSTRAINT recommendation_status_check
    CHECK (status IN ('pending', 'accepted', 'rejected', 'skipped'));

-- The newest forecast the client answered about (keep or change the hours).
-- forecast_run_at stays the run the hours came from.
ALTER TABLE recommendation ADD COLUMN IF NOT EXISTS seen_forecast_run_at timestamptz;


-- ============================================================ databases created before 2026-12

-- CREATE TABLE IF NOT EXISTS does not change a table that already exists, so
-- the foreign keys added in 2026-12 are added here, with the names PostgreSQL
-- gives the ones written above. NOT VALID: new rows are checked, the rows
-- already saved are not (run ALTER TABLE ... VALIDATE CONSTRAINT to check them).
-- The type CHECKs they replace are dropped: a new type is now a row of appliance_type.
DO $$
DECLARE
    fk record;
BEGIN
    FOR fk IN
        SELECT * FROM (VALUES
            ('solar_forecast',     'user_id',             'installation'),
            ('solar_actual',       'user_id',             'installation'),
            ('consumption_actual', 'user_id',             'app_user'),
            ('appliance_model',    'appliance_type',      'appliance_type'),
            ('user_appliance',     'user_id',             'app_user'),
            ('user_appliance',     'appliance_type',      'appliance_type')
        ) AS t (tab, col, parent)
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = fk.tab::regclass AND conname = fk.tab || '_' || fk.col || '_fkey'
        ) THEN
            EXECUTE format(
                'ALTER TABLE %I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES %I %s NOT VALID',
                fk.tab, fk.tab || '_' || fk.col || '_fkey', fk.col, fk.parent,
                CASE WHEN fk.col = 'user_id' THEN 'ON DELETE CASCADE' ELSE '' END);
        END IF;
    END LOOP;

    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid = 'appliance_model'::regclass
                 AND conname = 'appliance_model_appliance_type_check') THEN
        ALTER TABLE appliance_model DROP CONSTRAINT appliance_model_appliance_type_check;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid = 'user_appliance'::regclass
                 AND conname = 'user_appliance_appliance_type_check') THEN
        ALTER TABLE user_appliance DROP CONSTRAINT user_appliance_appliance_type_check;
    END IF;
END $$;
