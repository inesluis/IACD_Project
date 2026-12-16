"""The web API's connection to PostgreSQL (DATABASE_URL in .env).

Each request that needs the database gets its own connection:

    @app.get(...)
    def endpoint(conn=Depends(get_conn)): ...

The connection is in autocommit, like the pipelines' (api/weather/db.py):
every statement is saved at once, and "with conn.transaction():" groups
several into one. Rows come back as dicts, ready to be returned as JSON.
"""
import psycopg
from dotenv import load_dotenv
from fastapi import HTTPException
from psycopg.rows import dict_row

from api.weather.db import connect, ensure_schema

load_dotenv()

# Shown with every 503. The fix depends on the mode (README, Database): the
# Supabase project paused, or the local db container not started.
NO_DATABASE = "Sem ligação à base de dados. Ela está a correr? (ver DATABASE_URL e o README, secção Database)"


def connect_dict() -> psycopg.Connection:
    """A new connection whose rows are dicts (outside a request, e.g. at start-up)."""
    conn = connect()
    conn.row_factory = dict_row
    return conn


def open_conn() -> psycopg.Connection:
    """connect_dict() for a request: raises HTTPException 503 if it fails."""
    try:
        return connect_dict()
    except (ValueError, psycopg.OperationalError) as error:  # no DATABASE_URL, or the database is down
        raise HTTPException(503, NO_DATABASE) from error


def get_conn():
    """FastAPI dependency: one connection for the request, closed at the end."""
    with open_conn() as conn:
        yield conn


def init_database() -> None:
    """Create the tables that are missing (database/schema.sql). Run at start-up."""
    with connect() as conn:
        ensure_schema(conn)
