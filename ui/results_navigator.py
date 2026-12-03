"""Results of one environment: a tree of result sets on the left, the chosen one's grid on the right."""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from dataclasses import replace
from tkinter import ttk
from ui import messages as messagebox  # themed, same API

from tksheet import Sheet

import platforms
import result_copy
from result_places import Group, ResultPlace, places_found, rows_text
from sql_runner import ResultSetEvent, column_labels, format_cell
from ui.scrolling import scrolled_tree
from ui.fonts import mono_font, zoomable
from ui.theme import current_mode, on_theme_change, style_menu, style_text
from ui.text_menu import add_copy_menu

FILTER_DELAY_MS = 200
NAV_WIDTH = 330
_INDENT = 40  # room for the tree's indent and open/close sign
SELECTED_BG = "#CCE0FA"  # selected cells, close to SSMS


def open_file(path: str) -> None:
    """Open with the program the system uses for this file type."""
    platforms.open_path(path)


class ResultGrid(ttk.Frame):
    """One result set as a spreadsheet: cells, boxes, rows and columns can be selected and copied, as in SSMS."""

    def __init__(self, master, event: ResultSetEvent, row_limit: int, total: int | None = None):
        """`total`: the row count of the result when `event` holds only its first rows."""
        super().__init__(master)
        # Made once per Results view and refilled by load(): building a tksheet takes 0.3 s and more (it lays
        # out the whole window while it builds), too slow for each click on another result.
        self.sheet = Sheet(self, data=[], headers=[], show_top_left=True, default_column_width=120)
        on_theme_change(self.sheet, self._apply_theme)
        # Read-only: no editing, cut, paste, delete or tksheet's own menu; copying is ours (any keyboard layout).
        self.sheet.enable_bindings(
            "single_select", "drag_select", "ctrl_select", "select_all", "column_select", "row_select",
            "column_width_resize", "double_click_column_resize", "arrowkeys", "prior", "next",
        )
        self.note = ttk.Label(self, text="", anchor="w")
        self.sheet.grid(row=0, column=0, sticky="nsew")
        self.note.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.menu = tk.Menu(self, tearoff=False)
        on_theme_change(self.menu, lambda colours, menu=self.menu: style_menu(menu, colours))
        for widget in (self.sheet.MT, self.sheet.CH, self.sheet.RI):  # table, column headers, row numbers
            widget.bind(platforms.modifier_binding(), self._on_control_key, add="+")
        for button in platforms.right_buttons():
            self.sheet.MT.bind(button, self._on_right_click, add="+")
        self.load(event, row_limit, total)

    def load(self, event: ResultSetEvent, row_limit: int, total: int | None = None) -> None:
        """Show another result set in this grid: its columns, its first `row_limit` rows, no selection, at the top."""
        self._event = event
        self._shown = event.rows[:row_limit]
        self._labels = column_labels(event.columns)
        self.sheet.deselect("all", redraw=False)
        self.sheet.set_sheet_data([[format_cell(v) for v in row] for row in self._shown],
                                  reset_col_positions=True, reset_row_positions=True, redraw=False)
        self.sheet.headers(list(self._labels), redraw=False)
        # Back to the top left on the canvases themselves: tksheet's set_xview / set_yview each redraw it all.
        for canvas in (self.sheet.MT, self.sheet.CH):
            canvas.xview_moveto(0)
        for canvas in (self.sheet.MT, self.sheet.RI):
            canvas.yview_moveto(0)
        self.sheet.redraw()
        total = len(event.rows) if total is None else total
        if total > len(self._shown):
            self.note.configure(text=f"Showing {len(self._shown)} of {total} rows. The full result is in the run log.")
        else:
            self.note.configure(text=f"{total} rows")

    def row_count(self) -> int:
        return len(self._shown)

    def headers(self) -> list[str]:
        return list(self._labels)

    def cell_text(self, row: int, column: int) -> str:
        return str(self.sheet.get_cell_data(row, column))

    # --- copying (only the rows the grid shows; the full result is in the CSV) ----
    def _selection(self) -> tuple[list[int], list[int]]:
        """The rows and columns that hold a selected cell, in grid order."""
        cells = self.sheet.get_selected_cells(get_rows=True, get_columns=True)
        return sorted({r for r, _ in cells}), sorted({c for _, c in cells})

    def _box(self) -> tuple[list[str], list[tuple]]:
        rows, columns = self._selection()
        return ([self._event.columns[c] for c in columns],
                [tuple(self._shown[r][c] for c in columns) for r in rows])

    def _column_rows(self) -> list[tuple]:
        """The rows for a column copy: the selected ones, or all of them when at most one cell is selected."""
        rows, columns = self._selection()
        if len(rows) <= 1 and len(columns) <= 1:
            return list(self._shown)
        return [self._shown[r] for r in rows]

    def _apply_theme(self, colours: dict[str, str]) -> None:
        """tksheet's own dark or default theme, then our selection colour (tksheet's default fill is too pale to
        see which cells are selected)."""
        dark = current_mode(self) == "dark"
        self.sheet.change_theme("dark" if dark else "light blue", redraw=False)
        selected = colours["cell_selected_bg"]
        self.sheet.set_options(table_selected_cells_bg=selected, table_selected_rows_bg=selected,
                               table_selected_columns_bg=selected)
        if dark:  # tksheet's dark is near-black: match the editor and the line-number gutter
            self.sheet.set_options(table_bg=colours["text_bg"], header_bg=colours["gutter_bg"],
                                   index_bg=colours["gutter_bg"], top_left_bg=colours["gutter_bg"])

    def copy_selection(self, headers: bool = False) -> None:
        columns, rows = self._box()
        self._clip(result_copy.copy_rows(columns, rows, headers))

    def copy_cell(self, row: int, column: int) -> None:
        self._clip(format_cell(self._shown[row][column]))

    def copy_column(self, column: int) -> None:
        self._clip(result_copy.copy_column(self._column_rows(), column))

    def copy_in_list(self, column: int) -> None:
        self._clip(result_copy.copy_in_list(self._column_rows(), column))

    def copy_csv(self) -> None:
        columns, rows = self._box()
        self._clip(result_copy.copy_csv(columns, rows))

    def open_csv(self) -> None:
        try:
            open_file(self._event.csv_path)
        except OSError as exc:
            messagebox.showerror("Open full CSV", f"Cannot open {self._event.csv_path}:\n{exc}", parent=self)

    def build_menu(self, row: int, column: int) -> tk.Menu:
        """The right-click menu for a cell; a click outside the selection selects that cell, as in SSMS."""
        if (row, column) not in self.sheet.get_selected_cells(get_rows=True, get_columns=True):
            self.sheet.select_cell(row, column)
        menu = self.menu
        menu.delete(0, "end")
        menu.add_command(label="Copy", accelerator=platforms.shortcut_label("Ctrl+C"),
                         command=self.copy_selection)
        menu.add_command(label="Copy with headers", accelerator=platforms.shortcut_label("Ctrl+Shift+C"),
                         command=lambda: self.copy_selection(True))
        menu.add_command(label="Copy cell", command=lambda: self.copy_cell(row, column))
        menu.add_command(label="Copy column values", command=lambda: self.copy_column(column))
        menu.add_command(label="Copy as IN list", command=lambda: self.copy_in_list(column))
        menu.add_command(label="Copy as CSV", command=self.copy_csv)
        menu.add_separator()
        menu.add_command(label="Open full CSV", command=self.open_csv,
                         state="normal" if self._event.csv_path else "disabled")
        return menu

    def _clip(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)

    def _on_control_key(self, event):
        letter = platforms.key_letter(event)
        if letter == "c":
            self.copy_selection(headers=platforms.shift_held(event))
            return "break"
        if letter == "a":
            self.sheet.select_all()
            return "break"
        return None

    def _on_right_click(self, event) -> None:
        row = self.sheet.identify_row(event, allow_end=False)
        column = self.sheet.identify_column(event, allow_end=False)
        if row is None or column is None:
            return
        self.build_menu(row, column).tk_popup(event.x_root, event.y_root)


class _GroupState:
    """One group of the tree: what the filter searches and whether it has results."""

    def __init__(self, label: str, sql: str):
        self.label = label
        self.sql = sql
        self.search_sql = sql.lower()
        self.search_label = label.lower()
        self.messages: list[str] = []
        self.search_messages: list[str] = []  # the lines in lower case
        self.places: list[str] = []  # where the current filter matched
        self.has_results = False
        self.visible = False
        self.iid: str | None = None


class ResultsNavigator(ttk.Frame):
    """Only the shown result has a grid, so hundreds of result sets cost only tree rows."""

    def __init__(self, master):
        super().__init__(master)
        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)

        left = ttk.Frame(panes, width=NAV_WIDTH)
        left.pack_propagate(False)  # long names scroll sideways instead of widening the pane
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(0, 2))
        ttk.Label(bar, text="Filter:").pack(side="left", padx=(0, 4))
        self.filter_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.filter_var).pack(side="left", fill="x", expand=True)
        box, self.tree = scrolled_tree(left, show="tree", selectmode="browse")
        self.tree.column("#0", width=NAV_WIDTH, minwidth=NAV_WIDTH, stretch=True)
        box.pack(fill="both", expand=True)
        panes.add(left, weight=0)

        right = ttk.Frame(panes)
        self.caption = ttk.Label(right, text="", anchor="w")
        self.caption.pack(fill="x", padx=4)
        self._grid_host = ttk.Frame(right)
        self._grid_host.pack(fill="both", expand=True)
        panes.add(right, weight=1)

        self.messages_view = tk.Text(self._grid_host, wrap="word", state="disabled", font=mono_font(self),
                                     width=1, height=1)  # sized by the layout, not by the font
        zoomable(self.messages_view)
        on_theme_change(self.messages_view, lambda colours: style_text(self.messages_view, colours))
        add_copy_menu(self.messages_view)

        self._current_grid: ResultGrid | None = None  # the grid while a result is shown, else None
        # The result to show once the grid is first needed: building it takes 0.3 s and more, so results that
        # arrive on a tab nobody looks at (a run on several environments) do not build it.
        self._pending: tuple | None = None
        self._grid_host.bind("<Map>", lambda e: self._build_pending(), add="+")
        self._grid: ResultGrid | None = None  # made on the first result, then refilled
        self._font = tkfont.nametofont("TkDefaultFont")
        self._groups: dict[tuple, _GroupState] = {}  # every group that ran, in arrival order
        self._key_of_iid: dict[str, tuple] = {}
        # leaf iid -> (event with only the rows a grid can show, row limit, total rows, caption)
        self._leaves: dict[str, tuple[ResultSetEvent, int, int, str]] = {}
        self._shown: str | None = None  # a leaf (its grid) or a group without results (its messages)
        self._filter = ""
        self._filter_after: str | None = None
        self.filter_var.trace_add("write", lambda *_: self._schedule_filter())
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

    def note_group(self, group: Group) -> None:
        """The group ran; it can now be found by the filter."""
        known = group.key in self._groups and (self._groups[group.key].sql or not group.sql)
        self._state(group.key, group.label, group.sql)
        if not known:
            self._refresh(group.key)

    def add_message(self, group: Group, text: str) -> None:
        new = group.key not in self._groups
        state = self._state(group.key, group.label, group.sql)
        state.messages.append(text)
        line = text.lower()
        state.search_messages.append(line)
        if state.iid is not None and state.iid == self._shown:
            self._append_message(text)
        needle = self._needle()
        # A message changes nothing with an empty filter, nor for a group already matched on its messages.
        if new or (needle and needle in line and "messages" not in state.places):
            self._refresh(group.key)

    def add(self, place: ResultPlace, event: ResultSetEvent, row_limit: int) -> str:
        state = self._state(place.parent_key, place.parent_label, "")
        state.has_results = True
        parent = self._node(place.parent_key)
        total = len(event.rows)
        text = f"{place.leaf_label} · {rows_text(total)}"
        leaf = self.tree.insert(parent, "end", text=text)
        self._fit(text, 1)
        # Keep only what a grid can show: the run log already has every row.
        self._leaves[leaf] = (replace(event, rows=event.rows[:row_limit]), row_limit, total, place.caption)
        self._refresh(place.parent_key)
        if self._shown is None and self._visible(parent):
            self.tree.selection_set(leaf)  # no see(): the first result is at the top already
            self._show(leaf)
        return leaf

    def select(self, iid: str) -> None:
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self._show(iid)

    def set_filter(self, text: str) -> None:
        self._filter = text
        for key in self._groups:
            self._refresh(key, fallback=False)
        self._fall_back_if_hidden()

    def parent_labels(self) -> list[str]:
        return [self.tree.item(iid, "text") for iid in self.tree.get_children("")]

    # --- groups ----------------------------------------------------------------
    def _state(self, key: tuple, label: str, sql: str) -> "_GroupState":
        state = self._groups.get(key)
        if state is None:
            state = self._groups[key] = _GroupState(label, sql)
        elif sql and not state.sql:
            state.sql, state.search_sql = sql, sql.lower()
        return state

    def _node(self, key: tuple) -> str:
        state = self._groups[key]
        if state.iid is None:
            state.iid = self.tree.insert("", "end", text=state.label, open=True)
            self.tree.detach(state.iid)  # _refresh places it
            self._key_of_iid[state.iid] = key
        return state.iid

    def _refresh(self, key: tuple, fallback: bool = True) -> None:
        """Show or hide one group, with its label and place in arrival order."""
        state = self._groups[key]
        places = state.places = places_found(self._needle(), state.search_label, state.search_sql,
                                             state.search_messages)
        state.visible = bool(places) if self._needle() else state.has_results
        if not state.visible:
            if state.iid is not None:
                self.tree.detach(state.iid)
        else:
            iid = self._node(key)
            text = state.label + (f" · {', '.join(places)}" if places else "")
            text += "" if state.has_results else " (no results)"
            self.tree.item(iid, text=text)
            self._fit(text, 0)
            index = 0
            for other_key, other in self._groups.items():
                if other_key == key:
                    break
                index += other.visible
            self.tree.move(iid, "", index)
        if fallback:
            self._fall_back_if_hidden()

    def _needle(self) -> str:
        return self._filter.strip().lower()

    def _visible(self, iid: str) -> bool:
        return iid in self.tree.get_children("")

    def _fall_back_if_hidden(self) -> None:
        if self._shown is None:
            return
        group_iid = self.tree.parent(self._shown) if self._shown in self._leaves else self._shown
        if not self._visible(group_iid):
            self._show_first_visible()

    def _show_first_visible(self) -> None:
        """The shown item was filtered out: show the first one still listed, or nothing."""
        for group_iid in self.tree.get_children(""):
            children = self.tree.get_children(group_iid)
            self.select(children[0] if children else group_iid)
            return
        self._clear_right()
        self.caption.configure(text="")
        self._shown = None

    # --- filter ----------------------------------------------------------------
    def _schedule_filter(self) -> None:
        if self._filter_after is not None:
            self.after_cancel(self._filter_after)
        self._filter_after = self.after(FILTER_DELAY_MS, self._apply_filter)

    def _apply_filter(self) -> None:
        self._filter_after = None
        self.set_filter(self.filter_var.get())

    def _fit(self, label: str, depth: int) -> None:
        """Widen the label column to the longest label, so the tree scrolls sideways instead of cutting it."""
        needed = self._font.measure(label) + _INDENT * (depth + 1)
        if needed > int(self.tree.column("#0", "minwidth")):
            self.tree.column("#0", minwidth=needed, width=needed)

    # --- right pane --------------------------------------------------------------
    def _on_select(self, _event=None) -> None:
        selected = self.tree.selection()
        if selected:
            self._show(selected[0])

    def _show(self, iid: str) -> None:
        if iid not in self._leaves:  # a group: its first result, or its messages when it has none
            children = self.tree.get_children(iid)
            if children:
                iid = children[0]
        if iid == self._shown:
            return
        self._clear_right()
        if iid in self._leaves:
            event, row_limit, total, caption = self._leaves[iid]
            if self._grid is None and not self._grid_host.winfo_viewable():
                self._pending = (event, row_limit, total)  # built when shown, or when asked for
            else:
                self._place_grid(event, row_limit, total)
        else:
            state = self._groups[self._key_of_iid[iid]]
            self._fill_messages(state)
            self.messages_view.pack(fill="both", expand=True)
            caption = f"{state.label} · messages"
        self.caption.configure(text=caption)
        self._shown = iid

    def _fill_messages(self, state: "_GroupState") -> None:
        self.messages_view.configure(state="normal")
        self.messages_view.delete("1.0", "end")
        self.messages_view.insert("1.0", "\n".join(state.messages))
        self.messages_view.configure(state="disabled")

    def _append_message(self, text: str) -> None:
        """Add a line to the shown messages without moving the view."""
        self.messages_view.configure(state="normal")
        empty = self.messages_view.compare("end-1c", "==", "1.0")
        self.messages_view.insert("end", text if empty else "\n" + text)
        self.messages_view.configure(state="disabled")

    @property
    def current_grid(self) -> ResultGrid | None:
        """The grid of the shown result (built now if it was waiting to be shown), else None."""
        self._build_pending()
        return self._current_grid

    def _build_pending(self) -> None:
        if self._pending is not None:
            event, row_limit, total = self._pending
            self._pending = None
            self._place_grid(event, row_limit, total)

    def _place_grid(self, event: ResultSetEvent, row_limit: int, total: int) -> None:
        if self._grid is None:
            self._grid = ResultGrid(self._grid_host, event, row_limit, total)
        else:
            self._grid.load(event, row_limit, total)
        self._current_grid = self._grid
        self._grid.pack(fill="both", expand=True)

    def _clear_right(self) -> None:
        self._pending = None
        if self._current_grid is not None:
            self._current_grid.pack_forget()  # kept: refilled for the next result
            self._current_grid = None
        self.messages_view.pack_forget()

    def destroy(self) -> None:
        if self._filter_after is not None:
            self.after_cancel(self._filter_after)
            self._filter_after = None
        super().destroy()
