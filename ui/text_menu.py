"""Right-click Copy / Select all for read-only text panes (Messages)."""
from __future__ import annotations

import tkinter as tk

import platforms


def build_copy_menu(text: tk.Text) -> tk.Menu:
    """The menu for `text` as it is now: Copy only when something is selected."""
    menu = getattr(text, "_copy_menu", None)
    if menu is None:
        menu = text._copy_menu = tk.Menu(text, tearoff=False)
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
