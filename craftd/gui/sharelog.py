"""Share Log… (1.9.0): shows exactly what will be uploaded to mclo.gs, then gives the link."""

from __future__ import annotations

import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QTextOption
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout

from ..core import Craftd
from ..logshare import SharedLog, fit, hide
from . import theme
from .widgets import room_for_everything
from .workers import Runner, discard


def _label(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


class ShareLogDialog(QDialog):
    def __init__(self, app: Craftd, text: str, parent=None):
        super().__init__(parent)
        self.app = app
        self.shared: SharedLog | None = None
        self.gone = False  # the window was closed
        self.runner = Runner(lambda _text: None, self._failed)
        secrets = [t for a in app.accounts.accounts for t in (a.mc_token, a.refresh_token)]
        self.content = fit(hide(fit(text), secrets))  # cut first: hiding in a huge log takes a while
        self.setWindowTitle("Share Log")
        self.setMinimumWidth(700)
        self.heading = _label("Share this log", "DialogTitle")
        self.about = _label("Craftd uploads the log to mclo.gs, a free site for Minecraft logs, and gives you a link. Anyone "
                            "with the link can read it.", "Muted")
        self.hidden_title = QLabel("HIDDEN BEFORE UPLOADING")
        self.hidden_title.setObjectName("SectionLabel")
        who = "Windows user name" if sys.platform.startswith("win") else "user name"
        self.hidden = _label(f"Your {who} in folder names · IP addresses · Sign-in details")
        self.preview = QPlainTextEdit(self.content)
        self.preview.setReadOnly(True)
        self.preview.setFont(theme.mono_font())
        self.preview.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.preview.setMinimumHeight(self.preview.fontMetrics().height() * 9)
        self.preview.setToolTip("This is everything that's uploaded")
        self.link = QLineEdit()
        self.link.setReadOnly(True)
        self.status = _label("", "Muted")

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        self.delete_btn = QPushButton("Delete From Site")
        self.delete_btn.clicked.connect(self.delete)
        self.open_btn = QPushButton("Open")
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.shared.url)) if self.shared else None)
        self.copy_btn = QPushButton("Copy Again")
        self.copy_btn.clicked.connect(self.copy)
        self.upload_btn = QPushButton("Upload and Copy Link")
        self.upload_btn.setProperty("primary", True)
        self.upload_btn.clicked.connect(self.upload)
        self.done_btn = QPushButton("Done")
        self.done_btn.setProperty("primary", True)
        self.done_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.delete_btn)
        buttons.addStretch(1)
        for b in (self.open_btn, self.copy_btn, self.upload_btn, self.done_btn):
            buttons.addWidget(b)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        for w in (self.heading, self.about, self.hidden_title, self.hidden):
            layout.addWidget(w)
        layout.addWidget(self.preview, 1)
        for w in (self.link, self.status):
            layout.addWidget(w)
        layout.addLayout(buttons)
        self._show_step()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        room_for_everything(self, 700)

    def _show_step(self, message: str = "") -> None:
        """Before uploading: what goes up. After: the link."""
        up = self.shared is not None
        for w in (self.hidden_title, self.hidden, self.preview, self.cancel_btn, self.upload_btn):
            w.setVisible(not up)
        for w in (self.link, self.open_btn, self.copy_btn, self.done_btn):
            w.setVisible(up)
        self.delete_btn.setVisible(up and bool(self.shared.token))
        self.status.setText(message)
        self.status.setVisible(bool(message))
        for b in (self.upload_btn, self.delete_btn, self.open_btn, self.copy_btn):
            b.setEnabled(True)

    # ---- uploading -----------------------------------------------------------------------------------------------------
    def upload(self) -> None:
        self.upload_btn.setEnabled(False)
        self.status.setText("Uploading…")
        self.status.show()
        self.runner.run(lambda _p: self.app.log_share.upload(self.content), on_done=self._uploaded,
                        on_error=self._failed, progress=lambda _t: None)

    def _uploaded(self, shared: SharedLog) -> None:
        if self.gone:  # cancelled while it was on its way: take it back
            if shared.token:
                self.runner.run(lambda _p: self.app.log_share.delete(shared), on_error=lambda _m: None,
                                progress=lambda _t: None)
            return
        self.shared = shared
        self.link.setText(shared.url)
        self.heading.setText("Link copied")
        self.about.setText("Paste it into Discord or a bug report. The site deletes the log 90 days after someone last opened "
                           "it, or you can delete it now." if shared.token else
                           "Paste it into Discord or a bug report. The site deletes the log 90 days after someone last opened it.")
        self._show_step()
        self.copy()
        self.resize(self.width(), 10)  # shorter now: there's no preview anymore
        room_for_everything(self, 700)
        self.done_btn.setFocus()

    def _failed(self, message: str) -> None:
        if self.gone:
            return
        self._show_step(message)

    def copy(self) -> None:
        if self.shared:
            QGuiApplication.clipboard().setText(self.shared.url)

    def delete(self) -> None:
        shared = self.shared
        self.delete_btn.setEnabled(False)

        def deleted(_nothing) -> None:
            if self.gone:
                return
            self.heading.setText("Log deleted")
            self.about.setText("The link doesn't work anymore.")
            self.shared = None
            for w in (self.link, self.delete_btn, self.open_btn, self.copy_btn, self.status):
                w.hide()
        self.runner.run(lambda _p: self.app.log_share.delete(shared), on_done=deleted, on_error=self._failed,
                        progress=lambda _t: None)

    def done(self, result: int) -> None:
        self.gone = True
        super().done(result)


def share(app: Craftd, text: str, parent) -> ShareLogDialog:
    dlg = ShareLogDialog(app, text, parent)
    dlg.finished.connect(lambda _r: discard(dlg, dlg.runner))
    dlg.open()
    return dlg
