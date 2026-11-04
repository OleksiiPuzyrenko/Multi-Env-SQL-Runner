"""Test connection from the environment editor: password on the UI thread, connect on a worker thread."""
from __future__ import annotations

from config import ConfigStore, Environment
from credentials import CredentialStore, make_connect
import engines
from engines import get_engine, open_connection
from sql_runner import CheckResult, check_connection
from ui.dialogs import ask_password

LOGIN_TIMEOUT_SEC = 10


class ConnectionTester:
    def __init__(self, store: ConfigStore, credentials: CredentialStore, opener=open_connection):
        self.store = store
        self.credentials = credentials
        self._opener = opener

    def ensure_password(self, parent, env: Environment) -> bool:
        """Ask for a SQL login / PostgreSQL password up front (UI thread). False when the user cancels."""
        needs_password = getattr(env, "engine", "mssql") == "postgresql" or env.auth == "sql"
        if not needs_password or self.credentials.get(env) is not None:
            return True
        answer = ask_password(parent, env, self.credentials.can_remember)
        if answer is None:
            return False
        self.credentials.put(env, *answer)
        return True

    def run(self, env: Environment) -> CheckResult:
        """Worker thread: one connection attempt with a short login timeout."""
        if getattr(env, "engine", "mssql") == "postgresql" and not engines.POSTGRES_ENABLED:
            return CheckResult(False, engines.POSTGRES_DISABLED_MESSAGE)
        connect = make_connect(
            self.store.config, env, self.credentials, lambda e: None,
            opener=lambda config, e, password: self._opener(config, e, password, login_timeout=LOGIN_TIMEOUT_SEC),
        )
        return check_connection(connect, engine=get_engine(getattr(env, "engine", "mssql")))
