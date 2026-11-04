"""PostgreSQL engine (psycopg 3). psycopg is imported lazily, so the app runs without it."""
from __future__ import annotations

import datetime
import ipaddress
import json
import re
import uuid
from dataclasses import dataclass, field

from sql_runner import APP_NAME, Batch, MessageEvent, ResultSetEvent

_DOLLAR = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")
_DIRECTIVE = re.compile(r"^\s*--\s*mesr:\s*(whole-script|statement-by-statement)\s*$", re.IGNORECASE)
_GO_LINE = re.compile(r"^\s*GO(\s+\d+)?\s*$", re.IGNORECASE | re.MULTILINE)
_USE_LINE = re.compile(r"^\s*USE\s+\S", re.IGNORECASE | re.MULTILINE)
DIRECTIVE_LINES = 5
MODE_TEXT = {"whole": "whole script (one transaction)", "statement": "statement by statement"}
WHOLE_MODE_NOTE = (
    "In whole-script mode the script runs as one transaction: changes made before the error were rolled back "
    "(unless the script committed explicitly). Retry is safe."
)
TRANSACTION_ROLLED_BACK_NOTE = (
    "The failed statement was inside an explicit transaction (BEGIN): that transaction was rolled back. "
    "Statements before the BEGIN were already applied. Retry runs the whole script again from statement 1."
)
STATEMENT_MODE_NOTE = (
    "Statements before the failed one were already applied (statement-by-statement mode). "
    "Retry runs the whole script again from statement 1."
)
DESCRIBE_SQL = (
    "SELECT inet_server_addr()::text, inet_server_port(), current_database(), current_user, "
    "current_setting('server_version')"
)
_OPEN_TRANSACTION = {"INTRANS", "INERROR"}
_AS_TEXT = (uuid.UUID, datetime.timedelta, ipaddress.IPv4Address, ipaddress.IPv6Address,
            ipaddress.IPv4Network, ipaddress.IPv6Network)


class ScriptError(ValueError):
    """The script cannot be sent to PostgreSQL as it is (e.g. psql meta-commands)."""

    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line = line


def script_mode_directive(text: str) -> str | None:
    """"statement" / "whole" from a `-- mesr: …` line within the first lines, else None."""
    for line in _normalized(text).split("\n")[:DIRECTIVE_LINES]:
        m = _DIRECTIVE.match(line)
        if m:
            return "statement" if m.group(1).lower().startswith("statement") else "whole"
    return None


def _normalized(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _scan(text: str):
    """Yield (code_start, end, code_line) per statement that has code, splitting on ';' outside
    strings, identifiers, dollar quotes and comments. Raise ScriptError on psql meta-commands."""
    i, n, line = 0, len(text), 1
    seg_start, has_code, code_line, code_pos, at_line_start = 0, False, 1, 0, True
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "\n":
            line += 1
            at_line_start = True
            i += 1
            continue
        if c in " \t":
            i += 1
            continue
        if at_line_start:
            at_line_start = False
            if c == "\\":
                raise ScriptError(line, f"psql meta-command {text[i:].split(None, 1)[0]} is not supported")
        if c == "-" and nxt == "-":  # line comment
            end = text.find("\n", i)
            i = n if end == -1 else end
            continue
        if c == "/" and nxt == "*":  # block comment, nests in PostgreSQL
            depth, i = 1, i + 2
            while i < n and depth:
                if text.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    line += text[i] == "\n"
                    i += 1
            continue
        if c == ";":
            if has_code:
                yield code_pos, i, code_line
            seg_start, has_code = i + 1, False
            i += 1
            continue
        if not has_code:
            has_code, code_line, code_pos = True, line, i
        if c == "'":
            escapes = i > 0 and text[i - 1] in "eE" and not (i > 1 and _is_word_char(text[i - 2]))
            i += 1
            while i < n:
                ch = text[i]
                if escapes and ch == "\\":
                    line += text[i + 1:i + 2] == "\n"
                    i += 2
                    continue
                if ch == "'":
                    if text[i + 1:i + 2] == "'":
                        i += 2
                        continue
                    break
                line += ch == "\n"
                i += 1
            i += 1
            continue
        if c == '"':
            end = text.find('"', i + 1)
            end = n - 1 if end == -1 else end
            line += text.count("\n", i, end)
            i = end + 1
            continue
        if c == "$" and not (i > 0 and _is_word_char(text[i - 1])):
            m = _DOLLAR.match(text, i)
            if m:
                close = text.find(m.group(0), m.end())
                stop = n if close == -1 else close + len(m.group(0))
                line += text.count("\n", i, stop)
                i = stop
                continue
        i += 1
    if has_code:
        yield code_pos, n, code_line


def split_statements(text: str) -> list[Batch]:
    """One batch per statement (statement-by-statement mode), each with its starting file line."""
    norm = _normalized(text)
    batches: list[Batch] = []
    for start, end, code_line in _scan(norm):
        batches.append(Batch(len(batches) + 1, norm[start:end].strip(), code_line))
    return batches


def whole_batch(text: str) -> list[Batch]:
    """The whole script as one batch (whole-script mode); [] when there is no code."""
    norm = _normalized(text)
    if not list(_scan(norm)):  # also rejects psql meta-commands
        return []
    first_line = norm.count("\n", 0, len(norm) - len(norm.lstrip())) + 1
    return [Batch(1, norm.strip(), first_line)]


def available() -> bool:
    try:
        import psycopg  # noqa: F401
    except ImportError:
        return False
    return True


_TEXT_TYPES = ("date", "time", "timetz", "timestamp", "timestamptz", "interval")


def _register_text_loaders(conn) -> None:
    """Show date/time values as PostgreSQL prints them. Python's types cannot hold 'infinity', BC dates
    or years past 9999, and a failed load must never make a completed script look failed."""
    adapters = getattr(conn, "adapters", None)
    if adapters is None:
        return
    from psycopg.types.string import TextLoader

    for name in _TEXT_TYPES:
        adapters.register_loader(name, TextLoader)


def pg_cell(value):
    """PostgreSQL values the shared format_cell does not know: booleans, JSON, arrays, uuid, inet, interval."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str, ensure_ascii=False)
    if isinstance(value, _AS_TEXT):
        return str(value)
    if isinstance(value, memoryview):
        return bytes(value)
    return value


def _rows_text(n: int) -> str:
    return "(1 row)" if n == 1 else f"({n} rows)"


@dataclass
class PgSession:
    conn: object
    cursor: object
    env_name: str = ""
    batch: int = 0
    sink: object = field(default=None, repr=False)

    def notice(self, diag) -> None:
        if self.sink is not None:
            self.sink(MessageEvent(self.env_name, self.batch, f"{diag.severity}: {diag.message_primary}"))


class _Canceller:
    """What CancelToken calls on Stop: cancels the running statement from another thread."""

    def __init__(self, conn):
        self._conn = conn

    def cancel(self):
        self._conn.cancel_safe()


class PostgresEngine:
    name, label, short = "postgresql", "PostgreSQL", "PG"

    def connect(self, config, env, password, login_timeout=None):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("psycopg is not installed: pip install -r requirements.txt") from exc
        conn = psycopg.connect(
            host=env.server, port=env.port, dbname=env.database, user=env.user, password=password or "",
            sslmode=env.sslmode, autocommit=True, connect_timeout=login_timeout or 15,
            application_name=APP_NAME,
        )
        _register_text_loaders(conn)
        if config.query_timeout_sec:
            # Not via the `options` startup parameter: PgBouncer and RDS Proxy reject it.
            conn.execute(f"SET statement_timeout = {int(config.query_timeout_sec) * 1000}")
        return conn

    def start(self, conn, token):
        session = PgSession(conn, conn.cursor())
        conn.add_notice_handler(session.notice)
        token.attach(_Canceller(conn))
        return session

    def execute(self, env_name, batch, session, sink):
        session.env_name, session.batch, session.sink = env_name, batch.number, sink
        cur = session.cursor
        cur.execute(batch.text)  # server errors raise here: the batch did not complete
        index = 0
        try:
            while True:
                if cur.description:
                    columns = [c.name for c in cur.description]
                    rows = [tuple(pg_cell(v) for v in row) for row in cur.fetchall()]
                    index += 1
                    sink(ResultSetEvent(env_name, batch.number, index, columns, rows))
                    sink(MessageEvent(env_name, batch.number, _rows_text(len(rows))))
                elif cur.statusmessage:
                    sink(MessageEvent(env_name, batch.number, cur.statusmessage))
                if not cur.nextset():
                    break
        except Exception as exc:  # client-side: the server already completed (and committed) the batch
            sink(MessageEvent(
                env_name, batch.number,
                f"A result could not be displayed ({exc}). The statements themselves completed on the server.",
            ))

    def error_info(self, exc, batch):
        diag = getattr(exc, "diag", None)
        primary = getattr(diag, "message_primary", None) if diag is not None else None
        if not primary:
            return str(exc).strip() or exc.__class__.__name__, batch.start_line
        sqlstate = getattr(diag, "sqlstate", None) or getattr(exc, "sqlstate", None)
        text = f"{sqlstate}: {primary}" if sqlstate else primary
        if getattr(diag, "message_detail", None):
            text += f"\nDETAIL: {diag.message_detail}"
        if getattr(diag, "message_hint", None):
            text += f"\nHINT: {diag.message_hint}"
        line = batch.start_line
        position = str(getattr(diag, "statement_position", "") or "")
        if position.isdigit() and 1 <= int(position) <= len(batch.text) + 1:
            line = batch.start_line + batch.text.count("\n", 0, int(position) - 1)
        return text, line

    def failure_note(self, mode, session=None):
        if mode == "whole":
            return WHOLE_MODE_NOTE
        if session is not None:
            try:
                if self.open_transactions(session):
                    self.rollback(session)
                    return TRANSACTION_ROLLED_BACK_NOTE
            except Exception:
                pass
        return STATEMENT_MODE_NOTE

    def open_transactions(self, session):
        status = session.conn.info.transaction_status
        return 1 if getattr(status, "name", str(status)) in _OPEN_TRANSACTION else 0

    def rollback(self, session):
        session.cursor.execute("ROLLBACK")

    def describe(self, session):
        session.cursor.execute(DESCRIBE_SQL)
        addr, port, database, login, version = session.cursor.fetchall()[0]
        host = (addr or "").split("/")[0] or "local socket"
        return f"server {host}:{port}, database {database}, login {login}, PostgreSQL {version}"

    def split(self, text, mode="whole"):
        return split_statements(text) if mode == "statement" else whole_batch(text)

    def foreign_syntax(self, text):
        if _GO_LINE.search(text) or _USE_LINE.search(text):
            return "This script looks like MS SQL (GO or USE lines)."
        return None

    def is_login_failure(self, exc):
        # Auth errors raised while connecting carry no SQLSTATE in psycopg, only the server's FATAL text.
        if getattr(exc, "sqlstate", None) in ("28P01", "28000"):
            return True
        text = str(exc).lower()
        return "password authentication failed" in text or "no password supplied" in text
