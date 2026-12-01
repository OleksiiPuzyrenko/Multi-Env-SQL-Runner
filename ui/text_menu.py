"""Right-click menus for text: Copy / Select all for read-only panes (Messages); the edit menu and the edit keys
(Cut / Copy / Paste / Select all / Find / Replace) for the SQL editor and the Multi-script preview."""
from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING, Callable

import platforms
from ui.theme import current_palette, style_menu

if TYPE_CHECKING:
    from ui.find_bar import FindBar


def build_copy_menu(text: tk.Text) -> tk.Menu:
    """The menu for `text` as it is now: Copy only when something is selected."""
    menu = getattr(text, "_copy_menu", None)
    if menu is None:
        menu = text._copy_menu = tk.Menu(text, tearoff=False)
    style_menu(menu, current_palette(text))
    menu.delete(0, "end")
    menu.add_command(label="Copy", accelerator=platforms.shortcut_label("Ctrl+C"), command=lambda: _copy(text),
                     state="normal" if text.tag_ranges("sel") else "disabled")
    menu.add_command(label="Select all", command=lambda: _select_all(text))
    return menu


def add_copy_menu(text: tk.Text) -> None:
    # Tk hides the selection of a pane without the focus; Select all from the menu must still show it.
    text.configure(inactiveselectbackground=text.cget("selectbackground"))
    for button in platforms.right_buttons():
        text.bind(button, lambda event: build_copy_menu(text).tk_popup(event.x_root, event.y_root))


def _select_all(text: tk.Text) -> None:
    text.tag_add("sel", "1.0", "end-1c")
    text.focus_set()  # so Ctrl+C copies it next


def _copy(text: tk.Text) -> None:
    if text.tag_ranges("sel"):
        text.clipboard_clear()
        text.clipboard_append(text.get("sel.first", "sel.last"))


def build_edit_menu(text: tk.Text, can_edit: Callable[[], bool], find_bar: FindBar) -> tk.Menu:
    """The menu for `text` as it is now: Cut / Copy need a selection, Cut / Paste / Replace… editable text."""
    menu = getattr(text, "_edit_menu", None)
    if menu is None:
        menu = text._edit_menu = tk.Menu(text, tearoff=False)
    style_menu(menu, current_palette(text))
    menu.delete(0, "end")
    selected = bool(text.tag_ranges("sel"))
    editable = can_edit()

    def state(enabled: bool) -> str:
        return "normal" if enabled else "disabled"

    def item(label: str, keys: str, command, enabled: bool = True) -> None:
        menu.add_command(label=label, accelerator=platforms.shortcut_label(keys), command=command, state=state(enabled))

    item("Cut", "Ctrl+X", lambda: _cut(text), selected and editable)
    item("Copy", "Ctrl+C", lambda: _copy(text), selected)
    item("Paste", "Ctrl+V", lambda: _paste(text), editable)
    menu.add_separator()
    item("Select all", "Ctrl+A", lambda: _select_all(text))
    menu.add_separator()
    item("Find…", "Ctrl+F", lambda: find_bar.open())
    item("Replace…", "Ctrl+H", lambda: find_bar.open(replace=True), editable)
    return menu


def edit_key(event, text: tk.Text, can_edit: Callable[[], bool], find_bar: FindBar) -> str | None:
    """Ctrl+X / C / V / A / F / H (Cmd on macOS) in any keyboard layout. "break" keeps Tk's own Ctrl+H (delete),
    Ctrl+F (forward) and Ctrl+A (line start) from running too."""
    letter = platforms.key_letter(event)
    if letter == "c":
        _copy(text)
    elif letter == "x":
        if can_edit():
            _cut(text)
    elif letter == "v":
        if can_edit():
            _paste(text)
    elif letter == "a":
        _select_all(text)
    elif letter == "f":
        find_bar.open()
    elif letter == "h":
        find_bar.open(replace=True)
    else:
        return None
    return "break"


def add_edit_menu(text: tk.Text, can_edit: Callable[[], bool], find_bar: FindBar) -> None:
    text.configure(inactiveselectbackground=text.cget("selectbackground"))
    for button in platforms.right_buttons():
        text.bind(button, lambda event: build_edit_menu(text, can_edit, find_bar).tk_popup(event.x_root, event.y_root))
    text.bind(platforms.modifier_binding(), lambda event: edit_key(event, text, can_edit, find_bar), add="+")


def _cut(text: tk.Text) -> None:
    if text.tag_ranges("sel"):
        _copy(text)
        text.delete("sel.first", "sel.last")


def _paste(text: tk.Text) -> None:
    try:
        clip = text.clipboard_get()
    except tk.TclError:
        return  # an empty clipboard
    if text.tag_ranges("sel"):
        text.delete("sel.first", "sel.last")
    text.insert("insert", clip)
    text.see("insert")
