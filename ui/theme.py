"""Light and dark themes: the Sun Valley ttk theme plus our palette for everything ttk does not reach (tk.Text,
tksheet, highlights, menus, notes, the title bar). Parts register a recolour callback; a switch calls them all."""
from __future__ import annotations

import re
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable

import platforms
from config import THEME_CHOICES  # noqa: F401  (one list for the config and the UI)

try:
    import sv_ttk
    SV_TTK_AVAILABLE = True
except ImportError:  # a copy updated by file copy without `pip install sv-ttk`: today's look
    sv_ttk = None
    SV_TTK_AVAILABLE = False

LIGHT: dict[str, str] = {
    "text_bg": "#ffffff", "text_fg": "#000000", "insert": "#000000",
    "select_bg": "#cce0fa", "select_fg": "#000000",
    "gutter_bg": "#f0f0f0", "gutter_fg": "#808080",
    "note_fg": "#555555", "faint_fg": "#808080",
    "error_fg": "#c00000", "ok_fg": "#107c10",
    "protected_fg": "#B3261E",
    "match_bg": "#fff59d", "current_bg": "#ffb74d", "found_bg": "#fff9c4",
    "cell_selected_bg": "#CCE0FA",
    "list_selected_bg": "#cce0fa", "list_selected_fg": "#000000",  # a selected row in a list
    "menu_bg": "#ffffff", "menu_fg": "#000000", "menu_active_bg": "#cce0fa", "menu_active_fg": "#000000",
    "menu_disabled_fg": "#808080",
    "cross_idle": "#909090", "cross_hover": "#303030", "cross_pressed": "#c42b1c",
    "sql_keyword": "#0000FF", "sql_comment": "#008000", "sql_string": "#FF0000", "sql_sysvar": "#FF00FF",
    "frame_bg": "#fafafa", "content_bg": "#fafafa",  # sv-ttk light's own: Light looks as it did
    # outlined buttons and fields, clearly selected tabs (ui/outlines.py)
    "button_bg": "#fbfbfb", "button_hover_bg": "#f0f0f0", "button_pressed_bg": "#e5e5e5", "button_border": "#8a8a8a",
    "accent": "#005fb8", "field_bg": "#ffffff", "field_border": "#8a8a8a",
    "tab_bg": "#f3f3f3", "tab_hover_bg": "#e8e8e8", "tab_selected_bg": "#ffffff",
}
DARK: dict[str, str] = {
    "text_bg": "#1e1e1e", "text_fg": "#d4d4d4", "insert": "#d4d4d4",
    "select_bg": "#264f78", "select_fg": "#ffffff",
    "gutter_bg": "#252526", "gutter_fg": "#858585",
    "note_fg": "#a0a0a0", "faint_fg": "#8a8a8a",
    "error_fg": "#f48771", "ok_fg": "#89d185",
    "protected_fg": "#f1707a",
    "match_bg": "#623315", "current_bg": "#9e6a03", "found_bg": "#4b4423",
    "cell_selected_bg": "#264f78",
    "list_selected_bg": "#264f78", "list_selected_fg": "#ffffff",
    "menu_bg": "#2b2b2b", "menu_fg": "#e6e6e6", "menu_active_bg": "#3d6fb5", "menu_active_fg": "#ffffff",
    "menu_disabled_fg": "#777777",
    "cross_idle": "#8a8a8a", "cross_hover": "#d0d0d0", "cross_pressed": "#f1707a",
    "sql_keyword": "#569CD6", "sql_comment": "#6A9955", "sql_string": "#CE9178", "sql_sysvar": "#C586C0",
    "frame_bg": "#1c1c1c", "content_bg": "#1c1c1c",  # sv-ttk dark's own: Dark looks as it did
    "button_bg": "#2d2d2d", "button_hover_bg": "#353535", "button_pressed_bg": "#262626", "button_border": "#707070",
    "accent": "#4cc2ff", "field_bg": "#1f1f1f", "field_border": "#707070",
    "tab_bg": "#202020", "tab_hover_bg": "#2d2d2d", "tab_selected_bg": "#2b2b2b",
}
# Slate: SSMS-like — a blue-grey frame around near-black windows with content.
SLATE: dict[str, str] = {**DARK, "frame_bg": "#1b2a3a", "content_bg": "#1e1e1e", "text_bg": "#1e1e1e",
                         "gutter_bg": "#1e1e1e",
                         "button_bg": "#24364b", "button_hover_bg": "#2c4058", "button_pressed_bg": "#1d2c3d",
                         "button_border": "#5f7894", "accent": "#4cc2ff", "field_bg": "#1e1e1e",
                         "field_border": "#5f7894", "tab_bg": "#1b2a3a", "tab_hover_bg": "#24364b",
                         "tab_selected_bg": "#1e1e1e"}
ROLES = tuple(LIGHT)
THEMES = ("light", "dark", "slate", "custom")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
# The ttk styles whose background is the frame colour (containers, captions and the tab strips).
FRAME_STYLES = ("TFrame", "TLabel", "TRadiobutton", "TCheckbutton", "TNotebook", "TPanedwindow")

Colours = dict[str, str]


def resolve_theme(choice: str, system_dark: bool | None) -> str:
    """The theme for a saved choice; System follows Windows (Dark or Light), and is Light where that is unknown."""
    if choice == "system":
        return "dark" if system_dark else "light"
    return choice if choice in THEMES else "light"


def base_mode(theme: str) -> str:
    """sv-ttk's mode under a theme: Slate and Custom are built on its dark theme."""
    return "light" if theme == "light" else "dark"


def custom_palette(overrides) -> Colours:
    """Slate's colours with the valid entries of config.json's custom_theme (#rrggbb, known roles)."""
    colours = dict(SLATE)
    if isinstance(overrides, dict):
        colours.update({k: v for k, v in overrides.items()
                        if k in SLATE and isinstance(v, str) and _HEX.match(v)})
    return colours


def palette(theme: str, custom=None) -> Colours:
    if theme == "custom":
        return custom_palette(custom)
    return {"dark": DARK, "slate": SLATE}.get(theme, LIGHT)


class _State:
    """Per Tk application: the mode and the parts to recolour."""

    def __init__(self) -> None:
        self.theme = "light"
        self.colours: Colours = LIGHT
        self.load_failed = False  # sv-ttk is installed but its theme files could not be loaded
        self.callbacks: dict[str, list[tuple[tk.Misc, Callable[[Colours], None]]]] = {}


def _state(widget: tk.Misc) -> _State:
    root = widget._root()
    state = getattr(root, "_messi_theme", None)
    if state is None:
        state = root._messi_theme = _State()
    return state


def current_theme(widget: tk.Misc) -> str:
    return _state(widget).theme


def current_mode(widget: tk.Misc) -> str:
    """"light" or "dark": sv-ttk's mode under the current theme."""
    return base_mode(current_theme(widget))


def current_palette(widget: tk.Misc) -> Colours:
    return _state(widget).colours


def on_theme_change(widget: tk.Misc, callback: Callable[[Colours], None]) -> None:
    """Call `callback(colours)` now and after every switch, until `widget` is destroyed."""
    state = _state(widget)
    key = str(widget)
    first = key not in state.callbacks
    state.callbacks.setdefault(key, []).append((widget, callback))
    if first:
        def forget(event, key=key, widget=widget):
            if event.widget is widget:  # <Destroy> also reaches a widget for each of its children
                state.callbacks.pop(key, None)
        widget.bind("<Destroy>", forget, add="+")
    callback(state.colours)


def apply_theme(widget: tk.Misc, theme: str, custom=None) -> str:
    """Switch the whole application to `theme` (custom: config.json's colours); returns the theme applied
    (light without a usable sv-ttk)."""
    state = _state(widget)
    if theme not in THEMES or not themes_usable(widget):
        theme = "light"
    elif not _set_sv_theme(widget, base_mode(theme)):
        state.load_failed = True
        theme = "light"
    colours = palette(theme, custom)
    state.theme, state.colours = theme, colours
    if themes_usable(widget):
        _style_frame_and_content(widget, colours)
    for key, entries in list(state.callbacks.items()):
        alive = [(w, cb) for w, cb in entries if w.winfo_exists()]
        if not alive:
            state.callbacks.pop(key, None)
            continue
        for _, callback in alive:
            try:
                callback(colours)
            except tk.TclError:  # one broken part must not leave the rest in the old colours
                pass
    return theme


FLAT_FIELD = "Messi.Treeview.field"  # clam's list field: it is filled with fieldbackground


def _style_frame_and_content(widget: tk.Misc, colours: Colours) -> None:
    """Written on every switch, so a theme never keeps the previous one's frame or content colour."""
    root = widget._root()
    style = ttk.Style(root)
    for name in FRAME_STYLES:
        style.configure(name, background=colours["frame_bg"])
    style.configure("Treeview", background=colours["content_bg"], fieldbackground=colours["content_bg"])
    # sv-ttk's selected row is a grey close to the list's own background: hard to see, so the palette sets it
    style.map("Treeview", background=[("selected", colours["list_selected_bg"])],
              foreground=[("selected", colours["list_selected_fg"])])
    flat = current_theme(widget) in ("slate", "custom")
    _flat_lists_and_tab_strips(style, root, flat)
    # clam's flat elements draw light edges: blend them into the frame (the tab strip is flat in every theme)
    for name in ("Treeview", "TNotebook") if flat else ("TNotebook",):
        style.configure(name, bordercolor=colours["frame_bg"], lightcolor=colours["frame_bg"],
                        darkcolor=colours["frame_bg"])
    _colour_labels(root, colours["frame_bg"])
    from ui.outlines import style_outlines  # here: ui.outlines needs nothing from this module at import
    from ui.sashes import style_sashes

    style_outlines(root, colours)
    style_sashes(root, colours)


def _flat_lists_and_tab_strips(style: ttk.Style, root: tk.Misc, flat: bool) -> None:
    """sv-ttk draws a list's field and the strip behind notebook tabs with images (fixed greys). The tab strip is
    clam's flat client in every theme (the tabs are ours, ui/outlines.py); lists are flat in Slate and Custom only,
    so the content colour shows; Light and Dark get sv-ttk's list field back."""
    originals = getattr(root, "_messi_layouts", None)
    if originals is None:
        originals = root._messi_layouts = {}
    saved = originals.setdefault(style.theme_use(), {name: style.layout(name) for name in ("Treeview", "TNotebook")})
    style.layout("TNotebook", [("Notebook.client", {"sticky": "nswe"})])  # every theme: no grey band behind tabs
    if not flat:
        style.layout("Treeview", saved["Treeview"])
        return
    try:
        style.element_create(FLAT_FIELD, "from", "clam", "Treeview.field")
    except tk.TclError:
        pass  # made already in this ttk theme
    style.layout("Treeview", [(FLAT_FIELD, saved["Treeview"][0][1])])


def _colour_labels(root: tk.Misc, background: str) -> None:
    """A ttk label's own -background comes from the option database (sv-ttk's tk_setPalette) and wins over its
    style: set it on the labels there are and, through the option database, on the ones made later."""
    root.option_add("*TLabel.frameColor", background)  # the database name of a ttk label's -background
    pending = [root]
    while pending:
        widget = pending.pop()
        pending.extend(widget.winfo_children())
        if widget.winfo_class() == "TLabel":
            try:
                widget.configure(background=background)
            except tk.TclError:
                pass


def themes_usable(widget: tk.Misc) -> bool:
    """sv-ttk is installed and its theme loaded (the Theme drop-down is useful)."""
    return SV_TTK_AVAILABLE and not _state(widget).load_failed


def load_themes(root: tk.Tk) -> bool:
    """Load sv-ttk's theme files once, before any window is built (at start). A load in the middle of a busy
    session was seen to fail inside sv-ttk's own Tcl; at start it has not. False when they cannot be loaded."""
    if not SV_TTK_AVAILABLE:
        return False
    for attempt in range(2):
        try:
            sv_ttk.get_theme(root)  # sources the theme files without switching
            return True
        except tk.TclError:
            if attempt == 0:
                time.sleep(0.2)
    _state(root).load_failed = True
    return False


def _set_sv_theme(widget: tk.Misc, mode: str) -> bool:
    """Once more on failure: a theme file can be unreadable for a moment (a virus scan of newly installed files)."""
    for attempt in range(2):
        try:
            sv_ttk.set_theme(mode, root=widget._root())
            return True
        except tk.TclError:
            if attempt == 0:
                time.sleep(0.2)
    return False


def style_text(text: tk.Text, colours: Colours, gutter: bool = False) -> None:
    if gutter:
        text.configure(background=colours["gutter_bg"], foreground=colours["gutter_fg"])
        return
    text.configure(background=colours["text_bg"], foreground=colours["text_fg"],
                   insertbackground=colours["insert"], selectbackground=colours["select_bg"],
                   selectforeground=colours["select_fg"], inactiveselectbackground=colours["select_bg"])


def style_menu(menu: tk.Menu, colours: Colours) -> None:
    menu.configure(background=colours["menu_bg"], foreground=colours["menu_fg"],
                   activebackground=colours["menu_active_bg"], activeforeground=colours["menu_active_fg"],
                   disabledforeground=colours["menu_disabled_fg"])


def dress_window(win: tk.Misc) -> None:
    """A window of ours: the theme's background, and a dark title bar in the dark theme (Windows)."""
    def dress(colours: Colours) -> None:
        background = ttk.Style(win).lookup("TFrame", "background")
        if background:
            try:
                win.configure(background=background)
            except tk.TclError:
                pass
        win.update_idletasks()
        platforms.set_dark_title_bar(win, current_mode(win) == "dark")

    on_theme_change(win, dress)


def reset_for_tests(widget: tk.Misc, ttk_theme: str) -> None:
    """Back to light and the given ttk theme, so one test's switch does not leak into the next."""
    state = _state(widget)
    state.theme, state.colours, state.load_failed = "light", LIGHT, False
    widget._root().option_add("*TLabel.frameColor", "")  # labels made later take their style again
    style = ttk.Style(widget._root())
    if style.theme_use() != ttk_theme:
        style.theme_use(ttk_theme)
