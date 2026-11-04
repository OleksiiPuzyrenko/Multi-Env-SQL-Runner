"""The scripts of a run: one editor text (Script mode) or several files (Multi-script mode)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from engines.postgresql import ScriptError
from liquibase import liquibase_warnings, script_mode
from script_doc import ScriptReadError, read_script


class PackageError(Exception):
    """A script of the package cannot run; the message names the file."""


@dataclass(frozen=True)
class ScriptItem:
    number: int  # 1-based run order
    path: Path | None  # None for the editor text in Script mode
    label: str  # file name, or the editor title
    text: str  # exact text that runs
    batches: list
    mode: str  # "whole" | "statement" (always "whole" on MS SQL)


def _mode_for(text: str, engine, default_mode: str) -> str:
    if engine.name != "postgresql":
        return "whole"
    return script_mode(text)[0] or default_mode  # a -- mesr: line, then Liquibase attributes


def load_package(paths, engine, default_mode: str = "whole") -> list[ScriptItem]:
    """Read and split every file now (a fresh snapshot); raise PackageError naming the first bad file."""
    if not paths:
        raise PackageError("The script list is empty")
    items: list[ScriptItem] = []
    for number, raw in enumerate(paths, start=1):
        path = Path(raw)
        try:
            text = read_script(path)
        except ScriptReadError as exc:
            raise PackageError(str(exc)) from exc
        mode = _mode_for(text, engine, default_mode)
        try:
            batches = engine.split(text, mode)
        except ScriptError as exc:
            raise PackageError(f"{path.name}: {exc}") from exc
        if not text.strip() or not batches:
            raise PackageError(f"{path.name}: the script is empty")
        items.append(ScriptItem(number, path, path.name, text, batches, mode))
    return items


def liquibase_problems(items, engine) -> list[str]:
    """'<file>: <warning>' for each Liquibase warning of a PostgreSQL package."""
    if engine.name != "postgresql":
        return []
    return [f"{item.label}: {warning}" for item in items for warning in liquibase_warnings(item.text)]


def foreign_files(items, engine) -> list[str]:
    """'<file>: <hint>' for each script that looks like another engine's SQL."""
    found = []
    for item in items:
        hint = engine.foreign_syntax(item.text)
        if hint:
            found.append(f"{item.label}: {hint}")
    return found
