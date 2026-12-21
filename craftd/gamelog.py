"""The game log (1.6.3): what Minecraft prints, for the Logs tab.

Sources for an instance, newest first:
- Craftd's log of its last launch (<home>/logs/game-<name>.log): everything the game printed, live while it runs
- Minecraft's own logs in the game folder: latest.log, then the older ones it zipped (2026-12-14-1.log.gz)

Minecraft prints its console output as log4j XML events (Mojang's logging config, the same one the official launcher
uses); Log4jText turns them back into "[12:00:01] [Render thread/INFO]: message" lines, like latest.log.

Lines get a level (error, warn, info, debug) from Minecraft's "[12:00:01] [Render thread/WARN]:" and Forge's
"[14Dec2026 12:00:01.123] [main/INFO] [...]" styles; stack-trace lines carry the level of the line they belong to.
"""

from __future__ import annotations

import gzip
import re
import time
from html import unescape
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024  # a huge log shows its last 8 MB
MAX_OLD = 40  # older Minecraft logs listed
_LEVEL = re.compile(r"[/\[](FATAL|SEVERE|ERROR|WARN|WARNING|INFO|DEBUG|TRACE|FINE)\]")
_CONTINUES = re.compile(r"^(\s|Caused by|Suppressed:|[\w.$]+(Exception|Error|Throwable)\b|\.\.\. \d+ more)")
LEVELS = {"FATAL": "error", "SEVERE": "error", "ERROR": "error", "WARN": "warn", "WARNING": "warn", "INFO": "info",
          "DEBUG": "debug", "TRACE": "debug", "FINE": "debug"}


@dataclass
class LogSource:
    label: str
    path: Path
    live: bool = False  # Craftd's log of the game: grows while it runs

    @property
    def zipped(self) -> bool:
        return self.path.suffix == ".gz"


def sources(craftd_log: Path | None, game_dir: Path) -> list[LogSource]:
    out: list[LogSource] = []
    if craftd_log and craftd_log.is_file():
        out.append(LogSource("Last launch (Craftd)", craftd_log, live=True))
    logs = game_dir / "logs"
    for name in ("latest.log", "debug.log"):
        if (logs / name).is_file():
            out.append(LogSource(name, logs / name))
    try:
        old = sorted((p for p in logs.glob("*.log.gz") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        old = []
    out += [LogSource(p.name[:-3], p) for p in old[:MAX_OLD]]
    return out


def read(path: Path) -> tuple[str, int]:
    """(text, the byte offset it read up to). Zipped logs are unpacked; big ones keep their end."""
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as f:
            data = f.read()
        size = None
    else:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - MAX_BYTES))
            data = f.read()
    cut = len(data) > MAX_BYTES
    if cut:
        data = data[-MAX_BYTES:]
    if size is not None and data and not data.endswith(b"\n"):  # leave a half-written line for next time
        end = data.rfind(b"\n") + 1
        size -= len(data) - end
        data = data[:end]
    text = data.decode("utf-8", errors="replace")
    if cut or (size is not None and size > MAX_BYTES):
        text = text.split("\n", 1)[-1]
        text = f"(Only the last {MAX_BYTES // (1024 * 1024)} MB are shown: open the file for all of it.)\n" + text
    return text, size or 0


_ATTR = re.compile(r'([\w:]+)="([^"]*)"')
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
_EVENT_START = "<log4j:Event"
_EVENT_END = "</log4j:Event>"
MAX_EVENT_LINES = 5000  # an event that never closes is shown as it is


def _inner(event: str, tag: str) -> str | None:
    """The text inside <log4j:tag>…</log4j:tag> (its CDATA joined up, or the escaped text)."""
    m = re.search(rf"<log4j:{tag}>(.*?)</log4j:{tag}>", event, re.S)
    if not m:
        return None
    body = m.group(1)
    parts = _CDATA.findall(body)
    return "".join(parts) if parts else unescape(body.strip())


def event_lines(event: str) -> list[str]:
    """One log4j XML event as the lines latest.log would have."""
    head = event[:event.find(">") + 1] if ">" in event else event
    attrs = {k: unescape(v) for k, v in _ATTR.findall(head)}
    try:
        stamp = time.strftime("%H:%M:%S", time.localtime(int(attrs.get("timestamp", "0")) / 1000))
    except (ValueError, OverflowError, OSError):
        stamp = "--:--:--"
    message = (_inner(event, "Message") or "").rstrip("\n")
    lines = message.split("\n") or [""]
    out = [f"[{stamp}] [{attrs.get('thread', '?')}/{attrs.get('level', 'INFO')}]: {lines[0]}"] + lines[1:]
    thrown = _inner(event, "Throwable")
    if thrown:
        out += thrown.rstrip("\n").split("\n")
    return out


class Log4jText:
    """Turns log4j XML events into plain lines as text comes in (an event split across reads waits for its end).
    Anything that isn't an event (Craftd's header, mods printing straight to the console) passes through."""

    def __init__(self):
        self.pending: list[str] = []

    def feed(self, text: str) -> str:
        """Complete lines in, plain lines out."""
        out: list[str] = []
        for line in text.splitlines():
            if self.pending or line.lstrip().startswith(_EVENT_START):
                self.pending.append(line)
                if _EVENT_END in line:
                    out += event_lines("\n".join(self.pending))
                    self.pending = []
                elif len(self.pending) > MAX_EVENT_LINES:
                    out += self.pending
                    self.pending = []
                continue
            if line.lstrip().startswith(("<log4j:", "</log4j:")) and not out and not self.pending:
                continue  # the middle of an event cut off at the start of a big log
            out.append(line)
        return "".join(f"{line}\n" for line in out)


def plain(text: str) -> str:
    """A whole log as plain lines."""
    return Log4jText().feed(text)


class Follower:
    """Reads what's been added to a growing log since last time."""

    def __init__(self, path: Path, offset: int):
        self.path, self.offset = path, offset
        self._rest = b""

    def poll(self) -> str | None:
        """New complete lines ("" if none), or None if the file was started over (a new launch): read it again."""
        try:
            with open(self.path, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                if size < self.offset:
                    return None
                if size == self.offset:
                    return ""
                f.seek(self.offset)
                data = f.read(size - self.offset)
        except OSError:
            return ""
        self.offset += len(data)
        data = self._rest + data
        end = data.rfind(b"\n") + 1
        self._rest = data[end:]
        return data[:end].decode("utf-8", errors="replace")


def levels(lines: list[str], previous: str = "") -> list[str]:
    """The level of each line: "error", "warn", "info", "debug" or ""; stack traces follow the line above."""
    out = []
    for line in lines:
        m = _LEVEL.search(line[:160])
        if m:
            previous = LEVELS[m.group(1)]
        elif not (line.strip() and _CONTINUES.match(line)):  # a line of its own with no level
            previous = ""
        out.append(previous)
    return out
