"""Messi (Multi-Env SQL Runner): run SQL scripts on several SQL Server and PostgreSQL environments."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from ui import messages as messagebox  # themed, same API

from config import ConfigStore
import engines
import platforms
from engines.postgresql import available as postgres_available
from sql_runner import startup_problems
from ui import theme
from ui.main_window import MainWindow, log_folder_of
from version import APP_VERSION

APP_DIR = Path(__file__).resolve().parent
APP_TITLE = f"Messi {APP_VERSION} — Multi-Env SQL Runner"
ICON_FILE = "multi_env_sql_runner.ico"  # Windows
PNG_ICON_FILE = "multi_env_sql_runner.png"  # macOS and Linux
APP_USER_MODEL_ID = "Messi.MultiEnvSqlRunner"


def set_app_icon(root: tk.Tk, app_dir: Path, system_name: str | None = None) -> bool:
    """Use the icon for the main window and every dialog. A missing or unloadable file keeps the Tk icon."""
    try:
        if platforms.resolve(system_name) == platforms.WINDOWS:
            root.iconbitmap(default=str(Path(app_dir) / ICON_FILE))
        else:
            image = tk.PhotoImage(master=root, file=str(Path(app_dir) / PNG_ICON_FILE))
            root.iconphoto(True, image)
            root._messi_icon = image  # Tk drops an image nobody references
    except tk.TclError:
        return False
    return True


def set_taskbar_identity() -> None:
    """Give the app its own taskbar button, so Windows shows our icon instead of python.exe's."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def first_start_message(config, log_folder: Path, system_name: str | None = None) -> str:
    """What the app set up on its own when config.json did not exist yet."""
    names = ", ".join(env.name for env in config.environments) or "none"
    text = (
        "config.json was created from config_example.json, with sample settings:\n\n"
        f"• Environments: {names}\n"
        f"• Run logs: {log_folder}\n\n"
        "Change them in the environment editor (+ ✎ −) or with ⚙ Edit config (bottom right)."
    )
    if not platforms.windows_auth_available(config, system_name):
        text += ("\n\nWindows authentication is off on this system: "
                 "switch the sample environments to SQL login in the environment editor.")
    return text


def main() -> None:
    set_taskbar_identity()
    root = tk.Tk()
    theme.load_themes(root)  # before any window is built
    root.title(APP_TITLE)
    set_app_icon(root, APP_DIR)
    root.geometry("1280x860")
    store = ConfigStore(APP_DIR / "config.json", APP_DIR / "config_example.json")
    MainWindow(root, store, APP_DIR)
    if store.created_from_example and not store.error:
        messagebox.showinfo("First start", first_start_message(store.config, log_folder_of(store.config, APP_DIR)),
                            parent=root)
    if store.error:
        messagebox.showerror(
            "config.json",
            f"{store.error}\n\nThe app opens with an empty configuration. "
            "config.json will not be changed until you fix it and restart.",
            parent=root,
        )
    problems = startup_problems(store.config.odbc_driver)
    if (engines.POSTGRES_ENABLED and any(e.engine == "postgresql" for e in store.config.environments)
            and not postgres_available()):
        problems.append("psycopg is not installed, so PostgreSQL environments cannot connect. "
                        "Run: pip install -r requirements.txt")
    if problems:
        messagebox.showwarning("Setup", "\n\n".join(problems) + "\n\nRuns will fail until this is fixed.", parent=root)
    root.mainloop()


if __name__ == "__main__":
    main()
