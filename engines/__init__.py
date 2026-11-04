"""Database engines: one adapter per engine with the same interface (see engines/mssql.py)."""
from __future__ import annotations

import os

ENGINE_LABELS = {"mssql": "MS SQL", "postgresql": "PostgreSQL"}
ENGINE_SHORT = {"mssql": "MS", "postgresql": "PG"}

# PostgreSQL is on by default. Its driver psycopg is LGPL-3.0 and is used unmodified, as a regular dependency
# MESR_ENABLE_POSTGRES=0 switches it off, e.g. if that changes.
POSTGRES_ENABLED = os.environ.get("MESR_ENABLE_POSTGRES", "1") != "0"
POSTGRES_DISABLED_MESSAGE = "PostgreSQL support is disabled on this machine (MESR_ENABLE_POSTGRES=0)."


def available_engines() -> list[str]:
    return ["mssql"] + (["postgresql"] if POSTGRES_ENABLED else [])


def get_engine(name: str):
    if name == "postgresql":
        from engines.postgresql import PostgresEngine

        return PostgresEngine()
    from engines.mssql import MssqlEngine

    return MssqlEngine()


def open_connection(config, env, password=None, login_timeout=None):
    return get_engine(getattr(env, "engine", "mssql")).connect(config, env, password, login_timeout)
