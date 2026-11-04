"""MS SQL engine: delegates to the pyodbc code in sql_runner.py."""
from __future__ import annotations

import re

import sql_runner

_PG_HINTS = (re.compile(r"\$\$"), re.compile(r"\bRAISE\s+NOTICE\b", re.I), re.compile(r"\bLANGUAGE\s+plpgsql\b", re.I))


class MssqlEngine:
    name, label, short = "mssql", "MS SQL", "MS"

    def split(self, text, mode="whole"):
        return sql_runner.split_batches(text)

    def connect(self, config, env, password, login_timeout=None):
        return sql_runner.open_connection(config, env, password, login_timeout)

    def start(self, conn, token):
        cursor = conn.cursor()
        token.attach(cursor)
        return cursor

    def execute(self, env_name, batch, session, sink):
        sql_runner._execute_batch(env_name, batch, session, sink)

    def error_info(self, exc, batch):
        return sql_runner.error_text(exc), batch.start_line

    def failure_note(self, mode, session=None):
        return sql_runner.PARTIAL_BATCH_NOTE

    def open_transactions(self, session):
        session.execute(sql_runner.TRANCOUNT_SQL)
        return session.fetchone()[0]

    def rollback(self, session):
        session.execute("IF @@TRANCOUNT > 0 ROLLBACK")

    def describe(self, session):
        session.execute(sql_runner.CHECK_SQL)
        server, database, login, version = session.fetchall()[0]
        return f"server {server}, database {database}, login {login}, SQL Server {version}"

    def is_login_failure(self, exc):
        return sql_runner.is_login_failure(exc)

    def foreign_syntax(self, text):
        if any(p.search(text) for p in _PG_HINTS):
            return "This script looks like PostgreSQL ($$, RAISE NOTICE or plpgsql)."
        return None
