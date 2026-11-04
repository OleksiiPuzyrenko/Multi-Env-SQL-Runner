"""Runs one script, or a package of scripts, on several environments in order, asking what to do on failure."""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

from config import Environment
from sql_runner import (
    CANCELLED,
    FAILED,
    NOT_RUN,
    OK,
    SKIPPED,
    CancelToken,
    run_environment,
)

RETRY = "retry"
SKIP = "skip"  # Script mode: skip and continue; Multi-script mode: skip the rest of this environment
SKIP_SCRIPT = "skip_script"  # Multi-script mode only
ABORT = "abort"

CHOICE_TEXT = {RETRY: "retry script", SKIP_SCRIPT: "skip script", SKIP: "skip environment", ABORT: "abort"}


@dataclass(frozen=True)
class EnvStartedEvent:
    env: str
    attempt: int


@dataclass(frozen=True)
class EnvFinishedEvent:
    env: str
    status: str
    duration_sec: float
    error: str | None


@dataclass(frozen=True)
class ScriptStartedEvent:
    env: str
    number: int
    total: int
    label: str
    attempt: int


@dataclass(frozen=True)
class ScriptFinishedEvent:
    env: str
    number: int
    status: str
    duration_sec: float
    error: str | None


@dataclass(frozen=True)
class DecisionEvent:
    text: str


@dataclass(frozen=True)
class RunFinishedEvent:
    statuses: dict[str, str]


class RunController:
    def __init__(
        self,
        targets: list[Environment],
        scripts,
        connect_for: Callable[[Environment], Callable[[], object]],
        sink: Callable[[object], None],
        ask_failure: Callable[[Environment, str, tuple | None], str],
        confirm_env: Callable[[Environment], bool],
        run_env=run_environment,
        clock=time.monotonic,
        engine=None,
    ):
        self.targets = targets
        self.scripts = list(scripts)
        self.connect_for = connect_for
        self.sink = sink
        self.ask_failure = ask_failure
        self.confirm_env = confirm_env
        self.run_env = run_env
        self.clock = clock
        self.engine = engine
        self.token = CancelToken()
        self._stopped = threading.Event()

    def stop(self) -> None:
        """Called from the UI thread: cancel the running query and run nothing more."""
        self._stopped.set()
        self.token.cancel()

    def run(self) -> dict[str, str]:
        statuses = {env.name: NOT_RUN for env in self.targets}
        try:
            for env in self.targets:
                if self._stopped.is_set():
                    break
                if env.confirm:
                    ok = self.confirm_env(env)
                    self.sink(DecisionEvent(f"{env.name}: confirm run -> {'Yes' if ok else 'No (abort)'}"))
                    if not ok or self._stopped.is_set():
                        break
                run_one = self._run_one if len(self.scripts) == 1 else self._run_package
                if not run_one(env, statuses):
                    break
        finally:
            if self._stopped.is_set():
                self.sink(DecisionEvent("Stop pressed"))
            self.sink(RunFinishedEvent(dict(statuses)))
        return statuses

    def _execute(self, env: Environment, script):
        return self.run_env(
            env.name, script.batches, self.connect_for(env), self.sink, self.token,
            engine=self.engine, mode=script.mode,
        )

    def _run_one(self, env: Environment, statuses: dict[str, str]) -> bool:
        """Script mode: one script, with retries. Returns False when the whole run must end."""
        script = self.scripts[0]
        attempt = 0
        while True:
            attempt += 1
            self.sink(EnvStartedEvent(env.name, attempt))
            started = self.clock()
            result = self._execute(env, script)
            duration = self.clock() - started
            statuses[env.name] = result.status
            self.sink(EnvFinishedEvent(env.name, result.status, duration, result.error))
            if result.status == CANCELLED:
                return False
            if result.status != FAILED:
                return True
            if self._stopped.is_set():
                return False
            choice = self.ask_failure(env, result.error or "", None)
            self.sink(DecisionEvent(f"{env.name}: {choice}"))
            if choice == RETRY:
                continue
            if choice == SKIP:
                statuses[env.name] = SKIPPED
                self.sink(EnvFinishedEvent(env.name, SKIPPED, duration, result.error))
                return True
            return False

    def _run_package(self, env: Environment, statuses: dict[str, str]) -> bool:
        """Multi-script mode: every script on this environment in order. Returns False when the run must end."""
        total = len(self.scripts)
        self.sink(EnvStartedEvent(env.name, 1))
        started = self.clock()
        overall = OK
        error: str | None = None

        def finish(status: str) -> None:
            statuses[env.name] = status
            self.sink(EnvFinishedEvent(env.name, status, self.clock() - started, error))

        for script in self.scripts:
            if self._stopped.is_set():
                finish(CANCELLED)
                return False
            attempt = 0
            while True:
                attempt += 1
                self.sink(ScriptStartedEvent(env.name, script.number, total, script.label, attempt))
                began = self.clock()
                result = self._execute(env, script)
                duration = self.clock() - began
                self.sink(ScriptFinishedEvent(env.name, script.number, result.status, duration, result.error))
                if result.status == CANCELLED:
                    finish(CANCELLED)
                    return False
                if result.status != FAILED:
                    break
                error = result.error
                if self._stopped.is_set():
                    finish(FAILED)
                    return False
                choice = self.ask_failure(env, result.error or "", (script.number, total, script.label))
                self.sink(DecisionEvent(
                    f"{env.name}: script {script.number}/{total} {script.label}: {CHOICE_TEXT.get(choice, choice)}"
                ))
                if choice == RETRY:
                    continue
                if choice in (SKIP_SCRIPT, SKIP):
                    self.sink(ScriptFinishedEvent(env.name, script.number, SKIPPED, duration, result.error))
                    overall = SKIPPED
                    if choice == SKIP:
                        finish(SKIPPED)
                        return True
                    break
                finish(FAILED)
                return False
        finish(overall)
        return True


@dataclass
class PromptRequest:
    kind: str  # "failure" | "confirm_env" | "password"
    env: Environment
    error: str | None
    reply: queue.Queue
    script: tuple | None = None  # (number, total, label) for a failure in Multi-script mode


class PromptBridge:
    """Lets the worker thread ask the UI thread a question and wait for the answer."""

    def __init__(self, ui_queue: queue.Queue):
        self.ui_queue = ui_queue

    def _ask(self, kind: str, env: Environment, error: str | None, script: tuple | None = None):
        request = PromptRequest(kind, env, error, queue.Queue(maxsize=1), script)
        self.ui_queue.put(request)
        return request.reply.get()

    def ask_failure(self, env: Environment, error: str, script: tuple | None = None) -> str:
        return self._ask("failure", env, error, script)

    def confirm_env(self, env: Environment) -> bool:
        return bool(self._ask("confirm_env", env, None))

    def ask_password(self, env: Environment):
        """(password, remember) or None when the user cancels."""
        return self._ask("password", env, None)
