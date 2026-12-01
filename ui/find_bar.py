"""Find / replace bar above a tk.Text, and the match highlights it shares with the Multi-script file search."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

import bisect

from sql_highlight import line_starts
from text_search import find_all, nearest
from ui.theme import current_palette, on_theme_change

MATCH_TAG = "find_match"
CURRENT_TAG = "find_current"
MATCH_COLOR = "#fff59d"
CURRENT_COLOR = "#ffb74d"
FIND_DELAY_MS = 200  # recount the matches after a pause in typing


def _tk_index(content: str, starts: list[int], offset: int, astral: bool) -> str:
    """A Tk index for a Python offset. Tk 8.6 counts a character outside the BMP (an emoji) as two columns."""
    line = bisect.bisect_right(starts, offset) - 1
    column = offset - starts[line]
    if astral:
        column += sum(1 for c in content[starts[line]:offset] if ord(c) > 0xFFFF)
    return f"{line + 1}.{column}"


def _find(text: tk.Text, needle: str) -> tuple[list[tuple[int, int]], list[tuple[str, str]]]:
    """The matches as Python offsets and as Tk index ranges, from one copy of the text."""
    content = text.get("1.0", "end-1c")
    spans = find_all(content, needle)
    starts = line_starts(content)
    astral = any(ord(c) > 0xFFFF for c in content)
    return spans, [(_tk_index(content, starts, s, astral), _tk_index(content, starts, e, astral)) for s, e in spans]


def _ranges(text: tk.Text, needle: str) -> list[tuple[str, str]]:
    return _find(text, needle)[1]


def _tag(text: tk.Text, needle: str) -> tuple[list[tuple[int, int]], list[tuple[str, str]]]:
    clear_matches(text)
    _colour_tags(text, current_palette(text))
    if not getattr(text, "_find_tags_themed", False):  # tagged text follows a later switch
        text._find_tags_themed = True
        on_theme_change(text, lambda colours: _colour_tags(text, colours))
    spans, ranges = _find(text, needle)
    flat = [index for pair in ranges for index in pair]
    for i in range(0, len(flat), 4000):
        text.tag_add(MATCH_TAG, *flat[i:i + 4000])
    text.tag_raise(MATCH_TAG)
    text.tag_raise(CURRENT_TAG)
    return spans, ranges


def highlight_matches(text: tk.Text, needle: str) -> list[tuple[str, str]]:
    """Mark every match of `needle` (a disabled Text too), above the SQL colours; returns the match ranges."""
    return _tag(text, needle)[1]


def _colour_tags(text: tk.Text, colours: dict[str, str]) -> None:
    text.tag_configure(MATCH_TAG, background=colours["match_bg"])
    text.tag_configure(CURRENT_TAG, background=colours["current_bg"])


def clear_matches(text: tk.Text) -> None:
    text.tag_remove(MATCH_TAG, "1.0", "end")
    text.tag_remove(CURRENT_TAG, "1.0", "end")


def _offset(text: tk.Text, index: str) -> int:
    return len(text.get("1.0", index))


class FindBar(ttk.Frame):
    """Find (and, for editable text, Replace) for one tk.Text. Hidden until open()."""

    def __init__(self, master, text: tk.Text, can_replace: Callable[[], bool], grid: dict,
                 on_close: Callable[[], None] | None = None):
        super().__init__(master)
        self.text = text
        self._can_replace = can_replace
        self._grid = grid
        self._on_close = on_close or (lambda: None)
        self._open = False
        self._replace_wanted = False
        self._matches: list[tuple[str, str]] = []  # Tk index ranges
        self._spans: list[tuple[int, int]] = []  # the same matches as Python offsets
        self._held_label: str | None = None  # "Replaced N" stays until the next action
        self._current: int | None = None
        self._after: str | None = None

        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        find_row = ttk.Frame(self)
        find_row.pack(fill="x")
        # ▸ / ▾ shows or hides the Replace row, as in most editors.
        self.toggle_btn = ttk.Button(find_row, text="▸", width=2, command=self.toggle_replace)
        self.toggle_btn.pack(side="left", padx=(0, 4))
        ttk.Label(find_row, text="Find:", width=8).pack(side="left")
        self.find_entry = ttk.Entry(find_row, textvariable=self.find_var, width=30)
        self.find_entry.pack(side="left", padx=(0, 4))
        ttk.Button(find_row, text="▲", width=3, command=self.previous).pack(side="left")
        ttk.Button(find_row, text="▼", width=3, command=self.next).pack(side="left", padx=(0, 6))
        self.counter = ttk.Label(find_row, text="")
        self.counter.pack(side="left")
        ttk.Button(find_row, text="✕", width=3, command=self.close).pack(side="right")

        self.replace_row = ttk.Frame(self)
        indent = self.toggle_btn.winfo_reqwidth() + 4  # under the Find label, past the ▸ / ▾ button
        ttk.Label(self.replace_row, text="Replace:", width=8).pack(side="left", padx=(indent, 0))
        self.replace_entry = ttk.Entry(self.replace_row, textvariable=self.replace_var, width=30)
        self.replace_entry.pack(side="left", padx=(0, 4))
        self.replace_btn = ttk.Button(self.replace_row, text="Replace", command=self.replace)
        self.replace_btn.pack(side="left", padx=(0, 4))
        self.replace_all_btn = ttk.Button(self.replace_row, text="Replace all", command=self.replace_all)
        self.replace_all_btn.pack(side="left")

        for entry in (self.find_entry, self.replace_entry):
            entry.bind("<Return>", lambda e: self.next() or "break")
            entry.bind("<Shift-Return>", lambda e: self.previous() or "break")
            entry.bind("<Escape>", lambda e: self.close() or "break")
        self.text.bind("<Escape>", self._escape, add="+")
        self.find_var.trace_add("write", lambda *_: self._open and self.search())

    # --- open / close ---------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self._open

    def open(self, replace: bool = False) -> None:
        self._held_label = None
        selected = self._one_line_selection()
        self._replace_wanted = replace and self._can_replace()
        if not self._open:
            self._open = True
            self.grid(**self._grid)
        self.update_state()
        if selected:
            self.find_var.set(selected)  # the trace searches
        self.find_entry.select_range(0, "end")
        self.find_entry.icursor("end")
        self.find_entry.focus_set()
        self.search()

    def close(self) -> None:
        if not self._open:
            return
        self._open = False
        self._cancel_pending()
        self.grid_remove()
        clear_matches(self.text)
        self._matches, self._spans, self._current = [], [], None
        self.text.focus_set()
        self._on_close()

    def update_state(self) -> None:
        """Re-check whether the text can be replaced in: the row hides for read-only text, its buttons
        are disabled while the text is disabled (a run)."""
        if not self._can_replace():
            self._replace_wanted = False
        if self._replace_wanted:
            self.replace_row.pack(fill="x", pady=(2, 0))
        else:
            self.replace_row.pack_forget()
        state = "normal" if self._editable() else "disabled"
        self.replace_btn.configure(state=state)
        self.replace_all_btn.configure(state=state)
        self.toggle_btn.configure(text="▾" if self._replace_wanted else "▸",
                                  state="normal" if self._can_replace() else "disabled")

    def toggle_replace(self) -> None:
        """Show or hide the Replace row (only where the text can be replaced in)."""
        if not self._can_replace():
            return
        self._replace_wanted = not self._replace_wanted
        self.update_state()
        (self.replace_entry if self._replace_wanted else self.find_entry).focus_set()

    # --- finding --------------------------------------------------------------------
    def search(self) -> None:
        """Highlight every match and make the first one at or after the cursor current."""
        self._held_label = None
        self._recount()
        if self._matches:
            self._go(nearest(self._spans, _offset(self.text, "insert")))

    def next(self) -> None:
        self._step(1)

    def previous(self) -> None:
        self._step(-1)

    def text_changed(self) -> None:
        """The text was edited: recount after a pause in typing."""
        if not self._open:
            return
        self._cancel_pending()
        self._after = self.after(FIND_DELAY_MS, self._recount_later)

    # --- replacing ------------------------------------------------------------------
    def replace(self) -> None:
        if not self._editable() or not self.find_var.get():
            return
        self._held_label = None
        current = self.text.tag_ranges(CURRENT_TAG)
        if not current:
            self.next()
            return
        start, end = (str(i) for i in current[:2])
        after = _offset(self.text, start) + len(self.replace_var.get())
        self._edit(lambda: self._replace_range(start, end))
        self._recount()
        if self._matches:
            self._go(nearest(self._spans, after))

    def replace_all(self) -> int:
        if not self._editable() or not self.find_var.get():
            return 0
        ranges = _ranges(self.text, self.find_var.get())

        def run():
            for start, end in reversed(ranges):
                self._replace_range(start, end)

        if ranges:
            self._edit(run)
        self._held_label = f"Replaced {len(ranges)}"  # the recount after the edit keeps it
        self._recount()
        return len(ranges)

    # --- internals ------------------------------------------------------------------
    def _editable(self) -> bool:
        return self._replace_wanted and self._can_replace() and str(self.text.cget("state")) == "normal"

    def _one_line_selection(self) -> str:
        if not self.text.tag_ranges("sel"):
            return ""
        selected = self.text.get("sel.first", "sel.last")
        return selected if selected and "\n" not in selected else ""

    def _recount(self) -> None:
        """Highlight the matches; the current one is the match under the cursor, if any (nothing moves)."""
        needle = self.find_var.get()
        if needle:
            self._spans, self._matches = _tag(self.text, needle)
        else:
            self._spans, self._matches = [], []
            clear_matches(self.text)
        self._current = None
        if self._spans:
            insert = _offset(self.text, "insert")
            for i, (start, _) in enumerate(self._spans):
                if start == insert:
                    self._current = i
                    self.text.tag_add(CURRENT_TAG, *self._matches[i])
                    break
        self._show_count()

    def _recount_later(self) -> None:
        self._after = None
        if self._open:
            self._recount()

    def _show_count(self) -> None:
        if self._held_label is not None:
            label = self._held_label
        elif not self.find_var.get():
            label = ""
        elif not self._matches:
            label = "No matches"
        elif self._current is None:
            label = f"{len(self._matches)} matches"
        else:
            label = f"{self._current + 1} of {len(self._matches)}"
        self.counter.configure(text=label)

    def _step(self, delta: int) -> None:
        self._held_label = None
        if not self._matches:
            self.search()
            return
        if self._current is None:
            self._go(nearest(self._spans, _offset(self.text, "insert"), forward=delta > 0))
        else:
            self._go((self._current + delta) % len(self._matches))

    def _go(self, index: int | None) -> None:
        if index is None:
            return
        self._current = index
        start, end = self._matches[index]
        self.text.tag_remove(CURRENT_TAG, "1.0", "end")
        self.text.tag_add(CURRENT_TAG, start, end)
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", start, end)
        self.text.mark_set("insert", start)
        self.text.see(start)
        self._show_count()

    def _replace_range(self, start: str, end: str) -> None:
        self.text.delete(start, end)
        self.text.insert(start, self.replace_var.get())

    def _edit(self, change: Callable[[], None]) -> None:
        """One undo step for `change`."""
        auto = self.text.cget("autoseparators")
        self.text.configure(autoseparators=False)
        try:
            self.text.edit_separator()
            change()
            self.text.edit_separator()
        finally:
            self.text.configure(autoseparators=auto)

    def _escape(self, _event=None) -> str | None:
        if not self._open:
            return None
        self.close()
        return "break"

    def _cancel_pending(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None
