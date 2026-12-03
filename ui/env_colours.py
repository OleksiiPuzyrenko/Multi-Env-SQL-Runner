"""Environment type colours (config.json's env_types), muted towards the theme's background, and the small
images that show them: a square before a name, a bar under a result tab."""
from __future__ import annotations

import tkinter as tk

from ui.sashes import mix

SQUARE_SHARE = 0.70  # squares and thin bars: this far from the background towards the type's colour
STATUS_SHARE = 0.85  # the status line's squares (small: a little stronger)
SQUARE_SIZE = 11
SQUARE_GAP = 4  # see-through space after the square, before the name next to it
BAR_HEIGHT = 4  # every tab's bar image is this tall, so all tabs are equally tall; a thin bar fills 2 rows


def muted(colour: str, background: str, share: float = SQUARE_SHARE) -> str:
    return mix(background, colour, share)


def _cache(widget) -> dict:
    root = widget._root()
    cache = getattr(root, "_messi_env_colours", None)
    if cache is None:
        cache = root._messi_env_colours = {}
    return cache


def square(widget, colour: str | None) -> tk.PhotoImage:
    """A SQUARE_SIZE square in `colour` and SQUARE_GAP see-through pixels after it; once per application and colour.
    None: all see-through, so a name without a type lines up with the others."""
    cache, key = _cache(widget), ("square", colour)
    if key not in cache:
        image = tk.PhotoImage(master=widget._root(), width=SQUARE_SIZE + SQUARE_GAP, height=SQUARE_SIZE)
        if colour:
            image.put(colour, to=(0, 0, SQUARE_SIZE, SQUARE_SIZE))
        cache[key] = image
    return cache[key]


def bar(widget, colour: str | None, width: int, thick: bool) -> tk.PhotoImage:
    """A bar `width` wide, BAR_HEIGHT tall: thick fills it, thin only its 2 bottom rows; None = see-through."""
    cache, key = _cache(widget), ("bar", colour, width, thick)
    if key not in cache:
        image = tk.PhotoImage(master=widget._root(), width=max(width, 1), height=BAR_HEIGHT)
        if colour:
            image.put(colour, to=(0, 0 if thick else BAR_HEIGHT - 2, max(width, 1), BAR_HEIGHT))
        cache[key] = image
    return cache[key]
