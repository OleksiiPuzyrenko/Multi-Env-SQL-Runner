"""Questions and messages with the tkinter.messagebox API, drawn in Messi's theme (Windows' own message boxes stay
light in a dark theme). Modules use it as `from ui import messages as messagebox`."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont, ttk

from ui.placement import place_over
from ui.theme import current_palette, dress_window

GLYPHS = {"question": "?", "warning": "⚠", "error": "✖", "info": "ⓘ"}
_GLYPH_ROLE = {"question": "text_fg", "warning": "current_bg", "error": "error_fg", "info": "text_fg"}

# kind -> ([(label, value), ...], the answer of Esc and the close box), as Windows answers them
BUTTONS: dict[str, tuple[list[tuple[str, object]], object]] = {
    "yesno": ([("Yes", True), ("No", False)], False),
    "yesnocancel": ([("Yes", True), ("No", False), ("Cancel", None)], None),
    "ok": ([("OK", "ok")], "ok"),
}
_DEFAULTS = {"yes": True, "no": False, "cancel": None, "ok": "ok"}


def _parent(parent) -> tk.Misc:
    return parent if parent is not None else tk._get_default_root("use a message box")


def message_window(parent, title: str, message: str, icon: str, buttons, default, cancel_value,
                   answer: dict) -> tk.Toplevel:
    """The window, dressed while hidden and centred over `parent`; the chosen value goes to answer["value"]."""
    parent = _parent(parent)
    win = tk.Toplevel(parent)
    win.withdraw()  # dressing runs an idle step: a shown window would appear in the screen corner first
    win.title(title or "")
    win.transient(parent.winfo_toplevel())
    win.resizable(False, False)

    def pick(value) -> None:
        answer["value"] = value
        win.destroy()

    colours = current_palette(win)
    body = ttk.Frame(win, padding=(16, 14, 16, 8))
    body.pack(fill="both", expand=True)
    glyph_font = tkfont.nametofont("TkDefaultFont", root=win).copy()
    glyph_font.configure(size=22, weight="bold")
    glyph = ttk.Label(body, text=GLYPHS.get(icon, GLYPHS["info"]), font=glyph_font,
                      foreground=colours[_GLYPH_ROLE.get(icon, "text_fg")])
    glyph.pack(side="left", anchor="n", padx=(0, 14))
    glyph._font = glyph_font  # keep the font alive with the label
    ttk.Label(body, text=message or "", justify="left", wraplength=440).pack(side="left", anchor="w")

    row = ttk.Frame(win, padding=(16, 4, 16, 12))
    row.pack(fill="x")
    default_button = None
    answers: dict[str, object] = {}
    answer_buttons: list[ttk.Button] = []
    for label, value in buttons:
        button = ttk.Button(row, text=label, width=9, command=lambda v=value: pick(v))
        button.pack(side="left", padx=4, expand=True)
        answers[str(button)] = value
        answer_buttons.append(button)
        if value == default:
            button.configure(default="active")
            default_button = button

    def mark_default(chosen) -> None:
        # As Windows does: the button with the focus is the one Enter presses, so it alone looks like the default.
        for other in answer_buttons:
            other.configure(default="active" if other is chosen else "normal")

    for button in answer_buttons:
        button.bind("<FocusIn>", lambda e, b=button: mark_default(b), add="+")

    def enter(_event=None) -> None:
        # As Windows' own box: Enter presses the button with the focus (Tab moves it), else the default one.
        focused = win.focus_get()
        pick(answers[str(focused)] if focused is not None and str(focused) in answers else default)

    win.bind("<Return>", enter)
    win.bind("<KP_Enter>", enter)
    win.bind("<Escape>", lambda e: pick(cancel_value))
    win.protocol("WM_DELETE_WINDOW", lambda: pick(cancel_value))
    dress_window(win)
    place_over(win, parent)
    if default_button is not None and win.winfo_exists():
        default_button.focus_set()
    return win


def _ask(kind: str, title, message, icon: str, default, parent):
    buttons, cancel_value = BUTTONS[kind]
    answer = {"value": cancel_value}
    win = message_window(parent, title, message, icon, buttons, default, cancel_value, answer)
    if not win.winfo_exists():  # closed while being shown: nothing was chosen
        return answer["value"]
    previous = win.grab_current()  # a modal dialog asking this keeps its grab afterwards, as Tk's own box does
    win.grab_set()
    win.wait_window()
    if previous is not None and previous.winfo_exists():
        previous.grab_set()
    return answer["value"]


def askyesno(title=None, message=None, *, icon: str = "question", default: str = "yes", parent=None, **_) -> bool:
    return _ask("yesno", title, message, icon, _DEFAULTS.get(default, True), parent)


def askyesnocancel(title=None, message=None, *, icon: str = "question", default: str = "yes", parent=None,
                   **_) -> bool | None:
    return _ask("yesnocancel", title, message, icon, _DEFAULTS.get(default, True), parent)


def showinfo(title=None, message=None, *, parent=None, **_) -> str:
    return _ask("ok", title, message, "info", "ok", parent)


def showwarning(title=None, message=None, *, parent=None, **_) -> str:
    return _ask("ok", title, message, "warning", "ok", parent)


def showerror(title=None, message=None, *, parent=None, **_) -> str:
    return _ask("ok", title, message, "error", "ok", parent)
