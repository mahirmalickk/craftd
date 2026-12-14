"""Craftd's main window: instance sidebar on the left, Mods / Carry Over tabs on the right."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PySide6.QtCore import QFile, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..core import Craftd
from ..external import EXTERNAL
from ..instances import LAUNCHER_LABELS, Instance
from ..launchers import LAUNCHERS, available
from .dialogs import (
    EditInstanceDialog, ImportDialog, ImportExternalDialog, ImportPrismDialog, external_folder, InstallPackDialog, NewInstanceDialog, SettingsDialog,
    ShareDialog,
)
from ..launch import can_launch
from .play import CrashedDialog, LaunchDialog
from .sidebar import SidebarGrip
from .tabs import CarryOverTab, CrashTab, ModsTab, PacksTab
from .theme import ThemeManager
from .grid import (ENTRY_ROLE, ICON_ROLE, InstanceGrid, default_folder_icon, default_instance_icon, icon_from_data,
                   icon_from_file, icon_from_pixmap)
from .widgets import BADGE_ROLE, ElidedLabel
from .workers import Runner

ICON_FILE = Path(__file__).resolve().parent.parent / "assets" / "craftd.png"


class MainWindow(QMainWindow):
    def __init__(self, app: Craftd, themer: ThemeManager | None = None):
        super().__init__()
        self.app = app
        if themer is None:
            themer = ThemeManager(QApplication.instance(), app.settings)
            themer.apply()
        self.themer = themer
        self.setWindowTitle("Craftd")
        if ICON_FILE.is_file():
            self.setWindowIcon(QIcon(str(ICON_FILE)))
        self.resize(1100, 680)
        self.instances: list[Instance] = []
        self.ready_counts: dict[str, int] = {}
        self.runner = Runner(self.statusBar().showMessage, self._error)
        self.running: dict = {}  # instance id -> GameProcess (games Craftd started)
        self.logos = None  # downloads web logos for linked modpacks (CurseForge), made when first needed
        self._logo_timer = QTimer(self, singleShot=True, interval=300)  # logos arriving together: one refresh
        self._logo_timer.timeout.connect(lambda: self.refresh_instances(select_id=self._current_id))
        self._game_timer = QTimer(self, interval=1000)
        self._game_timer.timeout.connect(self._check_games)

        # ---- sidebar -------------------------------------------------------------------------
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        self.sidebar = sidebar
        brand = QWidget()  # the official pixel logo + "Craftd"
        brand.setObjectName("BrandRow")
        brand_row = QHBoxLayout(brand)
        brand_row.setContentsMargins(2, 2, 2, 10)
        brand_row.setSpacing(12)
        self.brand_logo = QLabel()
        self.brand_logo.setObjectName("BrandLogo")
        self.brand_logo.setAccessibleName("Craftd logo")
        brand_text = QLabel("Craftd")
        brand_text.setObjectName("Brand")
        brand_row.addWidget(self.brand_logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addWidget(brand_text, 1, Qt.AlignmentFlag.AlignVCenter)
        self.grip = SidebarGrip(self)  # smooth stone: drag it to move the sidebar to the other side
        self.grip.moved.connect(self.set_sidebar_side)
        brand_row.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignVCenter)
        self._set_brand_logo()
        # "INSTANCES", or "← FOLDER NAME" inside a folder
        self.section = QLabel("INSTANCES")
        self.section.setObjectName("SectionLabel")
        self.back_btn = QPushButton("←")
        self.back_btn.setObjectName("BackButton")
        self.back_btn.setToolTip("Back to all instances")
        self.back_btn.clicked.connect(lambda: self.show_folder(None))
        self.back_btn.hide()
        section_row = QHBoxLayout()
        section_row.setContentsMargins(0, 0, 0, 0)
        section_row.addWidget(self.back_btn)
        section_row.addWidget(self.section, 1)
        self.open_folder_id: str | None = None
        self._current_id: str | None = None
        self.entries: list = []
        self.list = InstanceGrid()  # icon tiles, like Prism and MultiMC
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)  # right-click → menus
        self.list.customContextMenuRequested.connect(self._instance_menu)
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemClicked.connect(self._tile_clicked)
        self.list.itemDoubleClicked.connect(self._tile_double_clicked)  # like Prism: double-click to play
        self.list.dropped_on_folder.connect(self.move_to_folder)
        self.list.layout_changed.connect(lambda: self.refresh_instances())
        new_btn = QPushButton("+ New Instance")
        new_btn.setProperty("primary", True)
        new_btn.clicked.connect(self.new_instance)
        packs_btn = QPushButton("Browse Modpacks")
        packs_btn.clicked.connect(self.browse_modpacks)
        import_btn = QPushButton("Import from")
        import_btn.clicked.connect(self.import_from)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 12, 12, 12)
        self.settings_btn = settings_btn = QPushButton(" Settings")
        settings_btn.clicked.connect(self.open_settings)
        self._set_settings_icon()
        # who Craftd plays as: click to sign in or switch accounts (Settings → Accounts)
        self.account_btn = QPushButton()
        self.account_btn.setObjectName("AccountButton")
        self.account_btn.clicked.connect(lambda: self.open_settings("Accounts"))
        side.addWidget(brand)
        side.addLayout(section_row)
        side.addWidget(self.list, 1)
        side.addWidget(new_btn)
        side.addWidget(packs_btn)
        side.addWidget(import_btn)
        side.addWidget(settings_btn)
        side.addWidget(self.account_btn)

        # ---- detail -----------------------------------------------------------------------------
        # a long name gets "…" (full name on hover) instead of pushing the window wider and squeezing the sidebar
        self.title = ElidedLabel(mode=Qt.TextElideMode.ElideRight)
        self.title.setObjectName("InstanceTitle")
        self.subtitle = ElidedLabel(mode=Qt.TextElideMode.ElideRight)  # long paths get "…", not a wider window
        self.subtitle.setObjectName("Muted")
        self.launch_btn = QPushButton("▶ Launch")
        self.launch_btn.setObjectName("LaunchButton")
        self.launch_btn.setProperty("primary", True)
        self.launch_btn.clicked.connect(lambda: self.launch_or_stop())
        folder_btn = QPushButton("Open Folder")
        folder_btn.clicked.connect(self.open_folder)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove_instance)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        header.addLayout(titles, 1)
        header.addWidget(self.launch_btn)
        header.addWidget(folder_btn)
        header.addWidget(self.remove_btn)

        self.mods_tab = ModsTab(app, self.runner)
        self.packs_tab = PacksTab(app, self.runner)
        self.carry_tab = CarryOverTab(app, self.runner)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.mods_tab, "Mods")
        self.tabs.addTab(self.packs_tab, "Packs && Shaders")  # "&&" shows one "&" (a single one underlines)
        self.tabs.addTab(self.carry_tab, "Carry Over")
        self.crash_tab = CrashTab(app, self.runner)
        self.tabs.addTab(self.crash_tab, "Crash Help")
        self.crash_tab.unseen.connect(self._crash_badge)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.themer.changed.connect(self._retheme)
        self.mods_tab.mods_changed.connect(lambda: setattr(self.carry_tab, "detected_for", None))
        self.carry_tab.mods_changed.connect(self.mods_tab.reload)
        self.carry_tab.mods_changed.connect(self.packs_tab.reload)  # packs can come along too
        self.mods_tab.packs_changed.connect(self.packs_tab.reload)
        self.mods_tab.mods_changed.connect(self.packs_tab.reload)  # Iris added or removed
        self.packs_tab.mods_changed.connect(self.mods_tab.reload)
        self.packs_tab.mods_changed.connect(lambda: setattr(self.carry_tab, "detected_for", None))
        self.carry_tab.mods_changed.connect(self._recount_ready)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(20, 16, 20, 12)
        dl.addLayout(header)
        dl.addWidget(self.tabs, 1)

        empty = QLabel("No instances yet.\n\nClick “+ New Instance” to make one, “Browse Modpacks” for a ready-made "
                       "set of mods, or “Import from” to bring in the instances you already have.")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setWordWrap(True)
        empty.setMargin(24)
        empty.setObjectName("Muted")
        self.stack = QStackedWidget()
        self.stack.addWidget(empty)
        self.stack.addWidget(detail)

        splitter = QSplitter()
        splitter.addWidget(sidebar)
        splitter.addWidget(self.stack)
        splitter.setSizes([290, 810])
        splitter.setChildrenCollapsible(False)
        self.splitter = splitter
        # "Found 8 instances in Prism that aren't in Craftd yet": a nudge toward Import from, never automatic
        self.import_notice = QFrame()
        self.import_notice.setObjectName("ImportNotice")
        self.import_label = QLabel()
        self.import_label.setWordWrap(True)
        import_btn = QPushButton("Import from…")
        import_btn.setProperty("primary", True)
        import_btn.clicked.connect(self.import_from)
        not_now = QPushButton("Not Now")
        not_now.clicked.connect(self.dismiss_import_notice)
        nl = QHBoxLayout(self.import_notice)
        nl.setContentsMargins(12, 8, 12, 8)
        nl.addWidget(self.import_label, 1)
        nl.addWidget(import_btn)
        nl.addWidget(not_now)
        self.import_notice.hide()
        self._unimported: list[str] = []
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.import_notice)
        cl.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self.sidebar_side = "left"
        self.set_sidebar_side(app.settings.sidebar_side, save=False)
        self.statusBar().showMessage(f"Craftd {__version__}")

        self.refresh_instances()
        self.update_account_button()
        self.update_import_notice()
        self.runner.run(lambda p: app.refresh_game_versions(), on_error=lambda _: None)
        if app.settings.check_waitlist_on_start:
            self._check_waitlists()

    # ---- instance grid -----------------------------------------------------------------------------
    def refresh_instances(self, select_id: str | None = None) -> None:
        """Rebuild the grid: the instances (and folders) at the current level, with their icons."""
        current = select_id or self._current_id
        self.instances = self.app.manager.list()
        by_id = {i.id: i for i in self.instances}
        folders = self.app.folders
        if select_id:  # show the folder the chosen instance is in, so it's visible
            home = folders.folder_of(select_id)
            self.open_folder_id = home.id if home else None
        if self.open_folder_id and not folders.get(self.open_folder_id):
            self.open_folder_id = None
        folder = folders.get(self.open_folder_id) if self.open_folder_id else None

        if folder:
            entries = [("instance", by_id[i]) for i in folder.instances if i in by_id]
        else:
            in_folders = {i for f in folders.folders for i in f.instances}
            entries = [("instance", i) for i in self.instances if i.id not in in_folders] + \
                      [("folder", f) for f in folders.folders]
        self.entries = entries
        self.back_btn.setVisible(folder is not None)
        self.section.setText(folder.name.upper() if folder else "INSTANCES")

        size = self.list.icon_size
        self.list.blockSignals(True)
        self.list.clear()
        for kind, obj in entries:
            item = QListWidgetItem(obj.name)
            item.setData(ENTRY_ROLE, (kind, obj.id))
            if kind == "instance":
                item.setData(Qt.ItemDataRole.UserRole, obj.id)
                item.setData(BADGE_ROLE, self.ready_counts.get(obj.id, 0))
                item.setData(ICON_ROLE, self.instance_pixmap(obj, size))
                item.setToolTip(f"{obj.name}\nMinecraft {obj.summary}" +
                                (f" · {obj.launcher_label}" if obj.linked else " · Craftd only"))
            else:
                item.setData(ICON_ROLE, icon_from_file(folders.icon_path(obj.icon), size) or default_folder_icon(size))
                inside = sum(1 for i in obj.instances if i in by_id)
                item.setToolTip(f"{obj.name}: {inside} instance(s)\nClick to open. Drag instances onto it to add them.")
            self.list.addItem(item)

        if current not in by_id:
            current = self.instances[0].id if self.instances else None
        self._current_id = current
        row = next((n for n, (k, o) in enumerate(entries) if k == "instance" and o.id == current), -1)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self._show(by_id.get(current))

    def instance_pixmap(self, inst: Instance, size: int):
        """A custom icon picked in Craftd, else the picture its own launcher shows (Prism/MultiMC's icon, the
        Modrinth App's or CurseForge's modpack logo, the Minecraft Launcher's own picture), else a grass block."""
        from ..folders import launcher_icon
        custom = self.app.folders.icon_path(self.app.folders.instance_icons.get(inst.id, ""))
        return (icon_from_file(custom, size) or icon_from_file(launcher_icon(inst), size)
                or self._linked_icon(inst, size) or default_instance_icon(size))

    def _linked_icon(self, inst: Instance, size: int):
        """The picture an external instance's launcher shows: a file, a data: URI, or a logo on the web (fetched
        in the background and kept in Craftd's cache, so it's there offline too)."""
        import base64
        icon = getattr(inst, "icon", "")
        if not icon:
            return None
        if icon.startswith("data:image/"):
            try:
                return icon_from_data(base64.b64decode(icon.split(",", 1)[1]), size)
            except (ValueError, IndexError):
                return None
        if icon.startswith(("https://", "http://")):
            if self.logos is None:
                from .browser import IconLoader
                self.logos = IconLoader(self.app.home / "cache" / "logos", getattr(self.app.client, "session", None))
                self.logos.loaded.connect(lambda _url: self._logo_timer.start())
            return icon_from_pixmap(self.logos.get(icon), size)  # None until it arrives; then a refresh shows it
        return icon_from_file(Path(icon), size)

    def current(self) -> Instance | None:
        return next((i for i in self.instances if i.id == self._current_id), None)

    def _row_changed(self, row: int) -> None:
        entry = self.entries[row] if 0 <= row < len(self.entries) else None
        if entry and entry[0] == "instance":
            self._current_id = entry[1].id
            self._show(entry[1])

    def _tile_clicked(self, item) -> None:
        kind, ident = item.data(ENTRY_ROLE) or ("", "")
        if kind == "folder":
            self.show_folder(ident)

    def _tile_double_clicked(self, item) -> None:
        kind, ident = item.data(ENTRY_ROLE) or ("", "")
        inst = next((i for i in self.instances if i.id == ident), None) if kind == "instance" else None
        if inst and can_launch(inst) is None and ident not in self.running:
            self.launch(inst)

    # ---- playing ----------------------------------------------------------------------------------------
    def _update_launch_button(self) -> None:
        inst = self.current()
        btn = self.launch_btn
        if not inst:
            return
        running = inst.id in self.running
        why = None if running else can_launch(inst)
        btn.setText("⏹ Stop" if running else "▶ Launch")
        btn.setProperty("primary", not running)
        btn.setEnabled(why is None)
        btn.setToolTip(why or ("Close Minecraft (like closing its window)" if running else
                               f"Play Minecraft {inst.game_version} as "
                               f"{a.name if (a := self.app.accounts.active()) else 'your account'}"))
        btn.style().unpolish(btn)
        btn.style().polish(btn)

    def launch_or_stop(self, inst: Instance | None = None) -> None:
        inst = inst or self.current()
        if not inst:
            return
        if inst.id in self.running:
            self.stop_game(inst)
        else:
            self.launch(inst)

    def launch(self, inst: Instance | None = None) -> None:
        inst = inst or self.current()
        if not inst or inst.id in self.running:
            return
        why = can_launch(inst)
        if why:
            QMessageBox.information(self, "Craftd", f"{why}\n\nFor now, play {inst.name} in "
                                    f"{inst.launcher_label if inst.kind == 'prism' else 'Prism'}.")
            return
        dlg = LaunchDialog(self.app, self.runner, inst, self)
        ok = dlg.exec()
        if dlg.game:
            self.running[inst.id] = dlg.game
            self._game_timer.start()
            self.statusBar().showMessage(f"Minecraft {inst.game_version} is running ({inst.name}). "
                                         f"Game log: {dlg.game.plan.log_path}")
            self._update_launch_button()
        elif ok and dlg.needs_sign_in:
            self.open_settings("Accounts")
            self.update_account_button()

    def stop_game(self, inst: Instance) -> None:
        game = self.running.get(inst.id)
        if not game:
            return
        if QMessageBox.question(self, "Stop Minecraft",
                                f"Close Minecraft ({inst.name}) now?\n\nAnything since the last autosave is lost. "
                                "Quitting from the game's own menu is safer.") != QMessageBox.StandardButton.Yes:
            return
        game.stop()

    def _check_games(self) -> None:
        for inst_id, game in list(self.running.items()):
            code = game.poll()
            if code is None:
                continue
            del self.running[inst_id]
            minutes = int((time.time() - game.started) // 60)
            played = f"played {minutes} min" if minutes else "played under a minute"
            inst = game.plan.inst
            self._update_launch_button()
            if code == 0 or game.stopped_by_user:
                self.statusBar().showMessage(f"Minecraft closed ({inst.name}, {played}).", 10000)
                continue
            self.statusBar().showMessage(f"Minecraft closed with an error ({inst.name}, exit code {code}).")
            choice = CrashedDialog(game, code, self).exec()
            if choice == CrashedDialog.CRASH_HELP:
                self.refresh_instances(select_id=inst_id)
                self.tabs.setCurrentWidget(self.crash_tab)
                self.crash_tab.refresh()
            elif choice == CrashedDialog.LOG:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(game.plan.log_path)))
        if not self.running:
            self._game_timer.stop()

    def show_folder(self, folder_id: str | None) -> None:
        """Show what's in a sidebar folder (None: back to all instances). The selected instance stays on screen."""
        self.open_folder_id = folder_id
        self.refresh_instances()

    def _show(self, inst: Instance | None) -> None:
        self.stack.setCurrentIndex(1 if inst else 0)
        if inst:
            self.title.setText(inst.name)
            kind = f"Linked {inst.launcher_label} instance" if inst.linked else "Craftd instance"
            self.subtitle.setText(f"Minecraft {inst.game_version} · {inst.loader_text} · {kind} · {inst.game_dir}")
            self.remove_btn.setText("Unlink" if inst.linked else "Delete")
        self._update_launch_button()
        self.mods_tab.set_instance(inst)
        self.packs_tab.set_instance(inst)
        self.carry_tab.set_instance(inst)
        self.crash_tab.set_instance(inst)
        if inst and self.tabs.currentWidget() is self.carry_tab:
            self.carry_tab.ensure_detected()

    # ---- folders and icons ---------------------------------------------------------------------------
    def new_folder(self, with_instance: str | None = None) -> None:
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:", QLineEdit.EchoMode.Normal, "")
        if not ok or not name.strip():
            return
        folder = self.app.folders.create(name)
        if with_instance:
            self.app.folders.move(with_instance, folder.id)
        self.refresh_instances()

    def move_to_folder(self, instance_id: str, folder_id: str | None) -> None:
        self.app.folders.move(instance_id, folder_id)
        target = self.app.folders.get(folder_id) if folder_id else None
        self.statusBar().showMessage(f"Moved to {target.name}" if target else "Moved back to all instances", 5000)
        self.refresh_instances()

    def rename_folder(self, folder_id: str) -> None:
        folder = self.app.folders.get(folder_id)
        if not folder:
            return
        name, ok = QInputDialog.getText(self, "Rename Folder", "Folder name:", QLineEdit.EchoMode.Normal, folder.name)
        if ok and name.strip():
            self.app.folders.rename(folder_id, name)
            self.refresh_instances()

    def delete_folder(self, folder_id: str) -> None:
        folder = self.app.folders.get(folder_id)
        if folder and QMessageBox.question(
                self, "Delete folder", f"Delete the folder {folder.name}?\n\nIts instances go back to the main "
                "grid. Nothing is deleted from your computer.") == QMessageBox.StandardButton.Yes:
            self.app.folders.delete(folder_id)
            if self.open_folder_id == folder_id:
                self.open_folder_id = None
            self.refresh_instances()

    def _pick_icon(self) -> Path | None:
        from ..folders import ICON_TYPES
        pattern = " ".join(f"*{ext}" for ext in ICON_TYPES)
        path, _ = QFileDialog.getOpenFileName(self, "Choose an icon", str(Path.home() / "Pictures"),
                                              f"Pictures ({pattern})")
        return Path(path) if path else None

    def change_icon(self, kind: str, ident: str, path: Path | None = None) -> None:
        """Change Icon…: any picture. Small pixel art (64 px or less) is scaled up with sharp pixels."""
        from PySide6.QtGui import QImage
        path = path or self._pick_icon()
        if not path:
            return
        if QImage(str(path)).isNull():
            self._error(f"Craftd can't open {path.name} as a picture.")
            return
        try:
            if kind == "folder":
                self.app.folders.set_folder_icon(ident, path)
            else:
                self.app.folders.set_instance_icon(ident, path)
        except (OSError, ValueError) as exc:
            self._error(str(exc))
            return
        self.refresh_instances()

    def reset_icon(self, kind: str, ident: str) -> None:
        if kind == "folder":
            self.app.folders.reset_folder_icon(ident)
        else:
            self.app.folders.reset_instance_icon(ident)
        self.refresh_instances()

    def folder_menu(self, folder) -> QMenu:
        menu = QMenu(self)
        header = menu.addAction(folder.name)
        header.setEnabled(False)
        menu.addSeparator()
        menu.addAction("Open", lambda: self.show_folder(folder.id))
        menu.addAction("Rename Folder…", lambda: self.rename_folder(folder.id))
        menu.addAction("Change Icon…", lambda: self.change_icon("folder", folder.id))
        if folder.icon:
            menu.addAction("Reset Icon", lambda: self.reset_icon("folder", folder.id))
        menu.addSeparator()
        menu.addAction("Delete Folder…", lambda: self.delete_folder(folder.id))
        return menu

    def empty_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("New Folder…", self.new_folder)
        return menu

    def _tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.packs_tab:
            self.packs_tab.reload()  # packs added in Minecraft or Explorer show up
        elif self.tabs.currentWidget() is self.carry_tab:
            self.carry_tab.ensure_detected()
        elif self.tabs.currentWidget() is self.crash_tab:
            self.crash_tab.refresh()
            self.crash_tab.mark_seen()

    def _crash_badge(self, unseen: bool) -> None:
        if unseen and self.tabs.currentWidget() is self.crash_tab:
            self.crash_tab.mark_seen()
            return
        self.tabs.setTabText(self.tabs.indexOf(self.crash_tab), "Crash Help ●" if unseen else "Crash Help")

    # ---- actions ----------------------------------------------------------------------------------
    def new_instance(self) -> None:
        dialog = NewInstanceDialog(self.app, self)
        if not dialog.exec():
            return
        name, version, loader, sources = dialog.values()

        def done(inst):
            self.refresh_instances(select_id=inst.id)
            self.statusBar().showMessage(f"Created {inst.name}. Press ▶ Launch to play.", 15000)
            if sources:
                # The headline feature: jump straight to the carry-over review for the new instance
                self.carry_tab.set_source(sources)
                self.tabs.setCurrentWidget(self.carry_tab)
                self.carry_tab.detected_for = None
                self.carry_tab.ensure_detected()

        self.statusBar().showMessage(f"Creating {name}…")
        self.runner.run(lambda p: self.app.new_instance(name, version, loader), on_done=done,
                        on_error=lambda msg: self._error(f"Couldn't create the instance: {msg}"))

    def import_from(self) -> None:
        """One Import from button: pick the launcher (or a modpack file) first, then what to import."""
        dialog = ImportDialog(self.app, self)
        if not dialog.exec() or not dialog.choice:
            return
        if dialog.choice == "mrpack":
            self.import_mrpack()
        elif dialog.choice in EXTERNAL:
            self.import_external(dialog.choice)
        else:
            self.import_prism(dialog.choice)

    def import_external(self, launcher: str) -> None:
        """The Minecraft Launcher, the Modrinth App or CurseForge."""
        dialog = ImportExternalDialog(self.app, self, launcher=launcher)
        if dialog.exec() and dialog.linked:
            self.refresh_instances(select_id=dialog.linked[-1].id)
            self.statusBar().showMessage(f"Linked {len(dialog.linked)} {dialog.launcher_name} instance(s)")
        self.update_import_notice()

    def import_prism(self, launcher: str = "prism") -> None:
        dialog = ImportPrismDialog(self.app, self, launcher=launcher)
        if dialog.exec() and dialog.linked:
            self.refresh_instances(select_id=dialog.linked[-1].id)
            self.statusBar().showMessage(f"Linked {len(dialog.linked)} {dialog.launcher_name} instance(s)")
        self.update_import_notice()

    def import_multimc(self) -> None:
        self.import_prism("multimc")

    def import_mrpack(self, path: str | None = None) -> None:
        from .. import mrpack
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Open a modpack file", str(Path.home()),
                                                  "Modrinth modpack (*.mrpack)")
            if not path:
                return
        try:
            index = mrpack.read_index(Path(path))
        except mrpack.PackError as exc:
            self._error(str(exc))
            return
        dialog = InstallPackDialog(self.app, index, self)
        if not dialog.exec():
            return
        name = dialog.values()

        app = self.app

        def work(progress):
            inst = mrpack.install(app.manager, app.client, Path(path), name or None, progress)
            progress("Getting the modpack's logo…")
            return inst, mrpack.find_logo(app.client, Path(path), app.home / "cache" / "logos")

        def done(result):
            inst, logo = result
            if logo:
                try:
                    app.folders.set_instance_icon(inst.id, logo)
                except OSError:
                    pass
            self.refresh_instances(select_id=inst.id)
            self.statusBar().showMessage(f"Installed {inst.name}. Press ▶ Launch to play.", 15000)

        self.runner.run(work, on_done=done, on_error=lambda msg: self._error(f"Couldn't install the modpack: {msg}"))

    def browse_modpacks(self) -> None:
        from .modpacks import ModpacksDialog
        dialog = ModpacksDialog(self.app, self.runner, self)
        dialog.exec()
        if dialog.installed:
            self.refresh_instances(select_id=dialog.installed.id)

    def instance_menu(self, inst: Instance) -> QMenu:
        """The right-click menu for an instance, like Prism's and MultiMC's."""
        menu = QMenu(self)
        header = menu.addAction(inst.name)
        header.setEnabled(False)
        menu.addSeparator()
        if inst.id in self.running:
            menu.addAction("⏹ Stop Minecraft", lambda: self.stop_game(inst))
        else:
            play = menu.addAction("▶ Launch", lambda: self.launch(inst))
            why = can_launch(inst)
            play.setEnabled(why is None)
            if why:
                play.setToolTip(why)
            menu.setToolTipsVisible(True)
        menu.addSeparator()
        menu.addAction("Edit Instance…", self.edit_instance)
        menu.addAction("Rename…", self.rename_instance)
        menu.addAction("Open Folder", self.open_folder)
        menu.addAction("Copy Instance…", self.copy_instance)
        menu.addAction("Share Instance…", self.share_instance)
        menu.addAction(f"Download Game Files ({inst.game_version})", self.download_game_files)
        menu.addSeparator()
        menu.addAction("Change Icon…", lambda: self.change_icon("instance", inst.id))
        if inst.id in self.app.folders.instance_icons:
            menu.addAction("Reset Icon", lambda: self.reset_icon("instance", inst.id))
        move = menu.addMenu("Move to Folder")
        here = self.app.folders.folder_of(inst.id)
        for f in self.app.folders.folders:
            action = move.addAction(f.name, lambda fid=f.id: self.move_to_folder(inst.id, fid))
            action.setEnabled(here is None or here.id != f.id)
        if self.app.folders.folders:
            move.addSeparator()
        move.addAction("New Folder…", lambda: self.new_folder(with_instance=inst.id))
        if here:
            move.addAction("Out of the Folder", lambda: self.move_to_folder(inst.id, None))
        menu.addSeparator()
        if not inst.linked:
            places = available(self.app.settings)
            for key, label in LAUNCHERS.items():
                action = menu.addAction(f"Move to {label}…", lambda k=key: self.move_to_launcher(k))
                action.setEnabled(key in places)
            menu.addSeparator()
        else:
            menu.addAction("Unlink from Craftd", self.unlink_instance)
        if inst.kind != "external":  # those are deleted in their own launcher, which keeps records of them
            menu.addAction("Delete…", self.delete_instance)
        return menu

    def _instance_menu(self, pos) -> None:
        row = self.list.indexAt(pos).row()
        where = self.list.viewport().mapToGlobal(pos)
        if row < 0:
            self.empty_menu().exec(where)
            return
        kind, obj = self.entries[row]
        if kind == "folder":
            self.folder_menu(obj).exec(where)
            return
        self.list.setCurrentRow(row)
        inst = self.current()
        if inst:
            self.instance_menu(inst).exec(where)

    def edit_instance(self) -> None:
        inst = self.current()
        if not inst:
            return
        dialog = EditInstanceDialog(self.app, inst, self.runner, self)
        if dialog.exec() and dialog.result_instance:
            new = dialog.result_instance
            self.refresh_instances(select_id=new.id)
            self.statusBar().showMessage(f"Saved {new.name}: Minecraft {new.game_version} · {new.loader_text}")

    def _launcher_closed(self, inst: Instance, doing: str) -> bool:
        """Prism/MultiMC can overwrite an instance's files while open: ask to close it first."""
        from ..loaders import launcher_running
        if inst.kind != "prism":
            return True
        while launcher_running(inst.launcher):
            answer = QMessageBox.warning(
                self, "Close " + inst.launcher_label,
                f"{inst.launcher_label} is open. Close it before you {doing}, then click Retry.",
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Retry:
                return False
        return True

    def rename_instance(self) -> None:
        inst = self.current()
        if not inst:
            return
        name, ok = QInputDialog.getText(self, "Rename", f"New name for {inst.name}:", QLineEdit.EchoMode.Normal,
                                        inst.name)
        if not ok or not name.strip() or name.strip() == inst.name or not self._launcher_closed(inst, "rename it"):
            return
        try:
            new = self.app.manager.rename(inst, name)
        except (OSError, ValueError) as exc:
            self._error(f"Couldn't rename it: {exc}")
            return
        self.refresh_instances(select_id=new.id)

    def copy_instance(self) -> None:
        inst = self.current()
        if not inst:
            return
        prompt = ("Name of the copy:" if inst.kind != "external" else
                  f"Name of the copy (a Craftd instance; {inst.launcher_label} keeps the original):")
        name, ok = QInputDialog.getText(self, "Copy Instance", prompt, QLineEdit.EchoMode.Normal,
                                        f"{inst.name} (Copy)")
        if not ok or not name.strip():
            return
        self.runner.run(lambda p: (p(f"Copying {inst.name}…"), self.app.manager.copy(inst, name.strip()))[1],
                        on_done=lambda new: self.refresh_instances(select_id=new.id),
                        on_error=lambda msg: self._error(f"Couldn't copy it: {msg}"))

    def download_game_files(self) -> None:
        """Get Minecraft's own files for this instance's version (Launch does this too, if they're missing)."""
        from .dialogs import GameDownloadDialog
        inst = self.current()
        if inst:
            GameDownloadDialog(self.app, self.runner, inst.game_version, self).exec()

    def share_instance(self) -> None:
        inst = self.current()
        if inst:
            ShareDialog(self.app, inst, self.runner, self).exec()

    def move_to_launcher(self, launcher: str) -> None:
        inst = self.current()
        if not inst or inst.linked:
            return
        label = LAUNCHERS[launcher]
        if QMessageBox.question(
                self, f"Move to {label}",
                f"Move {inst.name} into {label}?\n\nCraftd makes the same instance there (Minecraft "
                f"{inst.game_version}, {inst.loader_label}) and moves its mods, settings and worlds into it. It "
                f"stays in Craftd too, linked, so you can play it from either.") != QMessageBox.StandardButton.Yes:
            return

        def done(new):
            self.refresh_instances(select_id=new.id)
            self.statusBar().showMessage(f"Moved {new.name} to {new.launcher_label}. It's linked here too.", 15000)

        self.runner.run(lambda p: self.app.move_to_launcher(inst, launcher), on_done=done,
                        on_error=lambda msg: self._error(f"Couldn't move it: {msg}"))

    def update_account_button(self) -> None:
        from .accounts import face_icon
        acc = self.app.accounts.active()
        self.account_btn.setIcon(face_icon(self.app, acc, 24))
        self.account_btn.setIconSize(QSize(24, 24))
        if not acc:
            self.account_btn.setText("Sign In")
            self.account_btn.setToolTip("Sign in with the Microsoft account that owns Minecraft")
        else:
            self.account_btn.setText(acc.name + ("  ⚠" if acc.needs_sign_in else ""))
            self.account_btn.setToolTip("Needs signing in again" if acc.needs_sign_in
                                        else f"Playing as {acc.name}. Click to switch accounts.")

    # ---- other launchers ----------------------------------------------------------------------------------
    def unimported(self) -> dict[str, list[str]]:
        """Instances in other launchers that aren't in Craftd yet, per launcher (ones Craftd can't play left out).
        Prism/MultiMC ones by folder; the others as launcher:folder:key."""
        out: dict[str, list[str]] = {}
        for key, folder in available(self.app.settings).items():
            try:
                found = self.app.manager.discover_prism(folder, key)
            except OSError:
                continue
            if found:
                out[key] = [str(path.resolve()) for path, _info in found]
        for key in EXTERNAL:
            folder = external_folder(self.app.settings, key)
            if not folder:
                continue
            try:
                found = [f for f in self.app.manager.discover_external(key, folder) if not f.problem]
            except (OSError, ValueError):
                continue
            if found:
                out[key] = [f"{key}:{f.source}:{f.key}" for f in found]
        return out

    def update_import_notice(self) -> None:
        """Show the note when another launcher has instances Craftd hasn't imported (and you haven't said Not Now
        to them: new ones bring it back)."""
        found = self.unimported()
        dismissed = set(self.app.settings.dismissed_imports)
        fresh = {k: [p for p in paths if p not in dismissed] for k, paths in found.items()}
        fresh = {k: v for k, v in fresh.items() if v}
        self._unimported = [p for paths in found.values() for p in paths]
        if not fresh:
            self.import_notice.hide()
            return
        parts = [f"{len(v)} {'instance' if len(v) == 1 else 'instances'} in {LAUNCHER_LABELS[k]}"
                 for k, v in fresh.items()]
        total = sum(len(v) for v in fresh.values())
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        self.import_label.setText(f"Found {listed} that {'isn' if total == 1 else 'aren'}'t in Craftd "
                                  "yet. Import from brings them over: they stay where they are, and both launchers "
                                  "can use them.")
        self.import_notice.show()

    def dismiss_import_notice(self) -> None:
        s = self.app.settings
        s.dismissed_imports = sorted(set(s.dismissed_imports) | set(self._unimported))
        try:
            s.save(self.app.home)
        except OSError:
            pass
        self.import_notice.hide()

    def unlink_instance(self) -> None:
        inst = self.current()
        if inst and QMessageBox.question(
                self, "Craftd", f"Unlink {inst.name} from Craftd?\n\nIt stays in {inst.launcher_label}, "
                "untouched.") == QMessageBox.StandardButton.Yes:
            self.app.manager.remove(inst)
            self.app.folders.forget_instance(inst.id)
            self.refresh_instances()
            self.update_import_notice()

    def delete_instance(self) -> None:
        inst = self.current()
        if not inst:
            return
        where = f" It disappears from {inst.launcher_label} too." if inst.kind == "prism" else ""
        if QMessageBox.question(
                self, "Delete instance",
                f"Delete {inst.name} and everything in it (mods, settings, worlds)?{where}\n\n{inst.root}\n\n"
                "It goes to the Recycle Bin, so you can still get it back from there.") \
                != QMessageBox.StandardButton.Yes or not self._launcher_closed(inst, "delete it"):
            return
        try:
            self.app.manager.delete(inst, remove_folder=lambda path: QFile.moveToTrash(str(path)))
            self.app.folders.forget_instance(inst.id)
        except OSError as exc:
            self._error(f"Couldn't delete it: {exc}")
        self.refresh_instances()

    def remove_instance(self) -> None:
        """The Unlink / Delete button in the header."""
        inst = self.current()
        if not inst:
            return
        if inst.linked:
            self.unlink_instance()
        else:
            self.delete_instance()

    def open_folder(self) -> None:
        inst = self.current()
        if inst:
            inst.mods_dir.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(inst.game_dir)))

    # ---- waitlist notifications ---------------------------------------------------------------------
    def _check_waitlists(self) -> None:
        def done(ready_by_id):
            self.ready_counts = {k: len(v) for k, v in ready_by_id.items()}
            if ready_by_id:
                total = sum(self.ready_counts.values())
                self.refresh_instances()
                self.statusBar().showMessage(f"{total} waitlisted mod(s) now have builds — see the Carry Over tab", 15000)
                cur = self.current()
                if cur and cur.id in ready_by_id:
                    self.carry_tab.show_ready(ready_by_id[cur.id])

        self.runner.run(lambda p: self.app.carry.check_all_waitlists(self.app.manager.list()),
                        on_done=done, on_error=lambda _: None)

    def _recount_ready(self) -> None:
        cur = self.current()
        if cur and cur.id in self.ready_counts:
            self.ready_counts.pop(cur.id)
            self.refresh_instances()

    def open_settings(self, page: str = "General") -> None:
        if SettingsDialog(self.app, self.themer, self, page=page).exec():
            self.set_sidebar_side(self.app.settings.sidebar_side, save=False)  # Appearance → Sidebar
            self.update_import_notice()  # a launcher folder may have been set
            self.carry_tab.set_instance(self.current())  # new Carry Over defaults show right away
            self.carry_tab.detected_for = None
            if self.tabs.currentWidget() is self.carry_tab:
                self.carry_tab.ensure_detected()
        self.update_account_button()

    def _set_brand_logo(self) -> None:
        from . import theme
        size = theme.logo_size_for_brand()
        self.brand_logo.setPixmap(theme.logo_pixmap(size))
        self.grip.set_size(24 if size <= 32 else 32)

    # ---- movable sidebar ----------------------------------------------------------------------------
    def set_sidebar_side(self, side: str, save: bool = True) -> None:
        """Put the sidebar on the left or the right, keeping its width. Saved unless save=False."""
        side = "right" if side == "right" else "left"
        if self.isVisible():  # keep the width it has now
            sizes = self.splitter.sizes()
            sidebar_w = sizes[self.splitter.indexOf(self.sidebar)]
            rest = max(sum(sizes) - sidebar_w, 0)
        else:  # not on screen yet: Qt only knows minimum sizes, so use the starting ones
            sidebar_w, rest = 290, 810
        self.splitter.insertWidget(0 if side == "left" else 1, self.sidebar)
        self.splitter.setStretchFactor(self.splitter.indexOf(self.sidebar), 0)  # a wider window widens the rest
        self.splitter.setStretchFactor(self.splitter.indexOf(self.stack), 1)
        self.splitter.setSizes([sidebar_w, rest] if side == "left" else [rest, sidebar_w])
        self.sidebar_side = side
        if save and self.app.settings.sidebar_side != side:
            self.app.settings.sidebar_side = side
            try:
                self.app.settings.save(self.app.home)
            except OSError:
                pass
            self.statusBar().showMessage(f"Sidebar moved to the {side}. Drag the stone again to move it back.", 6000)

    def _set_settings_icon(self) -> None:
        """Mahir's gear, one art pixel per font pixel: 2× normally, 3× with Large text (1× with a system font)."""
        from . import pixelart, theme
        scale = max(1, round(theme.px("button") / 9)) if theme.is_pixel() else 1
        pm = pixelart.gear(scale, self.devicePixelRatioF())
        self.settings_btn.setIcon(QIcon(pm))
        self.settings_btn.setIconSize(pm.deviceIndependentSize().toSize())

    def _retheme(self) -> None:
        self._set_brand_logo()  # 32px, or 48px with Large text
        self._set_settings_icon()
        self.mods_tab.retheme()
        self.packs_tab.retheme()
        self.carry_tab.retheme()
        self.list.doItemsLayout()
        self.list.viewport().update()

    def fit_to_screen(self) -> None:
        """Open at a comfortable size that fits the screen, centered."""
        screen = self.screen().availableGeometry() if self.screen() else None
        if not screen:
            return
        w = min(1200, int(screen.width() * 0.85))
        h = min(760, int(screen.height() * 0.85))
        self.resize(max(w, self.minimumSizeHint().width()), max(h, 480))
        self.move(screen.center() - self.rect().center())

    def _error(self, message: str) -> None:
        QMessageBox.warning(self, "Craftd", message)

    def closeEvent(self, event) -> None:
        self._game_timer.stop()  # a running game keeps going: it doesn't need Craftd
        self.runner.wait(5000)
        super().closeEvent(event)


def run() -> int:
    qt_app = QApplication.instance() or QApplication(sys.argv)
    qt_app.setApplicationName("Craftd")
    qt_app.setStyle("Fusion")
    if sys.platform.startswith("win"):  # so the taskbar shows Craftd's icon instead of Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mahirmalickk.craftd")
        except (AttributeError, OSError):
            pass
    if ICON_FILE.is_file():
        qt_app.setWindowIcon(QIcon(str(ICON_FILE)))
    from ..log import setup
    from ..paths import data_dir
    setup(data_dir())
    core = Craftd()
    themer = ThemeManager(qt_app, core.settings)
    themer.apply()
    window = MainWindow(core, themer)
    window.fit_to_screen()
    window.show()
    return qt_app.exec()
