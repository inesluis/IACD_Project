"""PostgreSQL storage for generated appliance recommendations."""

import os
from datetime import date

import psycopg
from dotenv import load_dotenv


class RecommendationStoreError(Exception):
    pass


def _connect():
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RecommendationStoreError("DATABASE_URL is not set; configure .env to store recommendations.")
    try:
        conn = psycopg.connect(url)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recommendation (
                id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                username text NOT NULL,
                date date NOT NULL,
                user_appliance_id bigint NOT NULL,
                letter text NOT NULL,
                appliance text NOT NULL,
                type_label text NOT NULL,
                start_hour smallint NOT NULL CHECK (start_hour BETWEEN 0 AND 23),
                end_hour smallint NOT NULL CHECK (end_hour BETWEEN 1 AND 24 AND end_hour > start_hour),
                energy_kwh double precision NOT NULL CHECK (energy_kwh >= 0),
                solar_share double precision NOT NULL CHECK (solar_share BETWEEN 0 AND 1),
                status text NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected')),
                created_at timestamptz NOT NULL DEFAULT now(),
                UNIQUE (username, date, user_appliance_id)
            )
        """)
        return conn
    except psycopg.Error as error:
        raise RecommendationStoreError(f"Could not access recommendation database: {error}") from error


def for_day(username: str, day: date) -> list[dict]:
    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT id, username, date, user_appliance_id, letter, appliance, type_label, "
                "start_hour, end_hour, energy_kwh, solar_share, status "
                "FROM recommendation WHERE username = %s AND date = %s ORDER BY start_hour, letter",
                (username, day),
            ).fetchall()
    except psycopg.Error as error:
        raise RecommendationStoreError(f"Could not read recommendations: {error}") from error
    return [_as_dict(row) for row in rows]


def replace_day(username: str, day: date, recommendations: list[dict]) -> list[dict]:
    return replace_day_remainder(username, day, recommendations, [])


def replace_day_remainder(
    username: str,
    day: date,
    recommendations: list[dict],
    preserve_ids: list[int],
) -> list[dict]:
    """Replace generated rows while keeping recommendations the user committed to."""
    try:
        with _connect() as conn:
            with conn.transaction():
                conn.execute(
                    "DELETE FROM recommendation WHERE username = %s AND date = %s "
                    "AND NOT (id = ANY(%s))",
                    (username, day, preserve_ids),
                )
                for rec in recommendations:
                    conn.execute(
                        "INSERT INTO recommendation (username, date, user_appliance_id, letter, appliance, "
                        "type_label, start_hour, end_hour, energy_kwh, solar_share, status) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (username, day, rec["user_appliance_id"], rec["letter"], rec["appliance"],
                         rec["type_label"], rec["start_hour"], rec["end_hour"], rec["energy_kwh"],
                         rec["solar_share"], rec["status"]),
                    )
                rows = conn.execute(
                    "SELECT id, username, date, user_appliance_id, letter, appliance, type_label, "
                    "start_hour, end_hour, energy_kwh, solar_share, status "
                    "FROM recommendation WHERE username = %s AND date = %s ORDER BY start_hour, letter",
                    (username, day),
                ).fetchall()
                return [_as_dict(row) for row in rows]
    except psycopg.Error as error:
        raise RecommendationStoreError(f"Could not save recommendations: {error}") from error


def set_decision(rec_id: int, username: str, status: str) -> dict | None:
    try:
        with _connect() as conn:
            row = conn.execute(
                "UPDATE recommendation SET status = %s WHERE id = %s AND username = %s "
                "RETURNING id, username, date, user_appliance_id, letter, appliance, type_label, "
                "start_hour, end_hour, energy_kwh, solar_share, status",
                (status, rec_id, username),
            ).fetchone()
    except psycopg.Error as error:
        raise RecommendationStoreError(f"Could not update recommendation: {error}") from error
    return _as_dict(row) if row else None


def get(rec_id: int, username: str) -> dict | None:
    try:
        with _connect() as conn:
            row = conn.execute(
                "SELECT id, username, date, user_appliance_id, letter, appliance, type_label, "
                "start_hour, end_hour, energy_kwh, solar_share, status "
                "FROM recommendation WHERE id = %s AND username = %s",
                (rec_id, username),
            ).fetchone()
    except psycopg.Error as error:
        raise RecommendationStoreError(f"Could not read recommendation: {error}") from error
    return _as_dict(row) if row else None


def _as_dict(row):
    keys = ("id", "username", "date", "user_appliance_id", "letter", "appliance", "type_label",
            "start_hour", "end_hour", "energy_kwh", "solar_share", "status")
    result = dict(zip(keys, row))
    result["date"] = result["date"].isoformat()
    return result
