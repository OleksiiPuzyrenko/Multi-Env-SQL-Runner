"""Main window: wires the environment panel, script editor, run controls and output."""
from __future__ import annotations

import queue
import threading
import traceback
from dataclasses import replace
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont, ttk
from ui import messages as messagebox  # themed, same API

from config import (
    type_colour,
    custom_theme_problems,
    GEOMETRY_RE,
    GRID_ROW_LIMIT_MAX,
    GRID_ROW_LIMIT_MIN,
    ConfigStore,
    expand_folder,
    group_label,
    ordered_targets,
    target_groups,
    valid_grid_row_limit,
)
from credentials import CredentialStore, default_backend, make_connect
from run_controller import ABORT, PromptBridge, PromptRequest, RunController
import platforms
from platforms import is_maximized, set_maximized
from ui import fonts
from ui.sashes import throttle_drag
from ui.placement import desktop_bounds
from ui.theme import SLATE, apply_theme, current_theme, dress_window, on_theme_change, resolve_theme, themes_usable
from run_log import RunLog
from sql_runner import ResultSetEvent
from script_package import PackageError, ScriptItem, foreign_files, liquibase_problems, load_package
from liquibase import liquibase_warnings, script_mode
import engines
from engines import get_engine, open_connection
from engines.postgresql import MODE_TEXT, ScriptError

PG_MODE_LABELS = {"whole": "Whole script", "statement": "Statement by statement"}
THEME_LABELS = {"system": "System", "light": "Light", "dark": "Dark", "slate": "Slate", "custom": "Custom"}
MULTI_MODE_NOTE = "(default for files without -- mesr:)"
from ui.dialogs import ask_failure_choice, ask_password, confirm_protected, confirm_run, show_about
from ui.connection_test import ConnectionTester
from engines import ENGINE_LABELS
from ui.engine_tab import EngineTab
from ui.env_panel import NOT_SAVED, EnvPanel, engine_icons
from ui.icons import icon_button
from ui.scrolling import apply_column_widths, column_widths
from ui.output_panel import OutputPanel
from ui.script_editor import ScriptEditor

def open_path(path) -> None:
    """Open a file or folder with the system's default program (Explorer, Finder, the file manager)."""
    platforms.open_path(path)


POLL_MS = 50
CLOSE_TIMEOUT_MS = 10_000
_DONE = object()
MIN_VISIBLE = 100  # px of the window that must stay on screen to keep a saved position
SETTLE_MS = 1500  # after start, the window has its final size (geometry, maximize, first layout)
MIN_SASH = 50  # a saved splitter closer to the edge than this is treated as "not saved"


DEFAULT_GEOMETRY = "1400x900"  # the first start (no size saved yet)


def fit_geometry(geometry: str, screen: tuple[int, int, int, int]) -> str:
    """Fit a saved "WxH+X+Y" to the desktop (left, top, width, height); drop an off-screen position."""
    m = GEOMETRY_RE.match(geometry or "")
    if not m:
        return ""
    left, top, width, height = screen
    w, h = min(int(m.group(1)), width), min(int(m.group(2)), height)
    if m.group(3) is None:
        return f"{w}x{h}"
    x, y = int(m.group(3)), int(m.group(4))
    visible = (
        x + w - MIN_VISIBLE >= left and x + MIN_VISIBLE <= left + width
        and top <= y <= top + height - MIN_VISIBLE
    )
    return f"{w}x{h}+{x}+{y}" if visible else f"{w}x{h}"


def log_folder_of(config, app_dir: Path) -> Path:
    """The run log folder: log_folder with %VARIABLES% expanded, else logs\\ next to the app."""
    configured = expand_folder(config.log_folder)
    return Path(configured) if configured else Path(app_dir) / "logs"


def log_event(run_log, event):
    """Write the event to the run log; a result set comes back carrying the path of its CSV file."""
    path = run_log.handle(event)
    if isinstance(event, ResultSetEvent) and path is not None:
        return replace(event, csv_path=str(path))
    return event


class MainWindow:
    def __init__(self, root: tk.Tk, store: ConfigStore, app_dir: Path):
        self.root = root
        self.store = store
        # The theme before any widget is laid out: a switch afterwards re-measures everything (and on Linux moved
        # a just-restored splitter by a pixel); the window also does not flash light before turning dark.
        apply_theme(root, resolve_theme(store.config.theme, platforms.windows_dark_mode()),
                    store.config.custom_theme)
        throttle_drag(root)
        fonts.set_size(root, store.config.editor_font_size)  # before the editors are made
        fonts.size_listeners(root)[:] = [self._font_size_zoomed]
        self.credentials = CredentialStore(default_backend())
        self.app_dir = Path(app_dir)
        self.ui_queue: queue.Queue = queue.Queue()
        self.controller: RunController | None = None
        self._pending_prompt: PromptRequest | None = None
        self._run_log_folder: Path | None = None
        self._log_error_reported = False
        self._closing = False
        self._destroyed = False

        self.status_var = tk.StringVar(value="; ".join(store.warnings) or "Ready")
        status_bar = ttk.Frame(root)
        status_bar.pack(side="bottom", fill="x")
        self.logs_btn = icon_button(status_bar, "Logs", "logs", command=self.open_log_folder)
        self.logs_btn.pack(side="right", padx=(2, 4), pady=2)
        self.edit_config_btn = icon_button(status_bar, "Edit config", "edit_config", command=self.edit_config)
        self.edit_config_btn.pack(side="right", padx=2, pady=2)
        self.about_btn = ttk.Button(status_bar, text=platforms.about_label(), command=lambda: show_about(self.root))
        self.about_btn.pack(side="right", padx=2, pady=2)
        self.theme_box = ttk.Combobox(status_bar, values=list(THEME_LABELS.values()), state="readonly", width=8)
        self.theme_box.pack(side="right", padx=(2, 8), pady=2)
        self.theme_box.bind("<<ComboboxSelected>>", lambda e: self.set_theme_choice(
            next(k for k, v in THEME_LABELS.items() if v == self.theme_box.get())))
        ttk.Label(status_bar, text="Theme:").pack(side="right", padx=(8, 2))
        status_font = tkfont.nametofont("TkDefaultFont", root=root).copy()
        status_font.configure(weight="bold")
        ttk.Label(status_bar, textvariable=self.status_var, anchor="w", relief="sunken", font=status_font).pack(
            side="left", fill="x", expand=True
        )

        outer = self.outer = ttk.PanedWindow(root, orient="vertical")
        outer.pack(fill="both", expand=True, padx=6, pady=6)
        upper = ttk.Frame(outer)
        self.notebook = ttk.Notebook(upper)
        self.notebook.pack(fill="both", expand=True)
        self.tabs: dict[str, EngineTab] = {}
        self._running_tab: EngineTab | None = None
        icons = engine_icons(root)
        tester = ConnectionTester(store, self.credentials)
        for engine in engines.available_engines():
            tab = EngineTab(
                self.notebook, engine, store, self.set_status, self._start, tester,
                self._sync_mode_from_script,
                self._panel_changed,
            )
            self.notebook.add(tab, text=ENGINE_LABELS[engine], image=icons.get(engine, ""), compound="left")
            self.tabs[engine] = tab

        run_bar = ttk.Frame(upper)
        run_bar.pack(fill="x", pady=(6, 0))
        self.run_checked_btn = icon_button(run_bar, "Run checked", "run", command=self.run_checked)
        self.run_selected_btn = icon_button(run_bar, "Run selected", "run", command=self.run_selected)
        self.run_group_btn = icon_button(run_bar, "Run group", "run", command=self.run_group)
        self.run_all_btn = icon_button(run_bar, "Run all", "run", command=self.run_all)
        self.stop_btn = icon_button(run_bar, "Stop", "stop", command=self.stop, state="disabled")
        for button in (self.run_selected_btn, self.run_checked_btn, self.run_group_btn, self.run_all_btn,
                       self.stop_btn):
            button.pack(side="left", padx=(0, 4))
        ttk.Label(run_bar, text="Rows in Results:").pack(side="left", padx=(16, 4))
        self.row_limit_var = tk.StringVar(value=str(store.config.grid_row_limit))
        self.row_limit_spin = ttk.Spinbox(
            run_bar, from_=GRID_ROW_LIMIT_MIN, to=GRID_ROW_LIMIT_MAX, increment=10, width=8,
            textvariable=self.row_limit_var, command=self._commit_row_limit,
        )
        self.row_limit_spin.pack(side="left")
        self.pg_mode_frame = ttk.Frame(run_bar)
        ttk.Label(self.pg_mode_frame, text="PostgreSQL:").pack(side="left", padx=(0, 4))
        self.pg_mode_var = tk.StringVar(value=PG_MODE_LABELS["whole"])
        # Script and Multi-script keep their own value, so the editor's -- mesr: line never sets the list's default.
        self._pg_modes = {"script": "whole", "multi": "whole"}
        self._pg_view = "script"
        self.pg_mode_box = ttk.Combobox(
            self.pg_mode_frame, textvariable=self.pg_mode_var, values=list(PG_MODE_LABELS.values()),
            state="readonly", width=22,
        )
        self.pg_mode_box.pack(side="left")
        self.pg_mode_box.bind("<<ComboboxSelected>>", lambda e: self._pg_mode_picked())
        self.pg_mode_note = ttk.Label(self.pg_mode_frame, text="")
        on_theme_change(self.pg_mode_note, lambda colours: self.pg_mode_note.configure(foreground=colours["note_fg"]))
        self.pg_mode_note.pack(side="left", padx=4)
        self.row_limit_spin.bind("<FocusOut>", lambda e: self._commit_row_limit())
        self.row_limit_spin.bind("<Return>", lambda e: self._commit_row_limit())

        # One output panel per tab; the active tab's panel is the one shown.
        output_area = ttk.Frame(outer)
        self.outputs: dict[str, OutputPanel] = {engine: OutputPanel(output_area) for engine in self.tabs}
        self._run_output: OutputPanel | None = None
        outer.add(upper, weight=3)
        outer.add(output_area, weight=2)
        self.select_tab(store.config.window.active_tab)
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())
        self._tab_changed()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<FocusIn>", lambda e: (self.check_config_changed(), self.refresh_system_theme()), add="+")
        self._poll_id = root.after(POLL_MS, self._poll)
        self._restore_window()
        self._restore_column_widths()
        dress_window(root)
        self._show_theme_choice()

    # --- window size and splitters ----------------------------------------------
    def _column_trees(self):
        """(config key, tree) of the lists whose column widths are remembered."""
        for engine, tab in self.tabs.items():
            yield f"env.{engine}", tab.panel.tree
            yield f"list.{engine}", tab.script_list.tree

    def _restore_column_widths(self) -> None:
        saved = self.store.config.window.column_widths
        for name, tree in self._column_trees():
            apply_column_widths(tree, saved.get(name, {}))

    def _restore_window(self) -> None:
        state = self.store.config.window
        # No saved size: a default one. The editors ask for no size of their own (so a bigger font does not move
        # the controls), and the smallest window that fits them would be cramped.
        geometry = fit_geometry(state.geometry or DEFAULT_GEOMETRY, desktop_bounds(self.root))
        if geometry:
            self.root.geometry(geometry)
        if state.maximized:
            set_maximized(self.root)
        # Sash positions only stick once the panes have their real size, so wait for it.
        self._sashes_restored = False
        self.outer.bind("<Configure>", self._on_outer_configure, add="+")
        # Each tab's splitters get their real width only when first laid out (or first shown).
        self._tab_sash_restored: set[str] = set()
        self._list_sash_restored: set[str] = set()
        self._tab_sash_applied: set[str] = set()  # the tab's own splitter is in place
        # Until the window has its final size a pane narrower than its saved splitter waits for more width; after
        # that, the saved position is clamped into the pane (so it is placed, and the user's drags are saved).
        self._sashes_settled = False
        self._settle_id = self.root.after(SETTLE_MS, self.settle_sashes)
        for engine, tab in self.tabs.items():
            tab.paned.bind("<Configure>", lambda e, eng=engine: self._on_tab_configure(eng, e), add="+")
            tab.script_list.paned.bind("<Configure>", lambda e, eng=engine: self._on_list_configure(eng, e),
                                       add="+")

    def _on_outer_configure(self, event) -> None:
        if not self._sashes_restored and event.height > MIN_SASH * 2:
            self._sashes_restored = True
            self.root.after_idle(self.restore_sashes)

    def _saved_sash(self, engine: str, name: str) -> int | None:
        state = self.store.config.window
        fallback = state.sash_top if name == "top" else None  # older configs keep one splitter for all tabs
        return state.tab_sashes.get(engine, {}).get(name, fallback)

    def _restore_once(self, done: set[str], engine: str, pane, name: str, width: int, then=None) -> None:
        if engine in done or width <= MIN_SASH * 2:
            return
        position = self._saved_sash(engine, name)
        if position is not None and position >= MIN_SASH and width < position + MIN_SASH:
            if not self._sashes_settled:
                return  # still being laid out narrower than it was: wait for its real width
            position = width - MIN_SASH  # saved on a wider screen: as far as this window allows
        done.add(engine)

        def apply() -> None:
            if not pane.winfo_exists():
                return
            if position is not None and position >= MIN_SASH:
                pane.sashpos(0, position)
            if then is not None:
                then()

        self.root.after_idle(apply)

    def settle_sashes(self) -> None:
        """The window has its final size: place the splitters still waiting for a width they will not get."""
        if self._destroyed:
            return
        self._sashes_settled = True
        for engine, tab in self.tabs.items():
            width = tab.paned.winfo_width()
            if engine not in self._tab_sash_restored:
                self._restore_once(self._tab_sash_restored, engine, tab.paned, "top", width,
                                   then=lambda e=engine: self._tab_sash_placed(e))
            elif engine in self._tab_sash_applied:
                self._place_list_sash(engine, tab.script_list.paned.winfo_width())

    def _on_tab_configure(self, engine: str, event) -> None:
        self._restore_once(self._tab_sash_restored, engine, self.tabs[engine].paned, "top", event.width,
                           then=lambda: self._tab_sash_placed(engine))

    def _tab_sash_placed(self, engine: str) -> None:
        # The tab's splitter resizes the script list, and a resize moves the list's own splitter: place that
        # one only now, at the list's final width.
        pane = self.tabs[engine].script_list.paned
        pane.update_idletasks()  # passes through the in-between widths (each a Configure): not final yet
        self._tab_sash_applied.add(engine)
        self._place_list_sash(engine, pane.winfo_width())

    def _on_list_configure(self, engine: str, event) -> None:
        self._place_list_sash(engine, event.width)

    def _place_list_sash(self, engine: str, width: int) -> None:
        if engine in self._tab_sash_applied:
            self._restore_once(self._list_sash_restored, engine, self.tabs[engine].script_list.paned, "list",
                               width)

    # --- engine tabs ------------------------------------------------------------
    def active_tab(self) -> "EngineTab":
        return self.notebook.nametowidget(self.notebook.select())

    def tab(self, engine: str) -> "EngineTab":
        return self.tabs[engine]

    def select_tab(self, engine: str) -> None:
        if engine in self.tabs:
            self.notebook.select(self.tabs[engine])
            self._tab_changed()

    @property
    def env_panel(self):
        return self.active_tab().panel

    @property
    def editor(self):
        return self.active_tab().editor

    @property
    def output(self) -> OutputPanel:
        return self.outputs[self.active_tab().engine]

    @property
    def top(self):
        return self.active_tab().paned

    def _panel_changed(self, source) -> None:
        """A panel saved a config change (add, edit, move, …): bring the other tabs up to date."""
        for tab in getattr(self, "tabs", {}).values():
            if tab.panel is not source:
                tab.panel.reload()

    def _tab_changed(self) -> None:
        if not hasattr(self, "pg_mode_frame") or not hasattr(self, "outputs"):
            return
        shown = self.output
        for panel in self.outputs.values():
            if panel is not shown:
                panel.pack_forget()
        shown.pack(fill="both", expand=True)
        if self.active_tab().multi:
            self.active_tab().script_list.refresh()  # show files that went missing meanwhile
        self._update_mode_visibility()
        self._sync_mode_from_script()

    def restore_sashes(self) -> None:
        state = self.store.config.window
        panes = [(self.outer, state.sash_main)] + [(tab.paned, self._saved_sash(engine, "top"))
                                                   for engine, tab in self.tabs.items()]
        for pane, position in panes:
            if position is not None and position >= MIN_SASH:
                try:
                    pane.sashpos(0, position)
                except tk.TclError:
                    pass

    def _save_window_state(self) -> None:
        # config.json edited outside meanwhile (not picked up yet): take that edit, then add the window to it,
        # rather than losing the window's sizes to the rule that an external edit is never overwritten.
        if self.store.reload_if_changed() == "error":
            return
        state = self.store.config.window
        try:
            state.maximized = is_maximized(self.root)
            if not state.maximized:  # keep the normal size to come back to
                state.geometry = self.root.geometry()
            state.sash_main = self.outer.sashpos(0)
            state.sash_top = self.top.sashpos(0)
            for engine, tab in self.tabs.items():
                # A splitter never laid out (its tab or list not shown yet) has no real position: keep the saved one.
                for name, pane, done in (("top", tab.paned, self._tab_sash_restored),
                                         ("list", tab.script_list.paned, self._list_sash_restored)):
                    if engine in done:
                        state.tab_sashes.setdefault(engine, {})[name] = pane.sashpos(0)
            if engines.POSTGRES_ENABLED:  # with one tab, keep the saved choice for when PostgreSQL is back
                state.active_tab = self.active_tab().engine
            for name, tree in self._column_trees():
                state.column_widths[name] = column_widths(tree)
        except tk.TclError:
            return
        self._save_config()

    # --- small helpers ------------------------------------------------------
    def set_status(self, text: str) -> None:
        self.status_var.set(text)

    # --- config file and log folder -------------------------------------------
    def _log_folder(self) -> Path:
        return log_folder_of(self.store.config, self.app_dir)

    def open_log_folder(self) -> None:
        folder = self._log_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_path(folder)
        except OSError as exc:
            messagebox.showerror("Logs", f"Cannot open {folder}:\n{exc}", parent=self.root)

    def edit_config(self) -> None:
        if not self.store.path.exists():
            self.store.save()
        try:
            open_path(self.store.path)
        except OSError as exc:
            messagebox.showerror("Edit config", f"Cannot open {self.store.path}:\n{exc}", parent=self.root)
            return
        self.set_status("Edit config.json and save it; the changes are picked up when you come back to this window")

    def _font_size_zoomed(self, size: int) -> None:
        """Ctrl+wheel / Ctrl+= / Ctrl+- / Ctrl+0 in an editor: kept for the next start."""
        self.store.config.editor_font_size = size
        self.set_status(f"Editor font size {size}" if self.store.save() else NOT_SAVED)

    def check_config_changed(self) -> None:
        """Pick up an external edit of config.json (not while a run is going)."""
        if self.controller is not None or self._destroyed:
            return
        outcome = self.store.reload_if_changed()
        if outcome == "reloaded":
            for tab in self.tabs.values():
                tab.panel.reload()
                tab.load_multi_state()
            self._update_mode_visibility()
            self._sync_mode_from_script()  # the PostgreSQL tab may have switched between editor and list
            self.row_limit_var.set(str(self.store.config.grid_row_limit))
            fonts.set_size(self.root, self.store.config.editor_font_size)
            self._apply_saved_theme()
            warnings = "; ".join(self.store.warnings)
            self.set_status("config.json reloaded" + (f" ({warnings})" if warnings else ""))
        elif outcome == "error":
            self.set_status("config.json has an error: the previous settings are kept and nothing is saved")
            messagebox.showerror(
                "config.json",
                f"{self.store.error}\n\nThe previous settings stay in use. Fix the file and save it again.",
                parent=self.root,
            )

    # --- theme ----------------------------------------------------------------------
    def _apply_saved_theme(self) -> None:
        """The saved choice: System follows Windows (light elsewhere); without sv-ttk the look stays as it was."""
        apply_theme(self.root, resolve_theme(self.store.config.theme, platforms.windows_dark_mode()),
                    self.store.config.custom_theme)
        self._show_theme_choice()

    def _show_theme_choice(self) -> None:
        self.theme_box.set(THEME_LABELS.get(self.store.config.theme, THEME_LABELS["system"]))
        if not themes_usable(self.root):
            self.theme_box.configure(state="disabled")
            self.set_status("Themes need the sv-ttk package: pip install sv-ttk")

    def set_theme_choice(self, choice: str) -> None:
        """A choice from the drop-down: saved in config.json and applied at once. Custom starts from Slate's colours,
        written into config.json so the user has every colour to edit."""
        if choice == "custom":
            problems = custom_theme_problems(self.store.config.custom_theme)
            if problems:
                replace = messagebox.askyesno(
                    "Custom theme",
                    "custom_theme in config.json has errors:\n" + "\n".join(problems)
                    + "\n\nReplace it with Slate's colours? (No keeps it as it is and switches to the System theme.)",
                    icon="warning", default="no", parent=self.root)
                if replace:
                    self.store.config.custom_theme = dict(SLATE)
                else:
                    choice = "system"
            elif not self.store.config.custom_theme:
                self.store.config.custom_theme = dict(SLATE)
        self.store.config.theme = choice
        self._save_config()
        self._apply_saved_theme()

    def refresh_system_theme(self) -> None:
        """System follows a change of the Windows setting while Messi runs (checked when the window gets focus)."""
        if self.store.config.theme != "system" or not themes_usable(self.root):
            return
        name = resolve_theme("system", platforms.windows_dark_mode())
        if name != current_theme(self.root):
            apply_theme(self.root, name)

    def _save_config(self) -> None:
        if not self.store.save():
            self.set_status("config.json is invalid: changes are kept in memory only and not saved")

    def _commit_row_limit(self) -> None:
        try:
            value = int(self.row_limit_var.get())
        except ValueError:
            value = None
        if value is None or not valid_grid_row_limit(value):
            self.row_limit_var.set(str(self.store.config.grid_row_limit))
            self.set_status(f"Rows in Results must be between {GRID_ROW_LIMIT_MIN} and {GRID_ROW_LIMIT_MAX}")
            return
        if value != self.store.config.grid_row_limit:
            self.store.config.grid_row_limit = value
            self._save_config()

    def _set_running(self, running: bool) -> None:
        tab = self._running_tab or self.active_tab()
        tab.panel.set_enabled(not running)
        tab.set_enabled(not running)
        for button in (self.run_checked_btn, self.run_selected_btn, self.run_group_btn, self.run_all_btn):
            button.configure(state="disabled" if running else "normal")
        self.row_limit_spin.configure(state="disabled" if running else "normal")
        self.pg_mode_box.configure(state="disabled" if running else "readonly")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self.edit_config_btn.configure(state="disabled" if running else "normal")

    # --- run ----------------------------------------------------------------
    def run_checked(self) -> None:
        self._start(self.env_panel.checked_names())

    def pg_mode(self) -> str:
        return "statement" if self.pg_mode_var.get() == PG_MODE_LABELS["statement"] else "whole"

    def _sync_mode_from_script(self) -> None:
        """A `-- mesr: …` line, else Liquibase changeset attributes, set the PostgreSQL mode switch."""
        if not hasattr(self, "pg_mode_note"):
            return  # called while the editor is still being built
        if "postgresql" not in getattr(self, "tabs", {}):
            return
        view = "multi" if self.tabs["postgresql"].multi else "script"
        if view != self._pg_view:  # the PostgreSQL tab switched between editor and list
            self._pg_modes[self._pg_view] = self.pg_mode()
            self.pg_mode_var.set(PG_MODE_LABELS[self._pg_modes[view]])
            self._pg_view = view
        if view == "multi":
            self.pg_mode_note.configure(text=MULTI_MODE_NOTE)  # a listed file's own -- mesr: line wins
            return
        text = self.tabs["postgresql"].editor.get_text()
        mode, source = script_mode(text)
        if mode is None:
            self.pg_mode_note.configure(text="")
            return
        self.pg_mode_var.set(PG_MODE_LABELS[mode])
        note = f"(from {source})"
        if source == "liquibase" and (count := len(liquibase_warnings(text))):
            note += f" ⚠ {count} warning{'s' if count > 1 else ''}"
        self.pg_mode_note.configure(text=note)

    def _pg_mode_picked(self) -> None:
        """The user chose a mode by hand: it holds for the current view (editor or list)."""
        self._pg_modes[self._pg_view] = self.pg_mode()
        self.pg_mode_note.configure(text=MULTI_MODE_NOTE if self._pg_view == "multi" else "")

    def _update_mode_visibility(self) -> None:
        if engines.POSTGRES_ENABLED and self.active_tab().engine == "postgresql":
            self.pg_mode_frame.pack(side="left", padx=(16, 0))
        else:
            self.pg_mode_frame.pack_forget()

    def run_selected(self) -> None:
        names = self.env_panel.selected_targets()
        if names is None:
            self.set_status("Select an environment in the list")
            return
        self._start(names)

    def run_group(self) -> None:
        names = self.env_panel.selected_group_targets()
        if names is None:
            self.set_status("Select an environment or a group in the list")
            return
        self._start(names)

    def run_one(self, name: str) -> None:
        self._start([name])

    def run_all(self) -> None:
        self._start([e.name for e in self.env_panel.own_environments()])

    def _start(self, names: list[str]) -> None:
        if self.controller is not None:
            return
        self._commit_row_limit()
        targets = ordered_targets(self.store.config, names)
        if not targets:
            if not self.active_tab().multi and not self.editor.get_text().strip():
                self.set_status("The script is empty")
            else:
                self.set_status("No environments selected")
            return
        target_engines = {t.engine for t in targets}
        if len(target_engines) > 1:
            message = "Selected environments mix MS SQL and PostgreSQL: run them separately."
            self.set_status(message)
            messagebox.showerror("Run", message, parent=self.root)
            return
        engine = get_engine(targets[0].engine)
        if engine.name == "postgresql" and not engines.POSTGRES_ENABLED:
            self.set_status(engines.POSTGRES_DISABLED_MESSAGE)
            messagebox.showerror("Run", engines.POSTGRES_DISABLED_MESSAGE, parent=self.root)
            return
        tab = self.tabs[engine.name]  # the script comes from the tab of the targets' engine
        postgres = engine.name == "postgresql"
        prepared = self._prepare_scripts(tab, engine, self.pg_mode() if postgres else "whole")
        if prepared is None:
            return
        scripts, title, log_text, log_label, log_stem = prepared
        modes = {s.mode for s in scripts}
        mode_text = MODE_TEXT[next(iter(modes))] if len(modes) == 1 else "per script"
        detail = f"Engine: {engine.label}" + (f", mode: {mode_text}" if postgres else "")
        target_names = [t.name for t in targets]
        groups = target_groups(targets)
        mixed = [group_label(g) for g in groups] if len(groups) > 1 else []
        extra = {"scripts": [s.label for s in scripts]} if tab.multi else {}
        if not confirm_run(self.root, title, target_names, mixed, detail=detail, **extra):
            return

        config = self.store.config
        log_folder = self._log_folder()
        try:
            run_log = RunLog(log_folder, log_text, log_label, log_stem, target_names, datetime.now(),
                             engine_label=engine.label, mode_label=mode_text if postgres else None,
                             scripts=scripts if tab.multi else None, show_modes=postgres)
        except OSError as exc:
            messagebox.showerror(
                "Run log", f"Cannot create the run log folder in {log_folder}:\n{exc}\n\nThe run was not started.",
                parent=self.root,
            )
            return

        self._run_output = self.outputs[tab.engine]  # results of a run stay on its own tab
        self._run_output.reset(target_names, config.grid_row_limit,
                               scripts[0].batches if len(scripts) == 1 else (),
                               {s.number: s.text for s in scripts} if len(scripts) > 1 else None,
                               colours={e.name: type_colour(config, e.type) for e in config.environments})
        self._run_output.set_busy(target_names)
        self._log_error_reported = False
        self._run_log_folder = run_log.folder

        def sink(event) -> None:
            try:
                event = log_event(run_log, event)
            except OSError as exc:
                if not self._log_error_reported:
                    self._log_error_reported = True
                    self.ui_queue.put(("status", f"Run log write failed: {exc}"))
            self.ui_queue.put(event)

        bridge = PromptBridge(self.ui_queue)
        self.controller = RunController(
            targets, scripts, lambda env: self._connect_for(env, bridge.ask_password),
            sink, bridge.ask_failure, bridge.confirm_env, engine=engine,
        )
        self._running_tab = tab
        self._set_running(True)
        self.set_status(f"Running on the {ENGINE_LABELS[tab.engine]} tab… log: {run_log.folder}")
        threading.Thread(target=self._worker, args=(self.controller,), daemon=True).start()

    def _refuse(self, message: str) -> None:
        self.set_status(message)
        messagebox.showerror("Run", message, parent=self.root)

    def _prepare_scripts(self, tab, engine, default_mode: str):
        """(scripts, title, log text, log label, log stem) for the tab's mode, or None when the run must not start."""
        if tab.multi:
            if not tab.script_list.ask_save_before_run():  # the run reads the files from disk
                return None
            tab.script_list.refresh()  # files may have changed on disk since they were listed
            try:
                scripts = load_package(tab.script_list.files(), engine, default_mode)
            except PackageError as exc:
                self._refuse(f"The scripts cannot run on {engine.label}: {exc}")
                return None
            foreign = foreign_files(scripts, engine)
            if foreign and not messagebox.askyesno(
                "Run", "These scripts look like another engine:\n\n" + "\n".join(foreign)
                + f"\n\nRun them on {engine.label} anyway?", icon="warning", default="no", parent=self.root,
            ):
                return None
            if not self._accept_liquibase_warnings(liquibase_problems(scripts, engine)):
                return None
            if len(scripts) == 1:  # runs and is logged like Script mode, with the file's own text and path
                only = scripts[0]
                return scripts, "1 script", only.text, str(only.path), only.path.stem
            return scripts, f"{len(scripts)} scripts", "", "(multi-script)", f"multi_{scripts[0].path.stem}"
        text = tab.editor.get_text()
        if not text.strip():
            self.set_status("The script is empty")
            return None
        try:
            batches = engine.split(text, default_mode)
        except ScriptError as exc:
            self._refuse(f"The script cannot run on {engine.label}: {exc}")
            return None
        if not batches:
            self.set_status("The script is empty")
            return None
        hint = engine.foreign_syntax(text)
        if hint and not messagebox.askyesno(
            "Run", f"{hint}\n\nRun it on {engine.label} anyway?", icon="warning", default="no", parent=self.root
        ):
            return None
        if engine.name == "postgresql" and not self._accept_liquibase_warnings(liquibase_warnings(text)):
            return None
        title = tab.editor.title()
        scripts = [ScriptItem(1, None, title, text, batches, default_mode)]
        return scripts, title, text, tab.editor.log_label(), tab.editor.script_stem()

    def _accept_liquibase_warnings(self, warnings: list[str]) -> bool:
        """Changeset attributes that look wrong: run anyway? (default No)."""
        if not warnings:
            return True
        return messagebox.askyesno(
            "Liquibase warnings", "\n\n".join(f"• {w}" for w in warnings) + "\n\nRun anyway?",
            icon="warning", default="no", parent=self.root,
        )

    def _connect_for(self, env, ask_password):
        """connect() for one attempt; SQL logins get their password from the session, the vault or a prompt."""
        return make_connect(
            self.store.config, env, self.credentials, ask_password,
            opener=lambda config, e, password: open_connection(config, e, password),
        )

    def _worker(self, controller: RunController) -> None:
        try:
            controller.run()
        except Exception:
            self.ui_queue.put(("error", "The run stopped unexpectedly:\n\n" + traceback.format_exc()))
        finally:
            self.ui_queue.put(_DONE)

    def stop(self) -> None:
        if self.controller is not None:
            self.controller.stop()
            self.set_status("Stopping…")

    # --- UI thread side of the worker queue -----------------------------------
    def _poll(self) -> None:
        try:
            while self._pending_prompt is None:
                try:
                    item = self.ui_queue.get_nowait()
                except queue.Empty:
                    break
                self._dispatch(item)
        finally:
            if not self._destroyed:
                self._poll_id = self.root.after(POLL_MS, self._poll)

    def _dispatch(self, item) -> None:
        if isinstance(item, PromptRequest):
            # Show the dialog outside _poll so exactly one poll chain stays alive.
            self._pending_prompt = item
            self.root.after_idle(self._show_prompt)
        elif item is _DONE:
            self.controller = None
            if self._closing:
                self._force_close()
                return
            self._set_running(False)
            self._running_tab = None
            if self._run_output is not None:
                self._run_output.set_busy([])
            self.set_status(f"Finished. Log: {self._run_log_folder}")
            self.check_config_changed()
        elif isinstance(item, tuple) and item[0] == "status":
            self.set_status(item[1])
        elif isinstance(item, tuple) and item[0] == "error":
            messagebox.showerror("Run", item[1], parent=self.root)
        else:
            (self._run_output or self.output).handle(item)

    def _show_prompt(self) -> None:
        request = self._pending_prompt
        answer = {"confirm_env": False, "password": None}.get(request.kind, ABORT)
        try:
            if request.kind == "confirm_env":
                answer = confirm_protected(self.root, request.env)
            elif request.kind == "password":
                answer = ask_password(self.root, request.env, self.credentials.can_remember)
            else:
                answer = ask_failure_choice(self.root, request.env.name, request.error or "", script=request.script)
        finally:
            self._pending_prompt = None
            request.reply.put(answer)

    # --- closing --------------------------------------------------------------
    def on_close(self) -> None:
        if self._closing:
            return
        for tab in self.tabs.values():
            if tab.script_list.is_dirty():
                self.select_tab(tab.engine)  # the edited script is on screen in its list
                if not tab.script_list.confirm_leave_edit():
                    return
        for tab in self.tabs.values():
            if not tab.editor.is_dirty():
                continue
            self.select_tab(tab.engine)  # show which script the question is about
            was_multi = tab.multi
            if was_multi:
                tab.set_multi(False)  # the editor may be hidden behind the script list
            try:
                if not tab.editor.confirm_discard():
                    return
            finally:
                if was_multi:
                    tab.set_multi(True)
        if self.controller is None:
            self._save_window_state()
            self._force_close()
            return
        if not messagebox.askyesno("Exit", "A run is in progress. Stop it and exit?", parent=self.root):
            return
        self._save_window_state()
        # Let the worker finish the run log; _dispatch(_DONE) closes the window.
        self._closing = True
        self.controller.stop()
        self.set_status("Stopping… the window closes when the run log is finished")
        self.root.after(CLOSE_TIMEOUT_MS, self._force_close)

    def _force_close(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        try:
            self.root.after_cancel(self._poll_id)
            self.root.after_cancel(self._settle_id)
            self.root.destroy()
        except tk.TclError:
            pass
