"""The first-start setup (1.8.0): Welcome, Sign in, Your launchers, Your look, Carry Over, All set.

It covers the main window the first time Craftd starts, and again from Settings → Guide → Run Setup Again. Every step
can be skipped, and nothing is brought in, made or changed until you press that step's green button."""

from __future__ import annotations

import threading
from dataclasses import replace

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .. import firststart
from ..log import log
from . import theme
from .cover import Cover
from .reveal import Reveal, BAR_MS, ease
from .widgets import WrapCheckBox, fills_table, flow_row

STEPS = ["Welcome", "Sign in", "Your launchers", "Your look", "Carry Over", "All set"]


def _label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _button(text: str, slot, primary: bool = False) -> QPushButton:
    btn = QPushButton(text)
    btn.setProperty("primary", primary)
    btn.setAutoDefault(True)  # Enter presses the button the keyboard is on
    btn.clicked.connect(lambda _c=False: slot())
    return btn


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


class StepBar(QWidget):
    """The steps' names, with a line under the current one that slides along. "Step 2 of 6: Sign in" when they don't
    all fit (Large text, a narrow window)."""

    GAP = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.now = 0
        self.skipped: set[int] = set()
        self._from: QRect | None = None
        self._t = 1.0

    def sizeHint(self):  # noqa: N802
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self._short()), fm.height() + 16)

    def minimumSizeHint(self):  # noqa: N802
        return self.sizeHint()

    def _top(self) -> int:
        """The names sit level with "Craftd setup" beside them; the line goes under."""
        return (self.height() - self.fontMetrics().height()) // 2

    def _short(self) -> str:
        return f"Step {self.now + 1} of {len(STEPS)}: {STEPS[self.now]}"

    def _rects(self) -> list[QRect]:
        """Where each name goes (right-aligned); empty when they don't fit."""
        fm = self.fontMetrics()
        widths = [fm.horizontalAdvance(s) for s in STEPS]
        x = self.width() - sum(widths) - self.GAP * (len(STEPS) - 1)
        if x < 0:
            return []
        out = []
        for w in widths:
            out.append(QRect(x, self._top(), w, fm.height()))
            x += w + self.GAP
        return out

    def _line(self, n: int) -> QRect:
        rects = self._rects()
        fm = self.fontMetrics()
        if rects:
            r = rects[n]
        else:
            w = fm.horizontalAdvance(self._short())
            r = QRect(self.width() - w, self._top(), w, fm.height())
        return QRect(r.x(), r.bottom() + 5, r.width(), 3)

    def go(self, n: int) -> None:
        self._from, self._t = self._line(self.now), 0.0
        self.now = n
        self.updateGeometry()
        self.update()

    def slide(self, t: float) -> None:
        self._t = t
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setFont(self.font())
        fm = self.fontMetrics()
        rects = self._rects()
        if rects:
            for n, (name, r) in enumerate(zip(STEPS, rects)):
                p.setPen(QColor(theme.color("accent" if n == self.now else "text" if n < self.now else "faint")))
                p.drawText(r.x(), r.y() + fm.ascent(), name)
                if n:
                    p.setPen(QColor(theme.color("faint")))
                    p.drawText(r.x() - self.GAP // 2 - fm.horizontalAdvance("·") // 2, r.y() + fm.ascent(), "·")
        else:
            text = self._short()
            p.setPen(QColor(theme.color("accent")))
            p.drawText(self.width() - fm.horizontalAdvance(text), self._top() + fm.ascent(), text)
        line = self._line(self.now)
        if self._from is not None and self._t < 1:
            t, a = ease(self._t), self._from
            line = QRect(round(a.x() + (line.x() - a.x()) * t), line.y(),
                         round(a.width() + (line.width() - a.width()) * t), 3)
        p.fillRect(line, QColor(theme.color("accent")))
        p.end()


# ---- the steps -----------------------------------------------------------------------------------------------
class Step(QWidget):
    """One step: a title, a sentence, its own content and a row of buttons."""

    WIDTH = 820
    changed = Signal()  # its content changed size: lay it out again

    def __init__(self, setup: "SetupCover", title: str = "", intro: str = ""):
        super().__init__()
        self.setup, self.app, self.win = setup, setup.app, setup.win
        self.setObjectName("SetupStep")
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(14)
        self.title = _label(title, "DialogTitle")
        self.intro = _label(intro, "Muted")
        self.col.addWidget(self.title)
        self.col.addWidget(self.intro)
        self.col.addSpacing(4)
        self.build()
        self.col.addSpacing(10)
        self.buttons = QWidget()
        row = QHBoxLayout(self.buttons)
        row.setContentsMargins(0, 0, 0, 0)
        left, right = self.footer()
        for b in left:
            row.addWidget(b)
        row.addStretch(1)
        for b in right:
            row.addWidget(b)
        self.col.addWidget(self.buttons)

    def build(self) -> None:
        """Add the step's own content to self.col."""

    def footer(self) -> tuple[list, list]:
        return [], []

    def wanted(self) -> bool:
        """False: skip this step (there's nothing to do in it)."""
        return True

    def enter(self) -> None:
        """The step is about to show."""

    def first_focus(self) -> QWidget | None:
        """The button Enter presses when the step opens."""
        right = [b for b in self.buttons.findChildren(QPushButton) if b.isEnabled() and not b.isHidden()]
        return next((b for b in right if b.property("primary")), right[-1] if right else None)

    def left(self) -> None:
        """Setup closed, or moved on."""

    def need(self, width: int) -> int:
        """How tall it is at this width, with every line wrapped."""
        self.col.invalidate()
        self.col.activate()
        return max(self.col.totalHeightForWidth(width) if self.col.hasHeightForWidth() else 0,
                   self.col.totalMinimumSize().height())

    def rows(self) -> list[QRect]:
        """The rows that come in one by one: everything in the column, and each part of a Rows box."""
        out = []
        for i in range(self.col.count()):
            w = self.col.itemAt(i).widget()
            if w is None or w.isHidden():
                continue
            parts = [w.layout().itemAt(k).widget() for k in range(w.layout().count())] if isinstance(w, Rows) else [w]
            out += [QRect(p.mapTo(self, QPoint(0, 0)), p.size()) for p in parts if p is not None and not p.isHidden()]
        return [r for r in out if r.height() > 0]


class Rows(QWidget):
    """A stack of rows that animate one at a time."""

    def __init__(self):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(10)

    def clear(self) -> None:
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()


class WelcomeStep(Step):
    WIDTH = 640

    def __init__(self, setup):
        super().__init__(setup, "Welcome to Craftd",
                         "Let's get you ready to play. Craftd can bring in the instances and mods you already have "
                         "from other launchers. It takes about a minute, and you can skip any step.")
        self.logo = QLabel()
        self.logo.setObjectName("SetupLogo")
        self.logo.setPixmap(theme.logo_pixmap(96))
        self.logo.setAccessibleName("Craftd logo")
        self.col.insertWidget(0, self.logo)

    def footer(self):
        return [_button("Skip Setup", self.setup.skip_all)], [_button("Get Started", self.setup.next, True)]


class SignInStep(Step):
    WIDTH = 640

    def __init__(self, setup):
        self.code = None
        self.cancel = threading.Event()
        super().__init__(setup, "Sign in to play")

    def build(self) -> None:
        self.code_label = QLabel("…")
        self.code_label.setObjectName("SignInCode")
        self.code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.open_btn = _button("Open Sign-In Page", self.open_page, True)
        self.open_btn.setToolTip("Opens your browser and copies the code for you")
        self.copy_btn = _button("Copy Code", self.copy_code)
        self.again_btn = _button("Try Again", self.start, True)
        self.actions = flow_row(self.open_btn, self.copy_btn, self.again_btn)
        self.status = _label("", "Muted")
        for w in (self.code_label, self.actions, self.status):
            self.col.addWidget(w)

    def footer(self):
        self.skip_btn = _button("Skip for Now", self.setup.next)
        self.next_btn = _button("Next", self.setup.next, True)
        return [self.skip_btn], [_button("Back", self.setup.back), self.next_btn]

    def enter(self) -> None:
        acc = self.app.accounts.active()
        if acc is not None and not acc.needs_sign_in:
            self._show_account(acc)
        elif self.code is None:
            self.start()

    def _state(self, signed_in: bool = False, failed: bool = False) -> None:
        self.code_label.setVisible(not signed_in and not failed)
        self.actions.setVisible(not signed_in)
        for b in (self.open_btn, self.copy_btn):
            b.setVisible(not failed)
            b.setEnabled(self.code is not None)
        self.again_btn.setVisible(failed)
        self.skip_btn.setVisible(not signed_in)
        self.next_btn.setEnabled(signed_in)
        self.intro.setText(
            "You're ready to play. You can add more accounts in Settings → Accounts." if signed_in else
            "Use the Microsoft account that owns Minecraft: Java Edition. Open the sign-in page and paste this code "
            "there. Craftd never sees your password.")
        self.changed.emit()

    def _show_account(self, acc) -> None:
        self.title.setText(f"Signed in as {acc.name}")
        self.status.setText("")
        self.status.hide()
        self._state(signed_in=True)

    def start(self) -> None:
        """Ask Microsoft for a code, then wait for you to use it."""
        self.cancel.set()  # an older code, if there was one
        cancel = self.cancel = threading.Event()
        self.code = None
        self.title.setText("Sign in to play")
        self.code_label.setText("…")
        self.status.show()
        self.status.setText("Asking Microsoft for a code…")
        self._state()
        self.win.runner.run(lambda _p: self.app.auth.start_device_code(),
                            on_done=lambda code: self._got_code(code, cancel),
                            on_error=lambda msg: self._failed(msg, cancel), progress=lambda _m: None)

    def _got_code(self, code, cancel) -> None:
        if cancel.is_set():
            return
        self.code = code
        self.code_label.setText(code.user_code)
        self.status.setText("Waiting for you to sign in…")
        self._state()
        app = self.app

        def work(progress):
            acc = app.auth.sign_in(code, cancelled=cancel.is_set, progress=progress)
            progress("Getting your skin…")
            app.auth.download_skin(acc.skin_url, app.skin_file(acc))
            return acc

        def progress(text):
            if not cancel.is_set():
                self.status.setText(text)

        self.win.runner.run(work, on_done=lambda acc: self._signed_in(acc, cancel),
                            on_error=lambda msg: self._failed(msg, cancel), progress=progress)

    def _signed_in(self, acc, cancel) -> None:
        if cancel.is_set():
            return
        self._show_account(self.app.accounts.add(acc))
        self.win.update_account_button()
        self.setup.focus_step(self)

    def _failed(self, message: str, cancel) -> None:
        if cancel.is_set():
            return
        cancel.set()
        self.code = None
        self.title.setText("Couldn't sign in")
        self.status.setText(message)
        self._state(failed=True)

    def copy_code(self) -> None:
        if self.code:
            QGuiApplication.clipboard().setText(self.code.user_code)
            self.status.setText("Code copied. Paste it on the sign-in page.")

    def open_page(self) -> None:
        if self.code:
            QGuiApplication.clipboard().setText(self.code.user_code)
            QDesktopServices.openUrl(QUrl(self.code.verification_uri))

    def left(self) -> None:
        self.cancel.set()  # stops asking Microsoft


class ChooseInstancesDialog(QDialog):
    """"Choose…" next to a launcher: tick its instances one by one."""

    def __init__(self, found: firststart.FoundLauncher, chosen: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Instances in {found.label}")
        self.setMinimumSize(560, 400)
        self.list = QListWidget()
        self.list.setObjectName("Plain")
        self.list.setWordWrap(True)
        for item in found.items:
            mods = f" · {_count(item.mods, 'mod')}" if item.mods else ""
            row = QListWidgetItem(f"{item.name}\n{item.summary}{mods}")
            row.setData(Qt.ItemDataRole.UserRole, item.ident)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.ident in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(row)
        everything = _button("Select All", lambda: self._all(True))
        nothing = _button("Select None", lambda: self._all(False))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Done")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(_label(f"Which of {found.label}'s instances do you want in Craftd?"))
        lay.addWidget(self.list, 1)
        lay.addWidget(flow_row(everything, nothing))
        lay.addWidget(buttons)

    def _all(self, on: bool) -> None:
        for r in range(self.list.count()):
            self.list.item(r).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def chosen(self) -> set[str]:
        rows = [self.list.item(r) for r in range(self.list.count())]
        return {r.data(Qt.ItemDataRole.UserRole) for r in rows if r.checkState() == Qt.CheckState.Checked}


class LauncherRow(QFrame):
    """One launcher: a tick for all of it, what's in it, and Choose… for picking."""

    def __init__(self, step: "LaunchersStep", found: firststart.FoundLauncher):
        super().__init__()
        self.setObjectName("SetupBox")
        self.step, self.found = step, found
        self.box = QCheckBox()
        self.box.setAccessibleName(found.label)
        self.box.clicked.connect(self._clicked)
        self.names = _label(self._names(), "Muted")
        self.amount = QLabel()
        self.amount.setObjectName("SetupAmount")
        self.choose = _button("Choose…", self._choose)
        self.choose.setAccessibleName(f"Choose {found.label} instances")
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(QLabel(found.label))
        text.addWidget(self.names)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(14)
        row.addWidget(self.box)
        row.addLayout(text, 1)
        row.addWidget(self.amount)
        row.addWidget(self.choose)
        self.refresh()

    def _names(self) -> str:
        names = [i.name for i in self.found.items]
        return ", ".join(names) if len(names) <= 2 else f"{names[0]} and {len(names) - 1} more"

    def refresh(self) -> None:
        picked = [i for i in self.found.items if i.ident in self.step.chosen]
        total = len(self.found.items)
        self.box.setTristate(False)
        if picked and len(picked) < total:
            self.box.setCheckState(Qt.CheckState.PartiallyChecked)
        else:
            self.box.setChecked(bool(picked))
        shown = picked or self.found.items
        what = _count(total, "instance") if len(picked) in (0, total) else f"{len(picked)} of {total} instances"
        self.amount.setText(f"{what} · {_count(sum(i.mods for i in shown), 'mod')}")
        self.amount.setProperty("on", "true" if picked else "false")
        self.amount.style().unpolish(self.amount)
        self.amount.style().polish(self.amount)

    def _clicked(self) -> None:
        idents = {i.ident for i in self.found.items}
        if idents & self.step.chosen:
            self.step.chosen -= idents
        else:
            self.step.chosen |= idents
        self.refresh()
        self.step.count()

    def _choose(self) -> None:
        idents = {i.ident for i in self.found.items}
        dlg = ChooseInstancesDialog(self.found, self.step.chosen & idents, self.window())
        if dlg.exec():
            self.step.chosen = (self.step.chosen - idents) | dlg.chosen()
            self.refresh()
            self.step.count()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - the whole row is clickable, not just the tick
        if event.button() == Qt.MouseButton.LeftButton:
            self._clicked()


class LaunchersStep(Step):
    WIDTH = 860

    def __init__(self, setup):
        self.found: list[firststart.FoundLauncher] | None = None  # None: still looking
        self.chosen: set[str] = set()
        self._seen: set[str] = set()
        super().__init__(setup)

    def build(self) -> None:
        self.rows_box = Rows()
        self.other_btn = _button("I Use Another Launcher…", self._other)
        self.total = _label("", "Muted")
        self.total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        under = QWidget()
        lay = QHBoxLayout(under)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.other_btn)
        lay.addWidget(self.total, 1)
        self.col.addWidget(self.rows_box)
        self.col.addWidget(under)

    def footer(self):
        self.skip_btn = _button("Not Now", self._not_now)
        self.go_btn = _button("Bring Them In", self.bring_in, True)
        return [self.skip_btn], [_button("Back", self.setup.back), self.go_btn]

    def look(self) -> None:
        """Look for launchers in the background (it starts while Welcome is showing)."""
        self.found = None
        self._fill()
        self.win.runner.run(lambda _p: firststart.find_launchers(self.app), on_done=self._looked,
                            on_error=lambda _m: self._looked([]), progress=lambda _m: None)

    def _looked(self, found) -> None:
        if self.setup.closed:
            return
        self.found = found
        idents = {i.ident for f in found for i in f.items}
        self.chosen = (self.chosen & idents) | (idents - self._seen)  # ticked, unless you unticked it before
        self._seen |= idents
        self._fill()

    def _fill(self) -> None:
        self.rows_box.clear()
        found = self.found
        brought = bool(self.setup.linked)
        if found is None:
            self.title.setText("Looking for your other launchers…")
            self.intro.setText("Prism, MultiMC, the Minecraft Launcher, the Modrinth App and CurseForge.")
        elif not found:
            self.title.setText("Your instances are in" if brought else "No other launchers found")
            self.intro.setText("Nothing else was found. You can bring in more any time with Import from." if brought else
                               "That's fine: you can make a new instance or browse modpacks when you're done here. If "
                               "you do use another launcher, show Craftd where it is.")
        else:
            self.title.setText("We found your instances")
            self.intro.setText("Pick what you want in Craftd. Nothing is moved or copied: they stay where they are and "
                               "keep working in your old launcher.")
            for f in found:
                self.rows_box.lay.addWidget(LauncherRow(self, f))
        self.rows_box.setVisible(bool(found))
        self.skip_btn.setVisible(bool(found))
        self.count()

    def count(self) -> None:
        n = len(self.chosen) if self.found else 0
        self.total.setText(f"{_count(n, 'instance')} selected" if self.found else "")
        self.go_btn.setText("Bring Them In" if n > 1 else "Bring It In" if n else "Next")
        self.go_btn.setEnabled(self.found is not None)
        self.changed.emit()

    def _other(self) -> None:
        """Import from: pick any launcher and its folder."""
        before = {i.id for i in self.app.manager.list()}
        self.win.import_from()
        self._brought([i for i in self.app.manager.list() if i.id not in before])
        self.look()

    def _brought(self, new) -> None:
        self.setup.linked += new
        self.setup.brought |= {i.launcher_label for i in new if i.linked}

    def bring_in(self) -> None:
        items = [i for f in self.found or [] for i in f.items]
        chosen = [i for i in items if i.ident in self.chosen]
        if chosen:
            linked, problems = firststart.link(chosen)
            self._brought(linked)
            if linked:
                self.win.refresh_instances(select_id=linked[-1].id)
            if problems:
                self.win._error("Couldn't bring in " + "\n".join(problems))
        self._leave_out([i for i in items if i.ident not in self.chosen])
        self.setup.next()

    def _not_now(self) -> None:
        self._leave_out([i for f in self.found or [] for i in f.items])
        self.setup.next()

    def _leave_out(self, items) -> None:
        firststart.dismiss(self.app, items)
        self.setup.save()

    def enter(self) -> None:
        if self.found is not None and self.setup.linked:
            self.look()  # back again: only what's left


class LookStep(Step):
    WIDTH = 900

    def __init__(self, setup):
        super().__init__(setup, "Pick your look", "You can change this any time in Settings.")

    def build(self) -> None:
        from ..settings import LAYOUTS, THEMES
        from .layouts import LayoutCard
        notes = {"craftd": "Instances on the side, tabs beside them.", "classic": "Like Prism and MultiMC.",
                 "rail": "Like the Modrinth App."}
        s = self.app.settings
        self.before = s.theme
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        self.cards = {}
        group = QButtonGroup(self)
        for key, label in LAYOUTS.items():
            card = LayoutCard(key, label, notes[key])
            group.addButton(card.radio)
            card.radio.setChecked(key == s.layout)
            card.set_chosen(key == s.layout)
            card.radio.toggled.connect(lambda _on: self._chosen())
            lay.addWidget(card, 1)
            self.cards[key] = card
        self.themes = {}
        themes = QButtonGroup(self)
        for key in ("dark", "light", "system"):
            btn = _button(THEMES[key], lambda k=key: self.set_theme(k))
            btn.setCheckable(True)
            btn.setChecked(key == s.theme)
            themes.addButton(btn)
            self.themes[key] = btn
        self.col.addWidget(row)
        self.col.addWidget(flow_row(*self.themes.values(), spacing=8))

    def footer(self):
        return ([_button("Skip", self._skip)],
                [_button("Back", self.setup.back), _button("Next", self._save, True)])

    def layout_choice(self) -> str:
        return next((k for k, c in self.cards.items() if c.radio.isChecked()), "craftd")

    def theme_choice(self) -> str:
        return next((k for k, b in self.themes.items() if b.isChecked()), "system")

    def _chosen(self) -> None:
        for key, card in self.cards.items():
            card.set_chosen(key == self.layout_choice())

    def set_theme(self, key: str) -> None:
        """Shows right away; saved with Next."""
        self.themes[key].setChecked(True)
        self.win.themer.apply(replace(self.app.settings, theme=key))
        self.changed.emit()

    def enter(self) -> None:
        self.before = self.app.settings.theme

    def _skip(self) -> None:
        s = self.app.settings
        self.set_theme(s.theme)
        self.cards[s.layout].radio.setChecked(True)
        self.setup.next()

    def _save(self) -> None:
        s = self.app.settings
        s.theme, s.layout = self.theme_choice(), self.layout_choice()
        self.win.themer.settings = s
        self.setup.save()
        if s.layout != self.win.shell.name:
            self.win.apply_layout()
            self.setup.raise_()
        self.setup.next()

    def left(self) -> None:
        if self.win.themer.settings.theme != self.app.settings.theme:  # closed while trying a theme
            self.win.themer.apply(self.app.settings)


class CarryStep(Step):
    WIDTH = 840

    def __init__(self, setup):
        self.sources: list = []
        self.plan: firststart.CarryPlan | None = None
        self.made = None  # the new instance
        self.busy = False
        self._asked = 0
        super().__init__(setup, "Play with your mods",
                         "Craftd can make a new instance and bring your mods, packs and settings over. Your old one "
                         "stays as it is. Mods without a build yet go on a waitlist, and Craftd tells you when they're "
                         "ready.")

    def build(self) -> None:
        from .dialogs import fit_combo
        self.source = fit_combo(QComboBox(), 14)
        self.version = QComboBox()
        self.source.currentIndexChanged.connect(lambda _i: self._source_changed())
        self.version.currentIndexChanged.connect(lambda _i: self.check())
        pick = QWidget()
        row = QHBoxLayout(pick)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(QLabel("From"))
        row.addWidget(self.source, 1)
        row.addWidget(QLabel("to"))
        row.addWidget(self.version)
        self.table = QTableWidget(0, 2)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setFixedHeight(230)
        self.summary = _label("", "Muted")
        self.worlds = WrapCheckBox("Bring copies of its worlds too")
        self.worlds_note = _label("", "Muted")
        for w in (pick, self.table, self.summary, self.worlds, self.worlds_note):
            self.col.addWidget(w)

    def footer(self):
        self.skip_btn = _button("Not Now", self.setup.next)
        self.back_btn = _button("Back", self.setup.back)
        self.make_btn = _button("Make It", self.make, True)
        return [self.skip_btn], [self.back_btn, self.make_btn]

    def wanted(self) -> bool:
        return self.made is None and bool(firststart.carry_sources(self.app, self.setup.linked))

    def enter(self) -> None:
        self.sources = firststart.carry_sources(self.app, self.setup.linked)
        keep = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        for inst in self.sources:
            self.source.addItem(f"{inst.name}  ({inst.summary})", inst.id)
        self.source.setCurrentIndex(max(0, self.source.findData(keep)))
        self.source.blockSignals(False)
        self._source_changed()

    def picked(self):
        return next((i for i in self.sources if i.id == self.source.currentData()), None)

    def _source_changed(self) -> None:
        inst = self.picked()
        self.version.blockSignals(True)
        self.version.clear()
        for n, v in enumerate(firststart.newer_releases(self.app, inst) if inst else []):
            self.version.addItem(f"{v}  (newest)" if n == 0 else v, v)
        self.version.blockSignals(False)
        self.check()

    def check(self) -> None:
        """Look up which mods have a build, in the background."""
        inst, version = self.picked(), self.version.currentData()
        self.plan = None
        if version:
            self.title.setText(f"Play {version} with your mods")
        self.table.setRowCount(0)
        self.worlds.hide()
        self.worlds_note.hide()
        self.make_btn.setEnabled(False)
        if inst is None or not version:
            return
        self._asked += 1
        asked = self._asked
        self.summary.setText(f"Checking {inst.name}'s mods…")
        self.changed.emit()
        self.win.runner.run(lambda p: firststart.plan_carry(self.app, inst, version, p),
                            on_done=lambda plan: self._planned(plan, asked),
                            on_error=lambda msg: self._cant(msg, asked),
                            progress=lambda m: self.summary.setText(m) if asked == self._asked else None)

    def _cant(self, message: str, asked: int) -> None:
        if asked == self._asked and not self.setup.closed:
            self.summary.setText(f"Couldn't check the mods: {message}. You can do this later: make a new instance, then "
                                 "open its Carry Over tab.")
            self.changed.emit()

    @fills_table
    def _planned(self, plan: firststart.CarryPlan, asked: int) -> None:
        from ..sync import STATUS_LABELS, Status
        if asked != self._asked or self.setup.closed:
            return
        self.plan = plan
        self.table.setRowCount(len(plan.mods))
        for r, c in enumerate(plan.mods):
            status = QTableWidgetItem(STATUS_LABELS[c.status])
            status.setForeground(QColor(theme.color(c.status.value)))
            self.table.setItem(r, 0, QTableWidgetItem(c.title))
            self.table.setItem(r, 1, status)
        self.table.resizeRowsToContents()
        rows = sum(self.table.rowHeight(r) for r in range(min(8, self.table.rowCount())))
        self.table.setFixedHeight(max(80, rows + 2 * self.table.frameWidth() + 2))
        ready = plan.count(Status.AVAILABLE)
        waiting, local = plan.count(Status.UNAVAILABLE), plan.count(Status.LOCAL)
        parts = [f"{ready} of {_count(len(plan.mods), 'mod')} ready"]
        if waiting:
            parts.append(f"{_count(waiting, 'goes', 'go')} on the waitlist")
        text = ", ".join(parts) + "."
        if local:
            text += (f" {local} {'isn' if local == 1 else 'aren'}'t on Modrinth or CurseForge, so "
                     f"{'it stays' if local == 1 else 'they stay'} in {plan.source.name}.")
        self.summary.setText(text)
        everything = ready == len(plan.mods)
        n = len(plan.worlds)
        self.worlds.setVisible(bool(n))
        self.worlds.setText("Bring a copy of its world too" if n == 1 else f"Bring copies of its {n} worlds too")
        self.worlds.setChecked(everything)
        self.worlds_note.setVisible(bool(n) and not everything)
        self.worlds_note.setText("Some mods aren't coming, and their blocks and items disappear from the copies. The "
                                 "original worlds stay as they are.")
        self.make_btn.setEnabled(True)
        self.changed.emit()
        self.setup.focus_step(self)

    def make(self) -> None:
        plan, worlds = self.plan, self.worlds.isChecked() and not self.worlds.isHidden()
        if plan is None or self.busy:
            return
        self._set_busy(True)
        made: list = []

        def failed(message):
            self._set_busy(False)
            self._half = made[0] if made else self._half
            self.make_btn.setText("Try Again")
            self.summary.setText(f"Couldn't finish: {message}")
            self.changed.emit()

        half = self._half
        self.win.runner.run(lambda p: firststart.carry_over(self.app, plan, worlds, p, half, made.append),
                            on_done=self._finished, on_error=failed, progress=self.summary.setText)

    _half = None  # the instance from a try that stopped halfway

    def _set_busy(self, on: bool) -> None:
        self.busy = on
        for w in (self.skip_btn, self.back_btn, self.make_btn, self.source, self.version, self.worlds):
            w.setEnabled(not on)

    def _finished(self, result: firststart.CarryResult) -> None:
        self._set_busy(False)
        self.made = result.instance
        self.setup.carried = result
        for problem in result.problems:
            log.warning("Setup: %s", problem)
        self.win.refresh_instances(select_id=result.instance.id)
        if result.manual:  # their author only allows downloads from CurseForge's website
            from .manualdl import offer
            offer(self.win, result.manual, on_added=lambda _i: self.win.mods_tab.reload())
        if not self.setup.closed:
            self.setup.next()


class DoneStep(Step):
    WIDTH = 640

    def __init__(self, setup):
        super().__init__(setup, "You're all set", "Want a quick look around? The guide points at each part of Craftd.")

    def build(self) -> None:
        self.box = QFrame()
        self.box.setObjectName("SetupBox")
        self.lines = QVBoxLayout(self.box)
        self.lines.setContentsMargins(16, 14, 16, 14)
        self.lines.setSpacing(10)
        self.col.addWidget(self.box)

    def footer(self):
        return [], [_button("Start Playing", self.setup.done), _button("Show Me Around", self.setup.show_around, True)]

    def enter(self) -> None:
        while self.lines.count():
            w = self.lines.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for text in self.what_happened():
            self.lines.addWidget(_label(text))

    def what_happened(self) -> list[str]:
        from ..settings import LAYOUTS, THEMES
        setup, s = self.setup, self.app.settings
        acc = self.app.accounts.active()
        out = [f"✓ Signed in as {acc.name}" if acc else "• Not signed in yet: press Sign In before you play"]
        if setup.linked:
            where = sorted(setup.brought)
            out.append(f"✓ {_count(len(setup.linked), 'instance')}"
                       + (f" from {where[0] if len(where) == 1 else _count(len(where), 'launcher')}" if where else ""))
        r = setup.carried
        if r:
            bits = [f"with {_count(r.installed, 'mod')}"] if r.installed else []
            bits += [f"{r.waitlisted} on the waitlist"] if r.waitlisted else []
            bits += [_count(r.worlds, "world")] if r.worlds else []
            out.append(f"✓ New instance: {', '.join([r.instance.name, *bits])}")
            if r.manual:
                out.append(f"• {_count(len(r.manual), 'mod')} to download yourself: see the Download from CurseForge "
                           "window")
            if r.problems:
                out.append(f"• {_count(len(r.problems), 'thing')} didn't come along: open the new instance's Carry Over "
                           "tab to try again")
        out.append(f"✓ {LAYOUTS[s.layout]} layout, {THEMES[s.theme]}")
        return out


# ---- the setup itself ----------------------------------------------------------------------------------------
class SetupCover(Cover):
    def __init__(self, win):
        super().__init__(win)
        self.app = win.app
        self.closed = False
        self.linked: list = []  # instances brought in
        self.brought: set[str] = set()  # and their launchers
        self.carried: firststart.CarryResult | None = None
        self.at = 0
        self.setObjectName("Setup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        self.logo = QLabel()
        self.logo.setPixmap(theme.logo_pixmap(32))
        self.bar = StepBar()
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(self.logo)
        head.addWidget(QLabel("Craftd setup"))
        head.addWidget(self.bar, 1)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.page = QWidget()  # holds every step; only one shows
        self.scroll.setWidget(self.page)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 28, 40, 28)
        lay.addLayout(head)
        lay.addWidget(self.scroll, 1)
        self.steps = [kind(self) for kind in (WelcomeStep, SignInStep, LaunchersStep, LookStep, CarryStep, DoneStep)]
        for step in self.steps:
            step.setParent(self.page)
            step.hide()
            step.changed.connect(lambda s=step: self._changed(s))
        self.reveal = Reveal(self.scroll.viewport())
        self.reveal.anim.valueChanged.connect(lambda ms: self.bar.slide(float(ms) / BAR_MS))
        self.reveal.anim.finished.connect(lambda: self.bar.slide(1.0))
        self._again = QTimer(self, singleShot=True, interval=0)
        self._again.timeout.connect(self._refit)

    @property
    def step(self) -> Step:
        return self.steps[self.at]

    def open(self) -> None:
        super().open()
        self.app.settings.setup = "started"  # closed halfway: it's offered again next time
        self.save()
        self.steps[2].look()
        self.step.enter()
        self.step.show()
        self.fit()
        self.focus_step(self.step)

    def save(self) -> None:
        try:
            self.app.settings.save(self.app.home)
        except OSError as exc:
            log.warning("Couldn't save the settings: %s", exc)

    # ---- moving between steps ------------------------------------------------------------------------------
    def next(self) -> None:
        n = self.at + 1
        while n < len(self.steps) - 1 and not self.steps[n].wanted():
            n += 1
        self.go(n)

    def back(self) -> None:
        n = self.at - 1
        while n > 0 and not self.steps[n].wanted():
            n -= 1
        self.go(n)

    def go(self, n: int) -> None:
        n = max(0, min(n, len(self.steps) - 1))
        if n == self.at:
            return
        self.reveal.finish()
        old = self.scroll.viewport().grab()
        self.step.hide()
        self.at = n
        self.step.enter()
        self.step.show()
        self.fit()
        self.scroll.verticalScrollBar().setValue(0)
        self.bar.go(n)
        new, rows = self._picture()
        self.reveal.play(old, new, rows)
        if not self.reveal.playing:
            self.bar.slide(1.0)
        self.focus_step(self.step)

    def _picture(self):
        """The step as it is now, and where its rows are in it."""
        cover = self.reveal.isVisible()
        self.reveal.setVisible(False)
        view = self.scroll.viewport()
        pm = view.grab()
        self.reveal.setVisible(cover)
        at = self.step.mapTo(view, QPoint(0, 0))
        return pm, [r.translated(at) for r in self.step.rows()]

    def focus_step(self, step: Step) -> None:
        if step is self.step and not self.closed:
            w = step.first_focus()
            (w or self).setFocus()

    def _changed(self, step: Step) -> None:
        if step is self.step and not self.closed:
            self._again.start()  # once, after everything that changed

    def _refit(self) -> None:
        if self.closed:
            return
        self.fit()
        if self.reveal.playing:
            self.reveal.update_new(*self._picture())

    def fit(self) -> None:
        """Center the step; taller than the window (Large text): it scrolls."""
        view = self.scroll.viewport().size()
        step = self.step
        width = min(step.WIDTH if theme.px("base") <= 18 else round(step.WIDTH * 1.35), view.width() - 16)
        height = step.need(width)
        self.page.resize(view.width(), max(view.height(), height + 24))
        step.setGeometry((view.width() - width) // 2, max(12, (self.page.height() - height) // 2), width, height)
        step.col.activate()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.reveal.finish()
        self.layout().activate()
        self.fit()

    def window_closing(self) -> None:  # setup stays "started": it's offered again next time
        self.closed = True
        for step in self.steps:
            step.left()

    # ---- the end ---------------------------------------------------------------------------------------------
    def skip_all(self) -> None:
        self.done()

    def done(self) -> None:
        self._close()

    def show_around(self) -> None:
        self._close()
        self.win.start_guide()

    def _close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for step in self.steps:
            step.left()
        self.app.settings.setup = "done"
        self.save()
        self.leave()
        self.win.update_account_button()
        self.win.update_import_notice()
