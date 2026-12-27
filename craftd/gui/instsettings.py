"""Instance Settings (1.6.3): one instance's own Java, memory, game window, commands, account and what it opens.

Each of the first four sections has "Use Craftd's settings" (on by default), like Prism's override checkboxes."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget, QPushButton)

from .. import servers as serverlib
from .. import worlds as worldlib
from ..core import Craftd
from ..instance_settings import MAX_SIZE, MIN_SIZE, InstanceSettings
from ..instances import Instance
from ..settings import MAX_MEMORY_MB, MIN_MEMORY_MB
from .widgets import WrapCheckBox

SIZES = [(854, 480), (1280, 720), (1600, 900), (1920, 1080), (2560, 1440)]


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def _section(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("SectionLabel")
    return label


class InstanceSettingsDialog(QDialog):
    def __init__(self, app: Craftd, inst: Instance, parent=None, running: bool = False):
        super().__init__(parent)
        self.app, self.inst = app, inst
        self.original = app.instance_settings.get(inst)
        s = self.original
        g = app.settings
        self.setWindowTitle(f"Instance Settings: {inst.name}")
        self.setMinimumWidth(640)

        title = QLabel(f"Instance Settings: {inst.name}")
        title.setObjectName("DialogTitle")
        title.setWordWrap(True)
        intro = _muted("Settings for this instance only. Anything left on “Use Craftd's settings” follows "
                       "Settings, so changing it there changes it here too.")
        body: list = [title, intro]
        if inst.kind == "prism" and inst.id not in app.instance_settings.entries and not s.is_default:
            body.append(_muted(f"These start from what {inst.launcher_label} has for this instance. Craftd keeps its "
                               f"own copy and never changes {inst.launcher_label}'s files."))
        if running:
            body.append(_muted("⚠ The game is running: changes apply the next time it starts."))

        # ---- Java
        self.java_own = WrapCheckBox("Use Craftd's Java settings")
        self.java_own.setChecked(not s.java)
        self.java_path = QLineEdit(s.java_path)
        self.java_path.setPlaceholderText("Automatic: Mojang's Java for this Minecraft version")
        self.java_browse = QPushButton("Browse…")
        self.java_browse.clicked.connect(self._pick_java)
        self.jvm_args = QLineEdit(s.jvm_args)
        self.jvm_args.setPlaceholderText("None")
        java_form = QFormLayout()
        java_row = QHBoxLayout()
        java_row.addWidget(self.java_path, 1)
        java_row.addWidget(self.java_browse)
        java_form.addRow("Java", java_row)
        java_form.addRow("Java arguments", self.jvm_args)
        self.java_note = _muted("")
        self.java_box = self._box(java_form, self.java_note)
        self.java_own.toggled.connect(self._update)

        # ---- memory
        self.mem_own = WrapCheckBox("Use Craftd's memory settings")
        self.mem_own.setChecked(not s.memory)
        self.max_mem = QSpinBox()
        self.max_mem.setRange(MIN_MEMORY_MB, MAX_MEMORY_MB)
        self.max_mem.setSingleStep(512)
        self.max_mem.setSuffix(" MB")
        self.max_mem.setValue(s.max_memory_mb if s.memory else g.max_memory_mb)
        self.min_mem = QSpinBox()
        self.min_mem.setRange(256, MAX_MEMORY_MB)
        self.min_mem.setSingleStep(256)
        self.min_mem.setSuffix(" MB")
        self.min_mem.setValue(s.min_memory_mb if s.memory else g.min_memory_mb)
        mem_form = QFormLayout()
        mem_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        mem_form.addRow("Maximum", self.max_mem)
        mem_form.addRow("Minimum", self.min_mem)
        self.mem_note = _muted("")
        self.mem_box = self._box(mem_form, self.mem_note)
        self.mem_own.toggled.connect(self._update)
        self.max_mem.valueChanged.connect(self._update)

        # ---- game window
        self.window_default = WrapCheckBox("Minecraft's default size")
        self.window_default.setChecked(not s.window)
        self.width_box = QSpinBox()
        self.width_box.setRange(MIN_SIZE, MAX_SIZE)
        self.width_box.setValue(s.width)
        self.height_box = QSpinBox()
        self.height_box.setRange(MIN_SIZE // 2, MAX_SIZE)
        self.height_box.setValue(s.height)
        self.size_preset = QComboBox()
        self.size_preset.addItem("Custom", None)
        for w, h in SIZES:
            self.size_preset.addItem(f"{w} × {h}", f"{w}x{h}")
        self.size_preset.activated.connect(self._preset_chosen)
        self.width_box.valueChanged.connect(self._match_preset)
        self.height_box.valueChanged.connect(self._match_preset)
        size_row = QHBoxLayout()
        size_row.addWidget(self.width_box)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_box)
        size_row.addWidget(self.size_preset)
        size_row.addStretch(1)
        self.window_box = self._box(size_row, _muted("The size Minecraft's window opens at. Fullscreen (F11) and "
                                                     "the in-game video settings still work as usual."))
        self.window_default.toggled.connect(self._update)
        self._match_preset()

        # ---- commands
        self.cmd_on = WrapCheckBox("Run commands for this instance")
        self.cmd_on.setChecked(s.commands)
        self.pre_launch = QLineEdit(s.pre_launch)
        self.pre_launch.setPlaceholderText("e.g. a script that syncs your worlds")
        self.post_exit = QLineEdit(s.post_exit)
        self.post_exit.setPlaceholderText("e.g. a script that backs up your worlds")
        cmd_form = QFormLayout()
        cmd_form.addRow("Before launch", self.pre_launch)
        cmd_form.addRow("After it closes", self.post_exit)
        var = "%INST_NAME%" if sys.platform.startswith("win") else "$INST_NAME"
        cmd_note = _muted(f"They run in the instance's game folder. Minecraft waits for the before-launch command and "
                          f"doesn't start if it fails. Use {var}, $INST_DIR, $INST_MC_DIR, $INST_JAVA and "
                          "$INST_MC_VERSION (the same names as Prism); after it closes there's also $INST_EXIT_CODE. "
                          "What they print goes in the game log.")
        self.cmd_box = self._box(cmd_form, cmd_note)
        self.cmd_on.toggled.connect(self._update)

        # ---- account
        self.account = QComboBox()
        active = app.accounts.active()
        self.account.addItem(f"Craftd's active account ({active.name})" if active else "Craftd's active account", "")
        for acc in app.accounts:
            self.account.addItem(acc.name + (" (needs to sign in again)" if acc.needs_sign_in else ""), acc.uuid)
        i = self.account.findData(s.account)
        if s.account and i < 0:  # an account that was signed out since
            self.account.addItem("An account that isn't in Craftd anymore", s.account)
            i = self.account.count() - 1
        self.account.setCurrentIndex(max(i, 0))
        account_note = _muted("Who this instance plays as. Add accounts in Settings → Accounts. To play as someone "
                              "else just once, right-click the instance → Launch As.")

        # ---- when it starts
        self.join_group = QButtonGroup(self)
        self.join_title = QRadioButton("The title screen")
        self.join_world_radio = QRadioButton("A world")
        self.join_server_radio = QRadioButton("A server")
        for i, r in enumerate((self.join_title, self.join_world_radio, self.join_server_radio)):
            self.join_group.addButton(r, i)
        self.world_box = QComboBox()
        self.world_box.setMinimumContentsLength(18)
        self.world_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        try:
            found = worldlib.scan(inst, sizes=False)
        except OSError:
            found = []
        for w in sorted(found, key=lambda w: -(w.last_played or 0)):
            label = w.name if w.name == w.folder else f"{w.name} ({w.folder})"
            self.world_box.addItem(label, w.folder)
        if s.join_world and self.world_box.findData(s.join_world) < 0:
            self.world_box.addItem(f"{s.join_world} (not found)", s.join_world)
        self.world_box.setCurrentIndex(max(self.world_box.findData(s.join_world), 0))
        self.server_box = QComboBox()
        self.server_box.setEditable(True)
        self.server_box.setMinimumContentsLength(18)
        self.server_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.server_box.lineEdit().setPlaceholderText("play.example.net")
        try:
            known = serverlib.load(inst)
        except (OSError, ValueError):
            known = []
        for srv in known:
            self.server_box.addItem(f"{srv.name} · {srv.address}" if srv.name else srv.address, srv.address)
        i = self.server_box.findData(s.join_server)
        if i >= 0:
            self.server_box.setCurrentIndex(i)
        else:
            self.server_box.setEditText(s.join_server)
        world_row = QHBoxLayout()
        world_row.addWidget(self.join_world_radio)
        world_row.addWidget(self.world_box, 1)
        server_row = QHBoxLayout()
        server_row.addWidget(self.join_server_radio)
        server_row.addWidget(self.server_box, 1)
        {"": self.join_title, "world": self.join_world_radio, "server": self.join_server_radio}[s.join].setChecked(True)
        if not found:
            self.join_world_radio.setEnabled(s.join == "world")
            self.world_box.setEnabled(False)
            if self.world_box.count() == 0:
                self.world_box.addItem("No worlds yet")
        self.join_group.idToggled.connect(lambda *_: self._update())
        join_note = _muted("Minecraft goes straight into it. Opening a world needs Minecraft 1.20 or newer; servers "
                           "work in any version. To go in just once, use ▶ Play or ▶ Join in the Worlds tab.")

        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(8)
        for item in body + ["gap", _section("Java"), self.java_own, self.java_box,
                            "gap", _section("Memory"), self.mem_own, self.mem_box,
                            "gap", _section("Game window"), self.window_default, self.window_box,
                            "gap", _section("Commands"), self.cmd_on, self.cmd_box,
                            "gap", _section("Account"), self.account, account_note,
                            "gap", _section("When it starts, open"), self.join_title, world_row, server_row,
                            join_note]:
            if item == "gap":
                col.addSpacing(10)
            elif isinstance(item, QWidget):
                col.addWidget(item)
            else:
                col.addLayout(item)
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.error = QLabel()
        self.error.setWordWrap(True)
        from . import theme
        self.error.setStyleSheet(f"color: {theme.color('danger')};")
        self.error.hide()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("primary", True)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.reset_btn = buttons.addButton("Reset All", QDialogButtonBox.ButtonRole.ResetRole)
        self.reset_btn.setToolTip("Back to Craftd's settings for everything")
        self.reset_btn.clicked.connect(self.reset)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.resize(720, 700)
        self._update()

    @staticmethod
    def _box(content, note: QLabel | None = None) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 0, 0, 0)
        lay.setSpacing(6)
        if isinstance(content, QWidget):
            lay.addWidget(content)
        else:
            lay.addLayout(content)
        if note is not None:
            lay.addWidget(note)
        return w

    def _update(self, *_args) -> None:
        g = self.app.settings
        own_java = not self.java_own.isChecked()
        self.java_box.setEnabled(own_java)
        if not own_java:
            self.java_note.setText(f"Craftd's: {g.java_path or 'Automatic'}" +
                                   (f" · arguments: {g.jvm_args}" if g.jvm_args.strip() else ""))
        else:
            self.java_note.setText("Leave Java empty to use Mojang's Java for this version (recommended).")
        own_mem = not self.mem_own.isChecked()
        self.mem_box.setEnabled(own_mem)
        if own_mem:
            self.min_mem.setMaximum(self.max_mem.value())
            from ..launch import system_memory_mb
            total = system_memory_mb()
            text = f"This instance can use up to {self.max_mem.value() / 1024:g} GB."
            if total:
                text += f" This computer has {total / 1024:.0f} GB."
                if self.max_mem.value() > total * 0.75:
                    text += " That leaves too little for everything else: try less."
            self.mem_note.setText(text)
        else:
            self.mem_note.setText(f"Craftd's: up to {g.max_memory_mb / 1024:g} GB (Settings → Memory).")
        self.window_box.setEnabled(not self.window_default.isChecked())
        self.cmd_box.setEnabled(self.cmd_on.isChecked())
        self.world_box.setEnabled(self.join_world_radio.isChecked() and self.join_world_radio.isEnabled() and
                                  self.world_box.itemData(0) is not None)
        self.server_box.setEnabled(self.join_server_radio.isChecked())

    def _pick_java(self) -> None:
        name = "Java (java.exe javaw.exe)" if sys.platform.startswith("win") else "Java (java)"
        path, _ = QFileDialog.getOpenFileName(self, "Choose Java", self.java_path.text() or str(Path.home()), name)
        if path:
            self.java_path.setText(path)

    def _preset_chosen(self, index: int) -> None:
        size = self.size_preset.itemData(index)
        if size:
            w, h = (int(n) for n in size.split("x"))
            self.width_box.setValue(w)
            self.height_box.setValue(h)

    def _match_preset(self, *_args) -> None:
        i = self.size_preset.findData(f"{self.width_box.value()}x{self.height_box.value()}")
        self.size_preset.setCurrentIndex(max(i, 0))

    def server_address(self) -> str:
        text = self.server_box.currentText().strip()
        i = self.server_box.findText(text)
        if i >= 0 and self.server_box.itemData(i):
            return self.server_box.itemData(i)
        return serverlib.clean_address(text)

    def current(self) -> InstanceSettings:
        """What's on screen, as settings."""
        join = {0: "", 1: "world", 2: "server"}[self.join_group.checkedId()] if self.join_group.checkedId() >= 0 else ""
        return InstanceSettings(
            java=not self.java_own.isChecked(), java_path=self.java_path.text().strip(),
            jvm_args=self.jvm_args.text().strip(),
            memory=not self.mem_own.isChecked(), max_memory_mb=self.max_mem.value(),
            min_memory_mb=min(self.min_mem.value(), self.max_mem.value()),
            window=not self.window_default.isChecked(), width=self.width_box.value(), height=self.height_box.value(),
            commands=self.cmd_on.isChecked(), pre_launch=self.pre_launch.text().strip(),
            post_exit=self.post_exit.text().strip(),
            account=self.account.currentData() or "",
            join=join, join_world=self.world_box.currentData() or "" if join == "world" else self.original.join_world,
            join_server=self.server_address() if join == "server" else self.original.join_server)

    def problem(self, s: InstanceSettings) -> str | None:
        if s.java and s.java_path and not Path(s.java_path).expanduser().is_file():
            return f"That Java isn't there: {s.java_path}"
        if s.java and s.jvm_args:
            import shlex
            try:
                shlex.split(s.jvm_args, posix=not sys.platform.startswith("win"))
            except ValueError as exc:
                return f"The Java arguments have a problem: {exc}"
        if s.commands and not (s.pre_launch or s.post_exit):
            return "Type a command to run, or turn off “Run commands for this instance”."
        if s.join == "world" and not s.join_world:
            return "Pick a world to open, or choose the title screen."
        if s.join == "server" and not s.join_server:
            return "Type the server's address, or choose the title screen."
        return None

    def reset(self) -> None:
        self.java_own.setChecked(True)
        self.mem_own.setChecked(True)
        self.window_default.setChecked(True)
        self.cmd_on.setChecked(False)
        self.account.setCurrentIndex(0)
        self.join_title.setChecked(True)
        self._update()

    def _save(self) -> None:
        s = self.current()
        why = self.problem(s)
        if why:
            self.error.setText(why)
            self.error.show()
            return
        store = self.app.instance_settings
        if s.is_default and self.inst.kind != "prism":  # nothing of its own (Prism ones keep it: see set())
            store.forget(self.inst.id)
        elif s != self.original or self.inst.id not in store.entries:
            store.set(self.inst.id, s)
        self.accept()
