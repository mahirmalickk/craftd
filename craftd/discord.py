"""What you're playing, on Discord (1.9.0): "Playing Craftd", the instance's name, its version and the time played.

Off until it's turned on in Settings → General. Discord's app on the same computer listens on a local pipe (a socket on
macOS and Linux) and shows what a program tells it; nothing goes over the internet from Craftd. Every message is two
numbers (what kind, how long) and then JSON.

All of it happens on one background thread, which starts with the first game and never bothers you: when Discord isn't
open, it looks again every 15 seconds while a game runs.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Callable

from .log import log

APP_ID = "1587034753394016321"  # Craftd's Discord application: a public id, not a secret
HANDSHAKE, FRAME, CLOSE, PING, PONG = range(5)
PIPES = 10  # discord-ipc-0 to 9: one for each Discord that's open (Stable, PTB, Canary)
LOOK_AGAIN = 15.0  # seconds
SAY_AGAIN = 60.0  # seconds: tell it again now and then, so a Discord that was restarted shows it too
LONGEST = 128  # Discord's limit for each line; the shortest is 2
MAX_MESSAGE = 1 << 20


class DiscordError(OSError):
    pass


class _Pipe:
    """Windows' named pipe, or the socket Discord makes elsewhere, with the same few calls."""

    def __init__(self, read: Callable[[int], bytes], write: Callable[[bytes], object], close: Callable[[], None]):
        self._read, self._write, self.close = read, write, close

    def send(self, op: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self._write(struct.pack("<II", op, len(body)) + body)

    def _exactly(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            part = self._read(n - len(out))
            if not part:
                raise DiscordError("Discord closed the connection")
            out += part
        return out

    def receive(self) -> tuple[int, dict]:
        op, length = struct.unpack("<II", self._exactly(8))
        if length > MAX_MESSAGE:
            raise DiscordError("Discord sent something odd")
        try:
            data = json.loads(self._exactly(length) or b"{}")
        except ValueError as exc:
            raise DiscordError("Discord sent something odd") from exc
        return op, data if isinstance(data, dict) else {}


def socket_folders() -> list[Path]:
    """Where Discord's socket can be on macOS and Linux (also inside Flatpak's and Snap's folders)."""
    roots = [os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP")] + [tempfile.gettempdir(), "/tmp"]
    out: list[Path] = []
    for root in filter(None, roots):
        for sub in ("", "app/com.discordapp.Discord", "snap.discord"):
            if (p := Path(root) / sub) not in out:
                out.append(p)
    return out


def connect() -> _Pipe | None:
    """The first Discord that answers, or None when it isn't open."""
    if sys.platform.startswith("win"):
        for n in range(PIPES):
            try:
                f = open(rf"\\?\pipe\discord-ipc-{n}", "r+b", buffering=0)
            except OSError:
                continue
            return _Pipe(f.read, f.write, f.close)
        return None
    for folder in socket_folders():
        for n in range(PIPES):
            path = folder / f"discord-ipc-{n}"
            if not path.exists():
                continue
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(5)
            try:
                s.connect(str(path))
            except OSError:
                s.close()
                continue
            return _Pipe(s.recv, s.sendall, s.close)
    return None


def _line(text: str, short: str) -> str:
    """A line Discord takes: 2 to 128 characters."""
    text = " ".join((text or "").split())
    if len(text) < 2:
        text = f"{short} {text}".strip()
    return text if len(text) <= LONGEST else text[:LONGEST - 1] + "…"


def activity(name: str, version: str, started: float) -> dict:
    """What friends see under "Playing Craftd"."""
    return {"details": _line(name, "Instance"), "state": _line(version, "Minecraft"),
            "timestamps": {"start": int(started)}, "instance": False}


class DiscordStatus:
    def __init__(self, app_id: str = APP_ID, connect: Callable[[], _Pipe | None] = connect,
                 look_again: float = LOOK_AGAIN, say_again: float = SAY_AGAIN):
        self.app_id, self._connect, self.look_again, self.say_again = app_id, connect, look_again, say_again
        self._changed = threading.Condition()
        self._wanted: dict | None = None
        self._closing = False
        self._thread: threading.Thread | None = None
        self.shown: dict | None = None  # what Discord shows right now
        self._state = "idle"

    @property
    def state(self) -> str:
        """For Settings: "idle" (no game runs), "connecting", "shown", "not found" (Discord isn't open) or "refused"."""
        return self._state if self._wanted is not None else "idle"

    def _now(self, state: str) -> None:
        if state != self._state:  # once, not every 15 seconds
            log.info("Discord status: %s", state)
        self._state = state

    # ---- from the window ------------------------------------------------------------------------------------
    def show(self, name: str, version: str, started: float) -> None:
        self._want(activity(name, version, started))

    def clear(self) -> None:
        self._want(None)

    def _want(self, wanted: dict | None) -> None:
        with self._changed:
            if self._closing or wanted == self._wanted:
                return
            if self._wanted is None:
                self._state = "connecting"
            self._wanted = wanted
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="discord", daemon=True)
                self._thread.start()
            self._changed.notify_all()

    def close(self) -> None:
        """Craftd is closing: take the status away. (Discord also does that by itself when the connection ends.)"""
        with self._changed:
            self._wanted, self._closing = None, True
            self._changed.notify_all()
            thread = self._thread
        if thread:
            thread.join(1.0)  # a Discord that hangs doesn't keep Craftd open

    # ---- the background thread ----------------------------------------------------------------------------------
    def _run(self) -> None:
        pipe: _Pipe | None = None
        while True:
            again = False
            with self._changed:
                if self._wanted == self.shown and not self._closing:
                    again = not self._changed.wait(self.say_again if self.shown else None) and self.shown is not None
                wanted, closing = self._wanted, self._closing
            if again or wanted != self.shown:
                try:
                    if pipe is None and wanted is not None:
                        pipe = self._hello()
                    if pipe is not None:
                        took_it = self._tell(pipe, wanted)
                        self.shown = wanted
                        if wanted is not None:
                            self._now("shown" if took_it else "refused")
                    elif wanted is not None:
                        self._now("not found")
                except OSError as exc:
                    if self._state != "refused":
                        log.info("Discord: %s", exc)
                    self._now("refused")
                    if pipe is not None:
                        self._quietly_close(pipe)
                    pipe, self.shown = None, None  # gone from Discord too, now that the connection is
            if closing or (wanted is None and pipe is not None):
                if pipe is not None:
                    self._quietly_close(pipe)
                pipe, self.shown = None, None
            if closing:
                return
            if wanted is not None and self.shown != wanted:  # Discord isn't open (yet)
                with self._changed:
                    if self._wanted == wanted and not self._closing:
                        self._changed.wait(self.look_again)

    def _hello(self) -> _Pipe | None:
        pipe = self._connect()
        if pipe is None:
            return None
        try:
            pipe.send(HANDSHAKE, {"v": 1, "client_id": self.app_id})
            op, data = self._answer(pipe)
            if op != FRAME or data.get("evt") != "READY":
                raise DiscordError(data.get("message") or "Discord didn't accept Craftd")
        except OSError:
            self._quietly_close(pipe)
            raise
        return pipe

    def _tell(self, pipe: _Pipe, wanted: dict | None) -> bool:
        pipe.send(FRAME, {"cmd": "SET_ACTIVITY", "nonce": uuid.uuid4().hex,
                          "args": {"pid": os.getpid(), "activity": wanted}})
        op, data = self._answer(pipe)
        if op == CLOSE:
            raise DiscordError(data.get("message") or "Discord closed the connection")
        if data.get("evt") == "ERROR":  # it won't like it any better the next time
            log.warning("Discord refused the status: %s", (data.get("data") or {}).get("message"))
            return False
        return True

    @staticmethod
    def _answer(pipe: _Pipe) -> tuple[int, dict]:
        while True:
            op, data = pipe.receive()
            if op != PING:
                return op, data
            pipe.send(PONG, data)

    @staticmethod
    def _quietly_close(pipe: _Pipe) -> None:
        try:
            pipe.close()
        except OSError:
            pass
