from __future__ import annotations

import codecs
import locale
import os
import re
import shutil
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TextIO
from urllib.parse import urlsplit

_STYLE_CODES = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "cyan": "36",
}
_ANSI_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]")


@dataclass(frozen=True)
class TerminalCapability:
    """Terminal properties for one output stream."""

    tty: bool
    width: int | None
    encoding: str
    unicode: bool
    color: bool
    control: bool

    @property
    def delimiter(self) -> str:
        return " · " if self.unicode else " | "

    @property
    def ellipsis(self) -> str:
        return "…" if self.unicode else "..."

    def style(self, text: str, *styles: str) -> str:
        if not self.color or not text:
            return text
        codes = ";".join(_STYLE_CODES[style] for style in styles if style in _STYLE_CODES)
        return f"\x1b[{codes}m{text}\x1b[0m" if codes else text


def detect_terminal(
    stream: TextIO,
    *,
    env: Mapping[str, str] | None = None,
    no_color: bool = False,
) -> TerminalCapability:
    values = os.environ if env is None else env
    is_tty = _is_tty(stream)
    encoding = getattr(stream, "encoding", None) or locale.getpreferredencoding(False) or "utf-8"
    term = str(values.get("TERM", "")).casefold()
    dumb = term == "dumb"
    unicode = _is_utf8(encoding) and not dumb
    color = bool(is_tty and unicode and not dumb and not no_color and not values.get("NO_COLOR"))
    control = bool(is_tty and unicode and not dumb)
    width = _terminal_width(stream, values) if is_tty else None
    return TerminalCapability(
        tty=is_tty,
        width=width,
        encoding=str(encoding),
        unicode=unicode,
        color=color,
        control=control,
    )


def plain_terminal(width: int | None = None) -> TerminalCapability:
    return TerminalCapability(
        tty=False,
        width=width,
        encoding="utf-8",
        unicode=True,
        color=False,
        control=False,
    )


def sanitize_text(value: object) -> str:
    """Remove terminal controls and collapse remote text onto one line."""
    text = strip_ansi(str(value))
    cleaned: list[str] = []
    for character in text:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Cs"} or character in {"\r", "\n", "\t"}:
            cleaned.append(" ")
        else:
            cleaned.append(character)
    return " ".join("".join(cleaned).split())


def safe_url(value: str) -> str | None:
    text = sanitize_text(value)
    if not text:
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.casefold() not in {"http", "https"} or not parts.netloc:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if any(character.isspace() for character in text):
        return None
    return text


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def char_width(character: str) -> int:
    if unicodedata.combining(character) or unicodedata.category(character) in {"Mn", "Me", "Cf"}:
        return 0
    if unicodedata.east_asian_width(character) in {"W", "F"}:
        return 2
    return 1


def display_width(text: str) -> int:
    return sum(char_width(character) for character in strip_ansi(text))


def truncate_display(text: str, width: int | None, *, ellipsis: str = "…") -> str:
    if width is None or display_width(text) <= width:
        return text
    marker_width = display_width(ellipsis)
    if width <= 0:
        return ""
    if width <= marker_width:
        return ellipsis[:width]
    limit = width - marker_width
    result: list[str] = []
    used = 0
    for character in text:
        size = char_width(character)
        if used + size > limit:
            break
        result.append(character)
        used += size
    return "".join(result).rstrip() + ellipsis


def pad_display(text: str, width: int, *, right: bool = False) -> str:
    padding = " " * max(0, width - display_width(text))
    return padding + text if right else text + padding


def wrap_display(text: str, width: int | None, *, indent: str = "") -> list[str]:
    value = sanitize_text(text)
    if width is None:
        return [indent + value]
    available = max(1, width - display_width(indent))
    if not value:
        return [indent]
    lines: list[str] = []
    current = ""
    for word in value.split():
        candidate = f"{current} {word}".strip() if current else word
        if display_width(candidate) <= available:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        while display_width(word) > available:
            chunk = _take_display_prefix(word, available)
            if not chunk:
                break
            lines.append(chunk)
            word = word[len(chunk) :]
        current = word
    if current:
        lines.append(current)
    return [indent + line for line in lines] or [indent]


def _take_display_prefix(text: str, width: int) -> str:
    used = 0
    result: list[str] = []
    for character in text:
        size = char_width(character)
        if used + size > width:
            break
        result.append(character)
        used += size
    return "".join(result)


def _is_tty(stream: object) -> bool:
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except (OSError, ValueError):
        return False


def _is_utf8(encoding: str) -> bool:
    try:
        return codecs.lookup(encoding).name in {"utf-8", "utf-8-sig"}
    except LookupError:
        return False


def _terminal_width(stream: TextIO, env: Mapping[str, str]) -> int:
    override = env.get("COLUMNS")
    if override:
        try:
            columns = int(override)
        except ValueError:
            columns = 0
        if columns > 0:
            return columns
    try:
        return os.get_terminal_size(stream.fileno()).columns
    except (AttributeError, OSError, ValueError):
        return max(1, shutil.get_terminal_size((80, 24)).columns)
