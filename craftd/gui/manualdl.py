"""Download from CurseForge (1.7.0): files whose authors only allow downloads from the CurseForge website.

Craftd never downloads these itself. Each row opens the file's page; the user downloads it there, and Craftd picks
it up from the Downloads folder by itself (checking its SHA-1), or from a file they pick or drop on the window.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QLabel, QMessageBox, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..manual import ManualFile, add_file, pick_up


def download_folders() -> list[Path]:
    folders = []
    loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    for p in (Path(loc) if loc else None, Path.home() / "Downloads"):
        if p and p.is_dir() and p not in folders:
            folders.append(p)
    return folders


class ManualDownloadsDialog(QDialog):
    def __init__(self, items: list[ManualFile], parent=None, on_added: Callable[[ManualFile], None] | None = None,
                 folders: list[Path] | None = None):
        super().__init__(parent)
        self.items, self.on_added = items, on_added
        self.folders = folders if folders is not None else download_folders()
        self.setWindowTitle("Download from CurseForge")
        self.setAcceptDrops(True)
        title = QLabel("Download from CurseForge")
        title.setObjectName("DialogTitle")
        where = self.folders[0] if self.folders else "your Downloads folder"
        one = len(items) == 1
        intro = QLabel((f"The author of {items[0].title} only allows downloads from the CurseForge website. Open its "
                        f"page and download the file there: Craftd picks it up from {where} by itself. You can also "
                        f"drop the file on this window." if one else
                        f"The authors of these {len(items)} files only allow downloads from the CurseForge website. "
                        f"Open each page and download the file there: Craftd picks them up from {where} by itself. "
                        f"You can also drop the files on this window."))
        intro.setWordWrap(True)
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setColumnStretch(0, 1)
        grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        grid.setVerticalSpacing(10)
        self.status: dict[int, QLabel] = {}
        self.open_btns: dict[int, QPushButton] = {}
        for row, item in enumerate(items):
            name = QLabel(f"{item.title}\n{item.filename}")
            name.setWordWrap(True)
            status = QLabel()
            btn = QPushButton("Open Page ↗")
            btn.setToolTip(item.page_url)
            btn.clicked.connect(lambda _=False, it=item: self.open_page(it))
            grid.addWidget(name, row, 0)
            grid.addWidget(status, row, 1)
            grid.addWidget(btn, row, 2)
            self.status[row], self.open_btns[row] = status, btn
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(grid_host)
        buttons = QDialogButtonBox()
        self.all_btn = buttons.addButton("Open All Pages", QDialogButtonBox.ButtonRole.ActionRole)
        self.all_btn.clicked.connect(self.open_all)
        self.add_btn = buttons.addButton("Add File…", QDialogButtonBox.ButtonRole.ActionRole)
        self.add_btn.clicked.connect(self.pick_file)
        self.close_btn = buttons.addButton(QDialogButtonBox.StandardButton.Close)
        self.close_btn.clicked.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(intro)
        layout.addWidget(scroll, 1)
        layout.addWidget(buttons)
        self.resize(640, min(260 + 56 * len(items), 560))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.scan)
        self.timer.start(2000)
        self.refresh()

    @property
    def remaining(self) -> list[ManualFile]:
        return [i for i in self.items if not i.done]

    def refresh(self) -> None:
        for row, item in enumerate(self.items):
            self.status[row].setText("✓ Added" if item.done else "Waiting…")
            self.open_btns[row].setEnabled(not item.done)
        left = len(self.remaining)
        self.all_btn.setEnabled(left > 0)
        self.close_btn.setText("Done" if not left else "Close")
        if not left:
            self.timer.stop()

    def _couldnt(self, exc: Exception) -> None:
        """A world's zip that can't be unpacked: say so once, and stop looking for it."""
        self.timer.stop()
        QMessageBox.warning(self, "Craftd", f"Couldn't add it: {exc}")

    def _added(self, items: list[ManualFile]) -> None:
        for item in items:
            if self.on_added:
                self.on_added(item)
        if items:
            self.refresh()

    def scan(self) -> None:
        try:
            self._added(pick_up(self.items, self.folders))
        except (OSError, ValueError) as exc:
            self._couldnt(exc)

    def open_page(self, item: ManualFile) -> None:
        if item.page_url:
            QDesktopServices.openUrl(QUrl(item.page_url))

    def open_all(self) -> None:
        for item in self.remaining:
            self.open_page(item)

    def add_paths(self, paths) -> list[ManualFile]:
        try:
            added = [a for a in (add_file(self.items, Path(p)) for p in paths) if a]
        except (OSError, ValueError) as exc:
            self._couldnt(exc)
            return []
        self._added(added)
        return added

    def pick_file(self) -> None:
        start = str(self.folders[0]) if self.folders else ""
        paths, _ = QFileDialog.getOpenFileNames(self, "Add the downloaded files", start,
                                                "Mods and packs (*.jar *.zip);;All files (*)")
        if paths and not self.add_paths(paths):
            QMessageBox.information(self, "Craftd", "That isn't one of the files on this list.")

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        self.add_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])


def offer(parent, items: list[ManualFile], on_added=None) -> None:
    """Show the window if there's anything to download by hand (non-blocking)."""
    if not items:
        return
    host = parent  # the main window: the window that asked may close (a finished install) while this stays open
    while host.parentWidget() is not None:
        host = host.parentWidget()
    dlg = ManualDownloadsDialog(items, host, on_added=on_added)
    dlg.setModal(False)
    dlg.show()
    dlg.raise_()
    parent._manual_dialog = dlg  # the newest one, for tests
    if not hasattr(host, "_manual_dialogs"):
        host._manual_dialogs = []
    host._manual_dialogs.append(dlg)  # keep it alive
