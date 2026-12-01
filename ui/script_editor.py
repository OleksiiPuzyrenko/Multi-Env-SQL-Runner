"""Editable script window: line numbers, New / Open / Save / Save as, unsaved-changes tracking."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from ui import messages as messagebox  # themed, same API
from typing import Callable

from script_doc import ScriptDoc, ScriptReadError
from ui.dialogs import ask_save_changes
from ui.find_bar import FindBar
from ui.fonts import mono_font, zoomable
from ui.highlight import Highlighter
from ui.text_menu import add_edit_menu
from ui.theme import on_theme_change, style_text

SQL_FILETYPES = [("SQL scripts", "*.sql"), ("All files", "*.*")]


class ScriptEditor(ttk.Frame):
    def __init__(
        self,
        master,
        initial_folder: str = "",
        on_folder_change: Callable[[str], None] | None = None,
        on_change: Callable[[], None] | None = None,
        engine: str = "mssql",
    ):
        super().__init__(master)
        self.doc = ScriptDoc()
        self._folder = initial_folder
        self._on_folder_change = on_folder_change or (lambda folder: None)
        self._on_change = on_change or (lambda: None)
        self.context = ""  # e.g. the engine tab, named in the unsaved-changes prompt

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        self._buttons: list[ttk.Button] = []
        for label, command in (("New", self.new), ("Open…", self.open), ("Save", self.save), ("Save as…", self.save_as)):
            button = ttk.Button(bar, text=label, command=command)
            button.pack(side="left", padx=(0, 4))
            self._buttons.append(button)
        self.title_label = ttk.Label(bar, text="Untitled")
        self.title_label.pack(side="left", padx=8)

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(4, 0))
        self.gutter = tk.Text(
            body, width=5, height=1, padx=4, takefocus=0, borderwidth=0, background="#f0f0f0",
            foreground="#808080", state="disabled", font=mono_font(self), wrap="none",
        )
        # width / height 1: the layout gives the size; asked in characters, a bigger font would push the
        # controls around (Ctrl+wheel)
        self.text = tk.Text(body, undo=True, wrap="none", font=mono_font(self), width=1, height=1)
        zoomable(self.text)
        yscroll = ttk.Scrollbar(body, orient="vertical", command=self._yview)
        xscroll = ttk.Scrollbar(body, orient="horizontal", command=self.text.xview)
        self.text.configure(
            yscrollcommand=lambda first, last: self._on_text_scroll(yscroll, first, last),
            xscrollcommand=xscroll.set,
        )
        # Row 0 is the find bar while it is open. The editor stays editable as a document: during a run its
        # Replace buttons are disabled (the text is), not hidden.
        self.find_bar = FindBar(body, self.text, can_replace=lambda: True,
                                grid={"row": 0, "column": 0, "columnspan": 3, "sticky": "ew", "pady": (0, 4)})
        self.gutter.grid(row=1, column=0, sticky="ns")
        self.text.grid(row=1, column=1, sticky="nsew")
        yscroll.grid(row=1, column=2, sticky="ns")
        xscroll.grid(row=2, column=1, sticky="ew")
        body.rowconfigure(1, weight=1)
        body.columnconfigure(1, weight=1)
        add_edit_menu(self.text, lambda: str(self.text.cget("state")) == "normal", self.find_bar)

        on_theme_change(self.text, lambda colours: (style_text(self.text, colours),
                                                    style_text(self.gutter, colours, gutter=True)))
        self.highlighter = Highlighter(self.text, engine)  # the engine picks the keyword list
        self.text.bind("<<Modified>>", self._on_modified)
        self._refresh()

    # --- text and state ---------------------------------------------------
    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, text: str) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.edit_reset()
        self._refresh()
        self.highlighter.now()

    def destroy(self) -> None:
        self.highlighter.cancel()
        super().destroy()

    def title(self) -> str:
        return self.doc.title(self.get_text())

    def is_dirty(self) -> bool:
        return self.doc.is_dirty(self.get_text())

    def log_label(self) -> str:
        return self.doc.log_label(self.get_text())

    def script_stem(self) -> str:
        return self.doc.stem()

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.text.configure(state=state)
        for button in self._buttons:
            button.configure(state=state)
        self.find_bar.update_state()

    # --- file commands ----------------------------------------------------
    def new(self) -> bool:
        if not self.confirm_discard():
            return False
        self.doc = ScriptDoc()
        self.set_text("")
        return True

    def open(self, path=None) -> bool:
        if not self.confirm_discard():
            return False
        if path is None:
            path = filedialog.askopenfilename(parent=self, initialdir=self._folder or None, filetypes=SQL_FILETYPES)
            if not path:
                return False
        try:
            doc = ScriptDoc.open(path)
        except ScriptReadError as exc:
            messagebox.showerror("Open script", str(exc), parent=self)
            return False
        self.doc = doc
        self.set_text(doc.saved_text)
        self._remember_folder(path)
        return True

    def save(self) -> bool:
        if self.doc.path is None:
            return self.save_as()
        return self._write(self.doc.path)

    def save_as(self, path=None) -> bool:
        if path is None:
            path = filedialog.asksaveasfilename(
                parent=self, initialdir=self._folder or None, defaultextension=".sql",
                filetypes=SQL_FILETYPES, initialfile=self.doc.path.name if self.doc.path else "untitled.sql",
            )
            if not path:
                return False
        if not self._write(Path(path)):
            return False
        self._remember_folder(path)
        return True

    def confirm_discard(self) -> bool:
        """True when it is fine to replace the current text (saved, discarded, or clean)."""
        if not self.is_dirty():
            return True
        name = self.doc.path.name if self.doc.path else "Untitled"
        if self.context:
            name += f" ({self.context})"
        answer = ask_save_changes(self, name)
        if answer is None:
            return False
        return self.save() if answer else True

    # --- internals --------------------------------------------------------
    def _write(self, path: Path) -> bool:
        try:
            self.doc.save_as(path, self.get_text())
        except OSError as exc:
            messagebox.showerror("Save script", f"{path}: {exc}", parent=self)
            return False
        self._refresh()
        return True

    def _remember_folder(self, path) -> None:
        self._folder = str(Path(path).parent)
        self._on_folder_change(self._folder)

    def _yview(self, *args) -> None:
        self.text.yview(*args)
        self.gutter.yview(*args)

    def _on_text_scroll(self, scrollbar, first, last) -> None:
        scrollbar.set(first, last)
        self.gutter.yview_moveto(first)

    def _on_modified(self, _event=None) -> None:
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self._refresh()
            self.highlighter.later()
            self.find_bar.text_changed()

    def _refresh(self) -> None:
        lines = int(self.text.index("end-1c").split(".")[0])
        self.gutter.configure(state="normal")
        self.gutter.delete("1.0", "end")
        self.gutter.insert("1.0", "\n".join(str(i) for i in range(1, lines + 1)))
        self.gutter.configure(state="disabled")
        self.gutter.yview_moveto(self.text.yview()[0])
        self.title_label.configure(text=self.title())
        self._on_change()
