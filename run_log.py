"""Per-run log folder: summary, executed script, messages and result CSVs."""
from __future__ import annotations

import csv
import getpass
import hashlib
import re
import socket
from datetime import datetime
from pathlib import Path

from run_controller import (
    DecisionEvent,
    EnvFinishedEvent,
    EnvStartedEvent,
    RunFinishedEvent,
    ScriptFinishedEvent,
    ScriptStartedEvent,
)
from script_doc import write_script
from sql_runner import (
    NOT_RUN,
    RUNNING,
    BatchErrorEvent,
    MessageEvent,
    QuietBatchEvent,
    ResultSetEvent,
    column_labels,
    format_cell,
)

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def safe_name(text: str) -> str:
    cleaned = _UNSAFE.sub("_", text).strip(" .")
    return cleaned or "_"


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


class RunLog:
    def __init__(
        self,
        log_folder,
        script_text: str,
        script_label: str,
        script_stem: str,
        targets: list[str],
        started: datetime,
        user: str | None = None,
        machine: str | None = None,
        now=datetime.now,
        engine_label: str | None = None,
        mode_label: str | None = None,
        scripts=None,
        show_modes: bool = False,
    ):
        base = Path(log_folder) / f"{started:%Y-%m-%d_%H%M%S}_{safe_name(script_stem)}"
        folder = base
        n = 2
        while folder.exists():
            folder = base.with_name(f"{base.name}_{n}")
            n += 1
        folder.mkdir(parents=True)
        self.folder = folder
        self._now = now
        self._script_label = script_label
        self._sha256 = hashlib.sha256(script_text.encode("utf-8")).hexdigest()
        self._user = user or getpass.getuser()
        self._machine = machine or socket.gethostname()
        self._started = started
        self._engine_label = engine_label
        self._mode_label = mode_label
        self._ended: datetime | None = None
        self._envs: dict[str, list] = {name: [NOT_RUN, None] for name in targets}
        self._decisions: list[str] = []
        self._scripts = list(scripts) if scripts and len(scripts) > 1 else []
        self._show_modes = show_modes
        self._current: dict[str, int] = {}  # env -> number of the script now running
        self._script_status: dict[str, dict[int, str]] = {
            name: {s.number: NOT_RUN for s in self._scripts} for name in targets
        }
        if self._scripts:
            (folder / "scripts").mkdir()
            for s in self._scripts:
                write_script(folder / "scripts" / f"{s.number:02d}_{safe_name(s.label)}", s.text)
        else:
            write_script(folder / "script.sql", script_text)
        self._write_summary()

    def handle(self, event) -> Path | None:
        """Log the event. Returns the CSV file written for a result set, else None."""
        if isinstance(event, MessageEvent):
            label = "[connect]" if event.batch == 0 else f"[batch {event.batch}]"
            self._append(event.env, f"{label} {event.text}")
        elif isinstance(event, BatchErrorEvent):
            label = "[connect]" if event.batch == 0 else f"[batch {event.batch}, line {event.start_line}]"
            self._append(event.env, f"{label} ERROR: {event.text}")
        elif isinstance(event, ResultSetEvent):
            return self._write_csv(event)
        elif isinstance(event, QuietBatchEvent):
            self._append(event.env, f"[batch {event.batch}] OK")
        elif isinstance(event, ScriptStartedEvent):
            self._current[event.env] = event.number
            self._script_status.setdefault(event.env, {})[event.number] = RUNNING
            self._append(event.env, f"=== script {event.number}/{event.total} {event.label}, "
                                    f"attempt {event.attempt} ===")
            self._write_summary()
        elif isinstance(event, ScriptFinishedEvent):
            self._script_status.setdefault(event.env, {})[event.number] = event.status
            self._write_summary()
        elif isinstance(event, EnvStartedEvent):
            self._envs[event.env] = [RUNNING, None]
            self._append(event.env, f"=== attempt {event.attempt} started {self._now():%H:%M:%S} ===")
            self._write_summary()
        elif isinstance(event, EnvFinishedEvent):
            self._envs[event.env] = [event.status, event.duration_sec]
            self._write_summary()
        elif isinstance(event, DecisionEvent):
            self._decisions.append(f"{self._now():%H:%M:%S}  {event.text}")
            self._write_summary()
        elif isinstance(event, RunFinishedEvent):
            for name, status in event.statuses.items():
                self._envs.setdefault(name, [status, None])[0] = status
            self._ended = self._now()
            self._write_summary()
        return None

    def _append(self, env: str, line: str) -> None:
        with open(self.folder / f"{safe_name(env)}_messages.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _write_csv(self, event: ResultSetEvent) -> Path:
        prefix = f"{safe_name(event.env)}_s{self._current.get(event.env, 1)}" if self._scripts else safe_name(event.env)
        path = _unique(self.folder / f"{prefix}_result_b{event.batch}_{event.index}.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(column_labels(event.columns))
            for row in event.rows:
                writer.writerow([format_cell(v) for v in row])
        return path

    def _write_summary(self) -> None:
        width = max([len(n) for n in self._envs] + [4])
        head = [] if self._scripts else [f"Script:    {self._script_label}", f"SHA-256:   {self._sha256}"]
        lines = [
            *head,
            f"User:      {self._user}",
            f"Machine:   {self._machine}",
            *([f"Engine:    {self._engine_label}"] if self._engine_label else []),
            *([f"Mode:      {self._mode_label}"] if self._mode_label else []),
            f"Started:   {self._started:%Y-%m-%d %H:%M:%S}",
            f"Ended:     {self._ended:%Y-%m-%d %H:%M:%S}" if self._ended else "Ended:     (running)",
            "",
        ]
        if self._scripts:
            lines.append("Scripts (run order):")
            for s in self._scripts:
                sha = hashlib.sha256(s.text.encode("utf-8")).hexdigest()
                source = str(s.path) if s.path else s.label
                lines.append(f"  {s.number:>2}  {source}  SHA-256 {sha}" + (f"  {s.mode}" if self._show_modes else ""))
            lines.append("")
        lines.append("Environments (run order):")
        for name, (status, duration) in self._envs.items():
            dur = f"{duration:.1f}s" if duration is not None else ""
            lines.append(f"  {name:<{width}}  {status:<9}  {dur}".rstrip())
            if self._scripts:
                per = self._script_status.get(name, {})
                lines.append(" " * (width + 4) + "  ".join(f"{n} {per.get(n, NOT_RUN)}" for n in sorted(per)))
        lines += ["", "Decisions:"]
        lines += [f"  {d}" for d in self._decisions] or ["  (none)"]
        (self.folder / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
