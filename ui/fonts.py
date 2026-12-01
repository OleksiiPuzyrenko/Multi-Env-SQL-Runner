"""The monospace font (and its size from config.json) of the editor, Messages and the script preview, as
installed on this system. One named font per Tk application: a size change (Ctrl+wheel, Ctrl+= / Ctrl+-,
Ctrl+0, or config.json's editor_font_size) reaches every editor at once."""
from __future__ import annotations

import tkinter.font as tkfont
from typing import Callable

import platforms
from config import DEFAULT_EDITOR_FONT_SIZE, EDITOR_FONT_SIZE_MAX, EDITOR_FONT_SIZE_MIN

_FAMILIES: dict[str, frozenset[str]] = {}  # per Tk interpreter
_SIZES: dict[str, int] = {}  # per Tk interpreter: config.json's editor_font_size
_FONTS: dict[str, tkfont.Font] = {}
_LISTENERS: dict[str, list[Callable[[int], None]]] = {}
FONT_NAME = "MessiMono"


def mono(widget) -> tuple[str, int]:
    key = str(widget.tk)
    if key not in _FAMILIES:
        _FAMILIES[key] = frozenset(tkfont.families(widget))
    # A font tuple takes a family name, so TkFixedFont is used by the family it stands for.
    fallback = tkfont.nametofont("TkFixedFont", root=widget).actual("family")
    family, size = platforms.mono_font(families=_FAMILIES[key], fallback=fallback)
    return family, _SIZES.get(key, size)


def mono_font(widget) -> tkfont.Font:
    """The editors' font: widgets made with it follow every later size change."""
    key = str(widget.tk)
    font = _FONTS.get(key)
    if font is None:
        family, size = mono(widget)
        font = _FONTS[key] = tkfont.Font(root=widget._root(), name=FONT_NAME, family=family, size=size,
                                         exists=FONT_NAME in tkfont.names(widget._root()))
        font.configure(family=family, size=size)
    return font


def current_size(widget) -> int:
    return mono(widget)[1]


def size_listeners(widget) -> list[Callable[[int], None]]:
    """Called with the new size after a zoom (not after set_size: that is the config's own value)."""
    return _LISTENERS.setdefault(str(widget.tk), [])


def set_size(widget, size: int) -> None:
    key = str(widget.tk)
    _SIZES[key] = size
    if key in _FONTS:
        _FONTS[key].configure(size=size)


def zoom(widget, step: int) -> None:
    """One point bigger (+1) or smaller (-1) within the config's limits; 0 = back to the default size."""
    old = current_size(widget)
    new = DEFAULT_EDITOR_FONT_SIZE if step == 0 else max(EDITOR_FONT_SIZE_MIN,
                                                         min(EDITOR_FONT_SIZE_MAX, old + step))
    if new == old:
        return
    set_size(widget, new)
    for listener in list(size_listeners(widget)):
        listener(new)


def zoomable(text) -> None:
    """Ctrl (Cmd on macOS) + wheel, + = / + / - and 0 on this widget change the editors' font size."""
    mod = "Command" if platforms.modifier_binding() == "<Command-Key>" else "Control"

    def by(step: int):
        def handler(event=None):
            zoom(text, step)
            return "break"  # not also typed, scrolled or handled as another shortcut
        return handler

    for key in ("equal", "plus", "KP_Add"):
        text.bind(f"<{mod}-{key}>", by(+1))
    for key in ("minus", "KP_Subtract"):
        text.bind(f"<{mod}-{key}>", by(-1))
    text.bind(f"<{mod}-Key-0>", by(0))
    text.bind(f"<{mod}-MouseWheel>", lambda event: by(1 if event.delta > 0 else -1)())
    text.bind(f"<{mod}-Button-4>", by(+1))  # Linux wheel
    text.bind(f"<{mod}-Button-5>", by(-1))
