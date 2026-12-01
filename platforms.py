"""What differs between Windows, macOS and Linux. Each function takes the system as an optional argument,
so tests on one system also check the others. Nothing else in the app looks at sys.platform."""
from __future__ import annotations

import contextlib
import os
import subprocess
import sys

WINDOWS, MAC, LINUX = "windows", "mac", "linux"

_FONTS = {WINDOWS: "Consolas", MAC: "Menlo", LINUX: "DejaVu Sans Mono"}
_FONT_SIZE = 10
_FALLBACK_FONT = "TkFixedFont"

# The shortcut keys by physical position, for layouts whose letters are not Latin (Cyrillic, Hebrew, Greek, ...).
_KEYCODES = {
    WINDOWS: {65: "a", 67: "c", 83: "s", 88: "x", 86: "v", 70: "f", 72: "h"},  # virtual-key codes
    LINUX: {38: "a", 54: "c", 39: "s", 53: "x", 55: "v", 41: "f", 43: "h"},  # X11 / evdev codes, PC keyboard
    MAC: {0: "a", 8: "c", 1: "s", 7: "x", 9: "v", 3: "f", 4: "h"},  # kVK_ANSI_* codes; not checked on a real Mac
}
_SHORTCUT_LETTERS = {"a", "c", "s", "x", "v", "f", "h"}
_SHIFT = 0x1
_ALT = {WINDOWS: 0x20000, LINUX: 0x8, MAC: 0x10}  # the Alt / Option bit of a Tk event's state

_KEY_STORES = {
    WINDOWS: ("Windows Credential Manager", "Credential Manager"),
    MAC: ("Keychain", "Keychain"),
    LINUX: ("the system keyring", "the system keyring"),
}


def system(platform: str | None = None) -> str:
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        return WINDOWS
    if platform == "darwin":
        return MAC
    return LINUX


def resolve(system_name: str | None = None) -> str:
    """A system name ("windows", "mac", "linux") as given, or the running system's when None."""
    return system_name or system()


def is_wsl(environ=None, kernel_release: str | None = None) -> bool:
    """Linux under Windows (WSL), where Windows programs can open our files."""
    environ = os.environ if environ is None else environ
    if kernel_release is None:
        kernel_release = os.uname().release if hasattr(os, "uname") else ""
    return "WSL_DISTRO_NAME" in environ or "microsoft" in kernel_release.lower()


def _windows_path(path) -> str:
    """\\\\wsl.localhost\\... for a Linux path, so a Windows program can open it."""
    return subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()


def open_path(path, system_name: str | None = None, run=subprocess.Popen, startfile=None,
              wsl: bool | None = None, to_windows_path=_windows_path) -> None:
    """Open a file or folder with the system's default program.

    Linux needs xdg-open (package xdg-utils). Without it, WSL opens the file with Windows' own program."""
    name = resolve(system_name)
    if name == WINDOWS:
        (startfile or os.startfile)(path)
        return
    if name == MAC:
        run(["open", str(path)])
        return
    try:
        run(["xdg-open", str(path)])
    except FileNotFoundError:
        if is_wsl() if wsl is None else wsl:
            run(["explorer.exe", to_windows_path(path)])
            return
        raise FileNotFoundError(2, "xdg-open is not installed: install the xdg-utils package to open files", "xdg-open")


def mono_font(system_name: str | None = None, families=None, fallback: str = _FALLBACK_FONT) -> tuple[str, int]:
    """The monospace font; `fallback` (the family behind Tk's TkFixedFont) when the usual one is not installed."""
    family = _FONTS[resolve(system_name)]
    if families is not None and family not in families:
        family = fallback
    return family, _FONT_SIZE


def modifier_binding(system_name: str | None = None) -> str:
    """The event pattern for shortcuts: Cmd on macOS, Ctrl elsewhere."""
    return "<Command-Key>" if resolve(system_name) == MAC else "<Control-Key>"


def shortcut_label(keys: str, system_name: str | None = None) -> str:
    return keys.replace("Ctrl", "Cmd") if resolve(system_name) == MAC else keys


def _new_mac_packing(patchlevel: str) -> bool:
    """Tk 8.6.11+ on macOS puts the virtual key in the top 8 bits; earlier versions put it at bit 16."""
    try:
        parts = tuple(int(x) for x in patchlevel.split(".")[:3])
    except ValueError:
        return True
    return parts >= (8, 6, 11)


def _mac_virtual_key(keycode: int, patchlevel: str | None) -> int:
    # Not checked on a real Mac: taken from Tk's sources (tkMacOSXPrivate.h). The right-click menu always works.
    if patchlevel is None or _new_mac_packing(patchlevel):
        return (keycode >> 24) & 0xFF
    return (keycode >> 16) & 0xFF


def _tk_patchlevel(event) -> str | None:
    try:
        return str(event.widget.tk.call("info", "patchlevel"))
    except Exception:
        return None


def key_letter(event, system_name: str | None = None, tk_patchlevel: str | None = None) -> str | None:
    """"a", "c", "s", "x", "v", "f" or "h" for a shortcut key in any keyboard layout, else None.

    A Latin layout counts the letter itself (on AZERTY the key labelled A is A); a non-Latin one counts the
    physical key, since its letters are not a, c or s."""
    name = resolve(system_name)
    if getattr(event, "state", 0) & _ALT[name]:
        return None  # AltGr (Ctrl+Alt on Windows) types a letter: Polish a-ogonek, Hungarian @ on AltGr+V
    keysym = getattr(event, "keysym", "") or ""
    if len(keysym) == 1 and keysym.isascii() and keysym.isalpha():
        letter = keysym.lower()
        return letter if letter in _SHORTCUT_LETTERS else None
    keycode = getattr(event, "keycode", None)
    if not isinstance(keycode, int):
        return None
    if name == MAC:
        keycode = _mac_virtual_key(keycode, tk_patchlevel or _tk_patchlevel(event))
    return _KEYCODES[name].get(keycode)


def shift_held(event) -> bool:
    return bool(getattr(event, "state", 0) & _SHIFT)


def right_buttons(system_name: str | None = None) -> tuple[str, ...]:
    """The events of the right mouse button. Tk on macOS calls it Button-2 up to 8.6 and Button-3 from 9.0,
    so menus listen to both there."""
    return ("<Button-2>", "<Button-3>") if resolve(system_name) == MAC else ("<Button-3>",)


def middle_button(system_name: str | None = None) -> str | None:
    """The middle button, which closes a tab; None on macOS, where its number clashes with the right button's."""
    return None if resolve(system_name) == MAC else "<Button-2>"


def key_store_names(system_name: str | None = None) -> tuple[str, str]:
    """(long, short) name of where passwords are remembered."""
    return _KEY_STORES[resolve(system_name)]


def ssms_import_available(system_name: str | None = None) -> bool:
    return resolve(system_name) == WINDOWS


def windows_auth_available(config, system_name: str | None = None) -> bool:
    """Always on Windows; elsewhere only when config.json allows it (it needs Kerberos)."""
    return resolve(system_name) == WINDOWS or bool(getattr(config, "windows_auth_outside_windows", False))


def set_maximized(root, system_name: str | None = None) -> None:
    import tkinter as tk

    try:
        if resolve(system_name) == LINUX:
            root.attributes("-zoomed", True)
        else:
            root.state("zoomed")
    except tk.TclError:
        pass


def is_maximized(root, system_name: str | None = None) -> bool:
    import tkinter as tk

    try:
        if resolve(system_name) == LINUX:
            return bool(int(root.attributes("-zoomed")))
        return root.state() == "zoomed"
    except (tk.TclError, ValueError):
        return False


def lock_symbol(system_name: str | None = None) -> str:
    """The mark of an environment with a confirmation. Linux often has no emoji font, so plain text there."""
    return "🔒" if resolve(system_name) == WINDOWS else "*"


def about_label(system_name: str | None = None) -> str:
    return "ⓘ About" if resolve(system_name) == WINDOWS else "About"


_PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def _read_apps_use_light_theme() -> int:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE_KEY) as key:
        return int(winreg.QueryValueEx(key, "AppsUseLightTheme")[0])


def windows_dark_mode(system_name: str | None = None, read=None) -> bool | None:
    """True when Windows apps use the dark mode, False for light; None outside Windows or when it cannot be read."""
    if resolve(system_name) != WINDOWS:
        return None
    try:
        return (read or _read_apps_use_light_theme)() == 0
    except (OSError, ImportError, ValueError):
        return None


_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19  # Windows 10 before 20H1


def _dwm_set(hwnd: int, attribute: int, value: int) -> int:
    import ctypes

    flag = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(flag), ctypes.sizeof(flag))


def _parent_hwnd(hwnd: int) -> int:
    import ctypes

    return ctypes.windll.user32.GetParent(hwnd) or hwnd


def set_dark_title_bar(window, dark: bool, system_name: str | None = None, dwm=None, parent=None) -> bool:
    """Make a window's title bar dark (or light again) on Windows 10 / 11. False elsewhere or when refused."""
    if resolve(system_name) != WINDOWS:
        return False
    dwm, parent = dwm or _dwm_set, parent or _parent_hwnd
    try:
        hwnd = parent(window.winfo_id())  # Tk's frame window: the title bar belongs to its parent
        for attribute in (_DWMWA_USE_IMMERSIVE_DARK_MODE, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD):
            if dwm(hwnd, attribute, int(dark)) == 0:
                return True
    except (OSError, AttributeError):
        pass
    return False


_WM_SETREDRAW = 0x000B
_RDW_REPAINT = 0x0001 | 0x0004 | 0x0080 | 0x0100  # invalidate, erase, all children, now


def _send_redraw(hwnd: int, on: bool) -> None:
    import ctypes

    ctypes.windll.user32.SendMessageW(hwnd, _WM_SETREDRAW, int(on), 0)


def _repaint(hwnd: int) -> None:
    import ctypes

    ctypes.windll.user32.RedrawWindow(hwnd, None, None, _RDW_REPAINT)


@contextlib.contextmanager
def redraw_held(widget, system_name: str | None = None, send=None, repaint=None):
    """Windows: keep `widget`'s area as it is on screen while its content is changed and laid out, then show
    the result in one go. Tk draws every widget as a window of its own, so a view rebuilt in sight is seen
    emptying and then filling in piece by piece. Elsewhere: no change."""
    if resolve(system_name) != WINDOWS:
        yield
        return
    send, repaint = send or _send_redraw, repaint or _repaint
    try:
        hwnd = widget.winfo_id()
        send(hwnd, False)
    except (OSError, AttributeError):
        yield
        return
    try:
        yield
        widget.update_idletasks()
    finally:
        try:
            send(hwnd, True)
            repaint(hwnd)
        except (OSError, AttributeError):
            pass
