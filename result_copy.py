"""Text for copying result rows to the clipboard: as SSMS does (tabs), as a column, as an IN list or as CSV."""
from __future__ import annotations

import csv
import io
from decimal import Decimal

from sql_runner import column_labels, format_cell


def _flat(value) -> str:
    """One cell on one line: tabs and line breaks would split the pasted table."""
    return " ".join(format_cell(value).splitlines()).replace("\t", " ")


def copy_rows(columns: list[str], rows, headers: bool = False) -> str:
    """Tab-separated rows, one per line, like SSMS Copy / Copy with Headers."""
    lines = ["\t".join(column_labels(columns))] if headers else []
    lines += ["\t".join(_flat(v) for v in row) for row in rows]
    return "\n".join(lines)


def copy_column(rows, index: int) -> str:
    return "\n".join(format_cell(row[index]) for row in rows)


def copy_in_list(rows, index: int) -> str:
    """Values for `WHERE x IN (...)`: numbers as they are, everything else quoted; no NULLs, no repeats."""
    seen: dict[str, None] = {}
    for row in rows:
        value = row[index]
        if value is None:
            continue
        if isinstance(value, (bool, int, float, Decimal)):
            item = format_cell(value)
        else:
            item = "'" + format_cell(value).replace("'", "''") + "'"
        seen.setdefault(item, None)
    return ", ".join(seen)


def copy_csv(columns: list[str], rows) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(column_labels(columns))
    for row in rows:
        writer.writerow([format_cell(v) for v in row])
    return out.getvalue().rstrip("\n")
