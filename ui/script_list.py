"""Multi-script mode: an ordered list of script files with a preview; one file at a time can be edited."""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, ttk
from ui import messages as messagebox  # themed, same API

from engines import ENGINE_LABELS
from liquibase import liquibase_warnings, script_mode
from script_doc import ScriptDoc, ScriptReadError, read_script
from ui.dialogs import REPLACE_LIST, ask_add_folder, ask_save_changes
from text_search import contains
from ui.find_bar import FindBar, clear_matches, highlight_matches
from ui.highlight import Highlighter
import platforms
from ui.fonts import mono_font, zoomable
from ui.icons import icon_button
from ui.scrolling import AutoScrollbar, keep_min_widths, scrolled_tree
from ui.text_menu import add_edit_menu
from ui.theme import on_theme_change, style_text

FILE_TYPES = [("SQL scripts", "*.sql"), ("All files", "*.*")]
FOUND_TAG = "found"  # a list row whose file contains the searched text
FOUND_COLOR = "#fff9c4"


def _key(path) -> str:
    try:
        return str(Path(path).resolve()).casefold()
    except OSError:
        return str(path).casefold()


def sorted_by_name(paths) -> list[str]:
    return sorted((str(p) for p in paths), key=lambda p: Path(p).name.casefold())


def folder_scripts(folder) -> list[str]:
    """The folder's .sql files (no subfolders), by file name."""
    return sorted_by_name(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.casefold() == ".sql")


def file_problem(path) -> str | None:
    p = Path(path)
    if not p.is_file():
        return "missing"
    try:
        read_script(p)
    except ScriptReadError as exc:
        return "not UTF-8" if "not UTF-8" in str(exc) else "unreadable"
    return None


class ScriptList(ttk.Frame):
    def __init__(self, master, engine: str, get_folder, on_folder_change, on_change, on_status):
        super().__init__(master)
        self.engine = engine
        self._get_folder = get_folder
        self._on_folder_change = on_folder_change
        self._on_change = on_change
        self._on_status = on_status
        self._files: list[str] = []
        self._edit: ScriptDoc | None = None  # the one file open for editing, if any
        self._enabled = True

        self.paned = paned = ttk.PanedWindow(self, orient="horizontal")  # list | preview; its splitter is saved
        paned.pack(fill="both", expand=True)

        # Three rows on both sides: header, list / preview, buttons. align_rows() makes the preview's
        # header and bottom rows as tall as the list's, so the list and the preview line up.
        self._left = left = ttk.Frame(paned)
        self.header = ttk.Frame(left)  # EngineTab puts the Script / Multi-script switch here
        self.header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        columns = ("folder", "mode") if engine == "postgresql" else ("folder",)
        tree_box, self.tree = scrolled_tree(left, columns=columns, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="#  Script", anchor="w")
        self.tree.column("#0", width=200, stretch=False)
        self.tree.heading("folder", text="Folder", anchor="w")
        self.tree.column("folder", width=160, stretch=False)
        if engine == "postgresql":
            self.tree.heading("mode", text="Mode", anchor="w")
            self.tree.column("mode", width=140, stretch=False)
        keep_min_widths(self.tree)
        tree_box.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._selection_changed())

        self.bar = bar = ttk.Frame(left)
        bar.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)
        self.add_files_btn = ttk.Button(bar, text="Add files…", command=self.add_files_dialog)
        self.add_folder_btn = ttk.Button(bar, text="Add folder…", command=self.add_folder_dialog)
        self.up_btn = icon_button(bar, "", "up", command=lambda: self.move(-1))
        self.down_btn = icon_button(bar, "", "down", command=lambda: self.move(1))
        self.remove_btn = icon_button(bar, "", "remove", command=self.remove_selected)
        self.clear_btn = icon_button(bar, "", "clear", command=self.clear)

        # Search across the files: matching rows are marked, never hidden (the list is the run order).
        self._file_query = ""
        self._found: list[int] = []
        self.search_row = search_row = ttk.Frame(left)
        search_row.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(search_row, text="Find:").pack(side="left", padx=(0, 4))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_row, textvariable=self.search_var, width=18)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_btn = ttk.Button(search_row, text="Search", command=self.search_files)
        self.search_btn.pack(side="left", padx=(4, 0))
        self.clear_search_btn = ttk.Button(search_row, text="Clear", command=self.clear_search)
        self.clear_search_btn.pack(side="left", padx=(4, 0))
        self.search_count = ttk.Label(search_row, text="")
        self.search_count.pack(side="left", padx=(6, 0))
        self.search_entry.bind("<Return>", lambda e: self.search_files() or "break")
        # Bold as well as yellow: a selected row loses its background to the selection colour, not its font.
        self._found_font = tkfont.nametofont("TkDefaultFont", root=self).copy()
        self._found_font.configure(weight="bold")
        self.tree.tag_configure(FOUND_TAG, background=FOUND_COLOR, font=self._found_font)
        on_theme_change(self.tree, lambda colours: self.tree.tag_configure(FOUND_TAG, background=colours["found_bg"]))
        for widget in (self.tree, self.search_entry):
            widget.bind(platforms.modifier_binding(), self.focus_search, add="+")
        self._buttons = (self.add_files_btn, self.add_folder_btn, self.up_btn, self.down_btn,
                         self.remove_btn, self.clear_btn)
        for button in self._buttons:
            button.pack(side="left", padx=(0, 4))

        self._right = right = ttk.Frame(paned)
        self.preview_bar = ttk.Frame(right)
        self.preview_bar.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        self.preview_title = ttk.Label(self.preview_bar, text="(read-only preview)", anchor="w")
        self.preview_title.pack(side="left", fill="x", expand=True)
        self.close_btn = ttk.Button(self.preview_bar, text="Close", command=self.close_edit)
        self.save_btn = ttk.Button(self.preview_bar, text="Save", command=self.save_edit)
        self.edit_btn = icon_button(self.preview_bar, "Edit", "edit", command=self.start_edit)
        body = ttk.Frame(right)  # text, line numbers and both scrollbars, in the row level with the list
        self.gutter = tk.Text(body, width=5, height=1, state="disabled", font=mono_font(self), background="#f0f0f0",
                              foreground="#808080", takefocus=0)
        self.preview = tk.Text(body, wrap="none", state="disabled", font=mono_font(self), undo=True,
                               width=1, height=1)  # sized by the layout, not by the font
        zoomable(self.preview)
        on_theme_change(self.preview, lambda colours: (style_text(self.preview, colours),
                                                       style_text(self.gutter, colours, gutter=True)))
        self.highlighter = Highlighter(self.preview, engine)
        self.preview.bind("<<Modified>>", self._on_preview_modified)
        self.preview.bind(platforms.modifier_binding(), self._save_key)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self._yview)
        xscroll = AutoScrollbar(body, orient="horizontal", command=self.preview.xview)

        def on_scroll(first, last):
            scroll.set(first, last)
            self.gutter.yview_moveto(first)

        self.preview.configure(yscrollcommand=on_scroll, xscrollcommand=xscroll.set)
        # Row 0 is the find bar while it is open. Replace only while a file is edited; a run disables its buttons.
        self.preview_find = FindBar(body, self.preview, can_replace=lambda: self.editing,
                                    grid={"row": 0, "column": 0, "columnspan": 3, "sticky": "ew", "pady": (0, 4)},
                                    on_close=self._highlight_file_query)
        add_edit_menu(self.preview, lambda: self.editing and self._enabled, self.preview_find)
        self.gutter.grid(row=1, column=0, sticky="ns")
        self.preview.grid(row=1, column=1, sticky="nsew")
        scroll.grid(row=1, column=2, sticky="ns")
        xscroll.grid(row=2, column=1, sticky="ew")
        body.rowconfigure(1, weight=1)
        body.columnconfigure(1, weight=1)
        body.grid(row=1, column=0, columnspan=3, sticky="nsew")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(1, weight=1)

        paned.add(left, weight=1)
        paned.add(right, weight=2)
        for widget in (self.header, self.preview_bar, bar, self.search_row):
            widget.bind("<Configure>", lambda e: self.align_rows(), add="+")
        self._update_edit_bar()
        self.align_rows()

    def align_rows(self) -> None:
        """Give both sides' header rows one height and the preview's bottom row the button row's height
        plus the search row (with their 4 px gaps), so the list and the preview start and end at the same height."""
        top = max(self.header.winfo_reqheight(), self.preview_bar.winfo_reqheight()) + 4
        self._left.rowconfigure(0, minsize=top)
        self._right.rowconfigure(0, minsize=top)
        bottom = self.bar.winfo_reqheight() + 4 + self.search_row.winfo_reqheight() + 4
        self._right.rowconfigure(2, minsize=bottom)

    # --- state ------------------------------------------------------------------
    def files(self) -> list[str]:
        return list(self._files)

    def set_files(self, files) -> None:
        self._files = [str(f) for f in files]
        if self.editing and self._edit_index() is None:
            self._end_edit()  # the edited file left the list (a config reload)
        self.refresh()

    def _changed(self) -> None:
        self.refresh()
        self._on_change(self.files())

    def selected_index(self) -> int | None:
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def select(self, index: int) -> None:
        if 0 <= index < len(self._files):
            self.tree.selection_set(str(index))
            self.tree.see(str(index))
            self._selection_changed()

    def _selection_changed(self) -> None:
        """Leaving the edited file needs its changes saved or discarded; Cancel selects it again."""
        index = self.selected_index()
        if index is None:
            return  # the list is being rebuilt
        edited = self._edit_index()
        if self.editing and index != edited:
            if not self.confirm_leave_edit():
                self.tree.selection_set(str(edited))
                self.tree.see(str(edited))
                return
        self._show_preview()

    # --- search across the files ----------------------------------------------------
    def search_files(self) -> None:
        """Mark the files that contain the text (the edited file by its text on the screen)."""
        query = self.search_var.get()
        if not query:
            self.clear_search()
            return
        self._file_query = query
        self._mark_found()
        if not self.preview_find.is_open:
            self._highlight_file_query()

    def clear_search(self) -> None:
        self.search_var.set("")
        self._file_query = ""
        self._found = []
        for index in range(len(self._files)):
            self.tree.item(str(index), tags=())
        self.search_count.configure(text="")
        if not self.preview_find.is_open:
            clear_matches(self.preview)

    def found(self) -> list[int]:
        return list(self._found)

    def focus_search(self, event) -> str | None:
        """Ctrl+F (Cmd+F) in the list or the search field, in any layout."""
        if platforms.key_letter(event) != "f":
            return None
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def _file_text(self, index: int) -> str | None:
        if self.editing and index == self._edit_index():
            return self.preview_text()
        try:
            return read_script(self._files[index])
        except (ScriptReadError, OSError):
            return None

    def _mark_found(self) -> None:
        self._found = []
        for index in range(len(self._files)):
            text = self._file_text(index)
            hit = text is not None and contains(text, self._file_query)
            if hit:
                self._found.append(index)
            self.tree.item(str(index), tags=(FOUND_TAG,) if hit else ())
        self.search_count.configure(text=f"{len(self._found)} of {len(self._files)}")

    def _highlight_file_query(self) -> None:
        """The file search's matches in the preview (when the find bar is closed); scrolls to the first."""
        if not self._file_query:
            return
        ranges = highlight_matches(self.preview, self._file_query)
        if ranges:
            self.preview.see(ranges[0][0])

    # --- editing ------------------------------------------------------------------
    def add(self, paths) -> int:
        known = {_key(f) for f in self._files}
        added = skipped = 0
        for path in sorted_by_name(paths):
            key = _key(path)
            if key in known:
                skipped += 1
                continue
            known.add(key)
            self._files.append(str(Path(path)))
            added += 1
        if skipped:
            noun = "file already in the list was" if skipped == 1 else "files already in the list were"
            self._on_status(f"{skipped} {noun} skipped")
        if added:
            self._changed()
        return added

    def add_files_dialog(self) -> None:
        paths = filedialog.askopenfilenames(parent=self, title="Add scripts", initialdir=self._get_folder() or None,
                                            filetypes=FILE_TYPES)
        if paths:
            self._on_folder_change(str(Path(paths[0]).parent))
            self.add(paths)

    def add_folder_dialog(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="Add the .sql files of a folder",
                                         initialdir=self._get_folder() or None)
        if not folder:
            return
        self._on_folder_change(str(folder))
        found = folder_scripts(folder)
        if not found:
            self._on_status(f"No .sql files in {folder}")
            return
        if self._files:
            answer = ask_add_folder(self._left, len(self._files), str(folder))  # over the list, by the button
            if answer is None:
                return
            if answer == REPLACE_LIST:
                if not self.confirm_leave_edit():
                    return
                self._files = []  # the answer already covers "Remove all N scripts?"
        self.add(found)

    def move(self, delta: int) -> None:
        index = self.selected_index()
        if index is None:
            return
        target = index + delta
        if not 0 <= target < len(self._files):
            return
        self._files[index], self._files[target] = self._files[target], self._files[index]
        self._changed()
        self.select(target)

    def remove_selected(self) -> None:
        index = self.selected_index()
        if index is None or not self.confirm_leave_edit():
            return
        del self._files[index]
        self._changed()
        if self._files:
            self.select(min(index, len(self._files) - 1))

    def clear(self) -> None:
        if not self._files or not self.confirm_leave_edit():
            return
        if len(self._files) > 1 and not messagebox.askyesno(
            "Clear list", f"Remove all {len(self._files)} scripts from the list?", parent=self
        ):
            return
        self._files = []
        self._changed()

    # --- display ------------------------------------------------------------------
    def problems(self) -> list[str]:
        return [f"{Path(f).name} ({problem})" for f in self._files if (problem := file_problem(f))]

    def _mode_label(self, path: str) -> str:
        try:
            text = read_script(path)
        except ScriptReadError:
            return ""
        mode, source = script_mode(text)
        if mode is None:
            return "(switch)"
        if source != "liquibase":
            return mode
        return f"{'⚠ ' if liquibase_warnings(text) else ''}{mode} (liquibase)"

    def refresh(self) -> None:
        # While a file is edited the selection stays on it, wherever ↑ / ↓ moved it.
        selected = self._edit_index() if self.editing else self.selected_index()
        self.tree.delete(*self.tree.get_children())
        for index, path in enumerate(self._files):
            problem = file_problem(path)
            name = Path(path).name
            text = f"{index + 1}  {'⚠ ' if problem else ''}{name}"
            values = [f"({problem})" if problem else str(Path(path).parent)]
            if self.engine == "postgresql":
                values.append("" if problem else self._mode_label(path))
            self.tree.insert("", "end", iid=str(index), text=text, values=values)
        if selected is not None and selected < len(self._files):
            self.tree.selection_set(str(selected))
        if self._file_query:
            self._mark_found()
        self._show_preview()

    def row_text(self, index: int) -> tuple[str, ...]:
        item = self.tree.item(str(index))
        return (item["text"], *[str(v) for v in item["values"]])

    def _set_preview(self, title: str, text: str, readable: bool = False) -> None:
        self.preview_title.configure(text=title)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.edit_reset()
        self.preview.configure(state="normal" if self.editing and self._enabled else "disabled")
        self._update_gutter()
        self.highlighter.now()
        self._readable = readable
        self._update_edit_bar()
        self.preview_find.update_state()
        if self.preview_find.is_open:
            self.preview_find.search()  # the same query on the new text
        else:
            self._highlight_file_query()

    def _update_gutter(self) -> None:
        text = self.preview_text()
        lines = text.count("\n") + 1 if text else 0
        self.gutter.configure(state="normal")
        self.gutter.delete("1.0", "end")
        self.gutter.insert("1.0", "\n".join(str(i) for i in range(1, lines + 1)))
        self.gutter.configure(state="disabled")
        self.gutter.yview_moveto(self.preview.yview()[0])

    def _show_preview(self) -> None:
        index = self.selected_index()
        if self.editing:
            if index == self._edit_index():
                self._update_edit_bar()  # keep the text being edited
                return
            self._end_edit()  # not expected: callers ask before leaving the edited file
        if index is None:
            self._set_preview("(read-only preview)", "")
            return
        path = self._files[index]
        try:
            self._set_preview(f"{Path(path).name}   (read-only)", read_script(path), readable=True)
        except ScriptReadError as exc:
            self._set_preview(f"{Path(path).name}   (cannot be read)", str(exc))

    # --- editing one file -----------------------------------------------------------
    @property
    def editing(self) -> bool:
        return self._edit is not None

    def _edit_index(self) -> int | None:
        if self._edit is None:
            return None
        key = _key(self._edit.path)
        return next((i for i, f in enumerate(self._files) if _key(f) == key), None)

    def is_dirty(self) -> bool:
        return self._edit is not None and self._edit.is_dirty(self.preview_text())

    def _question_title(self) -> str:
        return f"{self._edit.path.name} ({ENGINE_LABELS.get(self.engine, self.engine)} multi-script)"

    def start_edit(self) -> None:
        """Open the selected file for editing, read fresh from disk."""
        index = self.selected_index()
        if index is None or self.editing or not self._enabled:
            return
        path = self._files[index]
        try:
            doc = ScriptDoc.open(path)
        except ScriptReadError as exc:
            self._on_status(str(exc))
            return
        self._edit = doc
        self._set_preview("", doc.saved_text)
        self._update_edit_bar()
        self.preview.focus_set()

    def save_edit(self, refresh: bool = True) -> bool:
        if self._edit is None:
            return True
        try:
            self._edit.save_as(self._edit.path, self.preview_text())
        except OSError as exc:
            messagebox.showerror("Save", f"{self._edit.path}: {exc}", parent=self)
            return False
        self._on_status(f"Saved {self._edit.path.name}")
        if refresh:
            self.refresh()  # the file's ⚠ mark and PostgreSQL mode may have changed
        return True

    def close_edit(self) -> bool:
        """Back to read-only; unsaved changes are saved or discarded first."""
        if not self.confirm_leave_edit():
            return False
        self._show_preview()
        return True

    def confirm_leave_edit(self) -> bool:
        """True when the edit is over: clean, saved or discarded. False when cancelled."""
        if self._edit is None:
            return True
        saved = False
        if self.is_dirty():
            answer = ask_save_changes(self, self._question_title())
            # Saved without a refresh: while editing it would move the selection back to this file.
            if answer is None or (answer and not self.save_edit(refresh=False)):
                return False
            saved = bool(answer)
        self._end_edit()
        if saved:
            self.refresh()
        return True

    def ask_save_before_run(self) -> bool:
        """A run reads the files from disk: offer to save the edit first. False when cancelled.
        Don't save runs the file on disk and keeps the edit."""
        if not self.is_dirty():
            return True
        answer = ask_save_changes(self, self._question_title())
        if answer is None:
            return False
        return self.save_edit() if answer else True

    def _end_edit(self) -> None:
        self._edit = None
        self.preview.configure(state="disabled")
        self._update_edit_bar()
        self.preview_find.update_state()

    def _update_edit_bar(self) -> None:
        for button in (self.edit_btn, self.save_btn, self.close_btn):
            button.pack_forget()
        state = "normal" if self._enabled else "disabled"
        if self._edit is not None:
            mark = "*" if self.is_dirty() else ""
            self.preview_title.configure(text=f"{self._edit.path.name}{mark}   (editing)")
            for button in (self.close_btn, self.save_btn):
                button.configure(state=state)
                button.pack(side="right", padx=(4, 0))
        else:
            can_edit = self._enabled and getattr(self, "_readable", False) and self.selected_index() is not None
            self.edit_btn.configure(state="normal" if can_edit else "disabled")
            self.edit_btn.pack(side="right")

    def _on_preview_modified(self, _event=None) -> None:
        if not self.preview.edit_modified():
            return
        self.preview.edit_modified(False)
        if self.editing:
            self._update_gutter()
            self._update_edit_bar()
            self.highlighter.later()
            self.preview_find.text_changed()

    def _save_key(self, event=None) -> str | None:
        """Ctrl+S (Cmd+S on macOS), in any keyboard layout."""
        if event is not None and platforms.key_letter(event) != "s":
            return None
        if self.editing and self._enabled:
            self.save_edit()
        return "break"

    def preview_text(self) -> str:
        return self.preview.get("1.0", "end-1c")

    def _yview(self, *args) -> None:
        self.preview.yview(*args)
        self.gutter.yview(*args)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        for button in self._buttons:
            button.configure(state="normal" if enabled else "disabled")
        self.preview.configure(state="normal" if enabled and self.editing else "disabled")
        self._update_edit_bar()
        self.preview_find.update_state()
