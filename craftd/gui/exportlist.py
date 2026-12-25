"""Export Mod List… (1.6.4): pick a format, see the list, copy it or save it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QVBoxLayout)

from ..core import Craftd
from ..instances import Instance
from ..modlist_export import EXTENSIONS, FORMATS, ListOptions, render
from ..mods import LocalMod
from . import theme
from .widgets import flow_row


class ExportModListDialog(QDialog):
    def __init__(self, app: Craftd, inst: Instance, mods: list[LocalMod], parent=None):
        super().__init__(parent)
        self.app, self.inst, self.mods = app, inst, mods
        self.setWindowTitle(f"Export Mod List: {inst.name}")
        title = QLabel(f"Export Mod List: {inst.name}")
        title.setObjectName("DialogTitle")
        title.setWordWrap(True)
        self.fmt = QComboBox()
        for key, label in FORMATS.items():
            self.fmt.addItem(label, key)
        self.fmt.setCurrentIndex(self.fmt.findData("markdown"))  # pastes nicely into Discord
        self.versions = QCheckBox("Versions")
        self.versions.setChecked(True)
        self.files = QCheckBox("File names")
        self.links = QCheckBox("Modrinth links")
        self.links.setChecked(True)
        self.off = QCheckBox("Turned-off mods")
        off_count = sum(not m.enabled for m in mods)
        self.off.setEnabled(off_count > 0)
        self.off.setToolTip(f"{off_count} mod(s) are turned off" if off_count else "No mods are turned off")
        for w in (self.versions, self.files, self.links, self.off):
            w.toggled.connect(self.refresh)
        self.fmt.currentIndexChanged.connect(self.refresh)
        row = QHBoxLayout()
        row.addWidget(QLabel("Format"))
        row.addWidget(self.fmt, 1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(theme.mono_font())
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        buttons = QDialogButtonBox()
        self.copy_btn = buttons.addButton("Copy", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_btn.setProperty("primary", True)
        self.copy_btn.clicked.connect(self.copy)
        self.save_btn = buttons.addButton("Save As…", QDialogButtonBox.ButtonRole.ActionRole)
        self.save_btn.clicked.connect(self.save)
        close = buttons.addButton(QDialogButtonBox.StandardButton.Close)
        close.clicked.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(row)
        layout.addWidget(flow_row(self.versions, self.files, self.links, self.off))
        layout.addWidget(self.preview, 1)
        layout.addWidget(buttons)
        self.resize(720, 560)
        self.refresh()

    def options(self) -> ListOptions:
        return ListOptions(fmt=self.fmt.currentData(), versions=self.versions.isChecked(),
                           files=self.files.isChecked(), links=self.links.isChecked(),
                           turned_off=self.off.isChecked())

    def text(self) -> str:
        return render(self.inst, self.mods, self.options())

    def refresh(self, *_args) -> None:
        self.preview.setPlainText(self.text())

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text())
        self.copy_btn.setText("Copied")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("Copy"))

    def save(self) -> None:
        ext = EXTENSIONS[self.fmt.currentData()]
        from ..launchers import folder_name
        start = Path.home() / f"{folder_name(self.inst.name, Path('/nonexistent'))} mods.{ext}"
        path, _ = QFileDialog.getSaveFileName(self, "Save the mod list", str(start), f"{ext.upper()} (*.{ext})")
        if not path:
            return
        dest = Path(path if path.lower().endswith(f".{ext}") else f"{path}.{ext}")
        try:
            dest.write_text(self.text(), encoding="utf-8")
        except OSError as exc:
            self.preview.setPlainText(f"Couldn't save it: {exc}")
            return
        self.save_btn.setText("Saved")
        QTimer.singleShot(1500, lambda: self.save_btn.setText("Save As…"))
