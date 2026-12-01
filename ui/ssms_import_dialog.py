"""Pick SSMS Registered Servers to import as environments."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from ui import messages as messagebox  # themed, same API

from ssms_import import SsmsServer, parse_registered_servers
from ui.placement import place_over
from ui.theme import current_palette, dress_window
from ui.scrolling import keep_min_widths, scrolled_tree

CHECKED, UNCHECKED, PARTIAL = "☑", "☐", "◩"
FOLDER_PREFIX = "folder::"
SERVER_PREFIX = "srv::"
CHECK_COLUMN = "#1"
AUTH_TEXT = {"windows": "Windows", "sql": "SQL login"}


def folder_iid(group: str) -> str:
    return FOLDER_PREFIX + group


class ImportDialog(tk.Toplevel):
    """Not modal by itself: use choose_servers() for the modal flow. .result = (servers, default database) or None."""

    def __init__(self, master, path: Path, servers: list[SsmsServer], default_database: str = "", existing_names=()):
        super().__init__(master)
        self.title("Import from SSMS Registered Servers")
        self.geometry("1200x600")
        self.withdraw()  # dressing runs an idle step: a shown window would appear in the screen corner first
        # Before it is shown: on Windows, making a shown window transient re-creates it (a white flash).
        self.transient(master.winfo_toplevel())
        dress_window(self)
        self.result: tuple[list[SsmsServer], str] | None = None
        self._existing = {n.strip().casefold() for n in existing_names}
        self._servers: list[SsmsServer] = []
        self._checked: set[str] = set()

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 4))
        self.path_var = tk.StringVar(value=str(path))
        ttk.Label(top, text="File:").pack(side="left")
        ttk.Label(top, textvariable=self.path_var).pack(side="left", padx=4)
        ttk.Button(top, text="Browse…", command=self._browse).pack(side="right")

        columns = (("check", "", 30), ("name", "Name", 260), ("server", "Server", 260),
                   ("database", "Database", 100), ("auth", "Authentication", 100), ("note", "", 200))
        tree_box, self.tree = scrolled_tree(self, columns=[c[0] for c in columns], height=16, selectmode="browse")
        self.tree.heading("#0", text="SSMS group")
        self.tree.column("#0", width=160, stretch=False)
        for col, heading, width in columns:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="center" if col == "check" else "w",
                             stretch=col in ("name", "server", "note"))
        keep_min_widths(self.tree)
        tree_box.pack(fill="both", expand=True, padx=10)
        self.tree.bind("<Button-1>", self._on_click)

        options = ttk.Frame(self)
        options.pack(fill="x", padx=10, pady=6)
        ttk.Button(options, text="Select all", command=lambda: self.toggle_all(True)).pack(side="left")
        ttk.Button(options, text="Select none", command=lambda: self.toggle_all(False)).pack(side="left", padx=4)
        ttk.Label(options, text="Database when SSMS has none:").pack(side="left", padx=(16, 4))
        self.database_var = tk.StringVar(value=default_database)
        ttk.Entry(options, textvariable=self.database_var, width=18).pack(side="left")

        ttk.Label(self, text="Passwords are not imported: SQL logins ask for theirs on first connection.",
                  foreground=current_palette(self)["note_fg"]).pack(anchor="w", padx=10)
        self.message_var = tk.StringVar()
        ttk.Label(self, textvariable=self.message_var, foreground=current_palette(self)["error_fg"]).pack(anchor="w", padx=10)

        buttons = ttk.Frame(self)
        buttons.pack(pady=10)
        ttk.Button(buttons, text="Import", command=self.accept).pack(side="left", padx=5)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)

        self.load(servers)
        place_over(self, master, size=(1200, 600))  # last: shown empty, it would flash white and then fill in

    # --- content ----------------------------------------------------------------
    def load(self, servers: list[SsmsServer]) -> None:
        self._servers = list(servers)
        self._checked = set()
        self.tree.delete(*self.tree.get_children())
        groups: list[str] = []
        for s in self._servers:
            if s.group not in groups:
                groups.append(s.group)
        for group in groups:
            self.tree.insert("", "end", iid=folder_iid(group), text=group or "(root)", open=True,
                             values=(UNCHECKED, "", "", "", "", ""))
        for index, s in enumerate(self._servers):
            note = "exists: imported as “name (group)”" if s.name.strip().casefold() in self._existing else ""
            self.tree.insert(folder_iid(s.group), "end", iid=f"{SERVER_PREFIX}{index}", values=(
                UNCHECKED, s.name, s.server, s.database or "(default)", AUTH_TEXT.get(s.auth, s.auth), note,
            ))
        self._refresh_marks()

    def server_iids(self) -> list[str]:
        return [f"{SERVER_PREFIX}{i}" for i in range(len(self._servers))]

    def selected_servers(self) -> list[SsmsServer]:
        return [s for i, s in enumerate(self._servers) if f"{SERVER_PREFIX}{i}" in self._checked]

    # --- check marks ----------------------------------------------------------------
    def toggle(self, iid: str) -> None:
        if iid.startswith(FOLDER_PREFIX):
            children = set(self.tree.get_children(iid))
            if children <= self._checked:
                self._checked -= children
            else:
                self._checked |= children
        elif iid.startswith(SERVER_PREFIX):
            self._checked ^= {iid}
        self._refresh_marks()

    def toggle_all(self, on: bool) -> None:
        self._checked = set(self.server_iids()) if on else set()
        self._refresh_marks()

    def _refresh_marks(self) -> None:
        for folder in self.tree.get_children():
            children = self.tree.get_children(folder)
            for child in children:
                self.tree.set(child, "check", CHECKED if child in self._checked else UNCHECKED)
            count = sum(c in self._checked for c in children)
            mark = UNCHECKED if count == 0 else CHECKED if count == len(children) else PARTIAL
            self.tree.set(folder, "check", mark)

    def _on_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == CHECK_COLUMN:
            row = self.tree.identify_row(event.y)
            if row:
                self.toggle(row)

    # --- buttons ------------------------------------------------------------------
    def accept(self) -> None:
        chosen = self.selected_servers()
        if not chosen:
            self.message_var.set("Tick at least one server to import.")
            return
        self.result = (chosen, self.database_var.get().strip())
        self.destroy()

    def _browse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="SSMS registered servers file", filetypes=[("SSMS registered servers", "RegSrvr*.xml"),
                                                                         ("XML files", "*.xml")],
        )
        if not path:
            return
        try:
            servers, _ = parse_registered_servers(path)
        except ValueError as exc:
            messagebox.showerror("Import from SSMS", str(exc), parent=self)
            return
        self.path_var.set(path)
        self.load(servers)


def choose_servers(parent, path: Path, servers: list[SsmsServer], default_database: str, existing_names):
    """Modal: (servers, default database) or None when cancelled."""
    dialog = ImportDialog(parent, path, servers, default_database, existing_names)
    dialog.grab_set()
    dialog.wait_window()
    return dialog.result
