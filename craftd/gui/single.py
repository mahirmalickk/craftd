"""One Craftd at a time (1.6.4): a second start (a desktop shortcut, or double-clicking Craftd again) hands its
request to the Craftd that's already open, which comes to the front (and launches the instance), then exits."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def server_name(data_dir: Path) -> str:
    """One per Craftd data folder, so a portable copy with its own data can still run next to it."""
    return "craftd-" + hashlib.sha1(str(Path(data_dir).resolve()).lower().encode()).hexdigest()[:12]


def hand_off(name: str, message: str, timeout_ms: int = 800) -> bool:
    """Give `message` to the Craftd already running. False if there isn't one."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write((message + "\n").encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


class SingleCraftd(QObject):
    """Listens for later starts. message(text): "show" or "launch <instance id>"."""

    message = Signal(str)

    def __init__(self, name: str, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        QLocalServer.removeServer(name)  # a leftover from a Craftd that crashed (nothing answered hand_off)
        self.listening = self.server.listen(name)
        self.server.newConnection.connect(self._connection)

    def _connection(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        data = bytes(sock.readAll()).decode("utf-8", errors="replace")
        for line in data.splitlines():
            if line.strip():
                self.message.emit(line.strip())
