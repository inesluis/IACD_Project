"""PostgreSQL access for the machines shown in the web client."""

import os

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

from api.weather.db import ensure_schema

from . import dummy


class ApplianceStoreError(Exception):
    pass


def _connect():
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        raise ApplianceStoreError("DATABASE_URL is not set; configure .env to store machines.")
    try:
        conn = psycopg.connect(url)
        ensure_schema(conn)
        _seed_demo_catalogue_if_empty(conn)
        return conn
    except (psycopg.Error, ValueError) as error:
        raise ApplianceStoreError(f"Could not access the appliance database: {error}") from error


def _seed_demo_catalogue_if_empty(conn):
    """Keep the app usable with its bundled example models before EPREL sync."""
    if conn.execute("SELECT EXISTS (SELECT 1 FROM appliance_model LIMIT 1)").fetchone()[0]:
        return

    groups = {
        "maq_lavar": "washingmachines2019",
        "maq_secar": "tumbledryers20232534",
        "maq_loica": "dishwashers2019",
        "maq_lavar_secar": "washerdriers2019",
        "frigorifico": "refrigeratingappliances2019",
        "forno": "ovens",
        "exaustor": "rangehoods",
        "ecra": "electronicdisplays",
        "ar_condicionado": "airconditioners",
        "termoacumulador": "waterheaters",
        "deposito_agua_quente": "hotwaterstoragetanks",
        "aquecedor": "localspaceheaters",
        "lampada": "lamps",
    }
    with conn.transaction():
        for model in dummy.CATALOGUE:
            brand = model["brand"]
            identifier = model["model_identifier"]
            conn.execute(
                "INSERT INTO appliance_model (registration_number, product_group, appliance_type, "
                "brand, brand_key, model_identifier, model_key, energy_class, energy_kwh_cycle, "
                "programme_minutes, raw, fetched_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now()) "
                "ON CONFLICT (registration_number) DO NOTHING",
                (model["registration_number"], groups[model["appliance_type"]],
                 model["appliance_type"], brand, brand.casefold(), identifier,
                 "".join(char for char in identifier.upper() if char.isalnum()),
                 model["energy_class"], model["energy_kwh_cycle"],
                 model["programme_minutes"], Jsonb({**model, "demo_catalogue": True})),
            )


def search(query: str, limit: int = 10) -> list[dict]:
    words = query.lower().split()
    if not words:
        return []
    conditions = " AND ".join("(brand ILIKE %s OR model_identifier ILIKE %s)" for _ in words)
    params = [pattern for word in words for pattern in (f"%{word}%", f"%{word}%")]
    params.append(limit)
    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT registration_number, appliance_type, brand, model_identifier, energy_class, "
                "energy_kwh_cycle, programme_minutes FROM appliance_model WHERE " + conditions +
                " ORDER BY brand, model_identifier LIMIT %s",
                params,
            ).fetchall()
    except psycopg.Error as error:
        raise ApplianceStoreError(f"Could not search the appliance catalogue: {error}") from error
    return [_catalogue_item(row) for row in rows]


def list_for_user(username: str) -> list[dict]:
    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT u.id, u.registration_number, u.appliance_type, u.name, u.input_brand, "
                "u.input_model, m.brand, m.model_identifier, m.energy_class, m.energy_kwh_cycle, "
                "m.programme_minutes FROM user_appliance u "
                "LEFT JOIN appliance_model m USING (registration_number) "
                "WHERE u.user_id = %s ORDER BY u.id",
                (username,),
            ).fetchall()
    except psycopg.Error as error:
        raise ApplianceStoreError(f"Could not load your machines: {error}") from error
    return [_user_item(row) for row in rows]


def add_for_user(username: str, registration_number: int, name: str | None) -> dict | None:
    try:
        with _connect() as conn:
            with conn.transaction():
                model = conn.execute(
                    "SELECT appliance_type, brand, model_identifier FROM appliance_model "
                    "WHERE registration_number = %s",
                    (registration_number,),
                ).fetchone()
                if model is None:
                    return None
                appliance_type, brand, model_identifier = model
                display_name = (name or f"{brand} {model_identifier}").strip()
                row = conn.execute(
                    "INSERT INTO user_appliance (user_id, appliance_type, input_brand, input_model, name, "
                    "registration_number, match_kind, score, quantity, matched_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'exact', 1, 1, now()) "
                    "RETURNING id, registration_number, appliance_type, name, input_brand, input_model",
                    (username, appliance_type, brand, model_identifier, display_name, registration_number),
                ).fetchone()
                return _user_item((*row, brand, model_identifier,
                                   *_model_details(conn, registration_number)))
    except psycopg.Error as error:
        raise ApplianceStoreError(f"Could not save your machine: {error}") from error


def rename_for_user(username: str, appliance_id: int, name: str) -> dict | None:
    try:
        with _connect() as conn:
            row = conn.execute(
                "UPDATE user_appliance SET name = %s WHERE id = %s AND user_id = %s "
                "RETURNING id, registration_number, appliance_type, name, input_brand, input_model",
                (name.strip(), appliance_id, username),
            ).fetchone()
            if row is None:
                return None
            details = conn.execute(
                "SELECT brand, model_identifier, energy_class, energy_kwh_cycle, programme_minutes "
                "FROM appliance_model WHERE registration_number = %s",
                (row[1],),
            ).fetchone()
    except psycopg.Error as error:
        raise ApplianceStoreError(f"Could not rename your machine: {error}") from error
    if details is None:
        return None
    return _user_item((*row, *details))


def _model_details(conn, registration_number):
    return conn.execute(
        "SELECT energy_class, energy_kwh_cycle, programme_minutes FROM appliance_model "
        "WHERE registration_number = %s",
        (registration_number,),
    ).fetchone()


def _catalogue_item(row):
    registration_number, appliance_type, brand, model_identifier, energy_class, energy, minutes = row
    return {
        "registration_number": registration_number,
        "appliance_type": appliance_type,
        "brand": brand,
        "model_identifier": model_identifier,
        "energy_class": energy_class,
        "energy_kwh_cycle": energy,
        "programme_minutes": minutes,
        "type_label": dummy.TYPE_LABELS[appliance_type],
        "schedulable": appliance_type in dummy.SCHEDULABLE_TYPES,
    }


def _user_item(row):
    appliance_id, registration_number, appliance_type, name, input_brand, input_model, brand, model_identifier, energy_class, energy, minutes = row
    brand = brand or input_brand
    model_identifier = model_identifier or input_model
    return {
        "id": appliance_id,
        "registration_number": registration_number,
        "appliance_type": appliance_type,
        "brand": brand,
        "model_identifier": model_identifier,
        "name": name or f"{brand} {model_identifier}",
        "energy_class": energy_class,
        "energy_kwh_cycle": energy,
        "programme_minutes": minutes,
        "type_label": dummy.TYPE_LABELS[appliance_type],
        "schedulable": appliance_type in dummy.SCHEDULABLE_TYPES,
    }
