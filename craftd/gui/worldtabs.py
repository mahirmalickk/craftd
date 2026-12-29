"""The Worlds (with the server list), Screenshots and Notes tabs (1.6.2), shown for the selected instance like the others.

Each loads the first time it's shown for an instance (scanning worlds or making thumbnails can take a moment).
Changing a world or the server list waits while that instance's game is running: Minecraft has them open.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QFile, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import screenshots as shotlib
from .. import servers as serverlib
from .. import worlds as worldlib
from ..activity import when
from ..core import Craftd
from ..extras import human_size
from ..instances import Instance
from .tabs import show_in_folder
from .workers import Runner
from .widgets import flow_row

PATH_ROLE = Qt.ItemDataRole.UserRole + 60


def _open(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("SectionLabel")
    return label


def _muted(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


def _tree(headers: list[str]) -> QTreeWidget:
    t = QTreeWidget()
    t.setHeaderLabels(headers)
    t.setRootIsDecorated(False)
    t.setUniformRowHeights(True)
    t.setAlternatingRowColors(False)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setIconSize(QSize(32, 32))
    t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    h = t.header()
    h.setStretchLastSection(True)  # spare room goes to the end, so names never get squeezed out
    for col in range(len(headers)):
        h.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
    _fit(t)
    return t


def _fit(t: QTreeWidget) -> None:
    """Each column as wide as its contents plus a gap, so neighbours don't run together. Names get at least 180 px;
    a narrow window scrolls sideways instead of cutting them short."""
    for col in range(t.columnCount() - 1):
        t.resizeColumnToContents(col)
        t.setColumnWidth(col, max(t.columnWidth(col) + 22, 180 if col == 0 else 0))


class _Lazy(QWidget):
    """Loads for an instance the first time the tab is shown (and again when asked)."""

    def __init__(self, app: Craftd, runner: Runner, is_running: Callable[[Instance], bool]):
        super().__init__()
        self.app, self.runner, self.is_running = app, runner, is_running
        self.inst: Instance | None = None
        self.loaded_for: str | None = None

    def set_instance(self, inst: Instance | None) -> None:
        self.inst = inst
        self.loaded_for = None
        self.clear()
        if inst and self.isVisible():
            self.reload()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.inst and self.loaded_for != self.inst.id:
            self.reload()

    def running(self) -> bool:
        return bool(self.inst) and self.is_running(self.inst)

    def clear(self) -> None:
        pass

    def reload(self) -> None:
        self.loaded_for = self.inst.id if self.inst else None

    def games_changed(self) -> None:
        """A game started or closed: what's allowed may have changed."""


# ====================================================================================================
class WorldsTab(_Lazy):
    """The instance's worlds (back up, restore, copy, rename, delete) and its multiplayer server list."""

    added_elsewhere = Signal()  # mods or packs were added from the Add worlds window

    def __init__(self, app: Craftd, runner: Runner, is_running: Callable[[Instance], bool]):
        super().__init__(app, runner, is_running)
        self.worlds: list[worldlib.World] = []
        self.servers: list[serverlib.Server] = []
        self.servers_error = ""
        self.play: Callable[[Instance, tuple[str, str]], None] | None = None  # launch straight into a world/server

        # ---- worlds
        self.count = _muted()
        self.saves_btn = QPushButton("Open Folder")
        self.saves_btn.setToolTip("Open this instance's saves folder")
        self.saves_btn.clicked.connect(self.open_saves)
        self.backups_btn = QPushButton("Backups…")
        self.backups_btn.setToolTip("Every backup of this instance's worlds: restore one, or tidy them up")
        self.backups_btn.clicked.connect(lambda: self.show_backups(None))
        self.add_btn = QPushButton("+ Add World…")
        self.add_btn.setToolTip("Get a world from CurseForge, or add one from a zip on your computer")
        self.add_btn.clicked.connect(self.add_world)
        head = QHBoxLayout()
        head.addWidget(_heading("Worlds"))
        head.addWidget(self.count)
        head.addStretch(1)
        self.count.setWordWrap(False)
        head.addWidget(flow_row(self.add_btn, self.backups_btn, self.saves_btn, right=True))
        self.table = _tree(["World", "Mode", "Version", "Last played", "Size"])
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.table.itemDoubleClicked.connect(lambda *_: self.open_world_folder())
        self.table.customContextMenuRequested.connect(self._world_menu)
        self.empty = _muted("No worlds yet. Worlds you make in this instance show up here.")
        self.play_btn = QPushButton("▶ Play")
        self.play_btn.setProperty("primary", True)
        self.play_btn.setToolTip("Launch this instance straight into this world (Minecraft 1.20 or newer)")
        self.play_btn.clicked.connect(self.play_selected)
        self.backup_btn = QPushButton("Back Up")
        self.backup_btn.setToolTip("Zip this world into the backups folder (like Minecraft's \"Make Backup\")")
        self.backup_btn.clicked.connect(self.backup_selected)
        self.copy_btn = QPushButton("Copy…")
        self.copy_btn.clicked.connect(self.copy_selected)
        self.rename_btn = QPushButton("Rename…")
        self.rename_btn.clicked.connect(self.rename_selected)
        self.delete_btn = QPushButton("Delete…")
        self.delete_btn.clicked.connect(self.delete_selected)
        self.folder_btn = QPushButton("Show in Folder")
        self.folder_btn.clicked.connect(self.open_world_folder)
        row = flow_row(self.play_btn, self.backup_btn, self.copy_btn, self.rename_btn, self.delete_btn, self.folder_btn)
        self.running_note = _muted("This instance's game is running, so changing its worlds and servers waits until "
                                   "it closes. Backing up works now.")
        self.running_note.hide()

        # ---- servers
        self.add_server_btn = QPushButton("+ Add Server…")
        self.add_server_btn.clicked.connect(self.add_server)
        shead = QHBoxLayout()
        shead.addWidget(_heading("Servers"))
        shead.addStretch(1)
        shead.addWidget(self.add_server_btn)
        self.server_table = _tree(["Server", "Address", "Server resource packs"])
        self.server_table.itemSelectionChanged.connect(self.update_buttons)
        self.server_table.itemDoubleClicked.connect(lambda *_: self.edit_server())
        self.server_table.customContextMenuRequested.connect(self._server_menu)
        self.server_empty = _muted("No servers yet. Add one here, or in Minecraft's Multiplayer screen.")
        self.join_btn = QPushButton("▶ Join")
        self.join_btn.setToolTip("Launch this instance and join this server")
        self.join_btn.clicked.connect(self.join_selected)
        self.edit_server_btn = QPushButton("Edit…")
        self.edit_server_btn.clicked.connect(self.edit_server)
        self.remove_server_btn = QPushButton("Remove")
        self.remove_server_btn.clicked.connect(self.remove_server)
        self.up_btn = QPushButton("Move Up")
        self.up_btn.clicked.connect(lambda: self.move_server(-1))
        self.down_btn = QPushButton("Move Down")
        self.down_btn.clicked.connect(lambda: self.move_server(1))
        srow = flow_row(self.join_btn, self.edit_server_btn, self.remove_server_btn, self.up_btn, self.down_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(head)
        layout.addWidget(self.running_note)
        layout.addWidget(self.table, 3)
        layout.addWidget(self.empty)
        layout.addWidget(row)
        layout.addSpacing(10)
        layout.addLayout(shead)
        layout.addWidget(self.server_table, 2)
        layout.addWidget(self.server_empty)
        layout.addWidget(srow)
        self.clear()

    # ---- loading -------------------------------------------------------------------------------------
    def clear(self) -> None:
        self.worlds, self.servers = [], []
        self.table.clear()
        self.server_table.clear()
        self.count.setText("")
        self.empty.hide()
        self.server_empty.hide()
        self.update_buttons()

    def reload(self) -> None:
        super().reload()
        inst = self.inst
        if not inst:
            return
        try:
            self.servers, self.servers_error = serverlib.load(inst), ""
        except (OSError, ValueError) as exc:
            self.servers, self.servers_error = [], str(exc)
        self._fill_servers()
        self.count.setText("Loading…")
        self.runner.run(lambda p: worldlib.scan(inst), on_done=lambda found: self._fill_worlds(inst, found),
                        progress=lambda _: None)

    def _fill_worlds(self, inst: Instance, found: list[worldlib.World]) -> None:
        if not self.inst or inst.id != self.inst.id:
            return
        keep = self.selected_world()
        self.worlds = sorted(found, key=lambda w: -(w.last_played or 0))  # last played first, like Minecraft
        self.table.clear()
        for w in self.worlds:
            item = QTreeWidgetItem([w.name, w.mode + (" · cheats" if w.cheats else ""), w.version or "?",
                                    when(w.last_played) or "", human_size(w.size)])
            item.setData(0, PATH_ROLE, str(w.path))
            if w.icon:
                pm = QPixmap(str(w.icon))
                if not pm.isNull():
                    item.setIcon(0, QIcon(pm.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.FastTransformation)))
            tip = [f"Folder: {w.folder}"]
            if w.seed is not None:
                tip.append(f"Seed: {w.seed}")
            if w.last_played:
                tip.append(f"Last played {datetime.fromtimestamp(w.last_played):%b %d, %Y %H:%M}")
            if not w.readable:
                tip.append("Its level.dat couldn't be read")
            item.setToolTip(0, "\n".join(tip))
            self.table.addTopLevelItem(item)
            if keep and w.path == keep.path:
                self.table.setCurrentItem(item)
        _fit(self.table)
        n = len(self.worlds)
        self.count.setText(f"{n} world{'' if n == 1 else 's'}" if n else "")
        self.empty.setVisible(not n)
        self.table.setVisible(bool(n))
        self.update_buttons()

    def _fill_servers(self) -> None:
        self.server_table.clear()
        blank = QPixmap(32, 32)  # servers Minecraft hasn't pinged yet have no icon: keep the rows the same height
        blank.fill(Qt.GlobalColor.transparent)
        for s in self.servers:
            item = QTreeWidgetItem([s.name, s.address, serverlib.PACKS[s.packs]])
            item.setIcon(0, QIcon(blank))
            if s.icon:
                img = QImage.fromData(s.icon)
                if not img.isNull():
                    item.setIcon(0, QIcon(QPixmap.fromImage(img).scaled(
                        32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)))
            self.server_table.addTopLevelItem(item)
        _fit(self.server_table)
        self.server_empty.setText(f"Couldn't read servers.dat: {self.servers_error}" if self.servers_error else
                                  "No servers yet. Add one here, or in Minecraft's Multiplayer screen.")
        self.server_empty.setVisible(not self.servers)
        self.server_table.setVisible(bool(self.servers))
        self.update_buttons()

    def games_changed(self) -> None:
        self.update_buttons()
        if self.inst and self.loaded_for == self.inst.id and not self.running() and self.isVisible():
            self.reload()  # the game may have made, changed or saved worlds and servers

    # ---- adding one (1.9.0) ----------------------------------------------------------------------------
    def add_world(self) -> None:
        """From CurseForge or a zip. Without a CurseForge key there's only the zip, so there's no menu."""
        if not self.inst:
            return
        if not getattr(self.app.client, "has_curseforge", False):
            self.add_world_file()
            return
        menu = QMenu(self)
        menu.addAction("Browse CurseForge…", self.browse_worlds)
        menu.addAction("From a Zip File…", self.add_world_file)
        menu.popup(self.add_btn.mapToGlobal(self.add_btn.rect().bottomLeft()))
        self._add_menu = menu

    def browse_worlds(self) -> None:
        from .browser import BrowseModsDialog
        dialog = BrowseModsDialog(self.app, self.runner, self.inst, self, kind="world")
        dialog.exec()
        if dialog.changed or dialog.packs_changed:
            self.added_elsewhere.emit()  # its other tabs add mods and packs
        self.reload()

    def add_world_file(self) -> None:
        inst = self.inst
        if not inst:
            return
        path, _ = QFileDialog.getOpenFileName(self, f"Add a world to {inst.name}", str(Path.home() / "Downloads"),
                                              "Worlds (*.zip)")
        if not path:
            return

        def done(target) -> None:
            self.runner.status(f"Added the world {target.name} to {inst.name}")
            self.reload()
        self.runner.run(lambda p: worldlib.import_world(Path(path), inst, p), on_done=done)

    def update_buttons(self) -> None:
        has, running = bool(self.inst), self.running()
        w = self.selected_world()
        self.running_note.setVisible(has and running)
        self.saves_btn.setEnabled(has)
        self.add_btn.setEnabled(has)
        self.backups_btn.setEnabled(has)
        self.play_btn.setEnabled(w is not None and not running and self.play is not None)
        self.play_btn.setVisible(self.play is not None)
        self.backup_btn.setEnabled(w is not None)
        self.copy_btn.setEnabled(w is not None)
        for b in (self.rename_btn, self.delete_btn):
            b.setEnabled(w is not None and not running)
        self.folder_btn.setEnabled(w is not None)
        s = self.server_table.currentIndex().row() if self.server_table.currentItem() else -1
        editable = has and not running and not self.servers_error
        self.join_btn.setVisible(self.play is not None)
        self.join_btn.setEnabled(has and not running and 0 <= s < len(self.servers) and self.play is not None
                                 and bool(self.servers[s].address))
        self.add_server_btn.setEnabled(editable)
        self.edit_server_btn.setEnabled(editable and s >= 0)
        self.remove_server_btn.setEnabled(editable and s >= 0)
        self.up_btn.setEnabled(editable and s > 0)
        self.down_btn.setEnabled(editable and 0 <= s < len(self.servers) - 1)

    # ---- worlds --------------------------------------------------------------------------------------
    def selected_world(self) -> worldlib.World | None:
        item = self.table.currentItem()
        if item is None or not item.isSelected():
            return None
        path = item.data(0, PATH_ROLE)
        return next((w for w in self.worlds if str(w.path) == path), None)

    def play_selected(self) -> None:
        w = self.selected_world()
        if w and self.inst and self.play and not self.running():
            self.play(self.inst, ("world", w.folder))

    def join_selected(self) -> None:
        row = self._server_row()
        if self.inst and self.play and not self.running() and 0 <= row < len(self.servers):
            self.play(self.inst, ("server", self.servers[row].address))

    def open_saves(self) -> None:
        if self.inst:
            saves = self.inst.game_dir / "saves"
            saves.mkdir(parents=True, exist_ok=True)
            _open(saves)

    def open_world_folder(self) -> None:
        w = self.selected_world()
        if w:
            show_in_folder(w.path / "level.dat")

    def _world_menu(self, pos) -> None:
        w = self.selected_world()
        if not w:
            return
        menu = QMenu(self)
        if self.play is not None:
            menu.addAction("Play This World", self.play_selected).setEnabled(not self.running())
            menu.addSeparator()
        for text, slot, ok in (("Back Up", self.backup_selected, True), ("Backups…", lambda: self.show_backups(w), True),
                               ("Copy…", self.copy_selected, True), ("Rename…", self.rename_selected, not self.running()),
                               ("Delete…", self.delete_selected, not self.running()),
                               ("Show in Folder", self.open_world_folder, True)):
            menu.addAction(text, slot).setEnabled(ok)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def backup_selected(self) -> None:
        w, inst = self.selected_world(), self.inst
        if not w or not inst:
            return
        self.backup_btn.setEnabled(False)

        def done(path):
            self.runner.status(f"Backed up {w.name}: {path.name}")
            self.update_buttons()

        def failed(msg):
            self.update_buttons()
            QMessageBox.warning(self, "Craftd", f"Couldn't back up {w.name}.\n\n{msg}")

        self.runner.run(lambda p: worldlib.backup(w, inst, progress=p), on_done=done, on_error=failed)

    def copy_selected(self) -> None:
        w, inst = self.selected_world(), self.inst
        if not w or not inst:
            return
        name, ok = QInputDialog.getText(self, "Copy World", "Name for the copy:", text=f"{w.name} copy")
        if not ok or not name.strip():
            return
        self.runner.run(lambda p: (p(f"Copying {w.name}…"), worldlib.duplicate(w, name.strip()))[1],
                        on_done=lambda _path: self.reload(),
                        on_error=lambda msg: QMessageBox.warning(self, "Craftd", f"Couldn't copy {w.name}.\n\n{msg}"))

    def rename_selected(self) -> None:
        w = self.selected_world()
        if not w or self.running():
            return
        name, ok = QInputDialog.getText(self, "Rename World", "World name (the folder stays the same):", text=w.name)
        if not ok or not name.strip() or name.strip() == w.name:
            return
        try:
            worldlib.rename(w, name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't rename {w.name}.\n\n{exc}")
            return
        self.reload()

    def delete_selected(self) -> None:
        w = self.selected_world()
        if not w or self.running():
            return
        answer = QMessageBox.question(self, "Delete World",
                                      f"Delete the world {w.name}?\n\nIt goes to the Recycle Bin, so you can still "
                                      "get it back from there. Its backups stay.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not QFile.moveToTrash(str(w.path)):
            QMessageBox.warning(self, "Craftd", f"Couldn't move {w.name} to the Recycle Bin.")
            return
        self.runner.status(f"Deleted {w.name} (it's in the Recycle Bin)")
        self.reload()

    def show_backups(self, world: worldlib.World | None) -> None:
        if not self.inst:
            return
        dlg = BackupsDialog(self, world)
        dlg.exec()
        if dlg.restored:
            self.reload()

    # ---- servers -------------------------------------------------------------------------------------
    def _server_row(self) -> int:
        item = self.server_table.currentItem()
        return self.server_table.indexOfTopLevelItem(item) if item is not None else -1

    def _server_menu(self, pos) -> None:
        if self._server_row() < 0:
            return
        menu = QMenu(self)
        if self.play is not None:
            menu.addAction("Join This Server", self.join_selected).setEnabled(self.join_btn.isEnabled())
            menu.addSeparator()
        for b in (self.edit_server_btn, self.remove_server_btn, self.up_btn, self.down_btn):
            menu.addAction(b.text(), b.click).setEnabled(b.isEnabled())
        menu.exec(self.server_table.viewport().mapToGlobal(pos))

    def _save_servers(self, select: int | None = None) -> None:
        try:
            serverlib.save(self.inst, self.servers)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't save the server list.\n\n{exc}")
        self._fill_servers()
        if select is not None and 0 <= select < self.server_table.topLevelItemCount():
            self.server_table.setCurrentItem(self.server_table.topLevelItem(select))

    def add_server(self) -> None:
        if not self.inst or self.running():
            return
        dlg = ServerDialog(self, serverlib.Server("Minecraft Server", ""))
        if dlg.exec():
            self.servers.append(dlg.server)
            self._save_servers(len(self.servers) - 1)

    def edit_server(self) -> None:
        row = self._server_row()
        if row < 0 or self.running():
            return
        dlg = ServerDialog(self, self.servers[row], editing=True)
        if dlg.exec():
            self.servers[row] = dlg.server
            self._save_servers(row)

    def remove_server(self) -> None:
        row = self._server_row()
        if row < 0 or self.running():
            return
        s = self.servers[row]
        if QMessageBox.question(self, "Remove Server", f"Remove {s.name} ({s.address}) from the server list?") \
                != QMessageBox.StandardButton.Yes:
            return
        del self.servers[row]
        self._save_servers(min(row, len(self.servers) - 1))

    def move_server(self, step: int) -> None:
        row = self._server_row()
        new = row + step
        if row < 0 or not 0 <= new < len(self.servers) or self.running():
            return
        self.servers[row], self.servers[new] = self.servers[new], self.servers[row]
        self._save_servers(new)


class ServerDialog(QDialog):
    """Add or edit a server, like Minecraft's Edit Server Info screen."""

    def __init__(self, parent, server: serverlib.Server, editing: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Edit Server" if editing else "Add Server")
        self.original = server
        self.server = server
        self.name = QLineEdit(server.name)
        self.address = QLineEdit(server.address)
        self.address.setPlaceholderText("play.example.com or 192.168.1.20:25565")
        self.packs = QComboBox()
        for key, label in serverlib.PACKS.items():
            self.packs.addItem(label, key)
        self.packs.setCurrentIndex(max(0, self.packs.findData(server.packs)))
        form = QFormLayout()
        form.addRow("Server name", self.name)
        form.addRow("Server address", self.address)
        form.addRow("Server resource packs", self.packs)
        self.error = _muted()
        self.error.hide()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("primary", True)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.error)
        lay.addWidget(buttons)
        self.resize(520, self.sizeHint().height())

    def _ok(self) -> None:
        address = serverlib.clean_address(self.address.text())
        if not address or " " in address:
            self.error.setText("Type the server's address, like play.example.com (no spaces).")
            self.error.show()
            return
        from dataclasses import replace
        self.server = replace(self.original, name=self.name.text().strip() or "Minecraft Server", address=address,
                              packs=self.packs.currentData())
        self.accept()


class BackupsDialog(QDialog):
    """An instance's world backups (Craftd's and Minecraft's own), newest first: restore, show, delete."""

    def __init__(self, tab: WorldsTab, world: worldlib.World | None):
        super().__init__(tab)
        self.tab, self.world, self.inst = tab, world, tab.inst
        self.restored = False
        self.setWindowTitle(f"Backups · {world.name}" if world else "World Backups")
        self.resize(760, 440)
        self.table = _tree(["Backup", "Made", "Kind", "Size"])
        self.table.itemSelectionChanged.connect(self._update)
        self.table.itemDoubleClicked.connect(lambda *_: self.restore())
        self.note = _muted("Restoring adds the backup as a new world next to the others (“… (restored)”). "
                           "Nothing is overwritten. Automatic backups (made before changing the Minecraft version) "
                           "keep the newest 3 of each world.")
        self.empty = _muted("No backups yet. Select a world and click Back Up.")
        self.restore_btn = QPushButton("Restore")
        self.restore_btn.setProperty("primary", True)
        self.restore_btn.clicked.connect(self.restore)
        self.show_btn = QPushButton("Show in Folder")
        self.show_btn.clicked.connect(self.show_file)
        self.delete_btn = QPushButton("Delete…")
        self.delete_btn.clicked.connect(self.delete)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        for b in (self.restore_btn, self.show_btn, self.delete_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.note)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.empty)
        lay.addLayout(row)
        self.fill()

    def fill(self) -> None:
        self.backups = worldlib.list_backups(self.inst, self.world)
        self.table.clear()
        names = {w.folder: w.name for w in self.tab.worlds}
        for b in self.backups:
            kind = f"Automatic ({b.reason})" if b.automatic else "Yours"
            item = QTreeWidgetItem([names.get(b.folder, b.folder),
                                    datetime.fromtimestamp(b.made).strftime("%b %d, %Y %H:%M"), kind,
                                    human_size(b.size)])
            item.setToolTip(0, b.path.name)
            self.table.addTopLevelItem(item)
        _fit(self.table)
        self.empty.setVisible(not self.backups)
        self.table.setVisible(bool(self.backups))
        if self.backups:
            self.table.setCurrentItem(self.table.topLevelItem(0))
        self._update()

    def selected(self) -> worldlib.Backup | None:
        item = self.table.currentItem()
        row = self.table.indexOfTopLevelItem(item) if item is not None else -1
        return self.backups[row] if 0 <= row < len(self.backups) else None

    def _update(self) -> None:
        b = self.selected()
        for btn in (self.restore_btn, self.show_btn, self.delete_btn):
            btn.setEnabled(b is not None)

    def restore(self) -> None:
        b = self.selected()
        if not b:
            return
        self.restore_btn.setEnabled(False)

        def done(path):
            self.restored = True
            self.tab.runner.status(f"Restored {b.folder} as {path.name}")
            self._update()
            QMessageBox.information(self, "Craftd", f"Restored as a new world: {path.name}")

        def failed(msg):
            self._update()
            QMessageBox.warning(self, "Craftd", f"Couldn't restore this backup.\n\n{msg}")

        self.tab.runner.run(lambda p: worldlib.restore(b.path, self.inst, p), on_done=done, on_error=failed)

    def show_file(self) -> None:
        b = self.selected()
        if b:
            show_in_folder(b.path)

    def delete(self) -> None:
        b = self.selected()
        if not b:
            return
        if QMessageBox.question(self, "Delete Backup", f"Delete the backup {b.path.name}?\n\nIt goes to the "
                                "Recycle Bin.") != QMessageBox.StandardButton.Yes:
            return
        if not QFile.moveToTrash(str(b.path)):
            QMessageBox.warning(self, "Craftd", "Couldn't move it to the Recycle Bin.")
            return
        self.fill()


# ====================================================================================================
THUMB = QSize(208, 117)  # 16:9


def _thumbnails(shots: list[shotlib.Shot], cache: dict) -> dict:
    """Small versions of screenshots (in the background; QImage is safe there). Cached by path and time."""
    out = {}
    for s in shots:
        key = (str(s.path), s.taken)
        if key in cache:
            continue
        reader = QImageReader(str(s.path))
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio))
        img = reader.read()
        if not img.isNull():
            out[key] = img
    return out


class ScreenshotsTab(_Lazy):
    """The instance's screenshots, newest first: open, copy, show in the folder, delete."""

    def __init__(self, app: Craftd, runner: Runner, is_running: Callable[[Instance], bool]):
        super().__init__(app, runner, is_running)
        self.shots: list[shotlib.Shot] = []
        self.cache: dict = {}  # (path, time) → QImage thumbnail
        self.count = _muted()
        self.folder_btn = QPushButton("Open Folder")
        self.folder_btn.setToolTip("Open this instance's screenshots folder")
        self.folder_btn.clicked.connect(self.open_folder)
        head = QHBoxLayout()
        head.addWidget(_heading("Screenshots"))
        head.addWidget(self.count)
        head.addStretch(1)
        head.addWidget(self.folder_btn)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setIconSize(THUMB)
        self.grid.setGridSize(QSize(THUMB.width() + 16, THUMB.height() + 36))
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.itemSelectionChanged.connect(self.update_buttons)
        self.grid.itemDoubleClicked.connect(lambda item: _open(Path(item.data(PATH_ROLE))))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.empty = _muted("No screenshots yet. Press F2 in Minecraft to take one; they show up here.")
        self.open_btn = QPushButton("Open")
        self.open_btn.setProperty("primary", True)
        self.open_btn.clicked.connect(self.open_selected)
        self.copy_btn = QPushButton("Copy Image")
        self.copy_btn.setToolTip("Copy it, to paste into a chat or an image editor")
        self.copy_btn.clicked.connect(self.copy_selected)
        self.show_btn = QPushButton("Show in Folder")
        self.show_btn.clicked.connect(self.show_selected)
        self.delete_btn = QPushButton("Delete…")
        self.delete_btn.clicked.connect(self.delete_selected)
        row = flow_row(self.open_btn, self.copy_btn, self.show_btn, self.delete_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addLayout(head)
        lay.addWidget(self.grid, 1)
        lay.addWidget(self.empty)
        lay.addWidget(row)
        self.clear()

    def clear(self) -> None:
        self.shots = []
        self.grid.clear()
        self.count.setText("")
        self.empty.hide()
        self.update_buttons()

    def reload(self) -> None:
        super().reload()
        inst = self.inst
        if not inst:
            return
        self.shots = shotlib.scan(inst)
        self.grid.clear()
        placeholder = QPixmap(THUMB)
        placeholder.fill(Qt.GlobalColor.transparent)
        for s in self.shots:
            item = QListWidgetItem(QIcon(placeholder), datetime.fromtimestamp(s.taken).strftime("%b %d, %H:%M"))
            item.setData(PATH_ROLE, str(s.path))
            item.setToolTip(f"{s.path.name}\n{human_size(s.size)}")
            img = self.cache.get((str(s.path), s.taken))
            if img is not None:
                item.setIcon(QIcon(QPixmap.fromImage(img)))
            self.grid.addItem(item)
        n = len(self.shots)
        self.count.setText(f"{n} screenshot{'' if n == 1 else 's'}" if n else "")
        self.empty.setVisible(not n)
        self.grid.setVisible(bool(n))
        self.update_buttons()
        todo = [s for s in self.shots if (str(s.path), s.taken) not in self.cache]
        if todo:
            cache = dict(self.cache)
            self.runner.run(lambda p: _thumbnails(todo, cache), on_done=lambda made: self._thumbs(inst, made),
                            progress=lambda _: None)

    def _thumbs(self, inst: Instance, made: dict) -> None:
        self.cache.update(made)
        if not self.inst or inst.id != self.inst.id:
            return
        for i in range(self.grid.count()):
            item = self.grid.item(i)
            s = self.shots[i] if i < len(self.shots) else None
            img = made.get((str(s.path), s.taken)) if s else None
            if img is not None:
                item.setIcon(QIcon(QPixmap.fromImage(img)))

    def games_changed(self) -> None:
        if self.inst and self.loaded_for == self.inst.id and self.isVisible():
            self.reload()  # new screenshots from that session

    def selected(self) -> list[Path]:
        return [Path(i.data(PATH_ROLE)) for i in self.grid.selectedItems()]

    def update_buttons(self) -> None:
        sel = self.selected()
        self.folder_btn.setEnabled(bool(self.inst))
        self.open_btn.setEnabled(len(sel) == 1)
        self.copy_btn.setEnabled(len(sel) == 1)
        self.show_btn.setEnabled(len(sel) == 1)
        self.delete_btn.setEnabled(bool(sel))
        self.delete_btn.setText("Delete…" if len(sel) <= 1 else f"Delete {len(sel)}…")

    def _menu(self, pos) -> None:
        if not self.selected():
            return
        menu = QMenu(self)
        for b in (self.open_btn, self.copy_btn, self.show_btn, self.delete_btn):
            menu.addAction(b.text(), b.click).setEnabled(b.isEnabled())
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def open_folder(self) -> None:
        if self.inst:
            d = shotlib.folder(self.inst)
            d.mkdir(parents=True, exist_ok=True)
            _open(d)

    def open_selected(self) -> None:
        sel = self.selected()
        if sel:
            _open(sel[0])

    def copy_selected(self) -> None:
        sel = self.selected()
        if sel:
            img = QImage(str(sel[0]))
            if not img.isNull():
                QGuiApplication.clipboard().setImage(img)
                self.runner.status(f"Copied {sel[0].name}: paste it anywhere")

    def show_selected(self) -> None:
        sel = self.selected()
        if sel:
            show_in_folder(sel[0])

    def delete_selected(self) -> None:
        sel = self.selected()
        if not sel:
            return
        what = sel[0].name if len(sel) == 1 else f"these {len(sel)} screenshots"
        if QMessageBox.question(self, "Delete Screenshots", f"Delete {what}?\n\nThey go to the Recycle Bin.") \
                != QMessageBox.StandardButton.Yes:
            return
        failed = [p.name for p in sel if not QFile.moveToTrash(str(p))]
        if failed:
            QMessageBox.warning(self, "Craftd", "Couldn't move these to the Recycle Bin:\n" + "\n".join(failed))
        self.reload()


# ====================================================================================================
class NotesTab(_Lazy):
    """Notes for the instance (seeds, coordinates, what a modpack needs): saved as you type."""

    def __init__(self, app: Craftd, runner: Runner, is_running: Callable[[Instance], bool]):
        super().__init__(app, runner, is_running)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Seeds, coordinates, server passwords you don't mind writing down, what a mod "
                                     "needs… Anything you want to remember about this instance.")
        self.edit.textChanged.connect(self._changed)
        self.note = _muted("Saved as you type.")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self.save)
        self._for: str | None = None
        self._loaded = ""  # what the notes were when loaded: only write when they've changed
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(_heading("Notes"))
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.note)
        self.edit.setEnabled(False)

    def set_instance(self, inst: Instance | None) -> None:
        self.save()  # what was typed for the last one
        self.inst = inst
        self.loaded_for = None
        self.reload()  # cheap: always load, so switching instances never shows the wrong notes

    def reload(self) -> None:
        super().reload()
        inst = self.inst
        self.edit.blockSignals(True)
        self._loaded = self.app.activity.notes(inst) if inst else ""
        self.edit.setPlainText(self._loaded)
        self.edit.blockSignals(False)
        self.edit.setEnabled(inst is not None)
        self._for = inst.id if inst else None

    def _changed(self) -> None:
        self._timer.start()

    def save(self) -> None:
        self._timer.stop()
        text = self.edit.toPlainText()
        if self._for and text != self._loaded:
            self.app.activity.set_notes(self._for, text)
            self._loaded = text

    def hideEvent(self, event) -> None:
        self.save()
        super().hideEvent(event)
