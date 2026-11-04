"""SQL login passwords: kept in memory for the session, optionally in Windows Credential Manager. Never on disk in clear."""
from __future__ import annotations

import threading
from typing import Callable

import platforms
from config import AppConfig, Environment

SERVICE = "MultiEnvSqlRunner"  # Credential Manager entry name

# ask_password(env) -> (password, remember) or None when the user cancels
AskPassword = Callable[[Environment], "tuple[str, bool] | None"]


class PasswordCancelled(Exception):
    """The user closed the password prompt."""


def default_backend():
    """The keyring module (Windows Credential Manager on Windows), or None when it is not installed."""
    try:
        import keyring

        return keyring
    except ImportError:
        return None


class CredentialStore:
    def __init__(self, backend=None):
        self._backend = backend
        self._session: dict[str, str] = {}
        self._lock = threading.Lock()

    @property
    def can_remember(self) -> bool:
        """False without keyring, or when keyring found no system store (common on Linux without a desktop)."""
        if self._backend is None:
            return False
        get_keyring = getattr(self._backend, "get_keyring", None)
        if get_keyring is None:
            return True
        try:
            from keyring.backends import fail

            return not isinstance(get_keyring(), fail.Keyring)
        except Exception:
            return False

    @staticmethod
    def key(env: Environment) -> str:
        if getattr(env, "engine", "mssql") == "postgresql":
            return f"postgresql|{env.server}:{env.port}|{env.user}"
        return f"{env.server}|{env.user}"

    def get(self, env: Environment) -> str | None:
        key = self.key(env)
        with self._lock:
            if key in self._session:
                return self._session[key]
        if self._backend is None:
            return None
        try:
            password = self._backend.get_password(SERVICE, key)
        except Exception:
            return None
        if password is not None:
            with self._lock:
                self._session[key] = password
        return password

    def put(self, env: Environment, password: str, remember: bool) -> None:
        key = self.key(env)
        with self._lock:
            self._session[key] = password
        if remember and self._backend is not None:
            try:
                self._backend.set_password(SERVICE, key, password)
            except Exception:
                pass  # still usable for this session

    def status(self, env: Environment) -> str:
        """"saved" (in Credential Manager), "session" (in memory until the app closes) or "none"."""
        key = self.key(env)
        if self._backend is not None:
            try:
                if self._backend.get_password(SERVICE, key) is not None:
                    return "saved"
            except Exception:
                pass  # treat a broken vault as empty
        with self._lock:
            return "session" if key in self._session else "none"

    def forget_saved(self, env: Environment) -> None:
        """Remove it from Credential Manager only; a password known for this session stays."""
        if self._backend is None:
            return
        try:
            self._backend.delete_password(SERVICE, self.key(env))
        except Exception:
            pass  # nothing stored, or the vault refused

    def forget(self, env: Environment) -> None:
        key = self.key(env)
        with self._lock:
            self._session.pop(key, None)
        if self._backend is not None:
            try:
                self._backend.delete_password(SERVICE, key)
            except Exception:
                pass  # nothing stored, or the vault refused: nothing more to do


WINDOWS_AUTH_OFF = (
    "Windows authentication is off on this system (windows_auth_outside_windows in config.json). "
    "Use a SQL login, or turn it on if Kerberos is set up."
)
KERBEROS_HINT = "Windows authentication outside Windows needs Kerberos: is this machine in the domain, and did you run kinit?"


def _windows_auth_connect(config: AppConfig, env: Environment, opener):
    """Windows auth: as always on Windows; elsewhere only when config.json allows it, with a Kerberos hint."""
    if not platforms.windows_auth_available(config):
        raise ConnectionError(WINDOWS_AUTH_OFF)
    if platforms.resolve() == platforms.WINDOWS:
        return opener(config, env, None)
    try:
        return opener(config, env, None)
    except Exception as exc:
        from sql_runner import error_text

        raise ConnectionError(f"{error_text(exc)} {KERBEROS_HINT}") from exc


def make_connect(
    config: AppConfig,
    env: Environment,
    store: CredentialStore,
    ask_password: AskPassword,
    opener=None,
) -> Callable[[], object]:
    """The connect() for one attempt on one environment. A rejected login forgets the password."""
    from engines import get_engine, open_connection

    opener = opener or open_connection
    engine = get_engine(getattr(env, "engine", "mssql"))
    needs_password = getattr(env, "engine", "mssql") == "postgresql" or env.auth == "sql"

    def connect():
        if not needs_password:
            return _windows_auth_connect(config, env, opener)
        password = store.get(env)
        if password is None:
            answer = ask_password(env)
            if answer is None:
                raise PasswordCancelled(f"Password entry for {env.user} on {env.server} was cancelled")
            password, remember = answer
            store.put(env, password, remember)
        try:
            return opener(config, env, password)
        except Exception as exc:
            if engine.is_login_failure(exc):
                store.forget(env)
            raise

    return connect
