"""Splitters: a pale line across their whole length, so the border shows everywhere, with a brighter dash in
the middle where to drag (sv-ttk's grip colour and size), a little room around it; and a drag that keeps up
with the mouse."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

SASH_THICKNESS = 9  # the line in the middle: 4 px of room on each side (sv-ttk's: 4 px in all)
LINE_SHARE = 0.45  # the line's colour: this far from the background towards the buttons' border colour
_LENGTH = 16  # along the splitter: the image is tiled to its length
GRIP = (3, 40)  # the dash to drag: across, along
GRIP_FALLBACK = "#9e9e9e"  # sv-ttk's grip colour, when the theme has none
# ttk's names follow the panedwindow, not the bar: a side-by-side (horizontal) one has an upright bar.
_ELEMENTS = {"Vertical.Sash": ("Messi.vline", "Messi.vgrip"), "Horizontal.Sash": ("Messi.hline", "Messi.hgrip")}
DRAG_MS = 30  # a drag re-lays the panes at most this often


def sash_images(root: tk.Misc) -> dict[str, tk.PhotoImage]:
    """One image per sash layout, made once per Tk application and repainted in place on a theme switch."""
    root = root._root()
    images = getattr(root, "_messi_sashes", None)
    if images is None:
        across, along = GRIP
        images = root._messi_sashes = {
            "Vertical.Sash": tk.PhotoImage(master=root, width=SASH_THICKNESS, height=_LENGTH),  # upright bar
            "Horizontal.Sash": tk.PhotoImage(master=root, width=_LENGTH, height=SASH_THICKNESS),  # lying bar
            "Vertical.Sash.grip": tk.PhotoImage(master=root, width=across, height=along),
            "Horizontal.Sash.grip": tk.PhotoImage(master=root, width=along, height=across),
        }
    return images


def mix(background: str, colour: str, share: float) -> str:
    """`share` of the way from `background` to `colour` (#rrggbb both)."""
    a = [int(background[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(a, b))


def _paint(images: dict[str, tk.PhotoImage], background: str, line: str, grip: str) -> None:
    middle = SASH_THICKNESS // 2
    upright, lying = images["Vertical.Sash"], images["Horizontal.Sash"]
    for key, image in images.items():
        image.blank()
        image.put(grip if key.endswith(".grip") else background, to=(0, 0, image.width(), image.height()))
    upright.put(line, to=(middle, 0, middle + 1, _LENGTH))
    lying.put(line, to=(0, middle, _LENGTH, middle + 1))


def style_sashes(root: tk.Misc, colours: dict) -> None:
    images = sash_images(root)
    background = colours["frame_bg"]
    style = ttk.Style(root._root())
    grip_colour = str(style.lookup("Sash", "bordercolor")) or GRIP_FALLBACK  # sv-ttk's, per light / dark
    _paint(images, background, mix(background, colours["button_border"], LINE_SHARE), grip_colour)
    names = style.element_names()
    for layout, (line, grip) in _ELEMENTS.items():
        if line not in names:  # an element belongs to the ttk theme it was made in
            style.element_create(line, "image", images[layout], sticky="nsew")
            style.element_create(grip, "image", images[layout + ".grip"], sticky="")  # its own size, centred
        # The dash on the line; the layout call also redraws the splitters on screen.
        style.layout(layout, [(line, {"sticky": "nswe", "children": [(grip, {"sticky": ""})]})])
    style.configure("Sash", sashthickness=SASH_THICKNESS)


_DRAG_TCL = """
namespace eval ::messi_sash { variable pending {}; variable id {} }
proc ::messi_sash::Motion {w x y ms} {
    variable pending; variable id
    set pending [list $w $x $y]
    if {$id eq ""} { set id [after $ms ::messi_sash::Flush] }
}
proc ::messi_sash::Flush {} {
    variable pending; variable id
    if {$id ne ""} { after cancel $id; set id "" }
    if {$pending eq ""} return
    lassign $pending w x y
    set pending {}
    if {[winfo exists $w]} { ttk::panedwindow::Drag $w $x $y }
}
bind TPanedwindow <B1-Motion> {::messi_sash::Motion %W %x %y DRAG_MS}
bind TPanedwindow <ButtonRelease-1> {::messi_sash::Flush; ttk::panedwindow::Release %W %x %y}
"""


def throttle_drag(root: tk.Misc) -> None:
    """Drag splitters at most once per DRAG_MS. Tk's own drag re-lays every pane (the tree, the editor, the
    results grid) on each mouse move, which a fast mouse sends far more often than the screen can show: the
    panes then visibly lag and redraw. The last position is always applied, at the latest on release."""
    root.tk.eval(_DRAG_TCL.replace("DRAG_MS", str(DRAG_MS)))
