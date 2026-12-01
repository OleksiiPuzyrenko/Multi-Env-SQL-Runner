"""One engine's tab: its environment panel, and its script editor or script list, side by side."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import platforms
from config import MultiScriptState, last_folder, remember_folder
from engines import ENGINE_LABELS
from ui.env_panel import NOT_SAVED, EnvPanel
from ui.script_editor import ScriptEditor
from ui.script_list import ScriptList


class EngineTab(ttk.Frame):
    def __init__(self, master, engine: str, store, on_status, on_run, tester,
                 on_change, on_config_changed=None):
        super().__init__(master)
        self.engine = engine
        self.store = store
        self._on_status = on_status
        self._on_change = on_change
        self.paned = ttk.PanedWindow(self, orient="horizontal")
        self.paned.pack(fill="both", expand=True)
        self.panel = EnvPanel(self.paned, store, on_status, on_run=on_run,
                              tester=tester, engine=engine, on_config_changed=on_config_changed)

        right = ttk.Frame(self.paned)
        self.switch = ttk.Frame(right)
        self.switch.pack(fill="x", pady=(0, 4))
        self.mode_var = tk.StringVar(value="script")
        self.script_radio, self.multi_radio = self._mode_radios(self.switch)

        # Each tab keeps two last folders: one for the editor's dialogs, one for the list's.
        self.editor = ScriptEditor(right, last_folder(store.config, engine, "script"),
                                   lambda folder: self._remember_folder("script", folder),
                                   on_change=on_change, engine=engine)
        self.editor.context = ENGINE_LABELS.get(engine, engine)
        self.script_list = ScriptList(
            right, engine, lambda: last_folder(store.config, engine, "multi"),
            lambda folder: self._remember_folder("multi", folder),
            lambda files: self._save_multi(), on_status,
        )
        # In Multi-script the switch sits in the list's header, level with the preview title.
        # Both pairs share mode_var, so they always show the same mode.
        self.list_script_radio, self.list_multi_radio = self._mode_radios(self.script_list.header)
        self.paned.add(self.panel, weight=1)
        self.paned.add(right, weight=3)
        self.load_multi_state()

    def _mode_radios(self, parent) -> tuple[ttk.Radiobutton, ttk.Radiobutton]:
        script = ttk.Radiobutton(parent, text="Script", value="script", variable=self.mode_var,
                                 command=self._mode_changed)
        multi = ttk.Radiobutton(parent, text="Multi-script", value="multi", variable=self.mode_var,
                                command=self._mode_changed)
        script.pack(side="left")
        multi.pack(side="left", padx=(8, 0))
        return script, multi

    @property
    def multi(self) -> bool:
        return self.mode_var.get() == "multi"

    def load_multi_state(self) -> None:
        state = self.store.config.multi_script.get(self.engine, MultiScriptState())
        self.mode_var.set("multi" if state.enabled else "script")
        self.script_list.set_files(state.files)
        self._show_mode()

    def set_multi(self, enabled: bool) -> None:
        self.mode_var.set("multi" if enabled else "script")
        self._mode_changed()

    def _mode_changed(self) -> None:
        if not self.multi and not self.script_list.confirm_leave_edit():
            self.mode_var.set("multi")  # cancelled: stay with the edited script
            return
        self._show_mode()
        self._save_multi()
        self._on_change()

    def _show_mode(self) -> None:
        with platforms.redraw_held(self.editor.master):  # shown once laid out, not filling in piece by piece
            if self.multi:
                self.switch.pack_forget()
                self.editor.pack_forget()
                self.script_list.refresh()
                self.script_list.pack(fill="both", expand=True)
            else:
                self.script_list.pack_forget()
                self.editor.pack_forget()
                self.switch.pack(fill="x", pady=(0, 4))
                self.editor.pack(fill="both", expand=True)

    def _remember_folder(self, kind: str, folder: str) -> None:
        remember_folder(self.store.config, self.engine, kind, folder)
        if not self.store.save():
            self._on_status(NOT_SAVED)

    def _save_multi(self) -> None:
        self.store.config.multi_script[self.engine] = MultiScriptState(self.multi, self.script_list.files())
        if not self.store.save():
            self._on_status(NOT_SAVED)

    def set_enabled(self, enabled: bool) -> None:
        """Lock or unlock what a run must not change: the editor, the switch and the list."""
        self.editor.set_enabled(enabled)
        for radio in (self.script_radio, self.multi_radio, self.list_script_radio, self.list_multi_radio):
            radio.configure(state="normal" if enabled else "disabled")
        self.script_list.set_enabled(enabled)
