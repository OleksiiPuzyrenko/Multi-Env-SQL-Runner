"""Modal dialogs: environment editor, run confirmations, failure choice, save prompt."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import simpledialog, ttk
from ui import messages as messagebox  # themed, same API

from ui.placement import place_over
from ui.theme import current_palette, dress_window, on_theme_change, style_text

from typing import Callable

from version import APP_VERSION
import platforms
from config import SSL_MODES, UNGROUPED_LABEL, ConfigError, Environment, check_new_group_name
import engines
from engines import ENGINE_LABELS
from run_controller import ABORT, RETRY, SKIP, SKIP_SCRIPT

NEW_GROUP_ITEM = "New group…"
NEW_SET_ITEM = "New set…"
WINDOWS_AUTH_OFF_NOTE = "Windows authentication is off on this system (windows_auth_outside_windows in config.json)."
NO_KEY_STORE_NOTE = "No system keyring here: the password is kept until the app closes."

AUTH_LABELS = {"windows": "Windows", "sql": "SQL login"}
ENCRYPT_LABELS = {"optional": "Optional", "mandatory": "Mandatory", "strict": "Strict"}


def engine_choices(current: str) -> list[str]:
    """Type values for the editor: the enabled engines, plus the environment's own engine if it is switched off."""
    names = engines.available_engines()
    if current not in names:
        names = names + [current]
    return [ENGINE_LABELS[n] for n in names if n in ENGINE_LABELS]


def build_environment(
    name: str,
    server: str,
    database: str,
    confirm: bool,
    group: str,
    auth: str,
    user: str,
    encrypt: str = "mandatory",
    trust: bool | None = None,
    host: str = "",
    engine: str = "mssql",
    port: str | int = "5432",
    sslmode: str = "prefer",
    env_type: str = "",
) -> Environment:
    """Validate the editor fields; raises ValueError with a message for the user."""
    values = {"name": name.strip(), "server": server.strip(), "database": database.strip()}
    missing = [k for k, v in values.items() if not v]
    if missing:
        raise ValueError(f"Fill in: {', '.join(missing)}")
    if engine == "postgresql":
        user = user.strip()
        if not user:
            raise ValueError("Fill in: User (the PostgreSQL login)")
        try:
            port_number = int(str(port).strip())
        except ValueError:
            port_number = 0
        if not 1 <= port_number <= 65535:
            raise ValueError("Port must be a number from 1 to 65535")
        return Environment(
            values["name"], values["server"], values["database"], confirm, group, "sql", user,
            "mandatory", None, "", engine, port_number, sslmode, env_type,
        )
    user = user.strip() if auth == "sql" else ""
    if auth == "sql" and not user:
        raise ValueError("Fill in: User (the SQL login)")
    if encrypt == "strict":
        trust = False  # Strict always validates the server certificate
    return Environment(
        values["name"], values["server"], values["database"], confirm, group, auth, user, encrypt, trust, host.strip(),
        type=env_type,
    )


class GroupPicker(ttk.Combobox):
    """Read-only group list: (Ungrouped), existing groups, and "New group…" which asks for a unique name."""

    def __init__(
        self,
        master,
        groups: list[str],
        group: str = "",
        ask_name: Callable[[], str | None] | None = None,
        show_error: Callable[[str], None] | None = None,
        **kwargs,
    ):
        super().__init__(master, state="readonly", **kwargs)
        self._groups = [g for g in groups if g]
        if group and group not in self._groups:
            self._groups.append(group)
        self._current = group
        self._ask_name = ask_name or (
            lambda: ask_string(self.winfo_toplevel(), "New group", "Group name:")
        )
        self._show_error = show_error or (
            lambda message: messagebox.showerror("Group", message, parent=self.winfo_toplevel())
        )
        self._refresh()
        self.bind("<<ComboboxSelected>>", lambda e: self.choose(self.get()))

    def group(self) -> str:
        return self._current

    def choose(self, item: str) -> None:
        if item != NEW_GROUP_ITEM:
            self._current = "" if item == UNGROUPED_LABEL else item
            self._refresh()
            return
        while True:
            name = self._ask_name()
            if name is None:  # cancelled: keep the previous group
                break
            try:
                new = check_new_group_name(name, self._groups)
            except ConfigError as exc:
                self._show_error(str(exc))
                continue
            self._groups.append(new)
            self._current = new
            break
        self._refresh()

    def set_groups(self, groups: list[str]) -> None:
        """Offer another list of groups (e.g. those of another engine); an unlisted current group is cleared."""
        self._groups = [g for g in groups if g]
        if self._current not in self._groups:
            self._current = ""
        self._refresh()

    def _refresh(self) -> None:
        self.configure(values=[UNGROUPED_LABEL, *self._groups, NEW_GROUP_ITEM])
        self.set(self._current or UNGROUPED_LABEL)


class ThemedDialog(simpledialog.Dialog):
    """simpledialog.Dialog with the theme's background and title bar and ttk buttons (its own are classic Tk
    buttons on a classic frame, which stay light in the dark theme)."""

    def __init__(self, parent, title=None):
        # simpledialog.Dialog.__init__, except that the window is shown by place_over: simpledialog shows it
        # unpainted, so it flashes white and then visibly draws itself.
        self._themed_parent = parent
        tk.Toplevel.__init__(self, parent)
        self.withdraw()
        if parent is not None and parent.winfo_viewable():
            self.transient(parent)
        if title:
            self.title(title)
        simpledialog._setup_dialog(self)
        self.parent = parent
        self.result = None
        body = tk.Frame(self)
        self.initial_focus = self.body(body)
        body.pack(padx=5, pady=5)
        self.buttonbox()
        if self.initial_focus is None:
            self.initial_focus = self
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        place_over(self, parent)
        if not self.winfo_exists():
            return
        self.initial_focus.focus_set()
        if not self.winfo_viewable():  # place_over has normally drawn it already: no visibility event will come
            self.wait_visibility()
        self.grab_set()
        self.wait_window(self)

    def body(self, master):
        dress_window(self)
        background = str(ttk.Style(self).lookup("TFrame", "background"))
        if background:
            master.configure(background=background)
        return None

    def buttonbox(self):
        box = ttk.Frame(self)
        ttk.Button(box, text="OK", width=10, command=self.ok, default="active").pack(side="left", padx=5, pady=5)
        ttk.Button(box, text="Cancel", width=10, command=self.cancel).pack(side="left", padx=5, pady=5)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()


NO_TYPE = "(none)"


def type_choices(env_types, current: str) -> list[str]:
    """The editor's Type list: none, config.json's types, and the environment's own type if no longer listed
    (so saving the environment does not drop it)."""
    choices = [NO_TYPE, *env_types]
    if current and current not in choices:
        choices.append(current)
    return choices


class _AskString(ThemedDialog):
    def __init__(self, parent, title: str, prompt: str, initialvalue: str = ""):
        self._prompt, self._initial, self.value = prompt, initialvalue, None
        super().__init__(parent, title)

    def body(self, master):
        super().body(master)
        ttk.Label(master, text=self._prompt).grid(row=0, column=0, sticky="w", padx=5)
        self.entry = ttk.Entry(master, width=30)
        self.entry.insert(0, self._initial)
        self.entry.select_range(0, "end")  # typing replaces the old name, as simpledialog.askstring did
        self.entry.icursor("end")
        self.entry.grid(row=1, column=0, sticky="ew", padx=5, pady=(2, 0))
        return self.entry

    def apply(self):
        self.value = self.entry.get()


def ask_string(parent, title: str, prompt: str, initialvalue: str = "") -> str | None:
    """A themed simpledialog.askstring: the text, or None when cancelled."""
    return _AskString(parent, title, prompt, initialvalue).value


class EnvironmentDialog(ThemedDialog):
    """Add/edit one environment. After closing, .result is an Environment or None."""

    def __init__(
        self,
        parent,
        title: str,
        env: Environment | None = None,
        groups=(),
        group: str = "",
        credentials=None,
        default_trust: bool = True,
        tester=None,
        groups_by_engine: dict[str, list[str]] | None = None,
        engine: str = "mssql",
        windows_auth: bool = True,
        env_types=(),
    ):
        """`windows_auth`: offer Windows authentication (outside Windows only when config.json allows it).
        `env_types`: config.json's environment types, in order, for the Type list."""
        self._env_types = list(env_types)
        self._env = env or Environment("", "", "", False, group, engine=engine)
        self._windows_auth = windows_auth
        self._tester = tester  # ui.connection_test.ConnectionTester, or None to hide "Test connection"
        self._default_trust = default_trust
        self._groups = list(groups)
        self._groups_by_engine = groups_by_engine or {"mssql": list(groups), "postgresql": list(groups)}
        self._credentials = credentials  # credentials.CredentialStore, or None to hide password handling
        self._pw_status = "none"  # "saved" | "session" | "none" for the server / user in the fields
        self._pw_editing = False  # Change was pressed: the field takes a new password
        super().__init__(parent, title)

    def _row(self, master, row: int, label: str, widget, *, sticky: str = "", engines=("mssql", "postgresql")):
        """Grid a label + widget pair and remember for which engines it is shown."""
        caption = ttk.Label(master, text=label)
        caption.grid(row=row, column=0, sticky="w", padx=4, pady=2)
        widget.grid(row=row, column=1, sticky=sticky, padx=4, pady=2)
        for engine in ("mssql", "postgresql"):
            if engine not in engines:
                self._hidden_for[engine] += [caption, widget]
        return caption

    def body(self, master):
        super().body(master)
        self._hidden_for: dict[str, list] = {"mssql": [], "postgresql": []}
        self._vars: dict[str, tk.StringVar] = {}
        self._engine = tk.StringVar(value=ENGINE_LABELS.get(self._env.engine, "MS SQL"))
        engine_box = ttk.Combobox(
            master, textvariable=self._engine, values=engine_choices(self._env.engine), state="readonly", width=38
        )
        self._row(master, 0, "Engine", engine_box)
        first = None
        for row, (label, key) in enumerate((("Name", "name"), ("Server", "server")), start=1):
            var = tk.StringVar(value=getattr(self._env, key))
            entry = ttk.Entry(master, textvariable=var, width=40)
            caption = self._row(master, row, label, entry)
            self._vars[key] = var
            first = first or entry
            if key == "server":
                self._server_caption = caption
        self._port = tk.StringVar(value=str(self._env.port))
        self._row(master, 3, "Port", ttk.Entry(master, textvariable=self._port, width=10), sticky="w",
                  engines=("postgresql",))
        self._vars["database"] = tk.StringVar(value=self._env.database)
        self._row(master, 4, "Database", ttk.Entry(master, textvariable=self._vars["database"], width=40))
        self._group_picker = GroupPicker(master, self._groups_by_engine.get(self._env.engine, self._groups),
                                         self._env.group, width=38)
        self._row(master, 5, "Group", self._group_picker)
        self._type = tk.StringVar(value=self._env.type or NO_TYPE)
        self.type_box = ttk.Combobox(master, textvariable=self._type, values=type_choices(self._env_types, self._env.type),
                                     state="readonly", width=38)
        self._row(master, 6, "Type", self.type_box)
        auth = self._env.auth if self._windows_auth else "sql"
        self._auth = tk.StringVar(value=AUTH_LABELS.get(auth, "Windows"))
        choices = list(AUTH_LABELS.values()) if self._windows_auth else [AUTH_LABELS["sql"]]
        auth_cell = ttk.Frame(master)  # the choice, and under it why Windows is missing (outside Windows)
        auth_box = self._auth_box = ttk.Combobox(
            auth_cell, textvariable=self._auth, values=choices, state="readonly", width=38
        )
        auth_box.pack(anchor="w")
        self._auth_note = ttk.Label(auth_cell, foreground=current_palette(master)["note_fg"], wraplength=280,
                                    text="" if self._windows_auth else WINDOWS_AUTH_OFF_NOTE)
        if not self._windows_auth:
            self._auth_note.pack(anchor="w")
        self._row(master, 7, "Authentication", auth_cell, sticky="w", engines=("mssql",))
        self._user = tk.StringVar(value=self._env.user)
        self._user_entry = ttk.Entry(master, textvariable=self._user, width=40)
        self._row(master, 8, "User", self._user_entry)
        self._password_row(master, 9)
        auth_box.bind("<<ComboboxSelected>>", lambda e: self._auth_changed())
        for var in (self._vars["server"], self._user, self._port):  # the password belongs to server + user
            var.trace_add("write", lambda *a: self._refresh_password(recheck=True))
        self._confirm = tk.BooleanVar(value=self._env.confirm)
        ttk.Checkbutton(
            master, text=f"Ask for confirmation before running here ({platforms.lock_symbol()})", variable=self._confirm
        ).grid(row=10, column=0, columnspan=2, sticky="w", padx=4, pady=4)

        ttk.Separator(master).grid(row=11, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        ttk.Label(master, text="Connection security").grid(row=12, column=0, columnspan=2, sticky="w", padx=4)
        self._encrypt = tk.StringVar(value=ENCRYPT_LABELS.get(self._env.encrypt, "Mandatory"))
        encrypt_box = ttk.Combobox(
            master, textvariable=self._encrypt, values=list(ENCRYPT_LABELS.values()), state="readonly", width=38
        )
        self._row(master, 13, "Encryption", encrypt_box, engines=("mssql",))
        trust = self._env.trust_server_certificate
        self._trust = tk.BooleanVar(value=self._default_trust if trust is None else trust)
        self._trust_box = ttk.Checkbutton(master, text="Trust server certificate", variable=self._trust)
        self._trust_box.grid(row=14, column=1, sticky="w", padx=4, pady=2)
        self._hidden_for["postgresql"].append(self._trust_box)
        self._host = tk.StringVar(value=self._env.host_name_in_certificate)
        self._row(master, 15, "Host name in certificate", ttk.Entry(master, textvariable=self._host, width=40),
                  engines=("mssql",))
        self._sslmode = tk.StringVar(value=self._env.sslmode)
        self._row(master, 16, "SSL mode", ttk.Combobox(master, textvariable=self._sslmode, values=list(SSL_MODES),
                                                       state="readonly", width=38), engines=("postgresql",))
        encrypt_box.bind("<<ComboboxSelected>>", lambda e: self._encrypt_changed())
        self._encrypt_changed()

        if self._tester is not None:
            ttk.Separator(master).grid(row=17, column=0, columnspan=2, sticky="ew", pady=(6, 2))
            self._test_btn = ttk.Button(master, text="Test connection", command=self._test_connection)
            self._test_btn.grid(row=18, column=0, sticky="w", padx=4, pady=2)
            self._test_result = tk.Label(master, text="", anchor="w", justify="left", wraplength=330,
                                         background=str(ttk.Style(master).lookup("TFrame", "background")))
            self._test_result.grid(row=18, column=1, sticky="w", padx=4, pady=2)
        engine_box.bind("<<ComboboxSelected>>", lambda e: self._engine_changed())
        self._engine_changed()
        return first

    def _engine_key(self) -> str:
        return next((k for k, v in ENGINE_LABELS.items() if v == self._engine.get()), "mssql")

    def _engine_changed(self) -> None:
        engine = self._engine_key()
        for widget in self._hidden_for["postgresql" if engine == "mssql" else "mssql"]:
            widget.grid()
        for widget in self._hidden_for[engine]:
            widget.grid_remove()
        self._server_caption.configure(text="Host" if engine == "postgresql" else "Server")
        self._group_picker.set_groups(self._groups_by_engine.get(engine, []))
        self._auth_changed()

    def _fields_environment(self) -> Environment:
        return build_environment(
            self._vars["name"].get(), self._vars["server"].get(), self._vars["database"].get(),
            self._confirm.get(), self._group_picker.group(), self._auth_key(), self._user.get(),
            encrypt=self._encrypt_key(), trust=self._trust.get(), host=self._host.get(),
            engine=self._engine_key(), port=self._port.get(), sslmode=self._sslmode.get(),
            env_type="" if self._type.get() == NO_TYPE else self._type.get(),
        )

    def _show_test_result(self, ok: bool | None, text: str) -> None:
        colours = current_palette(self)
        colour = {True: colours["ok_fg"], False: colours["error_fg"], None: colours["note_fg"]}[ok]
        mark = {True: "✔ ", False: "✖ ", None: ""}[ok]
        self._test_result.configure(text=mark + text, fg=colour)

    def _test_connection(self) -> None:
        try:
            env = self._fields_environment()
        except ValueError as exc:
            self._show_test_result(False, str(exc))
            return
        typed = self._typed_password()
        if typed is not None:  # use it for this session; OK decides whether to save it
            self._tester.credentials.put(env, typed, remember=False)
        if not self._tester.ensure_password(self, env):
            self._show_test_result(False, "Cancelled: no password")
            return
        self._test_btn.configure(state="disabled")
        self._show_test_result(None, "Connecting…")
        box: dict = {}
        threading.Thread(target=lambda: box.update(result=self._tester.run(env)), daemon=True).start()
        self._wait_for_test(box)

    def _wait_for_test(self, box: dict) -> None:
        try:
            if "result" not in box:
                self.after(100, lambda: self._wait_for_test(box))
                return
            self._test_btn.configure(state="normal")
            self._show_test_result(box["result"].ok, box["result"].text)
        except tk.TclError:
            pass  # the dialog was closed while the test was running

    def _encrypt_key(self) -> str:
        return next((k for k, v in ENCRYPT_LABELS.items() if v == self._encrypt.get()), "mandatory")

    def _encrypt_changed(self) -> None:
        self._trust_box.configure(state="disabled" if self._encrypt_key() == "strict" else "normal")

    def _auth_key(self) -> str:
        return "sql" if self._auth.get() == AUTH_LABELS["sql"] else "windows"

    def _password_login(self) -> bool:
        return self._engine_key() == "postgresql" or self._auth_key() == "sql"

    def _auth_changed(self) -> None:
        self._user_entry.configure(state="normal" if self._password_login() else "disabled")
        self._refresh_password(recheck=True)

    # --- Password row ------------------------------------------------------------
    def _password_row(self, master, row: int) -> None:
        """Password entry with its state, Change / Forget, and Remember in the system's key store."""
        ttk.Label(master, text="Password").grid(row=row, column=0, sticky="nw", padx=4, pady=2)
        box = ttk.Frame(master)
        box.grid(row=row, column=1, sticky="w", padx=4, pady=2)
        self._password = tk.StringVar()
        # Three short lines, as wide as the other fields: entry + buttons, state, Remember.
        self._password_entry = ttk.Entry(box, textvariable=self._password, show="•", width=22)
        self._password_entry.grid(row=0, column=0, sticky="w")
        self._change_btn = ttk.Button(box, text="Change", command=self._change_password, width=7)
        self._change_btn.grid(row=0, column=1, padx=(4, 0))
        self._forget_btn = ttk.Button(box, text="Forget", command=self._forget_password, width=7)
        self._forget_btn.grid(row=0, column=2, padx=(4, 0))
        self._password_note = ttk.Label(box, foreground=current_palette(master)["note_fg"])
        self._password_note.grid(row=1, column=0, columnspan=3, sticky="w")
        can_remember = self._credentials is not None and self._credentials.can_remember
        self._remember = tk.BooleanVar(value=can_remember)
        self._remember_box = ttk.Checkbutton(box, text=f"Remember in {platforms.key_store_names()[0]}",
                                             variable=self._remember)
        self._remember_box.grid(row=2, column=0, columnspan=3, sticky="w")
        no_store = self._credentials is not None and not can_remember
        self._no_store_note = ttk.Label(box, foreground=current_palette(master)["note_fg"], text=NO_KEY_STORE_NOTE if no_store else "")
        if no_store:
            self._no_store_note.grid(row=3, column=0, columnspan=3, sticky="w")

    def _key_environment(self) -> Environment:
        """Just what the password is stored under (server, port, user, type), without validating the rest."""
        try:
            port = int(self._port.get())
        except ValueError:
            port = 5432
        return Environment("", self._vars["server"].get().strip(), "", auth=self._auth_key(),
                           user=self._user.get().strip(), engine=self._engine_key(), port=port)

    def _refresh_password(self, recheck: bool = False) -> None:
        if not hasattr(self, "_password_entry"):
            return  # still building the dialog
        login = self._password_login() and self._credentials is not None
        if recheck:
            self._pw_status = self._credentials.status(self._key_environment()) if login else "none"
            self._pw_editing = False
        known = self._pw_status in ("saved", "session") and not self._pw_editing
        typing = login and not known
        if known:
            self._password.set("password")  # shown as dots; never the real one
        elif not self._pw_editing:
            self._password.set("")
        self._password_entry.configure(state="normal" if typing else "disabled")
        notes = {"saved": f"saved in {platforms.key_store_names()[1]}", "session": "kept until the app closes"}
        if not login:
            note = ""
        elif known:
            note = notes[self._pw_status]
        else:
            note = "asked on first connection if empty" if self._pw_status == "none" else "type the new one"
        self._password_note.configure(text=note)
        can_remember = typing and self._credentials.can_remember
        self._remember_box.configure(state="normal" if can_remember else "disabled")
        if known:
            self._remember.set(self._pw_status == "saved")
        self._change_btn.configure(state="normal" if login and known else "disabled")
        self._forget_btn.configure(state="normal" if login and self._pw_status != "none" else "disabled")

    def _change_password(self) -> None:
        self._pw_editing = True
        self._password.set("")
        self._refresh_password()
        self._password_entry.focus_set()

    def _forget_password(self) -> None:
        self._credentials.forget(self._key_environment())
        self._pw_status = "none"
        self._pw_editing = False
        self._refresh_password()

    def _typed_password(self) -> str | None:
        """The password typed in the field, or None when nothing new was typed."""
        if self._credentials is None or not self._password_login():
            return None
        if self._pw_status != "none" and not self._pw_editing:
            return None  # the field shows the stored one
        return self._password.get() or None

    def validate(self):
        try:
            self.result = self._fields_environment()
        except ValueError as exc:
            messagebox.showerror("Environment", str(exc), parent=self)
            return False
        return True

    def apply(self):
        """Store a newly typed password: in Credential Manager when ticked, else for this session only
        (then an older saved one is removed, so the next start does not use it)."""
        typed = self._typed_password()
        if typed is None:
            return
        remember = bool(self._remember.get()) and self._credentials.can_remember
        self._credentials.put(self.result, typed, remember)
        if not remember:
            self._credentials.forget_saved(self.result)


def save_set_choice(choice: str, new_name: str, all_sets) -> str:
    """The set to save into: an existing set as picked, or a new, unused name.

    Set names are shared by both engine tabs, so a new name must not match any set (any case)."""
    if choice != NEW_SET_ITEM:
        return choice
    name = new_name.strip()
    if not name:
        raise ConfigError("set name is empty")
    for existing in all_sets:
        if existing.casefold() == name.casefold():
            raise ConfigError(f"set '{existing}' already exists")
    return name


class SaveSetDialog(ThemedDialog):
    """Save the checked environments into an existing set of this tab or into a new one."""

    def __init__(self, parent, own_sets: list[str], all_sets, current: str, count: int):
        self._own_sets = list(own_sets)
        self._all_sets = list(all_sets)
        self._current = current
        self._count = count
        super().__init__(parent, "Save as set")

    def body(self, master):
        super().body(master)
        noun = "environment" if self._count == 1 else "environments"
        ttk.Label(master, text=f"Save {self._count} checked {noun} as:").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=4, pady=(4, 6)
        )
        ttk.Label(master, text="Set").grid(row=1, column=0, sticky="w", padx=4)
        self._choice = tk.StringVar(value=self._current if self._current in self._own_sets else NEW_SET_ITEM)
        self._combo = ttk.Combobox(master, textvariable=self._choice, state="readonly", width=32,
                                   values=[*self._own_sets, NEW_SET_ITEM])
        self._combo.grid(row=1, column=1, padx=4, pady=2)
        self._combo.bind("<<ComboboxSelected>>", lambda e: self._choice_changed())
        ttk.Label(master, text="Name").grid(row=2, column=0, sticky="w", padx=4)
        self._new_name = tk.StringVar()
        self._entry = ttk.Entry(master, textvariable=self._new_name, width=34)
        self._entry.grid(row=2, column=1, padx=4, pady=2)
        self._note = ttk.Label(master, foreground=current_palette(master)["faint_fg"])
        self._note.grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=(4, 0))
        self._choice_changed()
        return self._entry if self._choice.get() == NEW_SET_ITEM else self._combo

    def _choice_changed(self) -> None:
        new = self._choice.get() == NEW_SET_ITEM
        self._entry.configure(state="normal" if new else "disabled")
        self._note.configure(text="" if new else "The set's environments are replaced by the checked ones.")
        if new:
            self._entry.focus_set()

    def validate(self) -> bool:
        try:
            self.result = save_set_choice(self._choice.get(), self._new_name.get(), self._all_sets)
        except ConfigError as exc:
            messagebox.showerror("Save as set", str(exc), parent=self)
            return False
        return True


def ask_save_set(parent, own_sets: list[str], all_sets, current: str, count: int) -> str | None:
    """The set name to save into, or None when cancelled."""
    return SaveSetDialog(parent, own_sets, all_sets, current, count).result


class PasswordDialog(ThemedDialog):
    """Hidden password entry with an optional "Remember in" the system's key store."""

    def __init__(self, parent, env: Environment, can_remember: bool):
        self._env = env
        self._can_remember = can_remember
        super().__init__(parent, f"Password for {env.name}")

    def body(self, master):
        super().body(master)
        ttk.Label(master, text=f"SQL login {self._env.user} on {self._env.server}").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=4, pady=(4, 6)
        )
        ttk.Label(master, text="Password").grid(row=1, column=0, sticky="w", padx=4)
        self._password = tk.StringVar()
        entry = ttk.Entry(master, textvariable=self._password, show="•", width=34)
        entry.grid(row=1, column=1, padx=4, pady=2)
        self._remember = tk.BooleanVar(value=self._can_remember)
        box = ttk.Checkbutton(master, text=f"Remember in {platforms.key_store_names()[0]}", variable=self._remember)
        box.grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        if not self._can_remember:
            box.configure(state="disabled")
            ttk.Label(master, text=NO_KEY_STORE_NOTE, foreground=current_palette(master)["note_fg"]).grid(
                row=3, column=0, columnspan=2, sticky="w", padx=4)
        return entry

    def apply(self):
        self.result = (self._password.get(), bool(self._remember.get() and self._can_remember))


def ask_password(parent, env: Environment, can_remember: bool):
    """(password, remember) or None when cancelled."""
    return PasswordDialog(parent, env, can_remember).result


SKIP_SCRIPT_NOTE = "Skip script: the next scripts run without this one."


def failure_choices(script):
    if script is None:
        return [("Retry environment", RETRY), ("Skip and continue", SKIP), ("Abort", ABORT)]
    return [("Retry script", RETRY), ("Skip script", SKIP_SCRIPT), ("Skip environment", SKIP), ("Abort", ABORT)]


def failure_texts(env_name: str, script) -> tuple[str, str]:
    if script is None:
        return f"{env_name} failed", f"The script failed on {env_name}:"
    number, total, label = script
    return f"{env_name} — script {number}/{total} failed", f"The script {label} ({number}/{total}) failed on {env_name}:"


def failure_window(parent, env_name: str, error: str, script, choice: dict) -> tk.Toplevel:
    """The failure question, centred over `parent`; the picked value goes to choice["value"]."""
    title, intro = failure_texts(env_name, script)
    win = tk.Toplevel(parent)
    win.title(title)
    win.transient(parent.winfo_toplevel())

    ttk.Label(win, text=intro).pack(anchor="w", padx=10, pady=(10, 4))
    text = tk.Text(win, height=8, width=80, wrap="word")
    style_text(text, current_palette(win))
    text.insert("1.0", error)
    text.configure(state="disabled")
    text.pack(fill="both", expand=True, padx=10)

    buttons = ttk.Frame(win)
    buttons.pack(pady=10)

    def pick(value: str) -> None:
        choice["value"] = value
        win.destroy()

    for label, value in failure_choices(script):
        ttk.Button(buttons, text=label, command=lambda v=value: pick(v)).pack(side="left", padx=5)
    if script is not None:
        ttk.Label(win, text=SKIP_SCRIPT_NOTE, foreground=current_palette(win)["note_fg"]).pack(pady=(0, 10))
    win.protocol("WM_DELETE_WINDOW", lambda: pick(ABORT))
    win.withdraw()  # dressing runs an idle step: a shown window would appear in the screen corner first
    dress_window(win)
    place_over(win, parent)
    return win


def ask_failure_choice(parent, env_name: str, error: str, script=None) -> str:
    choice = {"value": ABORT}
    win = failure_window(parent, env_name, error, script, choice)
    win.grab_set()
    win.wait_window()
    return choice["value"]


def script_lines(labels, limit: int = 15) -> str:
    lines = [f"{i}. {label}" for i, label in enumerate(labels[:limit], start=1)]
    if len(labels) > limit:
        lines.append(f"… and {len(labels) - limit} more")
    return "\n".join(lines)


def confirm_run(parent, script_title: str, names: list[str], mixed_groups=(), detail: str = "", scripts=()) -> bool:
    question = f"Run {script_title} on:\n{', '.join(names)}?"
    if scripts:
        question += f"\n\n{script_lines(list(scripts))}"
    if detail:
        question += f"\n\n{detail}"
    if mixed_groups:
        return messagebox.askyesno(
            "Run script",
            f"⚠ This run spans several groups: {', '.join(mixed_groups)}\n\n{question}",
            icon="warning", default="no", parent=parent,
        )
    return messagebox.askyesno("Run script", question, parent=parent)


def confirm_protected(parent, env: Environment) -> bool:
    return messagebox.askyesno(
        "Protected environment", f"Run on {env.name} ({env.server})?", icon="warning", default="no", parent=parent
    )


REPLACE_LIST = "replace"
ADD_TO_LIST = "add"


def add_folder_choices() -> list[tuple[str, str | None]]:
    return [("Replace the list", REPLACE_LIST), ("Add to the list", ADD_TO_LIST), ("Cancel", None)]


def add_folder_window(parent, count: int, folder: str, choice: dict) -> tk.Toplevel:
    """The Add folder question, centred over `parent` (the Multi-script list); the answer goes to choice["value"]."""
    win = tk.Toplevel(parent)
    win.title("Add folder")
    win.transient(parent.winfo_toplevel())
    scripts = "1 script" if count == 1 else f"{count} scripts"
    ttk.Label(win, text=f"The list has {scripts}. Add the .sql files of\n{folder}:", justify="left").pack(
        anchor="w", padx=10, pady=(10, 4))
    buttons = ttk.Frame(win)
    buttons.pack(pady=10, padx=10)

    def pick(value: str | None) -> None:
        choice["value"] = value
        win.destroy()

    for label, value in add_folder_choices():
        ttk.Button(buttons, text=label, command=lambda v=value: pick(v)).pack(side="left", padx=5)
    win.protocol("WM_DELETE_WINDOW", lambda: pick(None))
    win.bind("<Escape>", lambda e: pick(None))
    win.withdraw()  # dressing runs an idle step: a shown window would appear in the screen corner first
    dress_window(win)
    place_over(win, parent)
    return win


def ask_add_folder(parent, count: int, folder: str) -> str | None:
    """Add folder on a non-empty Multi-script list: REPLACE_LIST, ADD_TO_LIST or None (Cancel / window closed)."""
    choice: dict[str, str | None] = {"value": None}
    win = add_folder_window(parent, count, folder, choice)
    win.grab_set()
    win.wait_window()
    return choice["value"]


def ask_save_changes(parent, title: str) -> bool | None:
    return messagebox.askyesnocancel("Unsaved changes", f"Save changes to {title}?", parent=parent)


ABOUT_DESCRIPTION = (
    "Runs SQL scripts on several SQL Server and PostgreSQL environments in order, and keeps every result."
)


def about_text(version: str) -> str:
    return f"Messi — Multi-Env SQL Runner\nVersion {version}\n\n{ABOUT_DESCRIPTION}"


ABOUT_PICTURE = Path(__file__).resolve().parent / "images" / "about.png"  # 480x320, also shown in README.md


def about_window(parent) -> tk.Toplevel:
    """About: the picture (when its file is there), the name, version and description, and OK."""
    win = tk.Toplevel(parent)
    win.withdraw()  # dressing runs an idle step: a shown window would appear in the screen corner first
    win.title("About Messi")
    win.transient(parent.winfo_toplevel())
    win.resizable(False, False)
    try:
        # Tk reads the bytes from Python: reading the file itself, Tk now and then failed with an empty TclError.
        win.picture = tk.PhotoImage(master=win, data=ABOUT_PICTURE.read_bytes(), format="png")
    except (OSError, tk.TclError):  # the file is missing or unreadable: About still works
        win.picture = None
    if win.picture is not None:
        ttk.Label(win, image=win.picture).pack(padx=10, pady=(10, 0))
    win.text_label = ttk.Label(win, text=about_text(APP_VERSION), justify="left", wraplength=480)
    win.text_label.pack(anchor="w", padx=10, pady=(10, 0))
    win.ok_btn = ttk.Button(win, text="OK", command=win.destroy)
    win.ok_btn.pack(pady=10)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.bind("<Escape>", lambda e: win.destroy())
    win.bind("<Return>", lambda e: win.destroy())
    dress_window(win)
    place_over(win, parent)
    win.ok_btn.focus_set()
    return win


def show_about(parent) -> None:
    win = about_window(parent)
    win.grab_set()
    win.wait_window()
