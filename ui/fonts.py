"""The monospace font of the editor, Messages and the script preview, as installed on this system."""
from __future__ import annotations

import tkinter.font as tkfont

import platforms

_FAMILIES: dict[str, frozenset[str]] = {}  # per Tk interpreter


def mono(widget) -> tuple[str, int]:
    key = str(widget.tk)
    if key not in _FAMILIES:
        _FAMILIES[key] = frozenset(tkfont.families(widget))
    # A font tuple takes a family name, so TkFixedFont is used by the family it stands for.
    fallback = tkfont.nametofont("TkFixedFont", root=widget).actual("family")
    return platforms.mono_font(families=_FAMILIES[key], fallback=fallback)
