"""SQL Server execution: GO batch splitting, running batches, collecting output."""
from __future__ import annotations

import re
import struct
import threading
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from typing import TYPE_CHECKING, Callable

import platforms

if TYPE_CHECKING:
    from config import AppConfig, Environment

_GO_RE = re.compile(r"^\s*GO(?:\s+(\d+))?\s*(?:--.*)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Batch:
    number: int
    text: str
    start_line: int
    repeat: int = 1


def _scan(line: str, depth: int, quote: str | None) -> tuple[int, str | None]:
    """Carry block-comment depth and open-quote state across one line."""
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        nxt = line[i + 1] if i + 1 < n else ""
        if depth > 0:
            if c == "/" and nxt == "*":
                depth += 1
                i += 2
                continue
            if c == "*" and nxt == "/":
                depth -= 1
                i += 2
                continue
            i += 1
            continue
        if quote is not None:
            if quote == "]" and c == "]" and nxt == "]":
                i += 2
                continue
            if c == quote:
                quote = None  # a doubled '' closes and reopens: still correct
            i += 1
            continue
        if c == "-" and nxt == "-":
            break
        if c == "/" and nxt == "*":
            depth = 1
            i += 2
            continue
        if c in ("'", '"'):
            quote = c
        elif c == "[":
            quote = "]"
        i += 1
    return depth, quote


def split_batches(text: str) -> list[Batch]:
    """Split on lines holding only GO [n] (outside comments and strings), like SSMS."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw: list[tuple[list[str], int, int]] = []  # (lines, first line number, repeat)
    current: list[str] = []
    current_start = 1
    depth, quote = 0, None
    for line_no, line in enumerate(lines, start=1):
        if depth == 0 and quote is None:
            m = _GO_RE.match(line)
            if m:
                raw.append((current, current_start, max(1, int(m.group(1) or 1))))
                current, current_start = [], line_no + 1
                continue
        current.append(line)
        depth, quote = _scan(line, depth, quote)
    raw.append((current, current_start, 1))

    batches: list[Batch] = []
    for body, start, repeat in raw:
        while body and not body[0].strip():
            body = body[1:]
            start += 1
        while body and not body[-1].strip():
            body = body[:-1]
        if body:
            batches.append(Batch(len(batches) + 1, "\n".join(body), start, repeat))
    return batches


OK = "OK"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
SKIPPED = "SKIPPED"
NOT_RUN = "NOT_RUN"
RUNNING = "RUNNING"

NO_COLUMN_NAME = "(No column name)"
APP_NAME = "MultiEnvSqlRunner"
TRANCOUNT_SQL = "SELECT @@TRANCOUNT"
PARTIAL_BATCH_NOTE = (
    "Statements after the error in this batch may still have run (their output is not shown). "
    "Retry runs the whole script again from batch 1."
)
_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")


@dataclass(frozen=True)
class MessageEvent:
    env: str
    batch: int
    text: str


@dataclass(frozen=True)
class ResultSetEvent:
    env: str
    batch: int
    index: int  # 1-based within the batch
    columns: list[str]
    rows: list[tuple]
    run: int = 1  # GO n: which run of the batch
    runs: int = 1
    csv_path: str | None = None  # the run log's file for this result, once written


@dataclass(frozen=True)
class QuietBatchEvent:
    """A batch completed (every run of it) without any message or result set."""
    env: str
    batch: int


@dataclass(frozen=True)
class BatchErrorEvent:
    env: str
    batch: int  # 0 = connection failure
    start_line: int
    text: str


@dataclass(frozen=True)
class EnvRunResult:
    status: str
    error: str | None = None


class CancelToken:
    """Shared between the worker and the UI thread; Stop calls cancel()."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancelled = False
        self._cursor = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            cursor = self._cursor
        if cursor is not None:
            try:
                cursor.cancel()
            except Exception:
                pass

    def attach(self, cursor) -> None:
        with self._lock:
            self._cursor = cursor

    def detach(self) -> None:
        with self._lock:
            self._cursor = None


_ODBC_PREFIX = re.compile(r"^(?:\[[^\]]*\]\s*)+")
_ODBC_SUFFIX = re.compile(r"\s*\(SQL\w+\)\s*$")


def clean_odbc_text(text: str) -> str:
    """Strip '[42000] [Microsoft][ODBC Driver 18 ...][SQL Server]' and '(SQLExecDirectW)' from each record."""
    records = str(text).split("; [")
    records = [records[0]] + ["[" + r for r in records[1:]]
    cleaned = [_ODBC_SUFFIX.sub("", _ODBC_PREFIX.sub("", r)).strip() for r in records]
    return "; ".join(c for c in cleaned if c)


def error_text(exc: BaseException) -> str:
    # Driver errors carry (sqlstate, message); errors pyodbc raises itself carry (message, sqlstate).
    texts = [a for a in getattr(exc, "args", ()) if isinstance(a, str) and not _SQLSTATE.match(a)]
    raw = max(texts, key=len) if texts else str(exc)
    return clean_odbc_text(raw) or exc.__class__.__name__


def sql_variant_value(raw: bytes | None):
    """Output converter for sql_variant (-150): pyodbc gets only the value bytes, not the base type.

    Readable UTF-16 text -> str (SERVERPROPERTY('ProductVersion'), 'Edition', ...); exactly 4 bytes -> int
    (IsClustered, IsHadrEnabled, ...); anything else stays bytes and is shown as 0x...
    """
    if raw is None:
        return None
    if len(raw) % 2 == 0 and raw:
        try:
            text = raw.decode("utf-16-le")
        except UnicodeDecodeError:
            text = None
        if text is not None and text.isprintable() and any(ch.isalnum() for ch in text) and len(raw) != 4:
            return text
    if len(raw) == 4:
        return int.from_bytes(raw, "little", signed=True)
    return raw


def datetimeoffset_text(raw: bytes | None) -> str | None:
    """Output converter for SQL_SS_TIMESTAMPOFFSET (-155), which pyodbc cannot read itself."""
    if raw is None:
        return None
    year, month, day, hour, minute, second, fraction, tz_hour, tz_minute = struct.unpack("<6hI2h", raw)
    sign = "-" if tz_hour < 0 or tz_minute < 0 else "+"
    return (
        f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:{second:02d}.{fraction // 100:07d} "
        f"{sign}{abs(tz_hour):02d}:{abs(tz_minute):02d}"
    )


def rows_affected_text(n: int) -> str:
    return f"({n} row affected)" if n == 1 else f"({n} rows affected)"


def format_cell(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex().upper()
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def column_labels(columns: list[str]) -> list[str]:
    return [c if c else NO_COLUMN_NAME for c in columns]


def _execute_batch(env_name: str, batch: Batch, cursor, sink) -> None:
    cursor.execute(batch.text)
    index = 0
    while True:
        for message in cursor.messages or []:
            sink(MessageEvent(env_name, batch.number, clean_odbc_text(message[1])))
        if cursor.description:
            columns = [d[0] for d in cursor.description]
            rows = [tuple(r) for r in cursor.fetchall()]
            index += 1
            sink(ResultSetEvent(env_name, batch.number, index, columns, rows))
            sink(MessageEvent(env_name, batch.number, rows_affected_text(len(rows))))
        elif cursor.rowcount is not None and cursor.rowcount >= 0:
            sink(MessageEvent(env_name, batch.number, rows_affected_text(cursor.rowcount)))
        if not cursor.nextset():
            break


def _default_engine(engine):
    if engine is not None:
        return engine
    from engines.mssql import MssqlEngine

    return MssqlEngine()


def run_environment(
    env_name: str,
    batches: list[Batch],
    connect: Callable[[], object],
    sink: Callable[[object], None],
    token: CancelToken,
    engine=None,
    mode: str = "whole",
) -> EnvRunResult:
    """Run all batches on one environment; stop at the first error."""
    engine = _default_engine(engine)
    try:
        conn = connect()
    except Exception as exc:
        if token.cancelled:
            return EnvRunResult(CANCELLED)
        text = f"Connection failed: {engine.error_info(exc, Batch(0, '', 0))[0]}"
        sink(BatchErrorEvent(env_name, 0, 0, text))
        return EnvRunResult(FAILED, text)
    try:
        session = engine.start(conn, token)
        for batch in batches:
            spoke = False
            for run in range(1, batch.repeat + 1):
                if token.cancelled:
                    return EnvRunResult(CANCELLED)

                def batch_sink(event, run=run, batch=batch):
                    nonlocal spoke
                    spoke = True
                    if batch.repeat > 1 and isinstance(event, ResultSetEvent):
                        event = replace(event, run=run, runs=batch.repeat)
                    sink(event)

                try:
                    engine.execute(env_name, batch, session, batch_sink)
                except Exception as exc:
                    if token.cancelled:
                        sink(MessageEvent(env_name, batch.number, "Query was cancelled by user."))
                        return EnvRunResult(CANCELLED)
                    text, line = engine.error_info(exc, batch)
                    note = engine.failure_note(mode, session)
                    sink(BatchErrorEvent(env_name, batch.number, line, text))
                    sink(MessageEvent(env_name, batch.number, note))
                    return EnvRunResult(FAILED, f"Batch {batch.number} (line {line}): {text}\n\n{note}")
            if not spoke:
                sink(QuietBatchEvent(env_name, batch.number))
        return _check_open_transactions(env_name, batches, engine, session, sink)
    finally:
        token.detach()
        try:
            conn.close()
        except Exception:
            pass


def _check_open_transactions(env_name: str, batches: list[Batch], engine, session, sink) -> EnvRunResult:
    """A transaction left open is rolled back when the connection closes: report it, never OK."""
    last = batches[-1] if batches else Batch(0, "", 0)
    try:
        open_count = engine.open_transactions(session)
        if not open_count:
            return EnvRunResult(OK)
        engine.rollback(session)
    except Exception as exc:
        text = f"Could not check for open transactions: {engine.error_info(exc, last)[0]}"
    else:
        text = (
            f"{open_count} open transaction(s) at the end of the script were rolled back. "
            "Check the script for a missing COMMIT."
        )
    sink(BatchErrorEvent(env_name, last.number, last.start_line, text))
    return EnvRunResult(FAILED, text)


_ENCRYPT_KEYWORD = {"optional": "no", "mandatory": "yes", "strict": "strict"}


def _odbc_value(value: str) -> str:
    return "{" + value.replace("}", "}}") + "}"


def build_connection_string(config: "AppConfig", env: "Environment", password: str | None = None) -> str:
    """Never log the result: for a SQL login it contains the password."""
    if env.auth == "sql":
        login = f"UID={_odbc_value(env.user)};PWD={_odbc_value(password or '')};"
    else:
        login = "Trusted_Connection=yes;"
    trust = config.trust_server_certificate if env.trust_server_certificate is None else env.trust_server_certificate
    host = f"HostNameInCertificate={_odbc_value(env.host_name_in_certificate)};" if env.host_name_in_certificate else ""
    return (
        f"DRIVER={_odbc_value(config.odbc_driver)};"
        f"SERVER={_odbc_value(env.server)};"
        f"DATABASE={_odbc_value(env.database)};"
        f"{login}"
        f"Encrypt={_ENCRYPT_KEYWORD.get(env.encrypt, 'yes')};"
        f"TrustServerCertificate={'yes' if trust else 'no'};"
        f"{host}"
        f"APP={APP_NAME}"
    )


def is_login_failure(exc: BaseException) -> bool:
    return "(18456)" in error_text(exc)


def open_connection(
    config: "AppConfig", env: "Environment", password: str | None = None, login_timeout: int | None = None
):
    import pyodbc

    extra = {"timeout": login_timeout} if login_timeout else {}
    conn = pyodbc.connect(build_connection_string(config, env, password), autocommit=True, **extra)
    conn.timeout = config.query_timeout_sec
    conn.add_output_converter(-155, datetimeoffset_text)  # datetimeoffset
    conn.add_output_converter(-150, sql_variant_value)  # sql_variant
    conn.add_output_converter(-151, lambda raw: raw)  # CLR UDT (hierarchyid, geometry, ...)
    return conn


_DRIVER_HINTS = {
    "mac": " On macOS: brew tap microsoft/mssql-release && brew install msodbcsql18 "
           "(https://learn.microsoft.com/sql/connect/odbc/linux-mac/install-microsoft-odbc-driver-sql-server-macos).",
    "linux": " On Linux: install msodbcsql18 from Microsoft's package repository "
             "(https://learn.microsoft.com/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server).",
}


def startup_problems(odbc_driver: str, drivers_fn=None, system_name: str | None = None) -> list[str]:
    if drivers_fn is None:
        try:
            import pyodbc
        except ImportError:
            return ["pyodbc is not installed. Run: pip install -r requirements.txt"]
        drivers_fn = pyodbc.drivers
    available = list(drivers_fn())
    if odbc_driver not in available:
        installed = ", ".join(available) or "none"
        return [
            f"ODBC driver '{odbc_driver}' is not installed. Installed drivers: {installed}. "
            "Install the Microsoft ODBC Driver for SQL Server or change odbc_driver in config.json."
            + _DRIVER_HINTS.get(platforms.resolve(system_name), "")
        ]
    return []


CHECK_SQL = (
    "SELECT @@SERVERNAME, DB_NAME(), SUSER_SNAME(), "
    "CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128))"
)


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    text: str


def check_connection(connect: Callable[[], object], clock=None, engine=None) -> CheckResult:
    """Connect once and describe where we landed; the error text on failure."""
    import time as _time

    engine = _default_engine(engine)
    clock = clock or _time.monotonic
    started = clock()
    conn = None
    try:
        conn = connect()
        description = engine.describe(engine.start(conn, CancelToken()))
        return CheckResult(True, f"Connected in {clock() - started:.1f} s: {description}")
    except Exception as exc:
        return CheckResult(False, engine.error_info(exc, Batch(0, "", 0))[0])
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
