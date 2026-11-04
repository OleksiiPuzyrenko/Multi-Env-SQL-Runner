"""Liquibase formatted SQL: the PostgreSQL run mode from changeset attributes, and warnings.

Liquibase splits a changeset on ";" unless splitStatements:false, and runs it in one transaction unless
runInTransaction:false. The app's whole-script mode is one request in one implicit transaction, and
statement-by-statement runs each statement on its own with autocommit, so:

    splitStatements  runInTransaction  ->  mode
    true (default)   true (default)        whole      (split, but one transaction)
    false            true                  whole
    true             false                 statement  (each statement on its own)
    false            false                 whole      (one statement, no BEGIN)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from engines.postgresql import ScriptError, script_mode_directive, split_statements

HEADER_LINES = 5  # the header may follow a few lines, e.g. a "-- mesr:" line
_HEADER = re.compile(r"^\s*--\s*liquibase\s+formatted\s+sql\b", re.IGNORECASE)
_CHANGESET = re.compile(r"^\s*--\s*changeset\s+(?P<rest>.*)$", re.IGNORECASE)
_FLAG = re.compile(r"\b(splitStatements|runInTransaction)\s*:\s*(\w+)", re.IGNORECASE)
NO_TRANSACTION = [  # statements PostgreSQL refuses inside a transaction block
    (re.compile(r"^\s*create\s+(unique\s+)?index\s+concurrently\b", re.IGNORECASE), "CREATE INDEX CONCURRENTLY"),
    (re.compile(r"^\s*drop\s+index\s+concurrently\b", re.IGNORECASE), "DROP INDEX CONCURRENTLY"),
    (re.compile(r"^\s*reindex\b.*\bconcurrently\b", re.IGNORECASE | re.DOTALL), "REINDEX CONCURRENTLY"),
    (re.compile(r"^\s*vacuum\b", re.IGNORECASE), "VACUUM"),
]


@dataclass
class Changeset:
    line: int  # 1-based line of the --changeset comment
    split: bool = True
    in_transaction: bool = True
    body: str = ""

    @property
    def mode(self) -> str:
        return "statement" if self.split and not self.in_transaction else "whole"


def _is_liquibase(lines: list[str]) -> bool:
    filled = [line for line in lines if line.strip()][:HEADER_LINES]
    return any(_HEADER.match(line) for line in filled)


def parse_changesets(text: str) -> list[Changeset] | None:
    """The file's changesets, or None when it is not Liquibase formatted SQL."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not _is_liquibase(lines):
        return None
    changesets: list[Changeset] = []
    body: list[str] = []
    for number, line in enumerate(lines, start=1):
        m = _CHANGESET.match(line)
        if not m:
            body.append(line)
            continue
        if changesets:
            changesets[-1].body = "\n".join(body)
        body = []
        cs = Changeset(number)
        for name, value in _FLAG.findall(m.group("rest")):
            flag = value.lower() != "false"
            if name.lower() == "splitstatements":
                cs.split = flag
            else:
                cs.in_transaction = flag
        changesets.append(cs)
    if changesets:
        changesets[-1].body = "\n".join(body)
    return changesets


def liquibase_mode(text: str) -> str | None:
    """"whole" / "statement" from the changesets (the careful one when they differ), else None."""
    changesets = parse_changesets(text)
    if not changesets:
        return None
    return "statement" if any(cs.mode == "statement" for cs in changesets) else "whole"


def _statements(body: str) -> list[str]:
    try:
        return [batch.text for batch in split_statements(body)]
    except ScriptError:
        return []


def liquibase_warnings(text: str) -> list[str]:
    changesets = parse_changesets(text) or []
    warnings = []
    if len(changesets) > 1:
        mode = "statement by statement" if liquibase_mode(text) == "statement" else "whole script"
        warnings.append(
            f"{len(changesets)} changesets in one file: keep one changeset per file. "
            f"All of them run {mode} here."
        )
    for cs in changesets:
        statements = _statements(cs.body)
        if not cs.split and len(statements) > 1:
            warnings.append(
                f"changeset at line {cs.line}: splitStatements:false with {len(statements)} statements. "
                "Liquibase may send them as one statement; use splitStatements:false only for one statement "
                "with inner semicolons (DO $$ … $$, CREATE FUNCTION … $$ … $$)."
            )
        if cs.in_transaction:
            for statement in statements:
                name = next((label for pattern, label in NO_TRANSACTION if pattern.match(statement)), None)
                if name:
                    warnings.append(
                        f"changeset at line {cs.line}: {name} cannot run in a transaction; "
                        "add runInTransaction:false."
                    )
                    break
    return warnings


def script_mode(text: str) -> tuple[str | None, str | None]:
    """(mode, source): a "-- mesr:" line wins ("script"), then Liquibase attributes ("liquibase")."""
    directive = script_mode_directive(text)
    if directive:
        return directive, "script"
    mode = liquibase_mode(text)
    if mode:
        return mode, "liquibase"
    return None, None
