"""Script file handling for the editor: encodings, unsaved state, titles."""
from __future__ import annotations

import codecs
from dataclasses import dataclass
from pathlib import Path

UNSAVED_LABEL = "(unsaved)"


class ScriptReadError(Exception):
    """The script file cannot be read or is not UTF-8 / UTF-16."""


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_script(path) -> str:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ScriptReadError(f"{path}: {exc}") from exc
    try:
        if data.startswith(codecs.BOM_UTF8):
            text = data[len(codecs.BOM_UTF8):].decode("utf-8")
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ScriptReadError(
            f"{path.name} is not UTF-8 or UTF-16 (it looks like an ANSI file). "
            "Save it as UTF-8 in your editor and open it again."
        ) from exc
    return _normalize(text)


def write_script(path, text: str) -> None:
    Path(path).write_bytes(_normalize(text).replace("\n", "\r\n").encode("utf-8"))


@dataclass
class ScriptDoc:
    path: Path | None = None
    saved_text: str = ""

    @classmethod
    def open(cls, path) -> "ScriptDoc":
        path = Path(path)
        return cls(path, read_script(path))

    def is_dirty(self, text: str) -> bool:
        return text != self.saved_text

    def title(self, text: str) -> str:
        name = self.path.name if self.path else "Untitled"
        return name + ("*" if self.is_dirty(text) else "")

    def log_label(self, text: str) -> str:
        if self.path is None or self.is_dirty(text):
            return UNSAVED_LABEL
        return str(self.path)

    def stem(self) -> str:
        return self.path.stem if self.path else "untitled"

    def save_as(self, path, text: str) -> None:
        write_script(path, text)
        self.path = Path(path)
        self.saved_text = text
