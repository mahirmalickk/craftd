"""Update Modpack… (1.6.4): pick a newer version, read what changed, see what the update will do, update."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QTextBrowser, QVBoxLayout)

from .. import packupdate
from ..core import Craftd
from ..instances import Instance
from .widgets import can_minimize
from .workers import Runner

MAX_NAMES = 8


def _muted(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def _names(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_NAMES])
    return shown + (f" and {len(items) - MAX_NAMES} more" if len(items) > MAX_NAMES else "")


class _Steps(QObject):
    moved = Signal(int, int)


class UpdateModpackDialog(QDialog):
    def __init__(self, app: Craftd, runner: Runner, inst: Instance, rec: packupdate.PackRecord, running: bool = False,
                 parent=None):
        super().__init__(parent)
        self.app, self.runner, self.inst, self.rec = app, runner, inst, rec
        self.running = running
        self.versions: list[dict] = []
        self.plan: packupdate.UpdatePlan | None = None
        self.updated: Instance | None = None
        self.cancel = threading.Event()
        self.busy = False
        self._ticket = 0
        self.cache = app.home / "cache" / "modpacks"
        self.setWindowTitle(f"Update Modpack: {inst.name}")
        can_minimize(self)
        self.setMinimumWidth(680)

        self.heading = QLabel(f"Update {rec.name}")
        self.heading.setObjectName("DialogTitle")
        self.heading.setWordWrap(True)
        self.installed = _muted(self._installed_text())
        self.version = QComboBox()
        self.version.currentIndexChanged.connect(self._version_changed)
        self.version.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(QLabel("Update to"))
        row.addWidget(self.version, 1)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(True)
        self.log.setMinimumHeight(140)
        self.changes_title = QLabel("WHAT CHANGES")
        self.changes_title.setObjectName("SectionLabel")
        self.changes = _muted("")
        self.changes.setTextFormat(Qt.TextFormat.PlainText)
        self.bar = QProgressBar()
        self.bar.setObjectName("DownloadBar")
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(True)
        self.bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar.hide()
        self.steps = _Steps(self)
        self.steps.moved.connect(self._step)
        self.on_cf = rec.project_id.startswith("cf:")
        site = "CurseForge" if self.on_cf else "Modrinth"
        self.status = _muted(f"Checking {site} for newer versions…")

        self.buttons = QDialogButtonBox()
        self.page_btn = QPushButton(f"View on {site}")
        self.page_url = "" if self.on_cf else f"https://modrinth.com/modpack/{rec.project_id}"
        self.page_btn.clicked.connect(self._open_page)
        self.buttons.addButton(self.page_btn, QDialogButtonBox.ButtonRole.HelpRole)
        self.update_btn = self.buttons.addButton("Update", QDialogButtonBox.ButtonRole.AcceptRole)
        self.update_btn.setProperty("primary", True)
        self.update_btn.setEnabled(False)
        self.update_btn.clicked.connect(self.start_update)
        self.cancel_btn = self.buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.cancel_btn.clicked.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(self.installed)
        layout.addLayout(row)
        layout.addWidget(self.log, 1)
        layout.addWidget(self.changes_title)
        layout.addWidget(self.changes)
        layout.addWidget(self.bar)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)
        self.resize(780, 700)
        self.changes_title.hide()
        self.runner.run(lambda _p: packupdate.newer_versions(app.client, rec), on_done=self._got_versions,
                        on_error=self._failed)

    def _open_page(self) -> None:
        url = self.page_url
        if not url and self.on_cf:  # the modpack's page: its versions carry it ("…/files/123" → the project)
            found = next((v.get("page_url") for v in self.versions if v.get("page_url")), "")
            url = found.split("/files/")[0] if found else ""
        if not url and self.on_cf:
            url = f"https://www.curseforge.com/projects/{self.rec.project_id[3:]}"
        QDesktopServices.openUrl(QUrl(url))

    # ---- choosing a version ----------------------------------------------------------------------------------
    def _got_versions(self, result) -> None:
        newer, installed = result
        self.versions = newer
        if installed and installed.get("page_url"):
            self.page_url = installed["page_url"].split("/files/")[0]
        if installed:
            self.installed.setText(self._installed_text((installed.get("date_published") or "")[:10]))
        if not newer:
            self.status.setText(f"You have the newest version of {self.rec.name}.")
            self.log.setMarkdown("")
            self.log.hide()
            self.cancel_btn.setText("Close")
            return
        self.version.blockSignals(True)
        for v in newer:
            games = ", ".join(v.get("game_versions") or [])
            date = (v.get("date_published") or "")[:10]
            self.version.addItem(f"{v.get('version_number') or v.get('name')} · Minecraft {games} · {date}", v["id"])
        self.version.setCurrentIndex(0)
        self.version.blockSignals(False)
        self.version.setEnabled(True)
        self._version_changed()

    def _installed_text(self, date: str = "") -> str:
        what = f"{self.rec.name} {self.rec.version or '(version unknown)'}" + (f", released {date}" if date else "")
        if self.inst.name == self.rec.name:
            return f"Installed: {what}."
        return f"{self.inst.name} has {what}."

    def target(self) -> dict | None:
        i = self.version.currentIndex()
        return self.versions[i] if 0 <= i < len(self.versions) else None

    def _version_changed(self, *_args) -> None:
        target = self.target()
        if not target:
            return
        if self.on_cf:
            self.log.setMarkdown("*Loading the changelog from CurseForge…*")
        else:
            self.log.setMarkdown(packupdate.changelog(self.versions, target))
        self.plan = None
        self.update_btn.setEnabled(False)
        self.changes_title.hide()
        self.changes.clear()
        self.status.setText("Working out what the update changes…")
        self._ticket += 1
        ticket, app, inst, rec = self._ticket, self.app, self.inst, self.rec

        versions, on_cf = list(self.versions), self.on_cf

        def work(progress):
            log = packupdate.changelog(versions, target, app.client) if on_cf else None
            progress(f"Downloading {target.get('version_number')}'s modpack file…")
            pack = packupdate.download_pack(app.client, target, self.cache)
            return packupdate.plan(inst, rec, pack, app.client), log

        def planned(result):
            up, log = result
            if log is not None and ticket == self._ticket:
                self.log.setMarkdown(log)
            self._planned(ticket, up)

        self.runner.run(work, on_done=planned, on_error=self._failed,
                        progress=lambda text: ticket == self._ticket and self.status.setText(text))

    def _planned(self, ticket: int, up: packupdate.UpdatePlan) -> None:
        if ticket != self._ticket:
            return  # another version was picked meanwhile
        self.plan = up
        text = " · ".join(up.summary()) or "Nothing: the files already match this version."
        if up.kept_changed:
            text += f"\nKept as yours: {_names(up.kept_changed)}"
        if up.yours:
            text += f"\nYour mods: {_names(up.yours)}"
        self.changes_title.show()
        self.changes.setText(text)
        self._fit()
        if self.running:
            self.status.setText("Close the game first: Craftd can't change the files while it's running.")
        elif up.nothing_to_do:
            self.status.setText("Nothing to download.")
            self.update_btn.setEnabled(True)
        else:
            note = "Everything it replaces or removes is copied to the instance's craftd-update-backup folder first."
            if up.game_change and self.app.settings.backup_worlds_on_version_change:
                note += " Your worlds are backed up too, since the Minecraft version changes."
            self.status.setText(note)
            self.update_btn.setEnabled(True)

    # ---- updating --------------------------------------------------------------------------------------------
    def start_update(self) -> None:
        up, target = self.plan, self.target()
        if up is None or target is None or self.busy:
            return
        self.busy = True
        self.update_btn.setEnabled(False)
        self.version.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, 0)
        app, inst, rec, cancel, step = self.app, self.inst, self.rec, self.cancel, self.steps.moved.emit

        def worlds_first():
            if app.settings.backup_worlds_on_version_change:
                from .. import worlds
                worlds.backup_all(inst, f"before {rec.name} {target.get('version_number', '')}".strip())

        def work(progress):
            return packupdate.apply(inst, rec, up, app.client, app.manager, target, progress, step=step,
                                    cancel=cancel, before_version_change=worlds_first)

        self.runner.run(work, on_done=self._updated, on_error=self._failed, progress=self._progress)

    def _fit(self) -> None:
        """Grow (up to the screen) when the text below the changelog needs more room."""
        self.layout().activate()
        want = self.layout().minimumSize().height() + 40
        screen = self.screen().availableGeometry().height() if self.screen() else 900
        if self.height() < want:
            self.resize(self.width(), min(want, screen - 60))

    def _progress(self, text: str) -> None:
        if not self.cancel.is_set():
            self.status.setText(text)

    def _step(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done if total else 1)
        self.bar.setFormat(f"{done} of {total} files" if total else "%p%")

    def _updated(self, inst: Instance) -> None:
        self.busy = False
        self.updated = inst
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.bar.setFormat("Done")
        target = self.target() or {}
        self.heading.setText(f"Updated to {self.rec.name} {target.get('version_number', '')}".strip())
        self.app.notify("installs", f"Updated {inst.name}", "It's ready to play.")
        self.status.setText("Done. The old files are in the instance's craftd-update-backup folder if you need them.")
        self.cancel_btn.hide()
        self.update_btn.setText("Done")
        self.update_btn.setEnabled(True)
        self.update_btn.clicked.disconnect()
        self.update_btn.clicked.connect(self.accept)
        if self.plan is not None and self.plan.manual:
            from .manualdl import offer
            self.status.setText(self.status.text() + f" {len(self.plan.manual)} file(s) must be downloaded from "
                                "CurseForge's website: the window that opened shows which.")
            offer(self, self.plan.manual)

    def _failed(self, message: str) -> None:
        self.busy = False
        if self.cancel.is_set():
            return
        self.bar.hide()
        self.status.setText(f"Couldn't update: {message}")
        self.version.setEnabled(bool(self.versions))
        self.update_btn.setEnabled(self.plan is not None and not self.running)

    def reject(self) -> None:
        if self.busy:
            self.cancel.set()  # stops before the next download; nothing in the instance has changed yet
        super().reject()
