"""Launching from the window: the Launch dialog (getting ready, with a bar from 0 to 100%) and what
happens when the game closes (a crash points to Crash Help and the game log)."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QPushButton, QVBoxLayout

from .. import preflight
from ..core import Craftd
from ..instances import Instance
from ..launch import GameProcess, LaunchError
from ..log import log
from .widgets import can_minimize
from .workers import Runner


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


class _Steps(QObject):
    moved = Signal(int, int)


class LaunchDialog(QDialog):
    """Checks the game files, Java and the sign-in, then starts Minecraft and closes by itself."""

    def __init__(self, app: Craftd, runner: Runner, inst: Instance, parent=None, account: str | None = None,
                 join: tuple[str, str] | None = None, check: bool = False, turned_off: set[str] = frozenset()):
        """check: look the mods over first (1.9.0). If something would stop the game, this closes with `problems`."""
        super().__init__(parent)
        self.app, self.inst = app, inst
        self.problems: list = []
        self.game: GameProcess | None = None
        self.error: str | None = None
        self.needs_sign_in = False
        self.cancel = threading.Event()
        self.setWindowTitle(f"Launching {inst.name}")
        can_minimize(self)
        self.setMinimumWidth(600)
        heading = QLabel(f"Launching {inst.name}")
        heading.setObjectName("DialogTitle")
        heading.setWordWrap(True)
        self.heading = heading
        self.status = _muted("Getting ready…")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setFormat("%p%")
        self.bar.setTextVisible(True)
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note = _muted(f"Minecraft {inst.game_version} · the first launch of a version also gets its files and "
                           "Java from Mojang, so it takes a little longer.")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self.steps = _Steps(self)
        self.steps.moved.connect(self._step)
        cancel, emit = self.cancel, self.steps.moved.emit
        if account:
            acc = app.accounts.get(account)
            heading.setText(f"Launching {inst.name} as {acc.name if acc else 'another account'}")
        if join:
            what = "the world" if join[0] == "world" else "the server"
            self.note.setText(f"Minecraft {inst.game_version} · it opens {what} {join[1]} when it's ready.")

        def work(progress):
            if check:
                try:
                    found = preflight.look(app, inst, progress, turned_off)
                except Exception:  # an odd jar must never keep a game from starting
                    log.exception("The check before launch didn't work for %s", inst.name)
                    found = []
                if found:
                    return found
            return app.launcher.prepare(inst, progress=progress, cancel=cancel, step=emit, account=account, join=join)

        runner.run(work, on_done=self._ready, on_error=self._failed, progress=self._progress)

    def _progress(self, text: str) -> None:
        if not self.cancel.is_set():
            self.status.setText(text)

    def _step(self, done: int, total: int) -> None:
        if not self.cancel.is_set():
            self.bar.setValue(max(self.bar.value(), done * 1000 // max(total, 1)))

    def _ready(self, plan) -> None:
        if self.cancel.is_set():
            return
        if isinstance(plan, list):
            self.problems = plan
            self.done(0)
            return
        try:
            self.game = self.app.launcher.start(plan)
        except LaunchError as exc:
            self._failed(str(exc))
            return
        self.bar.setValue(1000)
        self.accept()

    def _failed(self, message: str) -> None:
        if self.cancel.is_set():
            return
        self.error = message
        self.needs_sign_in = any(w in message.lower() for w in ("sign in", "signed in"))
        self.heading.setText(f"Couldn't launch {self.inst.name}")
        self.status.setText(message)
        self.bar.hide()
        self.note.hide()
        self.buttons.clear()
        if self.needs_sign_in:
            sign = QPushButton("Sign In…")
            sign.setProperty("primary", True)
            self.buttons.addButton(sign, QDialogButtonBox.ButtonRole.AcceptRole)
            sign.clicked.connect(self.accept)
        self.buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.adjustSize()

    def reject(self) -> None:
        self.cancel.set()  # stops downloads quickly; nothing half-done is used
        super().reject()


class CrashedDialog(QDialog):
    """Minecraft closed with an error: say so, show the end of its log, and offer Crash Help."""

    CRASH_HELP, LOG = 1, 2

    def __init__(self, game: GameProcess, code: int, parent=None):
        super().__init__(parent)
        inst = game.plan.inst
        self.setWindowTitle("Minecraft closed")
        self.setMinimumWidth(640)
        heading = QLabel(f"{inst.name} closed with an error")
        heading.setObjectName("DialogTitle")
        heading.setWordWrap(True)
        what = _muted(f"Minecraft {game.plan.version} stopped with exit code {code}. Crash Help reads the crash "
                      "report and explains it; the game log has everything Minecraft printed.")
        tail = QLabel(game.tail(12) or "(The game log is empty.)")
        tail.setObjectName("Excerpt")
        tail.setWordWrap(True)
        tail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        buttons = QDialogButtonBox()
        crash = buttons.addButton("Open Crash Help", QDialogButtonBox.ButtonRole.AcceptRole)
        crash.setProperty("primary", True)
        crash.clicked.connect(lambda: self.done(self.CRASH_HELP))
        log_btn = buttons.addButton("Open Game Log", QDialogButtonBox.ButtonRole.ActionRole)
        log_btn.clicked.connect(lambda: self.done(self.LOG))
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(what)
        layout.addWidget(tail)
        layout.addWidget(buttons)
