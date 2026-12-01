"""Where a dialog window opens: centred over the part of the app it is about, and fully on the screen."""
from __future__ import annotations

import tkinter as tk


def desktop_bounds(root) -> tuple[int, int, int, int]:
    """(x, y, width, height) of all monitors on Windows (the virtual screen); the primary screen elsewhere."""
    try:
        import ctypes

        metrics = ctypes.windll.user32.GetSystemMetrics
        bounds = (metrics(76), metrics(77), metrics(78), metrics(79))
        if bounds[2] > 0 and bounds[3] > 0:
            return bounds
    except (AttributeError, OSError):
        pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def dialog_position(size: tuple[int, int], anchor: tuple[int, int, int, int],
                    screen: tuple[int, int, int, int]) -> tuple[int, int]:
    """The top-left corner for a window of `size` centred over `anchor` (x, y, width, height), kept on `screen`."""
    width, height = size
    ax, ay, aw, ah = anchor
    sx, sy, sw, sh = screen
    x = ax + (aw - width) // 2
    y = ay + (ah - height) // 2
    x = max(sx, min(x, sx + sw - width))
    y = max(sy, min(y, sy + sh - height))
    return x, y


def place_over(win: tk.Toplevel, anchor: tk.Misc, size: tuple[int, int] | None = None) -> None:
    """Open `win` centred over `anchor` (the widget the question is about), not in the corner of the screen.
    `size`: the window's size when it was set with geometry() rather than taken from its content."""
    win.withdraw()
    win.update_idletasks()
    box = (anchor.winfo_rootx(), anchor.winfo_rooty(), anchor.winfo_width(), anchor.winfo_height())
    if not anchor.winfo_viewable() or box[2] <= 1:
        top = anchor.winfo_toplevel()  # the anchor is hidden or not laid out yet: centre over its window
        box = (top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height())
    size = size or (win.winfo_reqwidth(), win.winfo_reqheight())
    x, y = dialog_position(size, box, desktop_bounds(anchor))
    win.geometry(f"+{x}+{y}")
    _show_drawn(win)


def _show_drawn(win: tk.Toplevel) -> None:
    """Show a window only once Tk has drawn it: shown unpainted, it flashes white for a frame (seen in the dark
    themes). It is mapped fully transparent, drawn, then made opaque."""
    try:
        win.attributes("-alpha", 0.0)
    except tk.TclError:  # no transparency on this system: show it as before
        win.deiconify()
        return
    win.deiconify()
    win.update()  # Windows paints on WM_PAINT, which only the full event loop handles
    if win.winfo_exists():  # the event loop may have closed it meanwhile (a timer, a finished run)
        win.attributes("-alpha", 1.0)
