"""Outlined buttons and fields, clearly selected tabs: Tk images painted from the theme's palette, used by ttk
image elements in place of sv-ttk's own (whose edges are almost the colour of their fill)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

SIZE = 16  # images are 16×16; ttk stretches their middle (9-slice) to any widget size
RADIUS = 4


def _row_span(y: int, size: int, radius: int) -> tuple[int, list[bool]]:
    """(first opaque x, for each opaque pixel of row y: is it on the edge) of a rounded square."""
    edge_row = y in (0, size - 1)
    first, flags = None, []
    for x in range(size):
        dx = max(radius - x, x - (size - 1 - radius), 0)
        dy = max(radius - y, y - (size - 1 - radius), 0)
        distance = (dx * dx + dy * dy) ** 0.5
        if distance > radius + 0.3:
            continue  # outside the rounded corner: left transparent
        if first is None:
            first = x
        flags.append(distance > radius - 0.8 or edge_row or x in (0, size - 1))
    return first or 0, flags


def paint_rounded(image: tk.PhotoImage, fill: str, border: str, radius: int = RADIUS) -> None:
    """Repaint a square image as a rounded rectangle: a 1 px `border` edge around `fill`, corners transparent."""
    size = image.width()
    image.blank()
    for y in range(size):
        first, flags = _row_span(y, size, radius)
        if flags:
            image.put("{" + " ".join(border if edge else fill for edge in flags) + "}", to=(first, y))


def paint_tab(image: tk.PhotoImage, fill: str, bar: str | None) -> None:
    """Repaint a tab image: all `fill`; with `bar`, its bottom 2 rows in that colour (the selected tab's mark)."""
    width, height = image.width(), image.height()
    image.blank()
    image.put(fill, to=(0, 0, width, height))
    if bar:
        image.put(bar, to=(0, height - 2, width, height))


BUTTON = "Messi.button"
FIELD = "Messi.field"
TAB = "Messi.tab"
TAB_PLAIN = "Messi.tabplain"  # result tabs: no accent bar of its own, each tab shows its environment's colour

# image key -> (painter, fill role, edge or bar role)
_IMAGES = {
    "button": ("rounded", "button_bg", "button_border"),
    "button_hover": ("rounded", "button_hover_bg", "button_border"),
    "button_pressed": ("rounded", "button_pressed_bg", "button_border"),
    "button_default": ("rounded", "button_bg", "accent"),
    "field": ("rounded", "field_bg", "field_border"),
    "field_focus": ("rounded", "field_bg", "accent"),
    "tab": ("tab", "tab_bg", None),
    "tab_hover": ("tab", "tab_hover_bg", None),
    "tab_selected": ("tab", "tab_selected_bg", "accent"),
    "tab_selected_plain": ("tab", "tab_selected_bg", None),
}
# sv-ttk's element -> ours, in the layouts of these styles
_RENAMES = {"Button.button": BUTTON, "Entry.field": FIELD, "Combobox.field": FIELD, "Spinbox.field": FIELD}
_STYLES = ("TButton", "TEntry", "TCombobox", "TSpinbox", "TNotebook.Tab", "Closable.TNotebook.Tab")


def outline_images(root: tk.Misc) -> dict[str, tk.PhotoImage]:
    """The images, made once per Tk application and repainted in place on a switch (widgets keep using them)."""
    root = root._root()
    images = getattr(root, "_messi_outlines", None)
    if images is None:
        images = root._messi_outlines = {key: tk.PhotoImage(master=root, width=SIZE, height=SIZE) for key in _IMAGES}
    return images


def _paint(images: dict[str, tk.PhotoImage], colours: dict) -> None:
    for key, (painter, fill, edge) in _IMAGES.items():
        if painter == "rounded":
            paint_rounded(images[key], colours[fill], colours[edge])
        else:
            paint_tab(images[key], colours[fill], colours[edge] if edge else None)


States = tuple[tk.PhotoImage, list[tuple[tuple[str, ...], tk.PhotoImage]]]


def button_states(images: dict[str, tk.PhotoImage]) -> States:
    """(default image, [(states, image)]) — ttk takes the first match. Disabled comes first: a button disabled while
    it has the focus (Run, clicked, then locked for the run) must not look like the default one."""
    return images["button"], [(("disabled",), images["button"]), (("pressed",), images["button_pressed"]),
                              (("active",), images["button_hover"]), (("alternate",), images["button_default"]),
                              (("focus",), images["button_default"])]


def field_states(images: dict[str, tk.PhotoImage]) -> States:
    return images["field"], [(("disabled",), images["field"]), (("focus",), images["field_focus"])]


def _create(style, name: str, states: States, border) -> None:
    default, rules = states
    style.element_create(name, "image", default, *[(*wanted, image) for wanted, image in rules],
                         border=border, sticky="nsew")


def _create_elements(style, images: dict[str, tk.PhotoImage]) -> None:
    """Once per ttk theme: an element belongs to the theme it was made in."""
    names = style.element_names()
    if BUTTON not in names:
        _create(style, BUTTON, button_states(images), 5)
    if FIELD not in names:
        _create(style, FIELD, field_states(images), 5)
    for name, selected in ((TAB, "tab_selected"), (TAB_PLAIN, "tab_selected_plain")):
        if name not in names:
            _create(style, name, (images["tab"], [(("selected",), images[selected]),
                                                  (("active",), images["tab_hover"])]), (4, 4, 4, 3))


def _renamed(layout, tab: str = TAB) -> list:
    out = []
    for name, options in layout:
        name = tab if name.endswith(".tab") else _RENAMES.get(name, name)
        if "children" in options:
            options = dict(options, children=_renamed(options["children"], tab))
        out.append((name, options))
    return out


def style_outlines(root: tk.Misc, colours: dict) -> None:
    """Paint the images in `colours` and point the buttons', fields' and tabs' layouts at them."""
    images = outline_images(root)
    _paint(images, colours)
    style = ttk.Style(root._root())
    _create_elements(style, images)
    # The layout and map calls below are what redraws the widgets on screen with the repainted images (each sends
    # <<ThemeChanged>>; an image element does not redraw by itself): keep them unconditional.
    for name in _STYLES:
        try:
            layout = style.layout(name)
        except tk.TclError:
            continue
        if name.startswith("Closable.") and "mesr_close" not in str(layout):
            continue  # not made in this ttk theme yet (this is TNotebook.Tab's): it is made with TAB later
        if layout:
            style.layout(name, _renamed(layout, TAB_PLAIN if name.startswith("Closable.") else TAB))
    style.map("TNotebook.Tab", foreground=[("selected", colours["text_fg"]), ("!selected", colours["note_fg"])])


def tab_element(widget: tk.Misc, plain: bool = False) -> str:
    """The tab element for a notebook layout made now: ours when this ttk theme has it. `plain`: without the
    selected tab's accent bar (result tabs draw their own)."""
    name = TAB_PLAIN if plain else TAB
    return name if name in ttk.Style(widget._root()).element_names() else "Notebook.tab"
