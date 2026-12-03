"""Environment tree: group folders, check marks, ▶ per row, named sets, add / edit / remove / reorder."""
from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from tkinter import filedialog, ttk
from ui import messages as messagebox  # themed, same API
from typing import Callable

from config import (
    type_colour,
    ENGINES,
    group_engine,
    ConfigError,
    ConfigStore,
    add_environment,
    clone_name,
    dissolve_group,
    find_environment,
    group_label,
    group_members,
    group_order,
    move_environment,
    move_group,
    ordered_targets,
    remove_environment,
    rename_group,
    replace_environment,
    set_engine,
    set_members,
)
from ssms_import import ImportResult, find_regsrvr_files, import_servers, parse_registered_servers
from ui.dialogs import EnvironmentDialog, ask_save_set, ask_string
import platforms
from ui.icons import icon_button, load_icon
from ui.scrolling import keep_min_widths, scrolled_tree
from ui.env_colours import muted, square
from ui.theme import current_palette, on_theme_change
from ui.ssms_import_dialog import choose_servers

CHECKED, UNCHECKED, PARTIAL = "☑", "☐", "◩"
LOCK = "🔒"
PLAY = "▶"
PROTECTED_TAG = "protected"  # rows of environments with 🔒 (no colour of their own: red belongs to the Prod type)
PROTECTED_COLOR = "#B3261E"
CHECK_COLUMN = "#1"
RUN_COLUMN = "#7"  # displayed columns: check, type, lock, server, user, database, run
WINDOWS_AUTH_LABEL = "Win.Auth"  # the User column of an environment with Windows authentication
GROUP_PREFIX = "group::"  # tree iid prefix for folder rows; environment rows use the environment name
NOT_SAVED = "config.json is invalid: changes are kept in memory only and not saved"


def user_label(env) -> str:
    """The User column: the SQL login or PostgreSQL user, or Win.Auth."""
    if env.engine == "postgresql" or env.auth == "sql":
        return env.user
    return WINDOWS_AUTH_LABEL


def engine_icons(widget) -> dict[str, tk.PhotoImage]:
    """16×16 engine icons; an engine whose file is missing or unreadable is left out (text only)."""
    return {engine: image for engine in ENGINES if (image := load_icon(widget, engine))}


def group_iid(group: str) -> str:
    return GROUP_PREFIX + group


def group_of_iid(iid: str) -> str | None:
    return iid[len(GROUP_PREFIX):] if iid.startswith(GROUP_PREFIX) else None


class EnvPanel(ttk.Frame):
    def __init__(
        self,
        master,
        store: ConfigStore,
        on_status: Callable[[str], None],
        on_run: Callable[[list[str]], None] | None = None,
        tester=None,
        engine: str = "mssql",
        on_config_changed: Callable | None = None,
    ):
        super().__init__(master)
        self.engine = engine
        self._on_config_changed = on_config_changed or (lambda panel: None)  # this panel shows only environments of this engine
        self.store = store
        self._on_status = on_status
        self._on_run = on_run or (lambda names: None)
        self._tester = tester
        self._checked: set[str] = set()
        self._enabled = True

        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Set:").pack(side="left")
        self.set_var = tk.StringVar()
        self.set_combo = ttk.Combobox(top, textvariable=self.set_var, state="readonly", width=18)
        self.set_combo.pack(side="left", padx=4, fill="x", expand=True)
        self.set_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_set(self.set_var.get()))

        sets_bar = ttk.Frame(self)
        sets_bar.pack(fill="x", pady=4)
        self._set_buttons = [
            ttk.Button(sets_bar, text="Save as set", command=self._ask_save_set),
            ttk.Button(sets_bar, text="Delete set", command=self._ask_delete_set),
        ]
        for button in self._set_buttons:
            button.pack(side="left", padx=(0, 4))

        columns = (("check", "", 30), ("server", "Server", 120), ("user", "User", 80),
                   ("database", "Database", 90), ("lock", "", 30), ("run", "", 30), ("type", "Type", 60))
        tree_box, self.tree = scrolled_tree(self, columns=[c[0] for c in columns], selectmode="browse", height=12)
        # The tab tells the engine, so the first column is the group or the environment's name, no icon.
        self.tree.column("#0", width=150, stretch=False)
        self.tree.heading("#0", text="Group / Name", anchor="w")
        for col, heading, width in columns:
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, stretch=False,
                             anchor="center" if col in ("check", "lock", "run") else "w")
        # Type is kept last in the values (their positions stay); shown right after the check box, then 🔒.
        self.tree.configure(displaycolumns=("check", "type", "lock", "server", "user", "database", "run"))
        keep_min_widths(self.tree)
        self._theme_seen = False

        def theme_changed(colours) -> None:  # the squares are muted for the theme: redrawn after a switch
            if self._theme_seen:
                self.refresh()
            self._theme_seen = True  # the first call comes now, before the list is filled and its set restored

        on_theme_change(self.tree, theme_changed)
        tree_box.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<<TreeviewOpen>>", lambda e: self._on_open_close(True))
        self.tree.bind("<<TreeviewClose>>", lambda e: self._on_open_close(False))

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(4, 0))
        self._edit_buttons = []
        for icon, command in (("add", self._add), ("clone", self.clone_selected), ("edit", self._edit),
                              ("remove", self._remove),
                              ("up", lambda: self.move_selected(-1)), ("down", lambda: self.move_selected(1))):
            button = icon_button(bar, "", icon, command=command)
            button.pack(side="left", padx=1)
            self._edit_buttons.append(button)
        self.clone_button = self._edit_buttons[1]
        self.import_button = None
        if engine == "mssql" and platforms.ssms_import_available():  # there is no SSMS outside Windows
            self.import_button = ttk.Button(bar, text="Import SSMS…", command=self._import_from_ssms)
            self.import_button.pack(side="right", padx=1)
            self._edit_buttons.append(self.import_button)

        self.reload()

    def reload(self) -> None:
        """Take check marks and the chosen set from the (possibly re-read) config."""
        config = self.store.config
        own = {e.name for e in self.own_environments()}
        self._checked = {e.name for e in ordered_targets(config, config.last_selected) if e.name in own}
        last_set = config.last_sets.get(self.engine, "")
        if last_set and self.checked_names() != set_members(config, last_set):
            last_set = ""  # checks were changed after the set was chosen
        self.set_var.set(last_set)
        self.refresh()

    # --- queries ------------------------------------------------------------
    def own_environments(self) -> list:
        return [e for e in self.store.config.environments if e.engine == self.engine]

    def members(self, group: str) -> list[str]:
        """This engine's environments in a group ("(Ungrouped)" can hold both engines)."""
        return [e.name for e in self.own_environments() if e.group == group]

    def own_sets(self) -> list[str]:
        return sorted(s for s in self.store.config.sets if set_engine(self.store.config, s) == self.engine)

    def checked_names(self) -> list[str]:
        return [e.name for e in self.own_environments() if e.name in self._checked]

    def selected_iid(self) -> str | None:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def selected_name(self) -> str | None:
        """The highlighted environment (None when nothing or a group folder is highlighted)."""
        iid = self.selected_iid()
        return iid if iid and group_of_iid(iid) is None else None

    def selected_targets(self) -> list[str] | None:
        """Environments to run for the highlighted row: one environment, or a whole group."""
        iid = self.selected_iid()
        if iid is None:
            return None
        group = group_of_iid(iid)
        return [iid] if group is None else self.members(group)

    def selected_group_targets(self) -> list[str] | None:
        """The whole group of the highlighted row: its environment's group, or the highlighted folder."""
        iid = self.selected_iid()
        if iid is None:
            return None
        group = group_of_iid(iid)
        if group is None:
            env = next((e for e in self.own_environments() if e.name == iid), None)
            group = env.group if env else ""
        return self.members(group)

    def is_grouped(self) -> bool:
        return any(e.group for e in self.own_environments())

    # --- check marks and sets ---------------------------------------------------
    def toggle(self, name: str) -> None:
        if name in self._checked:
            self._checked.discard(name)
        else:
            self._checked.add(name)
        self._selection_changed()

    def toggle_group(self, group: str) -> None:
        members = self.members(group)
        if all(m in self._checked for m in members):
            self._checked.difference_update(members)
        else:
            self._checked.update(members)
        self._selection_changed()

    def apply_set(self, set_name: str) -> None:
        self._checked = set(set_members(self.store.config, set_name))
        self._open_checked_groups()
        self._set_last(set_name)
        self.set_var.set(set_name)
        self._persist_selection()
        self.refresh()

    def save_set(self, set_name: str) -> None:
        names = self.checked_names()
        if not names:
            self._on_status("Check at least one environment to save a set")
            return
        self.store.config.sets[set_name] = names
        self._set_last(set_name)
        self.set_var.set(set_name)
        self._save()
        self.refresh()

    def delete_set(self, set_name: str) -> None:
        self.store.config.sets.pop(set_name, None)
        if self.store.config.last_sets.get(self.engine) == set_name:
            self._set_last("")
        self._save()
        self.refresh()

    def click_cell(self, iid: str, column: str) -> None:
        """☐/☑ column toggles (a folder toggles its group); ▶ column runs the row (a folder runs its group)."""
        if not self._enabled or not iid:
            return
        group = group_of_iid(iid)
        if column == CHECK_COLUMN:
            if group is None:
                self.toggle(iid)
            else:
                self.toggle_group(group)
        elif column == RUN_COLUMN:
            self._on_run([iid] if group is None else self.members(group))

    def _open_checked_groups(self) -> None:
        """Open this engine's groups that hold a checked environment and close the others; saved with the set."""
        config = self.store.config
        own = {e.group for e in self.own_environments()}
        checked = {e.group for e in self.own_environments() if e.name in self._checked}
        others = [g for g in config.collapsed_groups if g not in own]
        config.collapsed_groups = others + [g for g in group_order(config) if g in own and g not in checked]

    def set_group_open(self, group: str, is_open: bool) -> None:
        collapsed = [g for g in self.store.config.collapsed_groups if g != group]
        if not is_open:
            collapsed.append(group)
        if collapsed != self.store.config.collapsed_groups:
            self.store.config.collapsed_groups = collapsed
            self._save()

    # --- order --------------------------------------------------------------------
    def move_selected(self, delta: int) -> None:
        iid = self.selected_iid()
        if not iid:
            return
        group = group_of_iid(iid)
        if group is None:
            move_environment(self.store.config, iid, delta, engine=self.engine)
        else:
            move_group(self.store.config, group, delta, engine=self.engine)
        self._save()
        self.refresh()

    # --- drawing --------------------------------------------------------------------
    def refresh(self) -> None:
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        config = self.store.config
        grouped = self.is_grouped()
        self.tree.configure(show="tree headings")  # the Group / Name column is always shown
        for group in group_order(config):
            if not self.members(group):
                continue  # a group of the other engine (or an ungrouped part without ours)
            parent = ""
            if grouped:
                parent = self.tree.insert(
                    "", "end", iid=group_iid(group), text=group_label(group),
                    open=group not in config.collapsed_groups,
                    values=(self._group_mark(group), "", "", "", "", PLAY, ""),
                )
            for env in self.own_environments():
                if env.group == group:
                    server = f"{env.server}:{env.port}" if env.engine == "postgresql" else env.server
                    colour = type_colour(config, env.type)
                    self.tree.insert(
                        parent, "end", iid=env.name, text=env.name,
                        image=square(self, muted(colour, current_palette(self)["content_bg"]) if colour else None),
                        tags=(PROTECTED_TAG,) if env.confirm else (),
                        values=(
                            CHECKED if env.name in self._checked else UNCHECKED,
                            server, user_label(env), env.database, platforms.lock_symbol() if env.confirm else "", PLAY,
                            env.type,
                        ),
                    )
        keep = [s for s in selected if self.tree.exists(s)]
        if keep:
            self.tree.selection_set(keep)
        own_sets = self.own_sets()
        self.set_combo.configure(values=own_sets)
        if self.set_var.get() not in own_sets:
            self.set_var.set("")
            self._set_last("")

    def _group_mark(self, group: str) -> str:
        members = self.members(group)
        checked = sum(m in self._checked for m in members)
        if checked == 0:
            return UNCHECKED
        return CHECKED if checked == len(members) else PARTIAL

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        state = "normal" if enabled else "disabled"
        for button in self._edit_buttons + self._set_buttons:
            button.configure(state=state)
        self.set_combo.configure(state="readonly" if enabled else "disabled")

    # --- internals --------------------------------------------------------
    def _save(self) -> None:
        if not self.store.save():
            self._on_status(NOT_SAVED)
        self._on_config_changed(self)

    def _selection_changed(self) -> None:
        """Manual check changes: drop the chosen set once the checks no longer match it."""
        current = self.set_var.get()
        if current and self.checked_names() != set_members(self.store.config, current):
            self.set_var.set("")
            self._set_last("")
        self._persist_selection()
        self.refresh()

    def _set_last(self, set_name: str) -> None:
        if set_name:
            self.store.config.last_sets[self.engine] = set_name
        else:
            self.store.config.last_sets.pop(self.engine, None)

    def _persist_selection(self) -> None:
        """Save this tab's check marks; the other engine's check marks stay as they are."""
        config = self.store.config
        own = {e.name for e in self.own_environments()}
        keep = {n for n in config.last_selected if n not in own} | set(self.checked_names())
        config.last_selected = [e.name for e in config.environments if e.name in keep]
        self._save()

    def _on_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) == "cell":
            self.click_cell(self.tree.identify_row(event.y), self.tree.identify_column(event.x))

    def _on_double_click(self, event) -> None:
        self.double_click_cell(self.tree.identify_row(event.y), self.tree.identify_column(event.x))

    def double_click_cell(self, iid: str, column: str) -> None:
        """Edit the environment (or rename the group). On a group's name a double click opens or
        closes the group instead, as in any tree."""
        if not self._enabled or not iid or column in (CHECK_COLUMN, RUN_COLUMN):
            return
        if column == "#0" and group_of_iid(iid) is not None:
            return
        self._edit()

    def _on_open_close(self, is_open: bool) -> None:
        group = group_of_iid(self.tree.focus() or "")
        if group is not None:
            self.set_group_open(group, is_open)

    def _groups(self) -> list[str]:
        return [g for g in group_order(self.store.config) if g]

    def _groups_by_engine(self, exclude: str | None = None) -> dict[str, list[str]]:
        """Named groups each engine may join (a group whose only member is `exclude` fits either engine)."""
        config = self.store.config
        return {
            engine: [g for g in self._groups() if group_engine(config, g, exclude) in (engine, None)]
            for engine in ENGINES
        }

    def _credentials(self):
        """The password store the editor's Password row works on (the tester's), or None."""
        return self._tester.credentials if self._tester is not None else None

    def _add(self) -> None:
        group = group_of_iid(self.selected_iid() or "")
        if group is None and self.selected_name():
            group = find_environment(self.store.config, self.selected_name()).group
        dialog = EnvironmentDialog(
            self, "Add environment", groups=self._groups(), group=group or "",
            default_trust=self.store.config.trust_server_certificate, tester=self._tester,
            groups_by_engine=self._groups_by_engine(), engine=self.engine, credentials=self._credentials(),
            windows_auth=platforms.windows_auth_available(self.store.config),
            env_types=list(self.store.config.env_types),
        )
        if dialog.result is None:
            return
        try:
            add_environment(self.store.config, dialog.result)
        except ConfigError as exc:
            messagebox.showerror("Environment", str(exc), parent=self)
            return
        self._save()
        self.refresh()

    def clone_selected(self) -> None:
        """A new environment from the highlighted one: same settings (🔒 too), a free name, no password."""
        name = self.selected_name()
        if not name:
            self._on_status("Select an environment to clone")
            return
        source = find_environment(self.store.config, name)
        copy = replace(source, name=clone_name(self.store.config, name))
        dialog = EnvironmentDialog(
            self, f"Clone {name}", copy, groups=self._groups(), group=copy.group,
            default_trust=self.store.config.trust_server_certificate, tester=self._tester,
            groups_by_engine=self._groups_by_engine(), engine=copy.engine, credentials=self._credentials(),
            windows_auth=platforms.windows_auth_available(self.store.config),
            env_types=list(self.store.config.env_types),
        )
        if dialog.result is None:
            return
        try:
            add_environment(self.store.config, dialog.result, after=name)
        except ConfigError as exc:
            messagebox.showerror("Environment", str(exc), parent=self)
            return
        self._save()
        self.refresh()
        if self.tree.exists(dialog.result.name):
            self.tree.selection_set(dialog.result.name)
            self.tree.see(dialog.result.name)

    def _edit(self) -> None:
        iid = self.selected_iid()
        if not iid:
            return
        group = group_of_iid(iid)
        if group is not None:
            self._rename_group(group)
            return
        dialog = EnvironmentDialog(
            self, f"Edit {iid}", find_environment(self.store.config, iid), groups=self._groups(),
            credentials=self._credentials(),
            default_trust=self.store.config.trust_server_certificate,
            tester=self._tester,
            groups_by_engine=self._groups_by_engine(exclude=iid),
            windows_auth=platforms.windows_auth_available(self.store.config),
            env_types=list(self.store.config.env_types),
        )
        if dialog.result is None:
            return
        try:
            replace_environment(self.store.config, iid, dialog.result)
        except ConfigError as exc:
            messagebox.showerror("Environment", str(exc), parent=self)
            return
        if iid in self._checked:
            self._checked.discard(iid)
            self._checked.add(dialog.result.name)
        self._save()
        self.refresh()
        if self.tree.exists(dialog.result.name):  # absent when its Type moved it to the other tab
            self.tree.selection_set(dialog.result.name)

    def _rename_group(self, group: str) -> None:
        if not group:
            return  # "(Ungrouped)" is not a real group
        new = ask_string(self, "Rename group", "Group name:", initialvalue=group)
        if new is None or new.strip() == group:
            return
        try:
            rename_group(self.store.config, group, new)
        except ConfigError as exc:
            messagebox.showerror("Group", str(exc), parent=self)
            return
        self._save()
        self.refresh()

    def _remove(self) -> None:
        iid = self.selected_iid()
        if not iid:
            return
        group = group_of_iid(iid)
        if group is not None:
            if group and messagebox.askyesno(
                "Remove group", f"Remove group {group}? Its environments stay, without a group.", parent=self
            ):
                dissolve_group(self.store.config, group)
                self._save()
                self.refresh()
            return
        if not messagebox.askyesno("Remove environment", f"Remove {iid}?", parent=self):
            return
        remove_environment(self.store.config, iid)
        self._checked.discard(iid)
        self._save()
        self.refresh()

    def apply_import(self, servers, default_database: str) -> ImportResult:
        result = import_servers(self.store.config, servers, default_database)
        if result.added:
            self._save()
            self.refresh()
        return result

    def _default_database(self) -> str:
        databases = [e.database for e in self.store.config.environments]
        return max(set(databases), key=databases.count) if databases else ""

    def _import_from_ssms(self) -> None:
        files = find_regsrvr_files()
        path = files[0] if files else filedialog.askopenfilename(
            parent=self, title="SSMS registered servers file",
            filetypes=[("SSMS registered servers", "RegSrvr*.xml"), ("XML files", "*.xml")],
        )
        if not path:
            return
        try:
            servers, _ = parse_registered_servers(path)
        except ValueError as exc:
            messagebox.showerror("Import from SSMS", str(exc), parent=self)
            return
        if not servers:
            messagebox.showinfo("Import from SSMS", f"No registered Database Engine servers in {path}.", parent=self)
            return
        existing = [e.name for e in self.store.config.environments]
        choice = choose_servers(self, path, servers, self._default_database(), existing)
        if choice is None:
            return
        result = self.apply_import(*choice)
        lines = [f"Imported: {len(result.added)}"]
        if result.skipped:
            lines.append(f"Skipped: {len(result.skipped)}")
            lines += [f"  • {name}: {reason}" for name, reason in result.skipped[:15]]
        messagebox.showinfo("Import from SSMS", "\n".join(lines), parent=self)

    def _ask_save_set(self) -> None:
        count = len(self.checked_names())
        if not count:
            self._on_status("Check at least one environment to save a set")
            return
        set_name = ask_save_set(self, self.own_sets(), self.store.config.sets, self.set_var.get(), count)
        if set_name:
            self.save_set(set_name)

    def _ask_delete_set(self) -> None:
        set_name = self.set_var.get()
        if set_name and messagebox.askyesno("Delete set", f"Delete set {set_name}?", parent=self):
            self.delete_set(set_name)
