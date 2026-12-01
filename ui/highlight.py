"""Colour SQL in a tk.Text with SSMS-like colours."""
from __future__ import annotations

import tkinter as tk

from sql_highlight import line_col, line_starts, spans
from ui.theme import on_theme_change

COLORS = {"keyword": "#0000FF", "comment": "#008000", "string": "#FF0000", "sysvar": "#FF00FF"}
_CHUNK = 2000  # ranges per tag_add call
DELAY_MS = 200  # re-colour after a pause in typing, not on every key


def tag_name(kind: str) -> str:
    return f"sql_{kind}"


def setup_tags(text: tk.Text, colours: dict[str, str] | None = None) -> None:
    """SQL colours: today's SSMS ones, or the theme palette's sql_* roles."""
    for kind, color in COLORS.items():
        text.tag_configure(tag_name(kind), foreground=colours[f"sql_{kind}"] if colours else color)


def highlight(text: tk.Text, engine: str) -> None:
    """Re-colour the whole text. Works on a disabled (read-only) Text too."""
    content = text.get("1.0", "end-1c")
    starts = line_starts(content)
    ranges: dict[str, list[str]] = {kind: [] for kind in COLORS}
    for kind, start, end in spans(content, engine):
        ranges[kind] += (line_col(starts, start), line_col(starts, end))
    for kind, indexes in ranges.items():
        tag = tag_name(kind)
        text.tag_remove(tag, "1.0", "end")
        for i in range(0, len(indexes), _CHUNK * 2):
            text.tag_add(tag, *indexes[i:i + _CHUNK * 2])


class Highlighter:
    """Colours one tk.Text: now(), or later() after a pause in typing. cancel() before the widget goes away."""

    def __init__(self, text: tk.Text, engine: str):
        self.text = text
        self.engine = engine
        self.job = None
        on_theme_change(text, lambda colours: setup_tags(text, colours))

    def now(self) -> None:
        self.cancel()
        highlight(self.text, self.engine)

    def later(self) -> None:
        self.cancel()
        self.job = self.text.after(DELAY_MS, self.now)

    def cancel(self) -> None:
        if self.job is not None:
            self.text.after_cancel(self.job)
            self.job = None
