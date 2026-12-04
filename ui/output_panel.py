"""Run output: status line plus a tab per environment with Messages and Results."""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from config import DEFAULT_GRID_ROW_LIMIT
from run_controller import (
    EnvFinishedEvent,
    EnvStartedEvent,
    RunFinishedEvent,
    ScriptFinishedEvent,
    ScriptStartedEvent,
)
from sql_runner import (
    CANCELLED,
    FAILED,
    NOT_RUN,
    OK,
    RUNNING,
    SKIPPED,
    BatchErrorEvent,
    MessageEvent,
    QuietBatchEvent,
    ResultSetEvent,
)
from result_places import ResultPlacer
import platforms
from ui.fonts import mono, mono_font, zoomable
from ui.env_colours import STATUS_SHARE, bar, muted, square
from ui.outlines import tab_element
from ui.scrolling import AutoScrollbar
from ui.text_menu import add_copy_menu
from ui.theme import style_menu, current_palette, on_theme_change, style_text
from ui.results_navigator import ResultGrid, ResultsNavigator  # noqa: F401  (ResultGrid kept importable from here)

STATUS_ICONS = {OK: "✔", FAILED: "✖", SKIPPED: "↷", CANCELLED: "■", NOT_RUN: "—", RUNNING: "▶"}

CLOSABLE_STYLE = "Closable.TNotebook"
_CLOSE_ELEMENT = "mesr_close"
# Per Tk application and ttk theme: a ttk element and layout belong to the theme they were made in, so each theme
# (light, dark, vista without sv-ttk) gets its own; the style element refers to the images by name.
_CLOSE_IMAGES: dict[tuple[str, str], list[tk.PhotoImage]] = {}


def _cross_image(master, color: str, size: int = 12, gap: int = 4) -> tk.PhotoImage:
    """A ✕ of size×size, with a transparent gap on the left to keep it off the tab label."""
    image = tk.PhotoImage(master=master, width=size + gap, height=size)
    for i in range(3, size - 3):
        for dx in (0, 1):  # 2px wide strokes
            if i + dx < size - 3:
                image.put(color, (gap + i + dx, i))
                image.put(color, (gap + size - 1 - i - dx, i))
    return image


def _tab_font(widget) -> tkfont.Font:
    """The font of the tab labels (the theme's, else TkDefaultFont): the bar is as wide as the name."""
    name = str(ttk.Style(widget).lookup("TNotebook.Tab", "font")) or "TkDefaultFont"
    try:
        return tkfont.nametofont(name, root=widget)
    except tk.TclError:
        return tkfont.Font(root=widget, font=name)


def closable_notebook_style(widget) -> str:
    """A Notebook style whose tabs show a ✕ after the label. Made once per Tk application and ttk theme."""
    root = widget.winfo_toplevel().nametowidget(".")
    style = ttk.Style(root)
    key = (str(root.tk), style.theme_use())
    if key not in _CLOSE_IMAGES:
        # Tk marks the whole tab "active" on hover, so: grey, darker on a hovered tab, red while pressed.
        colours = current_palette(root)
        images = [_cross_image(root, colours[c]) for c in ("cross_idle", "cross_hover", "cross_pressed")]
        _CLOSE_IMAGES[key] = images
        style.element_create(_CLOSE_ELEMENT, "image", images[0],
                             ("active", "pressed", "!disabled", images[2]),
                             ("active", "!disabled", images[1]),
                             border=6, sticky="")
        style.layout(f"{CLOSABLE_STYLE}.Tab", [
            (tab_element(root, plain=True), {"sticky": "nswe", "children": [
                ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
                    ("Notebook.focus", {"side": "top", "sticky": "nswe", "children": [
                        ("Notebook.label", {"side": "left", "sticky": ""}),
                        (_CLOSE_ELEMENT, {"side": "left", "sticky": ""}),
                    ]}),
                ]}),
            ]}),
        ])
    return CLOSABLE_STYLE


def status_line(rows: list[tuple[str, str, float | None]], progress: dict[str, tuple[int, int]] | None = None) -> str:
    parts = []
    for name, status, duration in rows:
        part = f"{name} {STATUS_ICONS.get(status, status)}"
        if progress and name in progress:
            number, total = progress[name]
            part += f" {number}/{total}"
        if duration is not None and status != NOT_RUN:
            part += f" {duration:.1f}s"
        parts.append(part)
    return " │ ".join(parts)


STATUS_SEPARATOR = " │ "
MAX_STATUS_LINES = 3  # more lines scroll
TAB_NAME_LIMIT = 24  # a longer environment name is cut on its tab; the ▾ list shows it whole
TAB_EXTRA = 40  # what a tab adds around its label (padding, ✕) until a shown tab has been measured


def short_name(name: str, limit: int = TAB_NAME_LIMIT) -> str:
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"


def wrap_parts(widths: list[int], separator: int, available: int) -> list[list[int]]:
    """The parts' indexes per line: as many whole parts as fit (with `separator` between them); a part wider than
    the line gets a line of its own."""
    lines: list[list[int]] = []
    width = 0
    for index, part in enumerate(widths):
        if lines and lines[-1] and width + separator + part <= available:
            lines[-1].append(index)
            width += separator + part
        else:
            lines.append([index])
            width = part
    return lines


def tab_window(widths: list[int], available: int, first: int, selected: int | None) -> tuple[int, int]:
    """(first, last) of the tabs to show: from `first` while they fit, moved so that `selected` is shown, and pulled
    back to fill the room left at the end. At least one tab is shown, however wide."""
    count = len(widths)
    if count == 0:
        return 0, -1
    if sum(widths) <= available:
        return 0, count - 1
    first = max(0, min(first, count - 1))
    if selected is not None and selected < first:
        first = selected
    last, total = first, widths[first]
    while last + 1 < count and total + widths[last + 1] <= available:
        last += 1
        total += widths[last]
    if selected is not None and selected > last:
        first = last = selected
        total = widths[selected]
    while first > 0 and total + widths[first - 1] <= available:
        first -= 1
        total += widths[first]
    return first, last


class EnvTab(ttk.Frame):
    def __init__(self, master, batches=(), scripts=None):
        super().__init__(master)
        inner = ttk.Notebook(self)
        inner.pack(fill="both", expand=True)

        messages_frame = ttk.Frame(inner)
        self.messages = tk.Text(messages_frame, wrap="word", state="disabled", font=mono_font(self),
                                width=1, height=1)  # sized by the layout, not by the font
        zoomable(self.messages)
        scroll = ttk.Scrollbar(messages_frame, orient="vertical", command=self.messages.yview)
        self.messages.configure(yscrollcommand=scroll.set)
        on_theme_change(self.messages, lambda colours: (
            style_text(self.messages, colours), self.messages.tag_configure("error", foreground=colours["error_fg"])))
        add_copy_menu(self.messages)
        self.messages.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.results = ResultsNavigator(inner)
        inner.add(messages_frame, text="Messages")
        inner.add(self.results, text="Results")
        self._placer = ResultPlacer(batches, scripts)

    def start_script(self, number: int, label: str, attempt: int) -> None:
        """Multi-script mode: the following result sets belong to this script and attempt."""
        self._placer.start_script(number, label, attempt)
        self.results.note_group(self._placer.group(0))

    def start_attempt(self, attempt: int) -> None:
        """Script mode: a retry of the whole script."""
        self._placer.start_attempt(attempt)

    def add_message(self, text: str, error: bool = False, batch: int | None = None) -> None:
        """`batch`: the batch the line belongs to, so the Results filter can find it; None for the app's own lines."""
        self.messages.configure(state="normal")
        self.messages.insert("end", text + "\n", ("error",) if error else ())
        self.messages.see("end")
        self.messages.configure(state="disabled")
        group = None if batch is None else self._placer.group(batch)
        if group is not None:
            self.results.add_message(group, text)

    def note_batch(self, batch: int) -> None:
        """A batch ran without any output."""
        group = self._placer.group(batch)
        if group is not None:
            self.results.note_group(group)

    def add_result(self, event: ResultSetEvent, row_limit: int) -> None:
        self.results.note_group(self._placer.group(event.batch))
        self.results.add(self._placer.place(event), event, row_limit)

    def message_text(self) -> str:
        return self.messages.get("1.0", "end-1c")


class OutputPanel(ttk.Frame):
    """Results per environment. A run clears only its own environments; tabs can be closed by hand."""

    def __init__(self, master):
        super().__init__(master)
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        self.clear_button = ttk.Button(bar, text="Clear all", command=self.clear_all)
        self.clear_button.pack(side="right", padx=(4, 0))
        # Read-only lines: a Text, so each environment can have a square in its type's colour. It wraps between
        # environments, up to MAX_STATUS_LINES; more scroll.
        status_box = ttk.Frame(bar)
        status_box.pack(side="left", fill="x", expand=True, pady=(3, 0))
        status_box.columnconfigure(0, weight=1)
        self.status = tk.Text(status_box, height=1, width=1, wrap="none", borderwidth=0, highlightthickness=0,
                              font=mono(self), takefocus=0, cursor="arrow", state="disabled")
        self.status.grid(row=0, column=0, sticky="ew")
        self._status_scroll = AutoScrollbar(status_box, orient="vertical", command=self.status.yview)
        self._status_scroll.grid(row=0, column=1, sticky="ns")
        self.status.configure(yscrollcommand=self._status_scroll.set)
        self._status_box = status_box
        self._status_width = 0  # the width the status line was last laid out for
        status_box.bind("<Configure>", self._on_status_resize, add=True)
        self._status_plain = ""
        self.tabs = ttk.Notebook(self, style=closable_notebook_style(self))
        # After a switch the new ttk theme needs its own ✕ element and tab layout.
        on_theme_change(self.tabs, lambda colours: (closable_notebook_style(self), self._forget_tab_extra(),
                                                    self._show_bars(), self._update_status()))
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: (self._show_bars(), self.fit_tabs()), add=True)
        self.tabs.bind("<Configure>", lambda e: self.fit_tabs(), add=True)
        self.tabs.pack(fill="both", expand=True)
        # ◀ ▶ ▾ at the right end of the tab row, while some tabs are hidden (ttk tabs neither scroll nor wrap)
        self._nav = ttk.Frame(self)
        self.left_btn = ttk.Button(self._nav, text="◀", width=2, style="Toolbutton", command=lambda: self.scroll_tabs(-1))
        self.right_btn = ttk.Button(self._nav, text="▶", width=2, style="Toolbutton", command=lambda: self.scroll_tabs(1))
        self.list_btn = ttk.Button(self._nav, text="▾", width=2, style="Toolbutton", command=self._show_list_menu)
        for button in (self.left_btn, self.right_btn, self.list_btn):
            button.pack(side="left")
        self._nav_shown = False
        self._first = 0  # index of the first tab shown
        self._fit_width = 0  # the width the tabs were last fitted to
        self._tab_extra: int | None = None  # measured on a shown tab; TAB_EXTRA until then
        self._list_menu = tk.Menu(self, tearoff=False)
        on_theme_change(self._list_menu, lambda colours, menu=self._list_menu: style_menu(menu, colours))
        self._pressed_close: int | None = None  # index of the tab whose ✕ is held down
        self.tabs.bind("<ButtonPress-1>", self._on_close_press, add=True)
        self.tabs.bind("<ButtonRelease-1>", self._on_close_release, add=True)
        if platforms.middle_button():
            self.tabs.bind(platforms.middle_button(), self._on_middle_click)
        for button in platforms.right_buttons():
            self.tabs.bind(button, self._on_right_click)
        self._menu = tk.Menu(self, tearoff=False)
        on_theme_change(self._menu, lambda colours, menu=self._menu: style_menu(menu, colours))
        self._env_tabs: dict[str, EnvTab] = {}
        self._colours: dict[str, str | None] = {}  # env -> its type's colour (#rrggbb) or None
        self._rows: dict[str, list] = {}
        self._progress: dict[str, tuple[int, int]] = {}  # Multi-script mode: env -> (script number, total)
        self.busy: set[str] = set()  # environments of the run in progress: their tabs cannot be closed
        self.row_limit = DEFAULT_GRID_ROW_LIMIT
        self.update_buttons()
        self._update_status()  # the status line's colours now: the theme's first call came before _rows existed

    def reset(self, env_names: list[str], row_limit: int, batches=(), scripts=None,
              colours: dict[str, str | None] | None = None) -> None:
        """Start a run: fresh tabs for these environments (in place if they exist); others stay.

        `batches`: those of a single-script run, so results can be grouped by the file markers of a glued script.
        `scripts`: script number -> text in Multi-script mode, so the filter can search it.
        `colours`: env -> its type's colour, for the bar under its tab and its square in the status line."""
        for name in env_names:
            fresh = EnvTab(self.tabs, batches, scripts)
            old = self._env_tabs.get(name)
            if old is not None:
                index = self.tabs.index(old)
                self.tabs.forget(old)
                old.destroy()
                position = index if index < len(self.tabs.tabs()) else "end"  # it was the last tab
                self.tabs.insert(position, fresh, text=short_name(name))
            else:
                self.tabs.add(fresh, text=short_name(name))
            self._env_tabs[name] = fresh
            self._colours[name] = (colours or {}).get(name)
            self._rows[name] = [NOT_RUN, None]
            self._progress.pop(name, None)
        self.row_limit = row_limit
        self._show_bars()
        self._update_status()
        self.update_buttons()
        self.fit_tabs()

    # --- the tab row: the tabs that fit, ◀ ▶ ▾ for the rest ---

    def fit_tabs(self, available: int | None = None) -> None:
        """Show the tabs that fit (with the selected one), hide the rest, and show ◀ ▶ ▾ while any is hidden.
        `available`: the row's width (tests); else the notebook's own, once it has one."""
        if not hasattr(self, "_nav"):
            return  # a theme call while the panel is being made
        if available is None:
            width = self.tabs.winfo_width()
            available = width if width > 1 else self._fit_width
        if available <= 1:
            return  # not laid out yet: <Configure> fits it
        self._fit_width = available
        tabs = self.tabs.tabs()
        self._measure_tab_extra()
        widths = [self._tab_width(tab) for tab in tabs]
        selected = self.tabs.index("current") if self.tabs.select() else None
        overflow = sum(widths) > available
        room = available - (self._nav.winfo_reqwidth() if overflow else 0)
        first, last = tab_window(widths, room, self._first, selected)
        self._first = first
        for index, tab in enumerate(tabs):
            state = "normal" if first <= index <= last else "hidden"
            if str(self.tabs.tab(tab, "state")) != state:
                self.tabs.tab(tab, state=state)
        if overflow:
            self.left_btn.configure(state="normal" if first > 0 else "disabled")
            self.right_btn.configure(state="normal" if last < len(tabs) - 1 else "disabled")
            if not self._nav_shown:
                self._nav.place(in_=self.tabs, relx=1.0, x=0, y=0, anchor="ne")
        elif self._nav_shown:
            self._nav.place_forget()
        self._nav_shown = overflow

    def scroll_tabs(self, step: int) -> None:
        """Shift the shown tabs by one; a selected tab that would leave the row hands the selection to its
        neighbour (ttk cannot hide the selected tab)."""
        tabs = self.tabs.tabs()
        if not tabs:
            return
        shown = [i for i, tab in enumerate(tabs) if str(self.tabs.tab(tab, "state")) != "hidden"]
        first = max(0, min(self._first + step, len(tabs) - 1))
        if step > 0 and shown and shown[-1] >= len(tabs) - 1:
            return  # the last tab is already shown
        count = len(shown) or 1
        selected = self.tabs.index("current") if self.tabs.select() else None
        self._first = first
        if selected is not None and not first <= selected < first + count:
            self.tabs.select(tabs[first if selected < first else min(first + count - 1, len(tabs) - 1)])
        self.fit_tabs()

    def show_env(self, name: str) -> None:
        tab = self._env_tabs.get(name)
        if tab is not None:
            self.tabs.select(tab)
            self.fit_tabs()

    def list_menu_labels(self) -> list[str]:
        """Build the ▾ list: every environment by its full name, in tab order, with its type's square."""
        self._list_menu.delete(0, "end")
        labels = []
        selected = self._selected_name()
        for tab in self.tabs.tabs():
            name = self._name_of(tab)
            if name is None:
                continue
            labels.append(name)
            self._list_menu.add_command(label=("● " if name == selected else "   ") + name,
                                        image=square(self, self._colours.get(name)), compound="left",
                                        command=lambda n=name: self.show_env(n))
        return labels

    def _show_list_menu(self) -> None:
        self.list_menu_labels()
        self._list_menu.tk_popup(self.list_btn.winfo_rootx(),
                                 self.list_btn.winfo_rooty() + self.list_btn.winfo_height())

    def scroll_buttons_shown(self) -> bool:
        return self._nav_shown

    def first_shown(self) -> int:
        return self._first

    def _tab_width(self, tab) -> int:
        extra = TAB_EXTRA if self._tab_extra is None else self._tab_extra
        return _tab_font(self).measure(str(self.tabs.tab(tab, "text"))) + extra

    def _forget_tab_extra(self) -> None:
        if hasattr(self, "_tab_extra"):
            self._tab_extra = None  # another theme: other padding

    def _measure_tab_extra(self) -> None:
        """Learn what a tab adds around its label from the first shown tab (hidden tabs cannot be measured)."""
        if self._tab_extra is not None or not self.tabs.winfo_ismapped():
            return
        tabs = self.tabs.tabs()
        shown = [i for i, tab in enumerate(tabs) if str(self.tabs.tab(tab, "state")) != "hidden"]
        if not shown:
            return
        index, xs = shown[0], []
        for x in range(0, min(self.tabs.winfo_width(), 1000)):
            try:
                if self.tabs.index(f"@{x},10") == index:
                    xs.append(x)
            except tk.TclError:
                continue
        if xs:
            label = _tab_font(self).measure(str(self.tabs.tab(tabs[index], "text")))
            self._tab_extra = max(16, min(120, xs[-1] - xs[0] + 1 - label))

    def tab_colour(self, name: str) -> str | None:
        return self._colours.get(name)

    def _show_bars(self) -> None:
        """Each result tab's bar: thin and muted in its type's colour; the selected one thick in full colour (the
        accent for an untyped one, so the selected tab is always marked)."""
        if not hasattr(self, "_env_tabs"):
            return  # the first theme call comes while the panel is being made
        palette = current_palette(self)
        font = _tab_font(self)
        selected = self.tabs.select()
        for name, tab in self._env_tabs.items():
            if not tab.winfo_exists() or str(tab) not in self.tabs.tabs():
                continue
            colour, width = self._colours.get(name), font.measure(short_name(name))
            if str(tab) == selected:
                image = bar(self, colour or palette["accent"], width, thick=True)
            else:
                image = bar(self, muted(colour, palette["tab_bg"]) if colour else None, width, thick=False)
            self.tabs.tab(tab, image=image, compound="bottom")

    def set_busy(self, env_names) -> None:
        self.busy = set(env_names)
        self.update_buttons()

    def close_tab(self, name: str) -> bool:
        if name in self.busy or name not in self._env_tabs:
            return False
        tab = self._env_tabs.pop(name)
        self.tabs.forget(tab)
        tab.destroy()
        self._rows.pop(name, None)
        self._progress.pop(name, None)
        self._update_status()
        self.update_buttons()
        self.fit_tabs()
        return True

    def close_selected(self) -> None:
        name = self._selected_name()
        if name:
            self.close_tab(name)

    def clear_all(self) -> None:
        if self.busy:
            return
        for name in list(self._env_tabs):
            self.close_tab(name)

    def update_buttons(self) -> None:
        self.clear_button.configure(state="normal" if self._env_tabs and not self.busy else "disabled")

    def _close_index_at(self, x: int, y: int) -> int | None:
        """The index of the tab whose ✕ is at (x, y), else None."""
        if not self.tabs.identify(x, y).endswith(_CLOSE_ELEMENT):
            return None
        try:
            return int(self.tabs.index(f"@{x},{y}"))
        except tk.TclError:
            return None

    def _on_close_press(self, event):
        index = self._close_index_at(event.x, event.y)
        if index is None:
            return None
        self._pressed_close = index
        self.tabs.state(["pressed"])
        return "break"  # a click on ✕ closes the tab without selecting it

    def _on_close_release(self, event):
        index, self._pressed_close = self._pressed_close, None
        if index is None:
            return None
        self.tabs.state(["!pressed"])
        if self._close_index_at(event.x, event.y) == index:  # released on the same ✕
            name = self._name_of(self.tabs.tabs()[index])
            if name and not self.close_tab(name):
                self.bell()  # the environment is part of the run in progress
        return "break"

    def _selected_name(self) -> str | None:
        current = self.tabs.select()
        return self._name_of(current) if current else None

    def _name_of(self, tab_id) -> str | None:
        widget = self.tabs.nametowidget(tab_id)
        return next((n for n, t in self._env_tabs.items() if t is widget), None)

    def _tab_at(self, event) -> str | None:
        try:
            index = self.tabs.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return None
        return self._name_of(self.tabs.tabs()[index])

    def _on_middle_click(self, event) -> None:
        name = self._tab_at(event)
        if name:
            self.close_tab(name)

    def _on_right_click(self, event) -> None:
        name = self._tab_at(event)
        self._menu.delete(0, "end")
        self._menu.add_command(label=f"Close {name}" if name else "Close",
                               state="normal" if name and name not in self.busy else "disabled",
                               command=lambda: self.close_tab(name))
        self._menu.add_command(label="Clear all", state="normal" if self._env_tabs and not self.busy else "disabled",
                               command=self.clear_all)
        self._menu.tk_popup(event.x_root, event.y_root)

    def env_tab(self, name: str) -> EnvTab:
        return self._env_tabs[name]

    def status_text(self) -> str:
        return self._status_plain  # without the colour squares

    def handle(self, event) -> None:
        if isinstance(event, MessageEvent):
            self.env_tab(event.env).add_message(event.text, batch=event.batch)
        elif isinstance(event, BatchErrorEvent):
            prefix = "" if event.batch == 0 else f"Batch {event.batch} (line {event.start_line}): "
            self.env_tab(event.env).add_message(prefix + event.text, error=True, batch=event.batch)
        elif isinstance(event, QuietBatchEvent):
            self.env_tab(event.env).note_batch(event.batch)
        elif isinstance(event, ResultSetEvent):
            self.env_tab(event.env).add_result(event, self.row_limit)
        elif isinstance(event, ScriptStartedEvent):
            tab = self.env_tab(event.env)
            self._progress[event.env] = (event.number, event.total)
            tab.start_script(event.number, event.label, event.attempt)
            if event.attempt == 1:
                tab.add_message(f"=== {event.number}/{event.total} {event.label} ===")
            else:
                tab.add_message(f"--- Retry script {event.number}/{event.total}, attempt {event.attempt} ---")
        elif isinstance(event, ScriptFinishedEvent):
            if event.status == SKIPPED:
                total = self._progress.get(event.env, (event.number, event.number))[1]
                self.env_tab(event.env).add_message(f"--- Script {event.number}/{total} skipped ---")
        elif isinstance(event, EnvStartedEvent):
            self._rows[event.env] = [RUNNING, None]
            tab = self.env_tab(event.env)
            if event.attempt > 1:
                tab.add_message(f"--- Retry, attempt {event.attempt} ---")
                tab.start_attempt(event.attempt)
            self.tabs.select(tab)
        elif isinstance(event, EnvFinishedEvent):
            self._rows[event.env] = [event.status, event.duration_sec]
            self.env_tab(event.env).add_message(
                f"{event.env}: {event.status} in {event.duration_sec:.1f}s", error=event.status == FAILED
            )
        elif isinstance(event, RunFinishedEvent):
            for name, status in event.statuses.items():
                self._rows.setdefault(name, [status, None])[0] = status
        self._update_status()

    def _update_status(self) -> None:
        if not hasattr(self, "_rows"):
            return  # the first theme call comes while the panel is being made
        rows = [(n, s, d) for n, (s, d) in self._rows.items()]
        self._status_plain = status_line(rows, self._progress)
        self.layout_status()

    def _on_status_resize(self, event) -> None:
        if event.width != self._status_width:  # a height change (more or fewer lines) needs no new layout
            self.layout_status()

    def layout_status(self, available: int | None = None) -> None:
        """Write the status line, wrapped between environments to `available` pixels (tests), else to the
        width of its place; at most MAX_STATUS_LINES lines tall, more scroll."""
        if not hasattr(self, "_rows"):
            return
        if available is None:
            width = self._status_box.winfo_width()
            available = width if width > 1 else 10 ** 6  # not laid out yet: one line; <Configure> wraps it
        self._status_width = available
        rows = [(n, s, d) for n, (s, d) in self._rows.items()]
        font = tkfont.Font(root=self, font=self.status.cget("font"))
        parts = [("■ " if self._colours.get(row[0]) else "") + status_line([row], self._progress) for row in rows]
        widths = [font.measure(part) for part in parts]
        separator = font.measure(STATUS_SEPARATOR)
        margin = 2 * int(self.status.cget("padx") or 0) + 4
        lines = wrap_parts(widths, separator, available - margin)
        if len(lines) > MAX_STATUS_LINES:  # the scrollbar takes its width
            lines = wrap_parts(widths, separator, available - margin - self._status_scroll.winfo_reqwidth())
        palette = current_palette(self)
        style = ttk.Style(self)
        self.status.configure(state="normal", background=palette["frame_bg"],
                              foreground=str(style.lookup("TLabel", "foreground")) or palette["text_fg"],
                              height=max(1, min(MAX_STATUS_LINES, len(lines))))
        self.status.delete("1.0", "end")
        for number, line in enumerate(lines):
            if number:
                self.status.insert("end", "\n")
            for position, index in enumerate(line):
                if position:
                    self.status.insert("end", STATUS_SEPARATOR)
                row = rows[index]
                colour = self._colours.get(row[0])
                if colour:
                    tag = "type_" + colour.lstrip("#")  # no space: Tk would split the name
                    self.status.tag_configure(tag, foreground=muted(colour, palette["frame_bg"], STATUS_SHARE))
                    self.status.insert("end", "■ ", tag)
                self.status.insert("end", status_line([row], self._progress))
        self.status.configure(state="disabled")
