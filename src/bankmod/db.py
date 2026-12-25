"""The connection to PostgreSQL and its schema."""

from __future__ import annotations

import os
from importlib import resources

import psycopg


def connect(purpose: str) -> psycopg.Connection:
    """Connect to DATABASE_URL, or to what the PG* variables of libpq say.

    The address is not a command line option, because everybody can read the arguments of a process.
    Every statement commits on its own; what belongs together uses conn.transaction().
    """
    return psycopg.connect(
        os.environ.get("DATABASE_URL", ""), autocommit=True, application_name=f"bankmod {purpose}"
    )


def init(conn: psycopg.Connection) -> None:
    schema = resources.files("bankmod").joinpath("schema.sql").read_text(encoding="utf-8")
    with conn.transaction():
        conn.execute(schema)
