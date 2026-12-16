"""What the web API reads from and writes to the database (database/schema.sql).

Every function takes an open connection (see db.py) and the user_id of who
is logged in, so one user never sees another's rows. The endpoints in
main.py only check the input and turn the answers into HTTP.

user_id is the internal id every table uses (e.g. demo_coimbra); username is
only what the user types to log in (e.g. demo).
"""
import hashlib
import hmac
import os
import secrets
import uuid
from datetime import date, datetime

import psycopg

from api.appliances.match import normalize_model

SESSION_DAYS = 30

# scrypt settings for new passwords. Each hash keeps its own, so changing
# these does not break the passwords already saved.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 16384, 8, 1


class UsernameTaken(Exception):
    pass


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    """scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>, the format of app_user.password_hash."""
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                            p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    """True if ``password`` gives the hash ``stored``."""
    try:
        scheme, n, r, p, salt, expected = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r),
                            p=int(p), dklen=32)
    # compare_digest takes the same time wherever the first difference is.
    return hmac.compare_digest(digest.hex(), expected)


# ---------------------------------------------------------------- accounts and sessions

def create_user(conn, username: str, password: str, name: str) -> str:
    """Create an account; returns its user_id. Raises UsernameTaken."""
    user_id = uuid.uuid4().hex
    try:
        conn.execute(
            "INSERT INTO app_user (user_id, username, name, password_hash) VALUES (%s, %s, %s, %s)",
            (user_id, username, name, hash_password(password)),
        )
    except psycopg.errors.UniqueViolation as error:
        raise UsernameTaken(username) from error
    return user_id


def authenticate(conn, username: str, password: str) -> str | None:
    """The user_id of ``username`` if ``password`` is right, else None."""
    row = conn.execute(
        "SELECT user_id, password_hash FROM app_user WHERE username = %s", (username,)
    ).fetchone()
    if row is None or not check_password(password, row["password_hash"]):
        return None
    return row["user_id"]


def create_session(conn, user_id: str) -> str:
    """Open a session for ``user_id``; returns its token. Clears expired sessions."""
    token = secrets.token_urlsafe(32)
    with conn.transaction():
        conn.execute("DELETE FROM user_session WHERE expires_at <= now()")
        conn.execute(
            "INSERT INTO user_session (token, user_id, expires_at) "
            "VALUES (%s, %s, now() + make_interval(days => %s))",
            (token, user_id, SESSION_DAYS),
        )
    return token


def session_user(conn, token: str) -> str | None:
    """The user_id of a session that has not expired, else None."""
    row = conn.execute(
        "SELECT user_id FROM user_session WHERE token = %s AND expires_at > now()", (token,)
    ).fetchone()
    return row["user_id"] if row else None


def delete_session(conn, token: str) -> None:
    conn.execute("DELETE FROM user_session WHERE token = %s", (token,))


# ---------------------------------------------------------------- profile

def public_user(conn, user_id: str) -> dict:
    """What the app shows of a user: name, tariff and installation (None if not set)."""
    row = conn.execute(
        "SELECT a.username, a.name, a.tariff_eur_kwh, i.user_id AS installation_user, "
        "i.latitude, i.longitude, i.tilt, i.azimuth, i.kwp "
        "FROM app_user a LEFT JOIN installation i USING (user_id) "
        "WHERE a.user_id = %s",
        (user_id,),
    ).fetchone()
    installation = None
    if row["installation_user"] is not None:
        installation = {"user_id": user_id,
                        **{k: row[k] for k in ("latitude", "longitude", "tilt", "azimuth", "kwp")}}
    return {
        "username": row["username"],
        "name": row["name"],
        "tariff_eur_kwh": row["tariff_eur_kwh"],
        "installation": installation,
    }


def tariff(conn, user_id: str) -> float | None:
    row = conn.execute("SELECT tariff_eur_kwh FROM app_user WHERE user_id = %s", (user_id,)).fetchone()
    return row["tariff_eur_kwh"] if row else None


def set_tariff(conn, user_id: str, tariff_eur_kwh: float | None) -> None:
    conn.execute("UPDATE app_user SET tariff_eur_kwh = %s WHERE user_id = %s",
                 (tariff_eur_kwh, user_id))


# ---------------------------------------------------------------- appliance catalogue

SEARCH_LIMIT = 10


def search_catalogue(conn, query: str, appliance_type: str | None = None,
                     limit: int = SEARCH_LIMIT) -> list[dict]:
    """Catalogue models whose brand + model contain every word of ``query``.

    ``appliance_type``: only that type, and then ``query`` may be empty (browse
    it all). A machine to schedule without its kWh or minutes per cycle is left
    out, so none of them is ever guessed.

    Words are compared like match.py compares models: uppercase letters and
    digits only, so "bosch sms-4" finds "Bosch SMS4HTI45E". Models whose name
    is exactly one of the words come first, then the schedulable types.
    """
    words = [key for key in (normalize_model(word) for word in query.split()) if key]
    if not words and not appliance_type:
        return []
    # The keys only hold A-Z and 0-9, so they need no escaping inside LIKE.
    conditions = ["upper(replace(m.brand_key, ' ', '')) || m.model_key LIKE %s"] * len(words)
    params = [f"%{word}%" for word in words]
    if appliance_type:
        conditions.append("m.appliance_type = %s")
        params.append(appliance_type)
    conditions.append("(NOT t.schedulable OR "
                      "(m.energy_kwh_cycle IS NOT NULL AND m.programme_minutes IS NOT NULL))")
    return conn.execute(
        "SELECT m.registration_number, m.appliance_type, m.brand, m.model_identifier, "
        "m.energy_class, m.energy_kwh_cycle, m.programme_minutes, "
        "t.label AS type_label, t.schedulable "
        "FROM appliance_model m JOIN appliance_type t ON t.appliance_type = m.appliance_type "
        f"WHERE {' AND '.join(conditions)} "
        "ORDER BY (m.model_key = ANY(%s)) DESC, t.schedulable DESC, m.brand, m.model_identifier, "
        "m.registration_number LIMIT %s",
        (*params, words, limit),
    ).fetchall()


# ---------------------------------------------------------------- the user's appliances

# One user appliance as the app shows it. Rows added by match.py may have no
# catalogue model (match_kind 'none'): brand and model are then what the user typed.
# name is the user's name for it, or brand + model when not named.
_APPLIANCE = """
    SELECT u.id, u.registration_number, u.appliance_type,
           t.label AS type_label, t.schedulable,
           coalesce(m.brand, u.input_brand) AS brand,
           coalesce(m.model_identifier, u.input_model) AS model_identifier,
           m.energy_class, m.energy_kwh_cycle, m.programme_minutes,
           coalesce(u.name, coalesce(m.brand, u.input_brand) || ' '
                            || coalesce(m.model_identifier, u.input_model)) AS name,
           u.matched_at AS added_at, u.uses_per_week
    FROM user_appliance u
    JOIN appliance_type t ON t.appliance_type = u.appliance_type
    LEFT JOIN appliance_model m ON m.registration_number = u.registration_number
    WHERE u.removed_at IS NULL
"""


def list_appliances(conn, user_id: str) -> list[dict]:
    """The appliances of ``user_id``, oldest first."""
    return conn.execute(_APPLIANCE + "AND u.user_id = %s ORDER BY u.id", (user_id,)).fetchall()


def get_appliance(conn, user_id: str, appliance_id: int) -> dict | None:
    """One appliance of ``user_id``; None if it does not exist or is someone else's."""
    return conn.execute(_APPLIANCE + "AND u.user_id = %s AND u.id = %s",
                        (user_id, appliance_id)).fetchone()


def add_appliance(conn, user_id: str, registration_number: int, name: str | None = None) -> dict | None:
    """Give ``user_id`` the catalogue model ``registration_number``; None if it is not in the catalogue.

    The user picked the model from the catalogue, so it is an exact match.
    A blank name is saved as NULL (not named).
    """
    row = conn.execute(
        "INSERT INTO user_appliance (user_id, appliance_type, input_brand, input_model, "
        "registration_number, match_kind, score, matched_at, name) "
        "SELECT %s, appliance_type, brand, model_identifier, registration_number, "
        "'exact', 1, now(), nullif(btrim(%s), '') "
        "FROM appliance_model WHERE registration_number = %s "
        "RETURNING id",
        (user_id, name, registration_number),
    ).fetchone()
    return get_appliance(conn, user_id, row["id"]) if row else None


def rename_appliance(conn, user_id: str, appliance_id: int, name: str) -> dict | None:
    """Change the name of one appliance of ``user_id``; None if it is not theirs."""
    row = conn.execute(
        "UPDATE user_appliance SET name = nullif(btrim(%s), '') "
        "WHERE id = %s AND user_id = %s AND removed_at IS NULL RETURNING id",
        (name, appliance_id, user_id),
    ).fetchone()
    return get_appliance(conn, user_id, appliance_id) if row else None


def set_uses_per_week(conn, user_id: str, appliance_id: int, uses: int | None) -> dict | None:
    """How many times a week the appliance runs (None = no limit); None if it is not theirs."""
    conn.execute("UPDATE user_appliance SET uses_per_week = %s WHERE id = %s AND user_id = %s",
                 (uses, appliance_id, user_id))
    return get_appliance(conn, user_id, appliance_id)


def remove_appliance(conn, user_id: str, appliance_id: int, today: date, first_hour: int) -> bool:
    """Take one appliance away from ``user_id``; False if it is not theirs.

    The row stays, so past days keep their recommendations and numbers. What has
    not started yet (from ``first_hour`` of ``today`` on) is forgotten.
    """
    with conn.transaction():
        row = conn.execute(
            "UPDATE user_appliance SET removed_at = now() "
            "WHERE id = %s AND user_id = %s AND removed_at IS NULL RETURNING id",
            (appliance_id, user_id),
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "DELETE FROM recommendation WHERE user_appliance_id = %s "
            "AND (day > %s OR (day = %s AND start_hour >= %s))",
            (appliance_id, today, today, first_hour),
        )
        conn.execute(
            "DELETE FROM appliance_selection s WHERE s.user_appliance_id = %s AND s.day >= %s "
            "AND NOT EXISTS (SELECT 1 FROM recommendation r "
            "WHERE r.user_appliance_id = s.user_appliance_id AND r.day = s.day)",
            (appliance_id, today),
        )
    return True


# ---------------------------------------------------------------- weekly selection

def get_selection(conn, user_id: str, first_day: date, last_day: date) -> list[dict]:
    """The days each appliance of ``user_id`` should run, from ``first_day`` to ``last_day``.

    [{user_appliance_id, days: ["YYYY-MM-DD", ...]}], by appliance; only
    appliances with at least one day.
    """
    rows = conn.execute(
        "SELECT s.user_appliance_id, array_agg(s.day ORDER BY s.day) AS days "
        "FROM appliance_selection s JOIN user_appliance u ON u.id = s.user_appliance_id "
        "WHERE u.user_id = %s AND s.day BETWEEN %s AND %s "
        "GROUP BY s.user_appliance_id ORDER BY s.user_appliance_id",
        (user_id, first_day, last_day),
    ).fetchall()
    return [{"user_appliance_id": row["user_appliance_id"],
             "days": [day.isoformat() for day in row["days"]]} for row in rows]


def set_selection(conn, user_id: str, first_day: date, last_day: date, items: list[dict]) -> None:
    """Replace the selection of ``user_id`` from ``first_day`` to ``last_day``.

    ``items``: [{user_appliance_id, days: [date, ...]}]; the appliances must be
    the user's (checked by the caller). Days outside the range are kept.
    """
    with conn.transaction():
        conn.execute(
            "DELETE FROM appliance_selection s USING user_appliance u "
            "WHERE s.user_appliance_id = u.id AND u.user_id = %s AND s.day BETWEEN %s AND %s",
            (user_id, first_day, last_day),
        )
        rows = [(item["user_appliance_id"], day) for item in items for day in item["days"]]
        if rows:
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO appliance_selection (user_appliance_id, day) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    rows,
                )


# ---------------------------------------------------------------- recommendations

# One recommendation as the app shows it. appliance is the appliance's current
# name, so a rename shows here too. appliance_type says which simulated meter
# column an accepted cycle replaces (dummy.consumption_kwh).
_RECOMMENDATION = """
    SELECT r.id, r.day AS date, r.user_appliance_id, r.letter,
           coalesce(u.name, coalesce(m.brand, u.input_brand) || ' '
                            || coalesce(m.model_identifier, u.input_model)) AS appliance,
           t.label AS type_label, u.appliance_type,
           r.start_hour, r.end_hour, r.energy_kwh, r.solar_share, r.status,
           r.forecast_run_at, r.seen_forecast_run_at
    FROM recommendation r
    JOIN user_appliance u ON u.id = r.user_appliance_id
    JOIN appliance_type t ON t.appliance_type = u.appliance_type
    LEFT JOIN appliance_model m ON m.registration_number = u.registration_number
"""


def get_recommendations(conn, user_id: str, first_day: date, last_day: date,
                        status: str | None = None) -> list[dict]:
    """The recommendations of ``user_id`` from ``first_day`` to ``last_day``, by day and hour.

    ``status``: only those with that status (e.g. 'accepted'); None for all.
    """
    return conn.execute(
        _RECOMMENDATION
        + "WHERE u.user_id = %s AND r.day BETWEEN %s AND %s "
          "AND (%s::text IS NULL OR r.status = %s::text) "
          "ORDER BY r.day, r.start_hour, r.letter",
        (user_id, first_day, last_day, status, status),
    ).fetchall()


def get_recommendation(conn, user_id: str, rec_id: int) -> dict | None:
    """One recommendation of ``user_id``; None if it does not exist or is someone else's."""
    return conn.execute(_RECOMMENDATION + "WHERE r.id = %s AND u.user_id = %s",
                        (rec_id, user_id)).fetchone()


def replace_day_recommendations(conn, user_id: str, day: date, recommendations: list[dict],
                                forecast_run_at: datetime | None = None, first_hour: int = 0) -> None:
    """Replace the recommendations of ``user_id`` on ``day``, decided or not.

    Those that start before ``first_hour`` (already gone) and the skipped ones are kept.

    ``recommendations`` as optimize_day gives them. One that is already
    accepted or rejected (the demo history) is saved as decided now.
    """
    with conn.transaction():
        conn.execute(
            "DELETE FROM recommendation r USING user_appliance u "
            "WHERE r.user_appliance_id = u.id AND u.user_id = %s AND r.day = %s "
            "AND r.start_hour >= %s AND r.status <> 'skipped'",
            (user_id, day, first_hour),
        )
        for rec in recommendations:
            conn.execute(
                "INSERT INTO recommendation (user_appliance_id, day, letter, start_hour, end_hour, "
                "energy_kwh, solar_share, forecast_run_at, status, decided_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "        CASE WHEN %s::text = 'pending' THEN NULL ELSE now() END)",
                (rec["user_appliance_id"], day, rec["letter"], rec["start_hour"], rec["end_hour"],
                 rec["energy_kwh"], rec["solar_share"], forecast_run_at, rec["status"], rec["status"]),
            )


def follow_forecast(conn, rec_id: int, forecast_run_at: datetime, new: dict | None = None) -> None:
    """Note that the newer forecast was seen; with ``new``, move the cycle to its hours.

    Only then does forecast_run_at change: it is the run the hours came from.

    ``rec_id`` must be the user's (checked by the caller).
    """
    conn.execute("UPDATE recommendation SET seen_forecast_run_at = %s WHERE id = %s", (forecast_run_at, rec_id))
    if new:
        conn.execute("UPDATE recommendation SET start_hour = %s, end_hour = %s, solar_share = %s, "
                     "forecast_run_at = %s WHERE id = %s",
                     (new["start_hour"], new["end_hour"], new["solar_share"], forecast_run_at, rec_id))


def decide(conn, user_id: str, rec_id: int, status: str) -> dict | None:
    """Accept or reject one recommendation of ``user_id``; None if it is not theirs."""
    row = conn.execute(
        "UPDATE recommendation r SET status = %s, decided_at = now() "
        "FROM user_appliance u "
        "WHERE r.id = %s AND r.user_appliance_id = u.id AND u.user_id = %s "
        "RETURNING r.id",
        (status, rec_id, user_id),
    ).fetchone()
    if row is None:
        return None
    return conn.execute(_RECOMMENDATION + "WHERE r.id = %s", (rec_id,)).fetchone()
