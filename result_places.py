"""Where a result set goes in the Results navigator: its parent node, its own label and its caption."""
from __future__ import annotations

import re
from dataclasses import dataclass

from sql_runner import Batch, ResultSetEvent

# A deploy-script generator writes "-- Folder/0005-....sql" before each file it glues into one script.
_MARKER = re.compile(r"^--\s*(\S.*\.sql)\s*$", re.IGNORECASE)


def batch_marker(text: str) -> str | None:
    """The first marker among the batch's leading blank and `--` lines, else None.

    The first, because the generator puts its marker before the file's own text, whose comments may name other files."""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith("--"):
            break
        m = _MARKER.match(line)
        if m:
            return m.group(1)
    return None


def marker_groups(batches) -> dict[int, tuple[int, str]]:
    """Batch number -> (number of the batch that opened its group, marker name); {} when there is no marker."""
    groups: dict[int, tuple[int, str]] = {}
    current = None
    for batch in batches:
        name = batch_marker(batch.text)
        if name is not None:
            current = (batch.number, name)
        if current is not None:
            groups[batch.number] = current
    return groups


def rows_text(n: int) -> str:
    return "1 row" if n == 1 else f"{n} rows"


def parent_matches(filter_text: str, parent_label: str) -> bool:
    needle = filter_text.strip().lower()
    return not needle or needle in parent_label.lower()


def match_places(filter_text: str, label: str, sql: str, messages: str) -> list[str]:
    """Where the filter text is found: a subset of name, SQL, messages, in that order; [] for an empty filter."""
    return places_found(filter_text.strip().lower(), label.lower(), sql.lower(), messages.lower().splitlines())


def places_found(needle: str, label: str, sql: str, message_lines: list[str]) -> list[str]:
    """match_places for text already in lower case (the needle too); messages are matched line by line."""
    if not needle:
        return []
    places = []
    if needle in label:
        places.append("name")
    if needle in sql:
        places.append("SQL")
    if any(needle in line for line in message_lines):
        places.append("messages")
    return places


@dataclass(frozen=True)
class ResultPlace:
    parent_key: tuple
    parent_label: str
    leaf_label: str
    caption: str


@dataclass(frozen=True)
class Group:
    """A node of the Results tree: a script, a marker group of a glued script or a batch, in one attempt."""
    key: tuple
    label: str
    sql: str


def _join(*parts: str) -> str:
    return " ".join(" ".join(parts).split())


class ResultPlacer:
    """Places the events of one environment in groups.

    `batches`: those of a single-script run, else (). `scripts`: script number -> file text (Multi-script)."""

    def __init__(self, batches: list[Batch] | tuple = (), scripts: dict[int, str] | None = None):
        self._lines = {b.number: b.start_line for b in batches}
        self._texts = {b.number: b.text for b in batches}
        self._groups = marker_groups(batches)
        self._group_sql: dict[int, str] = {}  # opening batch -> text of every batch in its marker group
        for number, (opened, _) in self._groups.items():
            text = self._texts[number]
            self._group_sql[opened] = self._group_sql[opened] + "\n" + text if opened in self._group_sql else text
        self._scripts = scripts or {}
        self._script: tuple[int, str] | None = None  # Multi-script: (number, file)
        self._attempt = 1

    def start_script(self, number: int, label: str, attempt: int) -> None:
        self._script = (number, label)
        self._attempt = attempt

    def start_attempt(self, attempt: int) -> None:
        self._attempt = attempt

    def group(self, batch: int) -> Group | None:
        """The group that events of `batch` belong to now; None for the connection (batch 0) in Script mode."""
        attempt = f" (attempt {self._attempt})" if self._attempt > 1 else ""
        if self._script is not None:
            number, label = self._script
            return Group(("script", number, self._attempt), f"#{number} {label}{attempt}", self._scripts.get(number, ""))
        if batch == 0:
            return None
        if batch in self._groups:
            opened, name = self._groups[batch]
            return Group(("marker", opened, self._attempt), name + attempt, self._group_sql[opened])
        line = self._lines.get(batch, "?")
        return Group(("batch", batch, self._attempt), f"batch {batch} · line {line}{attempt}", self._texts.get(batch, ""))

    def place(self, event: ResultSetEvent) -> ResultPlace:
        group = self.group(event.batch)
        attempt = f" (attempt {self._attempt})" if self._attempt > 1 else ""
        run = f"run {event.run}/{event.runs}" if event.runs > 1 else ""
        result = f"· Result {event.index}"
        if group.key[0] != "batch":
            return ResultPlace(group.key, group.label, _join(f"b{event.batch}", run, result),
                               _join(group.label, f"· batch {event.batch}", run, result))
        line = self._lines.get(event.batch, "?")
        return ResultPlace(group.key, group.label,
                           _join(run, result) if run else f"Result {event.index}",
                           _join(f"batch {event.batch} (line {line}){attempt}", run, result))
