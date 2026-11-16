"""16×16 PNG icons from ui/icons/, loaded once per Tk application. A missing file means text only.

The button icons are drawn by scripts/draw_icons.py; mssql.png and postgresql.png come from their owners
(README › Credits).
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

ICON_DIR = Path(__file__).resolve().parent / "icons"

# what a button does → its icon file (ui/icons/<name>.png)
BUTTON_ICONS = {
    "run": "run", "stop": "stop", "logs": "folder", "edit_config": "gear", "edit": "edit",
    "add": "add", "clone": "clone", "remove": "remove", "up": "up", "down": "down", "clear": "clear",
}

_CACHE: dict[tuple[object, str], tk.PhotoImage] = {}


def load_icon(widget, name: str):
    """The icon as a PhotoImage, or "" (Tk's "no image") when the file is missing or cannot be read."""
    root = widget.winfo_toplevel().nametowidget(".")
    key = (root.tk, name)  # per Tk interpreter: every Tk() has a "." root, but its own images
    if key not in _CACHE:
        path = ICON_DIR / f"{name}.png"
        if not path.exists():
            return ""
        for _ in range(2):  # Tk on Windows occasionally fails the first load with an empty TclError
            try:
                _CACHE[key] = tk.PhotoImage(file=str(path), master=root)
                break
            except tk.TclError:
                continue
    return _CACHE.get(key, "")


def icon_button(parent, text: str, icon: str, **options) -> ttk.Button:
    """A ttk.Button with its icon left of the text; with text "" just the icon."""
    image = load_icon(parent, BUTTON_ICONS[icon])
    return ttk.Button(parent, text=text, image=image, compound="left" if text else "image", **options)
