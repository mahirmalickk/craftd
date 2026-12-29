"""The check before launch, on screen (1.9.0): what would stop the game, with a button that fixes each one."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import preflight
from ..core import Craftd
from ..installer import NeedsManualDownload
from ..instances import Instance
from . import theme
from .widgets import WrapCheckBox, room_for_everything
from .workers import Runner


def _label(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


class ProblemCard(QFrame):
    """One problem: which mod, what's wrong, and the button (or what came of it)."""

    def __init__(self, found: preflight.Found):
        super().__init__()
        self.found = found
        self.fixed = False
        self.setObjectName("OptionRow")
        kind, role = ("Problem", "danger") if found.error else ("Warning", "unavailable")
        self.title = _label(f'<span style="color:{theme.color(role)}">{kind}</span>&nbsp; {escape(found.mod)}')
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.message = _label(found.message, "Muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.btn = QPushButton(found.fix.label if found.fix else "")
        self.btn.setVisible(found.fix is not None)
        if found.fix is not None and found.fix.action == "off":
            self.btn.setToolTip(f"Turn off {found.fix.name}. You can turn it back on in the Mods tab.")
        self.state = QLabel()
        self.state.hide()
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.title)
        text.addWidget(self.message)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.addLayout(text, 1)
        row.addWidget(self.btn, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.state, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_fixed(self, text: str = "✓ Fixed") -> None:
        self.fixed = True
        self.btn.hide()
        self.state.setText(text)
        self.state.setStyleSheet(f"color: {theme.color('available')};")
        self.state.show()

    def show_failed(self, why: str) -> None:
        self.message.setText(f"{self.found.message}\n{why}")


class ProblemsDialog(QDialog):
    """Ends with CANCEL, ANYWAY (launch as it is) or AGAIN (something was fixed: check once more, then launch)."""

    CANCEL, ANYWAY, AGAIN = 0, 1, 2

    def __init__(self, app: Craftd, runner: Runner, inst: Instance, found: list[preflight.Found], parent=None):
        super().__init__(parent)
        self.app, self.runner, self.inst = app, runner, inst
        self.changed = False  # the mods folder isn't what it was
        self.turned_off: set[str] = set()
        self.busy = False
        self.setWindowTitle(f"Launching {inst.name}")
        self.setMinimumWidth(700)
        errors = sum(1 for f in found if f.error)
        warnings = len(found) - errors
        heading = _label(f"{inst.name} might crash", "DialogTitle")
        counted = f"{errors} problem{'' if errors == 1 else 's'}" + \
            (f" and {warnings} warning{'' if warnings == 1 else 's'}" if warnings else "")
        self.about = _label(f"Craftd checked your mods before starting the game and found {counted}.", "Muted")

        self.cards = [ProblemCard(f) for f in found]
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        for card in self.cards:
            column.addWidget(card)
            card.btn.clicked.connect(lambda _c=False, c=card: self.fix([c.found.fix]))
        self.list: QWidget = inner
        if len(self.cards) > 4:  # a long list scrolls instead of making a window taller than the screen
            column.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(inner)
            scroll.setMinimumHeight(4 * theme.px("base") * 5)
            self.list = scroll

        self.off_note = _label("Turning a mod off can remove its blocks and items from your worlds, so Craftd only does "
                               "that when you click it. Back up a world first if it uses the mod.", "Muted")
        self.off_note.setVisible(any(f.fix is not None and f.fix.action == "off" for f in found))
        self.check = WrapCheckBox("Check mods before every launch")
        self.check.setChecked(app.settings.check_mods_before_launch)
        self.check.toggled.connect(self._remember_choice)
        self.status = _label("", "Muted")
        self.status.hide()

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        self.anyway_btn = QPushButton("Launch Anyway")
        self.anyway_btn.setToolTip("Start the game as it is. Craftd won't ask again until the mods change.")
        self.anyway_btn.clicked.connect(lambda: self.done(self.ANYWAY))
        self.main_btn = QPushButton()
        self.main_btn.setProperty("primary", True)
        self.main_btn.clicked.connect(self._main_clicked)
        buttons = QHBoxLayout()
        buttons.addWidget(self.cancel_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.anyway_btn)
        buttons.addWidget(self.main_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addWidget(heading)
        layout.addWidget(self.about)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.off_note)
        layout.addWidget(self.check)
        layout.addWidget(self.status)
        layout.addLayout(buttons)
        self._update_buttons()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 700)

    # ---- what's left -------------------------------------------------------------------------------------------------
    def left(self) -> list[ProblemCard]:
        """Problems (not warnings) that aren't fixed yet."""
        return [c for c in self.cards if c.found.error and not c.fixed]

    def fixable(self) -> list[preflight.Fix]:
        """What Fix All does: everything except turning mods off."""
        fixes = {c.found.fix.key: c.found.fix for c in self.left()
                 if c.found.fix is not None and c.found.fix.action != "off"}
        return list(fixes.values())

    def _update_buttons(self) -> None:
        left, fixes = self.left(), self.fixable()
        for w in [c.btn for c in self.cards] + [self.anyway_btn, self.main_btn]:
            w.setEnabled(not self.busy)
        self.anyway_btn.setVisible(bool(left))
        self.main_btn.setVisible(not left or bool(fixes))
        # turning a mod off is left to you, so Fix All only launches when it can fix them all
        all_of_them = all(c.found.fix is not None and c.found.fix.action != "off" for c in left)
        self.main_btn.setText("Launch" if not left else "Fix All and Launch" if all_of_them else
                              f"Fix {sum(1 for c in left if c.found.fix in fixes)} of {len(left)}")

    def _remember_choice(self, on: bool) -> None:
        self.app.settings.check_mods_before_launch = on
        try:
            self.app.settings.save(self.app.home)
        except OSError:
            pass

    # ---- fixing ------------------------------------------------------------------------------------------------------
    def _main_clicked(self) -> None:
        if not self.left():
            self.done(self.AGAIN)
        else:
            self.fix(self.fixable(), launch=True)

    def fix(self, fixes: list[preflight.Fix], launch: bool = False) -> None:
        if self.busy or not fixes:
            return
        self.busy = True
        self._update_buttons()
        self.status.show()
        app, inst = self.app, self.inst

        def work(progress):
            out = []
            for f in fixes:
                try:
                    preflight.apply(app, inst, f, progress)
                    out.append((f, None))
                except NeedsManualDownload as exc:
                    out.append((f, exc.item))
                except (preflight.FixFailed, OSError) as exc:
                    out.append((f, str(exc) or exc.__class__.__name__))
            return out

        def done(results):
            self.busy = False
            self.status.hide()
            self.changed = True
            manual = []
            for f, problem in results:
                mine = [c for c in self.cards if c.found.fix is not None and c.found.fix.key == f.key]
                if problem is None:
                    if f.action == "off":
                        self.turned_off.add(f.file.removesuffix(".disabled"))
                    for card in mine:
                        card.show_fixed("✓ Turned off" if f.action == "off" else "✓ Fixed")
                elif isinstance(problem, str):
                    for card in mine:
                        card.show_failed(problem)
                else:
                    manual.append(problem)
                    for card in mine:
                        card.show_failed("Its author only allows downloads from the CurseForge website.")
            if manual:
                from .manualdl import offer
                offer(self, manual)
                for card in self.cards:
                    if any(m.done and card.found.fix is not None and m.title == card.found.fix.name for m in manual):
                        card.show_fixed()
            self._update_buttons()
            if launch and not self.left():
                self.done(self.AGAIN)

        def failed(message):
            self.busy = False
            self.status.setText(f"Couldn't fix it: {message}")
            self._update_buttons()

        self.runner.run(work, on_done=done, on_error=failed, progress=self.status.setText)

    def reject(self) -> None:
        if not self.busy:  # a fix is being put in: wait for it
            super().reject()
