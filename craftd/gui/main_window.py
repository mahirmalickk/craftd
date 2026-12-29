"""Craftd's main window. Its layout (Craftd, Classic or Rail: Settings → Layout) is arranged by gui/layouts.py;
the window owns the shared pieces and everything they do."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QPoint, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..core import Craftd
from ..external import EXTERNAL
from ..activity import duration, when
from ..instances import LAUNCHER_LABELS, Instance
from ..launchers import LAUNCHERS, available
from .dialogs import (
    EditInstanceDialog, ImportDialog, ImportExternalDialog, ImportPrismDialog, external_folder, InstallPackDialog, NewInstanceDialog, SettingsDialog,
    ShareDialog,
)
from ..launch import can_launch, run_post_exit
from ..preflight import state_of
from ..updates import CHECK_EVERY
from .notify import Notifier
from .play import CrashedDialog, LaunchDialog
from .logtab import LogsTab
from .worldtabs import NotesTab, ScreenshotsTab, WorldsTab
from .tabs import CarryOverTab, CrashTab, ModsTab, PacksTab
from .theme import ThemeManager
from .grid import (ENTRY_ROLE, ICON_ROLE, PIN_ROLE, PLAY_ROLE, PLAYED_ROLE, SUBTITLE_ROLE, UPDATES_ROLE, InstanceGrid, default_folder_icon,
                   default_instance_icon, icon_from_data, icon_from_file, icon_from_pixmap)
from .widgets import BADGE_ROLE, ElidedLabel, FittedLabel, SearchBox
from .workers import Runner, discard

ICON_FILE = Path(__file__).resolve().parent.parent / "assets" / "craftd.png"


class MainWindow(QMainWindow):
    def __init__(self, app: Craftd, themer: ThemeManager | None = None):
        super().__init__()
        self.app = app
        # other launchers' folders (the Modrinth App's database, ...) are read at most every 3 s while the window
        # updates, not several times per click
        app.manager.external_cache_seconds = 3.0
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
        self._launched_with: dict[str, str] = {}  # instance id -> its mods when it started (preflight.state_of)
        self.notifier = Notifier(self)
        app.notify = self.notifier
        self._stop_looking = threading.Event()  # closing: stop checking instances for updates
        self._looking = False
        self._update_timer = QTimer(self, interval=CHECK_EVERY * 1000)
        self._update_timer.timeout.connect(self.look_for_updates)
        self.logos = None  # downloads web logos for linked modpacks (CurseForge), made when first needed
        self._logo_timer = QTimer(self, singleShot=True, interval=300)  # logos arriving together: one refresh
        self._logo_timer.timeout.connect(lambda: self.refresh_instances(select_id=self._current_id))
        self._game_timer = QTimer(self, interval=1000)
        self._game_timer.timeout.connect(self._check_games)

        # ---- the shared pieces: every layout (Settings → Layout) arranges these same widgets --------------
        self.parking = QWidget(self)  # where shared pieces wait while the current layout doesn't use them
        self.parking.hide()
        park = self.parking
        self.shell = None
        self.cover = None  # the first-start setup or the guide, while one is open (1.8.0)
        self.offer_tour = False  # start_up() has run
        self.stack: QStackedWidget | None = None  # the empty note / the instance's details (Craftd and Rail)
        self.sidebar = self.splitter = self.grip = self.brand_logo = None  # the Craftd layout's sidebar
        self.sidebar_side = "left"
        self.filter_text = ""  # Classic and Rail: the search box
        self.filter_kind = "all"  # Rail: All / Craftd / Linked
        self.sort_key: str | None = None  # Rail: name / newest / version (None: as listed)
        # "INSTANCES", or "← FOLDER NAME" inside a folder
        self.section = QLabel("INSTANCES", park)
        self.section.setObjectName("SectionLabel")
        self.back_btn = QPushButton("←", park)
        self.back_btn.setObjectName("BackButton")
        self.back_btn.setToolTip("Back to all instances")
        self.back_btn.clicked.connect(lambda: self.show_folder(None))
        self.back_btn.hide()
        self.open_folder_id: str | None = None
        self._current_id: str | None = None
        self.entries: list = []
        self.list = InstanceGrid(park)  # icon tiles, like Prism and MultiMC (cards in the Rail layout)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)  # right-click → menus
        self.list.customContextMenuRequested.connect(self._instance_menu)
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemClicked.connect(self._tile_clicked)
        self.list.itemDoubleClicked.connect(self._tile_double_clicked)  # like Prism: double-click to play
        self.list.dropped_on_folder.connect(self.move_to_folder)
        self.list.moved.connect(self.move_tile)
        self.list.layout_changed.connect(lambda: self.refresh_instances(only_grid=True))
        self.list.play_clicked.connect(self._card_play)
        self.search = SearchBox(park)
        self.search.setPlaceholderText("Search instances")
        self.search.textChanged.connect(lambda text: self.set_filter(text=text))
        self.settings_btn = QPushButton(" Settings", park)
        self.settings_btn.clicked.connect(lambda: self.open_settings())
        self._set_settings_icon()
        # who Craftd plays as: click to sign in or switch accounts (Settings → Accounts)
        self.account_btn = QPushButton(park)
        self.account_btn.setObjectName("AccountButton")
        self.account_btn.clicked.connect(lambda: self.open_settings("Accounts"))

        # the selected instance: its name, buttons and tabs
        # a long name gets "…" (full name on hover) instead of pushing the window wider and squeezing the sidebar
        self.title = ElidedLabel(mode=Qt.TextElideMode.ElideRight)
        self.title.setParent(park)
        self.title.setObjectName("InstanceTitle")
        self.subtitle = ElidedLabel(mode=Qt.TextElideMode.ElideRight)  # long paths get "…", not a wider window
        self.subtitle.setParent(park)
        self.subtitle.setObjectName("Muted")
        self.detail_icon = QLabel(park)  # the instance's icon (Rail's instance page, Classic's Edit window)
        self.launch_btn = QPushButton("▶ Launch", park)
        self.launch_btn.setObjectName("LaunchButton")
        self.launch_btn.setProperty("primary", True)
        self.launch_btn.clicked.connect(lambda: self.launch_or_stop())
        self.folder_btn = QPushButton("Open Folder", park)
        self.folder_btn.clicked.connect(self.open_folder)
        self.remove_btn = QPushButton("Remove", park)
        self.remove_btn.clicked.connect(self.remove_instance)
        self.inst_settings_btn = QPushButton(park)  # ⚙ this instance's own settings (1.6.3)
        self.inst_settings_btn.setObjectName("InstanceSettingsButton")
        self.inst_settings_btn.setToolTip("Instance Settings: Java, memory, window size, commands, account and what "
                                          "it opens")
        self.inst_settings_btn.clicked.connect(lambda: self.instance_settings())
        self._set_settings_icon()
        self.more_btn = QPushButton("More", park)  # Rail: the instance's menu
        self.more_btn.setToolTip("Rename, copy, share, move, delete…")
        self.more_btn.clicked.connect(self._more_menu)

        self.mods_tab = ModsTab(app, self.runner)
        self.packs_tab = PacksTab(app, self.runner)
        self.carry_tab = CarryOverTab(app, self.runner)
        self.tabs = QTabWidget(park)
        self.tabs.addTab(self.mods_tab, "Mods")
        self.tabs.addTab(self.packs_tab, "Packs && Shaders")  # "&&" shows one "&" (a single one underlines)
        # 1.6.2: worlds and servers, screenshots, notes
        running = lambda inst: inst.id in self.running  # noqa: E731
        self.worlds_tab = WorldsTab(app, self.runner, running)
        self.worlds_tab.added_elsewhere.connect(self.mods_tab.reload)
        self.worlds_tab.added_elsewhere.connect(self.packs_tab.refresh)
        self.worlds_tab.play = self.play_world  # ▶ Play a world / ▶ Join a server (1.6.3)
        self.shots_tab = ScreenshotsTab(app, self.runner, running)
        self.notes_tab = NotesTab(app, self.runner, running)
        self.tabs.addTab(self.worlds_tab, "Worlds")  # and the server list, under it
        self.tabs.addTab(self.shots_tab, "Screenshots")
        self.tabs.addTab(self.notes_tab, "Notes")
        self.tabs.addTab(self.carry_tab, "Carry Over")
        self.crash_tab = CrashTab(app, self.runner)
        self.logs_tab = LogsTab(app, self.crash_tab, running)  # 1.6.3: Game Log | Crash Help
        self.tabs.addTab(self.logs_tab, "Logs")
        self.logs_tab.unseen.connect(self._crash_badge)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.themer.changed.connect(self._retheme)
        self.mods_tab.mods_changed.connect(lambda: setattr(self.carry_tab, "detected_for", None))
        self.mods_tab.updates_changed.connect(self._show_updates)
        self.carry_tab.mods_changed.connect(self.mods_tab.reload)
        self.carry_tab.mods_changed.connect(self.packs_tab.refresh)  # packs can come along too
        self.mods_tab.packs_changed.connect(self.packs_tab.refresh)
        for tab in (self.mods_tab, self.packs_tab):  # a world was added there: the Worlds tab looks again when it's shown
            tab.packs_changed.connect(lambda: setattr(self.worlds_tab, "loaded_for", None))
        self.mods_tab.mods_changed.connect(self.packs_tab.refresh)  # Iris added or removed
        self.packs_tab.mods_changed.connect(self.mods_tab.reload)
        self.packs_tab.mods_changed.connect(lambda: setattr(self.carry_tab, "detected_for", None))
        self.carry_tab.mods_changed.connect(self._recount_ready)

        self.empty_note = QLabel("No instances yet.\n\nClick “+ New Instance” to make one, “Browse Modpacks” for a "
                                 "ready-made set of mods, or “Import from” to bring in the instances you already "
                                 "have.", park)
        self.empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_note.setWordWrap(True)
        self.empty_note.setMargin(24)
        self.empty_note.setObjectName("Muted")

        # "Found 8 instances in Prism that aren't in Craftd yet": a nudge toward Import from, never automatic
        self.import_notice = QFrame(park)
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
        # 1.8.0: "Want a tour?", for people updating, and for the guide's second half once there's an instance
        self.tour_notice = QFrame(park)
        self.tour_notice.setObjectName("ImportNotice")
        self.tour_label = QLabel()
        self.tour_label.setWordWrap(True)
        self.tour_btn = QPushButton("Show Me Around")
        self.tour_btn.setProperty("primary", True)
        self.tour_btn.clicked.connect(self._take_tour)
        tour_no = QPushButton("Not Now")
        tour_no.clicked.connect(self.dismiss_tour)
        tl = QHBoxLayout(self.tour_notice)
        tl.setContentsMargins(12, 8, 12, 8)
        tl.addWidget(self.tour_label, 1)
        tl.addWidget(self.tour_btn)
        tl.addWidget(tour_no)
        self.tour_notice.hide()
        self.statusBar().showMessage(f"Craftd {__version__}")
        # the status bar's right side: playtime (like Prism's)
        self.playtime_label = FittedLabel()  # in full when there's room; "…" rather than a wider window
        self.playtime_label.setObjectName("Muted")
        self.playtime_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.statusBar().addPermanentWidget(self.playtime_label)
        # ▶ the instance played last, one click (or Ctrl+L) away
        self.play_last_btn = QPushButton(park)
        self.play_last_btn.setObjectName("PlayLast")
        self.play_last_btn.clicked.connect(self.play_last)
        self.play_last_btn.hide()
        self._shortcuts()
        self.apply_layout(refresh=False)

        self.refresh_instances()
        self.update_account_button()
        self.update_import_notice()
        self.runner.run(lambda p: app.refresh_game_versions(), on_error=lambda _: None)
        if app.settings.check_waitlist_on_start:
            self._check_waitlists()
        self._find_old_modpacks()
        self._find_missing_logos()
        self.setAcceptDrops(True)  # modpacks, instance zips, mods, packs and worlds (1.6.4)
        from .dropzone import DropOverlay
        self.drop_overlay = DropOverlay(self)

    # ---- layouts (Settings → Layout) --------------------------------------------------------------------
    SHARED = ("section", "back_btn", "list", "search", "settings_btn", "account_btn", "title", "subtitle",
              "detail_icon", "launch_btn", "folder_btn", "remove_btn", "more_btn", "tabs", "empty_note",
              "import_notice", "play_last_btn", "inst_settings_btn", "tour_notice")

    GRID_KEYS = {Qt.Key.Key_Return: "_enter_pressed", Qt.Key.Key_Enter: "_enter_pressed",
                 Qt.Key.Key_F2: "_rename_selected", Qt.Key.Key_Delete: "_delete_selected"}
    if sys.platform == "darwin":
        GRID_KEYS[Qt.Key.Key_Backspace] = "_delete_selected"

    def _shortcuts(self) -> None:
        """Keyboard shortcuts (1.6.1). Ctrl+N/F/L/, work anywhere in the window. Enter, F2 and Delete belong to
        the instances themselves (eventFilter), and Esc only goes back when nothing else used it (keyPressEvent),
        so the Mods list keeps its own Delete and Esc, and typing in a box never triggers them."""
        for key, method in (("Ctrl+N", "new_instance"), ("Ctrl+F", "focus_search"), ("Ctrl+L", "play_last"),
                            ("Ctrl+,", "open_settings")):
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(lambda m=method: getattr(self, m)() if self.cover is None else None)
        self.list.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.list and event.type() == QEvent.Type.KeyPress and \
                not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            method = self.GRID_KEYS.get(event.key())
            if method:
                getattr(self, method)()
                return True
        return super().eventFilter(obj, event)

    # ---- dropping files onto the window (1.6.4) ---------------------------------------------------------
    def dragEnterEvent(self, event) -> None:
        from ..dropped import classify
        from .dropzone import dropped_paths, hint
        paths = dropped_paths(event)
        if not paths or self.cover is not None:
            return
        self._dragged = [classify(p) for p in paths]
        text, ok = hint(self._dragged, self.current(), getattr(self.app.client, "has_curseforge", False))
        self.drop_overlay.show_hint(text, ok)
        event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.drop_overlay.hide()

    def dropEvent(self, event) -> None:
        from ..dropped import classify
        from .dropzone import dropped_paths
        self.drop_overlay.hide()
        items = [classify(p) for p in dropped_paths(event)]
        if items:
            event.acceptProposedAction()
            self.add_dropped(items)

    def add_dropped(self, items) -> None:
        """Do the right thing with each dropped file."""
        from .dropzone import NEEDS_INSTANCE
        inst = self.current()
        by_kind: dict[str, list] = {}
        for d in items:
            by_kind.setdefault(d.kind, []).append(d.path)
        notes = []
        if by_kind.keys() & NEEDS_INSTANCE and inst is None:
            QMessageBox.information(self, "Craftd", "Select an instance first, then drop the files on Craftd again.")
            return
        if "mod" in by_kind:
            if inst.loader == "vanilla":
                notes.append(f"{inst.name} is Vanilla, so it can't use mods. Drop them on a Fabric, Quilt, NeoForge "
                             "or Forge instance.")
            else:
                self.shell.focus_tabs(self.mods_tab)
                self.mods_tab.add_files([str(p) for p in by_kind["mod"]])
        for kind, section in (("resourcepack", self.packs_tab.resourcepacks), ("shaderpack", self.packs_tab.shaders)):
            if kind in by_kind:
                self.shell.focus_tabs(self.packs_tab)
                section.add_files([str(p) for p in by_kind[kind]])
        if "world" in by_kind:
            self._import_worlds(inst, by_kind["world"])
        for path in by_kind.get("instance", []):
            self._import_instance_zip(path)
        if "curseforge" in by_kind and not getattr(self.app.client, "has_curseforge", False):
            notes.append("This copy of Craftd has no CurseForge key, so it can't install CurseForge modpacks. Install "
                         "it in the CurseForge app or Prism, then bring it in with Import from.")
        if "datapack" in by_kind:
            notes.append("Data packs go inside a world: in the Worlds tab, pick the world, press Show in Folder and "
                         "put the file in its datapacks folder.")
        if "unknown" in by_kind:
            notes.append("Craftd doesn't know what to do with: " + ", ".join(p.name for p in by_kind["unknown"])
                         + ". It takes modpacks (.mrpack), Prism/MultiMC instance zips, mods (.jar), resource packs, "
                           "shaders and worlds.")
        if notes:
            QMessageBox.information(self, "Craftd", "\n\n".join(notes))
        packs = by_kind.get("modpack", []) + (by_kind.get("curseforge", [])
                                              if getattr(self.app.client, "has_curseforge", False) else [])
        for path in packs:  # last: each opens its own window
            self.import_mrpack(str(path))

    def _import_worlds(self, inst: Instance, paths) -> None:
        from .. import worlds as worldlib

        def work(progress):
            return [worldlib.import_world(p, inst, progress).name for p in paths]

        def done(names):
            self.statusBar().showMessage(f"Added {', '.join(names)} to {inst.name}", 8000)
            self.shell.focus_tabs(self.worlds_tab)
            self.worlds_tab.reload()

        self.runner.run(work, on_done=done,
                        on_error=lambda msg: QMessageBox.warning(self, "Craftd", f"Couldn't add the world: {msg}"))

    def _import_instance_zip(self, path: Path) -> None:
        from ..dropped import import_instance_zip

        def done(new):
            self.refresh_instances(select_id=new.id)
            self.statusBar().showMessage(f"Added {new.name} from {path.name}", 8000)

        self.runner.run(lambda p: import_instance_zip(self.app.manager, path, self.app.home / "tmp", p), on_done=done,
                        on_error=lambda msg: QMessageBox.warning(self, "Craftd", f"Couldn't bring in {path.name}: "
                                                                               f"{msg}"))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        overlay = getattr(self, "drop_overlay", None)
        if overlay is not None and overlay.isVisible():
            overlay.setGeometry(self.rect().adjusted(24, 24, -24, -24))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.go_back()  # Esc that nothing else wanted (the Mods list clears its checks with it first)
            return
        super().keyPressEvent(event)

    def focus_search(self) -> None:
        """Ctrl+F: the search box (Classic and Rail; Rail goes to the Instances page first)."""
        if self.search.parent() is self.parking:
            self.statusBar().showMessage("Search is in the Classic and Rail layouts (Settings → Layout).", 5000)
            return
        self.shell.show_instances()
        self.search.setFocus()
        self.search.selectAll()

    def go_back(self) -> None:
        """Esc: out of a folder or a search, or (Rail) back to the Instances page."""
        if self.shell.back():
            return
        if self.search.text():
            self.search.clear()
        elif self.open_folder_id:
            self.show_folder(None)

    def _selected_entry(self):
        row = self.list.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) else (None, None)

    def _enter_pressed(self) -> None:
        kind, obj = self._selected_entry()
        if kind == "folder":
            self.show_folder(obj.id)
        elif kind == "instance":
            self.launch_or_stop(obj)

    def _rename_selected(self) -> None:
        kind, obj = self._selected_entry()
        if kind == "folder":
            self.rename_folder(obj.id)
        elif kind == "instance":
            self.rename_instance()

    def _delete_selected(self) -> None:
        kind, obj = self._selected_entry()
        if kind == "instance":
            self.remove_instance()
        elif kind == "folder":
            self.delete_folder(obj.id)

    def apply_layout(self, name: str | None = None, refresh: bool = True) -> None:
        """Arrange the window as Craftd, Classic or Rail (default: the saved choice). The shared pieces are
        parked, the layout builds around them, and the old arrangement is dropped."""
        from .layouts import SHELLS
        s = self.app.settings
        name = name if name in SHELLS else s.layout if s.layout in SHELLS else "craftd"
        if self.shell is not None:
            self.shell.teardown()
        for attr in self.SHARED:
            getattr(self, attr).setParent(self.parking)
        self.stack = None
        self.sidebar = self.splitter = self.grip = self.brand_logo = None
        self.search.blockSignals(True)
        self.search.clear()
        self.search.fit()
        self.search.blockSignals(False)
        self.filter_text, self.filter_kind, self.sort_key = "", "all", None
        shell = SHELLS[name](self)
        self.shell = shell
        body = shell.build()
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.tour_notice)
        cl.addWidget(self.import_notice)
        cl.addWidget(body, 1)
        self.setCentralWidget(central)  # the old arrangement goes; the shared pieces are already out of it
        for attr in self.SHARED:  # reparenting hides a widget: show the ones this layout uses
            w = getattr(self, attr)
            if w.parent() is not self.parking and attr not in ("back_btn", "import_notice", "play_last_btn", "tour_notice"):
                w.show()
        self.list.set_mode(shell.grid_mode, s.tile_size)
        self.statusBar().setVisible(s.status_bar)
        self.set_sidebar_side(self.layout_side(), save=False)
        if refresh:
            self.refresh_instances()
            self.update_account_button()
            self.update_import_notice()
            self.update_tour_notice()
        shell.games_changed()

    def build_stack(self, icon: bool = False, more: bool = False) -> QStackedWidget:
        """The empty note and the selected instance's details (header + tabs), for layouts that show them."""
        header = QHBoxLayout()
        if icon:
            header.addWidget(self.detail_icon)
            header.addSpacing(6)
        titles = QVBoxLayout()
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        header.addLayout(titles, 1)
        header.addWidget(self.launch_btn)
        header.addWidget(self.inst_settings_btn)
        header.addWidget(self.folder_btn)
        header.addWidget(self.more_btn if more else self.remove_btn)
        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(20, 16, 20, 12)
        dl.addLayout(header)
        dl.addWidget(self.tabs, 1)
        stack = QStackedWidget()
        stack.addWidget(self.empty_note)
        stack.addWidget(detail)
        return stack

    def set_filter(self, text: str | None = None, kind: str | None = None, sort: str | None = None) -> None:
        """Classic/Rail: search, the All / Craftd / Linked chips, and the sort order."""
        if text is not None:
            self.filter_text = text.strip()
        if kind is not None:
            self.filter_kind = kind
        if sort is not None:
            self.sort_key = sort
            if self.app.settings.instance_sort != sort:
                self.app.settings.instance_sort = sort
                self.app.settings.save(self.app.home)
        self.refresh_instances(only_grid=True)

    def _card_play(self, inst_id: str) -> None:
        inst = next((i for i in self.instances if i.id == inst_id), None)
        if inst:
            self.launch_or_stop(inst)

    def _more_menu(self) -> None:
        inst = self.current()
        if inst:
            self.instance_menu(inst).exec(self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height())))

    def _games_changed(self) -> None:
        self.shell.games_changed()
        for tab in (self.worlds_tab, self.shots_tab, self.logs_tab):
            tab.games_changed()  # worlds can't change while playing; new screenshots after; the live log
        self.refresh_instances()  # the cards' ▶ / ⏹, and playtime everywhere

    # ---- instance grid -----------------------------------------------------------------------------
    def refresh_instances(self, select_id: str | None = None, only_grid: bool = False) -> None:
        """Rebuild the grid: the instances (and folders) at the current level, with their icons.
        only_grid: just the order or what's listed changed, so the open instance's mods aren't read again (1.9.1)."""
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

        query = self.filter_text.lower()
        filtering = bool(query) or self.filter_kind != "all"
        if filtering:  # searching or filtering: every match, folders or not
            folder = None
            entries = [("instance", i) for i in self.instances
                       if (not query or query in i.name.lower() or query in i.summary.lower())
                       and (self.filter_kind == "all" or (self.filter_kind == "linked") == i.linked)]
        elif folder:
            entries = [("instance", by_id[i]) for i in folder.instances if i in by_id]
        else:
            in_folders = {i for f in folders.folders for i in f.instances}
            entries = [("instance", i) for i in self.instances if i.id not in in_folders] + \
                      [("folder", f) for f in folders.folders]
            if self.sort_key in (None, "mine"):
                entries = folders.arranged(entries)  # the way you dragged them (1.9.1)
        self.list.can_arrange = not filtering
        if self.sort_key not in (None, "mine"):
            entries = self._sorted(entries)
        pinned = self.app.activity.pinned
        entries = sorted(entries, key=lambda e: not (e[0] == "instance" and pinned(e[1].id)))  # pins first
        self.entries = entries
        self.back_btn.setVisible(folder is not None)
        self.section.setText(folder.name.upper() if folder else
                             f"{len(entries)} FOUND" if filtering else "INSTANCES")

        size = self.list.icon_size
        self.list.blockSignals(True)
        self.list.clear()
        for kind, obj in entries:
            item = QListWidgetItem(obj.name)
            item.setData(ENTRY_ROLE, (kind, obj.id))
            if kind == "instance":
                item.setData(Qt.ItemDataRole.UserRole, obj.id)
                item.setData(BADGE_ROLE, self.ready_counts.get(obj.id, 0))
                item.setData(UPDATES_ROLE, self.app.updates.count(obj.id))
                item.setData(ICON_ROLE, self.instance_pixmap(obj, size))
                played = self.played_text(obj)
                item.setToolTip(f"{obj.name}\nMinecraft {obj.summary}" +
                                (f" · {obj.launcher_label}" if obj.linked else " · Craftd only") + f"\n{played}" +
                                ("\nPinned to the top" if pinned(obj.id) else "") +
                                (f"\n{news}" if (news := self.app.updates.text(obj.id)) else ""))
                item.setData(PIN_ROLE, pinned(obj.id))
                running = obj.id in self.running
                bits = [f"{obj.loader_label} {obj.game_version}"]
                if obj.linked:
                    bits.append(obj.launcher_label)
                if running:
                    bits.append("Playing")
                if self.ready_counts.get(obj.id):
                    bits.append(f"{self.ready_counts[obj.id]} ready")
                item.setData(SUBTITLE_ROLE, " · ".join(bits))
                item.setData(PLAYED_ROLE, "" if running else self._card_played(obj))
                item.setData(PLAY_ROLE, "stop" if running else "play" if can_launch(obj) is None else "off")
            else:
                item.setData(ICON_ROLE, icon_from_file(folders.icon_path(obj.icon), size) or default_folder_icon(size))
                inside = sum(1 for i in obj.instances if i in by_id)
                item.setData(SUBTITLE_ROLE, f"Folder · {inside} instance{'' if inside == 1 else 's'}")
                item.setData(PLAY_ROLE, "")
                item.setToolTip(f"{obj.name}: {inside} instance(s)\nClick to open. Drag instances onto its middle to add them.")
            self.list.addItem(item)

        if current not in by_id:
            current = self.instances[0].id if self.instances else None
        self._current_id = current
        row = next((n for n, (k, o) in enumerate(entries) if k == "instance" and o.id == current), -1)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        if not (only_grid and current and self.mods_tab.inst and self.mods_tab.inst.id == current):
            self._show(by_id.get(current))
        if self.app.settings.guide == "started":
            self.update_tour_notice()

    def instance_pixmap(self, inst: Instance, size: int):
        """A custom icon picked in Craftd, else the picture its own launcher shows (Prism/MultiMC's icon, the
        Modrinth App's or CurseForge's modpack logo, the Minecraft Launcher's own picture), else a grass block."""
        from ..folders import launcher_icon
        custom = self.app.folders.icon_path(self.app.folders.instance_icons.get(inst.id, ""))
        return (icon_from_file(custom, size) or icon_from_file(launcher_icon(inst), size)
                or self._linked_icon(inst, size) or default_instance_icon(size))

    def _sorted(self, entries: list) -> list:
        """Classic's and Rail's sort: instances by name, last played, newest first, or newest Minecraft first;
        folders stay after them."""
        insts = [e for e in entries if e[0] == "instance"]
        rest = [e for e in entries if e[0] != "instance"]
        if self.sort_key == "played":  # last played first; never played at the end, by name
            last = self.app.activity.last_played
            insts.sort(key=lambda e: (-(last(e[1]) or 0), e[1].name.lower()))
        elif self.sort_key == "newest":
            insts.sort(key=lambda e: -(e[1].created or 0))
        elif self.sort_key == "version":
            order = {v.get("version"): n for n, v in enumerate(self.app.game_versions or [])}
            insts.sort(key=lambda e: (order.get(e[1].game_version, len(order)), e[1].name.lower()))
        else:
            insts.sort(key=lambda e: e[1].name.lower())
        return insts + rest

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
        elif kind == "instance":
            self.shell.instance_clicked(next((i for i in self.instances if i.id == ident), None))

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

    def launch(self, inst: Instance | None = None, account: str | None = None,
               join: tuple[str, str] | None = None) -> None:
        """Launch (as `account` and opening `join` this once, if given; otherwise the instance's own settings)."""
        inst = inst or self.current()
        if not inst or inst.id in self.running:
            return
        why = can_launch(inst)
        if why:
            QMessageBox.information(self, "Craftd", f"{why}\n\nFor now, play {inst.name} in "
                                    f"{inst.launcher_label if inst.kind == 'prism' else 'Prism'}.")
            return
        dlg, ok = self._check_and_launch(inst, account, join)
        if dlg is None:
            return
        if dlg.game:
            self.running[inst.id] = dlg.game
            self._launched_with[inst.id] = state_of(inst)
            self.app.activity.started(inst.id, dlg.game.started)
            self._game_timer.start()
            self._update_discord()
            if self.app.settings.open_log_on_launch:  # watch it start (Settings → General → Launching)
                if self.current() is None or self.current().id != inst.id:  # Play Last / a card's ▶
                    self.refresh_instances(select_id=inst.id)
                self.show_logs()
            plan = dlg.game.plan
            opening = ""
            if plan.joining:
                opening = f", opening {'the world' if plan.joining[0] == 'world' else 'the server'} {plan.joining[1]}"
            self.statusBar().showMessage(" ".join([f"Minecraft {inst.game_version} is running ({inst.name}{opening})."]
                                                  + plan.notes + ["The Logs tab shows what it prints."]))
            self._update_launch_button()
            self._games_changed()
        elif ok and dlg.needs_sign_in:
            self.open_settings("Accounts")
            self.update_account_button()

    def _check_and_launch(self, inst: Instance, account: str | None, join: tuple[str, str] | None):
        """The Launch window, with the check before launch first (1.9.0). Returns (the window, exec()'s answer), or
        (None, 0) if you decided not to launch after all."""
        from .problems import ProblemsDialog
        checks = self.app.launch_checks
        check = self.app.settings.check_mods_before_launch and checks.needed(inst)
        changed, turned_off = False, set()
        while True:
            dlg = LaunchDialog(self.app, self.runner, inst, self, account=account, join=join, check=check,
                               turned_off=turned_off)
            ok = dlg.exec()
            answer = None
            if dlg.problems:
                ask = ProblemsDialog(self.app, self.runner, inst, dlg.problems, self)
                answer = ask.exec()
                changed = changed or ask.changed
                turned_off |= ask.turned_off
                if answer == ProblemsDialog.ANYWAY:
                    checks.remember(inst, "anyway")
                    check = False
                if answer in (ProblemsDialog.ANYWAY, ProblemsDialog.AGAIN):
                    continue
            if changed and self.current() and self.current().id == inst.id:
                self.mods_tab.reload()
                self.carry_tab.detected_for = None
            return (None, 0) if answer is not None else (dlg, ok)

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
            if getattr(game.plan, "post_exit", ""):  # the instance's after-exit command, in the background
                threading.Thread(target=run_post_exit, args=(game.plan, code), daemon=True).start()
            seconds = self.app.activity.finished(inst_id, game.started)
            played = f"played {duration(seconds) or 'under a minute'}"
            inst = game.plan.inst
            self._update_launch_button()
            self._games_changed()
            self._update_discord()
            mods = self._launched_with.pop(inst_id, None)
            if code == 0 and mods:  # it ran fine with these mods: no need to check them again
                self.app.launch_checks.remember(inst, "good", mods)
            if code == 0 or game.stopped_by_user:
                self.statusBar().showMessage(f"Minecraft closed ({inst.name}, {played}).", 10000)
                continue
            self.statusBar().showMessage(f"Minecraft closed with an error ({inst.name}, exit code {code}).")
            self.notifier("crashes", f"{inst.name} crashed", "Open Craftd to see what went wrong.")
            choice = CrashedDialog(game, code, self).exec()
            if choice == CrashedDialog.CRASH_HELP:
                self.refresh_instances(select_id=inst_id)
                self.show_logs(crash_help=True)
            elif choice == CrashedDialog.LOG:
                self.refresh_instances(select_id=inst_id)
                self.show_logs()
        if not self.running:
            self._game_timer.stop()
        self._update_playtime()  # counts up while a game runs

    def _update_discord(self) -> None:
        """Settings → General → Discord: the game started last, or nothing."""
        games = self.running.values() if self.app.settings.discord_status else []
        game = max(games, key=lambda g: g.started, default=None)
        if game is None:
            self.app.discord.clear()
        else:
            inst = game.plan.inst
            self.app.discord.show(inst.name, f"{inst.loader_label} {inst.game_version}", game.started)

    def show_folder(self, folder_id: str | None) -> None:
        """Show what's in a sidebar folder (None: back to all instances). The selected instance stays on screen."""
        self.open_folder_id = folder_id
        self.refresh_instances()

    def _show(self, inst: Instance | None) -> None:
        if self.stack is not None:
            self.stack.setCurrentIndex(1 if inst else 0)
        if inst:
            self.title.setText(inst.name)
            kind = f"Linked {inst.launcher_label} instance" if inst.linked else "Craftd instance"
            from ..packupdate import load_record
            pack = load_record(inst)
            if pack:
                kind = f"{pack.name} {pack.version}".strip() + " modpack"
            played = duration(self.app.activity.played(inst, self._running_since(inst)))
            played = f"Played {played}" if played else "Not played yet"
            self.subtitle.setText(f"Minecraft {inst.game_version} · {inst.loader_text} · {kind} · {played} · "
                                  f"{inst.game_dir}")
            self.remove_btn.setText("Unlink" if inst.linked else "Delete")
        self._update_launch_button()
        self.mods_tab.set_instance(inst)
        self.packs_tab.set_instance(inst)
        self.carry_tab.set_instance(inst)
        self.logs_tab.set_instance(inst)
        for tab in (self.worlds_tab, self.shots_tab, self.notes_tab):
            if getattr(tab, "inst", None) is not inst:
                tab.set_instance(inst)
        if inst and self.tabs.currentWidget() is self.carry_tab:
            self.carry_tab.ensure_detected()
        if self.shell is not None:
            self.shell.instance_shown(inst)
        self._update_playtime()

    # ---- playtime (1.6.1) ------------------------------------------------------------------------------
    def _running_since(self, inst: Instance) -> float | None:
        game = self.running.get(inst.id)
        return getattr(game, "started", None) if game else None

    def played_text(self, inst: Instance) -> str:
        """"Played 12h 40m · last played today", or "Not played yet"."""
        act = self.app.activity
        played = duration(act.played(inst, self._running_since(inst)))
        if inst.id in self.running:
            return f"Played {played or 'under a minute'} · playing now"
        last = when(act.last_played(inst))
        if not played:
            return "Not played yet" if not last else f"Last played {last}"
        return f"Played {played}" + (f" · last played {last}" if last else "")

    def _card_played(self, inst: Instance) -> str:
        """A card's third line: "12h 40m · today"."""
        act = self.app.activity
        bits = [b for b in (duration(act.played(inst)), when(act.last_played(inst))) if b]
        return " · ".join(bits)

    def _update_playtime(self) -> None:
        """The status bar's right side: the selected instance's playtime, and the total across all of them."""
        inst = self.current()
        total = duration(self.app.activity.total(self.instances, self.running))
        parts = []
        if inst:
            parts.append(f"{inst.name}: {self.played_text(inst)[0].lower()}{self.played_text(inst)[1:]}")
        parts.append(f"Total playtime: {total or 'none yet'}")
        self.playtime_label.setText("   |   ".join(parts))
        self._update_play_last()

    def play_last_instance(self) -> Instance | None:
        """The instance played most recently (through Craftd, or in Prism/MultiMC for linked ones)."""
        last = self.app.activity.last_played
        played = [(last(i), i) for i in self.instances if last(i)]
        return max(played, key=lambda p: p[0])[1] if played else None

    def _update_play_last(self) -> None:
        inst = self.play_last_instance()
        btn = self.play_last_btn
        btn.setVisible(inst is not None and btn.parent() is not self.parking)
        if inst is None:
            return
        name = inst.name if len(inst.name) <= 18 else inst.name[:17] + "…"
        running = inst.id in self.running
        btn.setText(f"▶ {name}" if not running else f"Playing {name}")
        btn.setEnabled(not running and can_launch(inst) is None)
        btn.setToolTip(f"Play {inst.name} again: the one you played last (Ctrl+L)" if not running else
                       f"{inst.name} is running")

    def play_last(self) -> None:
        inst = self.play_last_instance()
        if inst and inst.id not in self.running and can_launch(inst) is None:
            self.refresh_instances(select_id=inst.id)
            self.launch(inst)

    def toggle_pin(self, inst: Instance) -> None:
        on = not self.app.activity.pinned(inst.id)
        self.app.activity.set_pinned(inst.id, on)
        self.statusBar().showMessage(f"Pinned {inst.name} to the top" if on else f"Unpinned {inst.name}", 5000)
        self.refresh_instances(select_id=inst.id)

    # ---- folders and icons ---------------------------------------------------------------------------
    def new_folder(self, with_instance: str | None = None) -> None:
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:", QLineEdit.EchoMode.Normal, "")
        if not ok or not name.strip():
            return
        folder = self.app.folders.create(name)
        if with_instance:
            self.app.folders.move(with_instance, folder.id)
        self.refresh_instances()

    def move_tile(self, source: int, before: int) -> None:
        """A tile was dragged to another spot: keep the new order (of the main grid, or of the open folder). In Classic
        and Rail that switches the sort to My order, starting from what was on the screen."""
        if not 0 <= source < len(self.entries) or self.filter_text or self.filter_kind != "all":
            return
        entries = list(self.entries)
        entry = entries.pop(source)
        entries.insert(before - (before > source), entry)
        self.app.folders.arrange(entries, self.open_folder_id)
        if self.sort_key not in (None, "mine"):
            box = getattr(self.shell, "sort", None)
            if box is not None:
                box.setCurrentIndex(box.findData("mine"))  # and that refreshes the grid
        else:
            self.refresh_instances(only_grid=True)
        name = entry[1].name
        pinned = self.app.activity.pinned
        if entry[0] == "instance" and pinned(entry[1].id) and self.entries[:len(entries)] != entries:
            self.statusBar().showMessage(f"{name} is pinned, so it stays at the top. Unpin it to move it further down.", 8000)
        elif self.entries != entries:
            self.statusBar().showMessage(f"Moved {name}, after your pinned instances", 6000)
        else:
            self.statusBar().showMessage(f"Moved {name}", 4000)

    def reset_order(self) -> None:
        self.app.folders.reset_order()
        self.refresh_instances(only_grid=True)
        self.statusBar().showMessage("Your instances are back in their usual order", 5000)

    def move_to_folder(self, instance_id: str, folder_id: str | None) -> None:
        self.app.folders.move(instance_id, folder_id)
        target = self.app.folders.get(folder_id) if folder_id else None
        self.statusBar().showMessage(f"Moved to {target.name}" if target else "Moved back to all instances", 5000)
        self.refresh_instances(only_grid=True)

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
        if self.app.folders.order and self.sort_key in (None, "mine"):
            menu.addAction("Reset Order", self.reset_order)
        return menu

    def _tab_changed(self, _index: int) -> None:
        if self.tabs.currentWidget() is self.packs_tab:
            if not self.packs_tab.loading:  # showing it may have started that already
                self.packs_tab.reload()  # packs added in Minecraft or Explorer show up
        elif self.tabs.currentWidget() is self.carry_tab:
            self.carry_tab.ensure_detected()
        elif self.tabs.currentWidget() is self.logs_tab and self.logs_tab.showing_crash_help():
            self.crash_tab.refresh()
            self.crash_tab.mark_seen()

    def _crash_badge(self, unseen: bool) -> None:
        if unseen and self.tabs.currentWidget() is self.logs_tab and self.logs_tab.showing_crash_help() \
                and self.logs_tab.isVisible():
            self.crash_tab.mark_seen()
            return
        self.tabs.setTabText(self.tabs.indexOf(self.logs_tab), "Logs ●" if unseen else "Logs")

    def show_logs(self, crash_help: bool = False) -> None:
        """The Logs tab: the game log, or Crash Help (after a crash)."""
        self.shell.focus_tabs(self.logs_tab)
        if crash_help:
            self.logs_tab.show_crash_help()
        else:
            self.logs_tab.show_game_log()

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
                self.shell.focus_tabs(self.carry_tab)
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
            kinds = "Modrinth modpack (*.mrpack)"
            if getattr(self.app.client, "has_curseforge", False):
                kinds = "Modpacks (*.mrpack *.zip);;Modrinth modpack (*.mrpack);;CurseForge modpack (*.zip)"
            path, _ = QFileDialog.getOpenFileName(self, "Open a modpack file", str(Path.home()), kinds)
            if not path:
                return
        try:
            index = mrpack.open_index(self.app.client, Path(path))
        except mrpack.PackError as exc:
            self._error(str(exc))
            return
        dialog = InstallPackDialog(self.app, index, self)
        if not dialog.exec():
            return
        name = dialog.values()
        from .dialogs import ModpackInstallDialog
        install = ModpackInstallDialog(self.app, self.runner, name or index.name, lambda _p: Path(path), name or None,
                                       parent=self)
        install.exec()
        if install.installed:
            self.refresh_instances(select_id=install.installed.id)
            self.statusBar().showMessage(f"Installed {install.installed.name}. Press ▶ Launch to play.", 15000)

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
        menu.addAction("Unpin" if self.app.activity.pinned(inst.id) else "Pin to Top", lambda: self.toggle_pin(inst))
        menu.addSeparator()
        accounts = list(self.app.accounts)
        if inst.id not in self.running and len(accounts) > 1 and can_launch(inst) is None:
            launch_as = menu.addMenu("Launch As")
            usual = self.app.instance_settings.get(inst).account or self.app.accounts.active_uuid
            for acc in accounts:
                launch_as.addAction(acc.name + (" (usual)" if acc.uuid == usual else ""),
                                    lambda a=acc.uuid: self.launch(inst, account=a))
        menu.addSeparator()
        menu.addAction("Edit Instance…", self.edit_instance)
        menu.addAction("Instance Settings…", lambda: self.instance_settings(inst))
        menu.addAction("Rename…", self.rename_instance)
        menu.addAction("Open Folder", self.open_folder)
        menu.addAction("Copy Instance…", self.copy_instance)
        menu.addAction("Share Instance…", self.share_instance)
        menu.addAction("Create Desktop Shortcut", lambda: self.create_shortcut(inst))
        from ..packupdate import load_record
        if load_record(inst) is not None:
            menu.addAction("Update Modpack…", lambda: self.update_modpack(inst))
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
        """Edit Instance…: the Classic layout opens the instance's tabs in their own window (like Prism); the
        others change its Minecraft version and loader."""
        if self.shell is not None and self.shell.name == "classic":
            self.shell.open_window()
            return
        self.change_version()

    def instance_settings(self, inst: Instance | None = None) -> None:
        """Instance Settings…: this instance's own Java, memory, window, commands, account and what it opens."""
        from .instsettings import InstanceSettingsDialog
        inst = inst or self.current()
        if not inst:
            return
        if InstanceSettingsDialog(self.app, inst, self, running=inst.id in self.running).exec():
            self.statusBar().showMessage(f"Saved {inst.name}'s settings", 6000)

    def play_world(self, inst: Instance, join: tuple[str, str]) -> None:
        """Worlds tab → Play This World / Join This Server: launch straight into it, this once."""
        if inst.id in self.running:
            return
        self.launch(inst, join=join)

    def handle_message(self, message: str) -> None:
        """From a second Craftd start (gui/single.py): come to the front, and launch an instance for a shortcut."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if not message.startswith("launch "):
            return
        if self.cover is not None:
            if not hasattr(self.cover, "finish"):  # the setup: it's not ready to play yet
                return
            self.cover.finish()  # the guide
        inst_id = message[len("launch "):].strip()
        inst = self.app.manager.get(inst_id)
        if inst is None:
            QMessageBox.information(self, "Craftd", "The instance this shortcut was made for isn't in Craftd anymore. "
                                    "You can delete the shortcut.")
            return
        self.refresh_instances(select_id=inst.id)
        if inst.id in self.running:
            self.statusBar().showMessage(f"{inst.name} is already running", 6000)
            return
        if QApplication.activeModalWidget() is not None:
            self.statusBar().showMessage(f"Close the open window first, then launch {inst.name}", 8000)
            return
        self.launch(inst)

    def create_shortcut(self, inst: Instance | None = None) -> None:
        """Create Desktop Shortcut: double-click it to launch this instance (1.6.4)."""
        from PySide6.QtCore import QStandardPaths
        from .. import shortcuts
        inst = inst or self.current()
        if not inst:
            return
        desktop = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
                       or shortcuts.default_desktop())
        folder = self.app.home / "shortcuts"
        folder.mkdir(parents=True, exist_ok=True)
        windows = sys.platform.startswith("win")
        icon = folder / f"{shortcuts.file_name(inst.id)}.{'ico' if windows else 'png'}"
        pm = self.instance_pixmap(inst, 256)
        if pm.isNull() or not pm.save(str(icon), "ICO" if windows else "PNG"):
            fallback = ICON_FILE.with_suffix(".ico") if windows else ICON_FILE
            icon = fallback if fallback.is_file() else None
        try:
            path = shortcuts.create(inst, desktop, icon)
        except (OSError, subprocess.SubprocessError) as exc:
            QMessageBox.warning(self, "Craftd", f"Couldn't make the shortcut: {exc}")
            return
        self.statusBar().showMessage(f"Made {path.name} on your desktop: double-click it to play {inst.name}", 10000)

    def update_modpack(self, inst: Instance | None = None) -> None:
        """Update Modpack…: a newer version of the Modrinth modpack this instance came from (1.6.4)."""
        from ..packupdate import load_record
        from .packupdate import UpdateModpackDialog
        inst = inst or self.current()
        rec = load_record(inst) if inst else None
        if not inst or rec is None:
            return
        if not rec.updatable:
            QMessageBox.information(self, "Craftd", f"{rec.name} isn't on Modrinth (it was made with Share Instance "
                                    "or by hand), so there's nowhere to get a newer version from.")
            return
        dlg = UpdateModpackDialog(self.app, self.runner, inst, rec, running=inst.id in self.running, parent=self)
        dlg.finished.connect(lambda _r: self.refresh_instances(select_id=inst.id))
        dlg.exec()
        if dlg.updated is not None:
            self.statusBar().showMessage(f"Updated {inst.name} to {rec.name} "
                                         f"{(load_record(dlg.updated) or rec).version}", 8000)
            self.app.updates.forget(inst.id)
            self._show_updates(inst.id)

    def _find_old_modpacks(self) -> None:
        """Modpacks installed before 1.6.4 have no record of where they came from: look for their .mrpack in the
        download cache (in the background), so Update Modpack works for them too."""
        from ..packupdate import adopt, record_path
        cache = self.app.home / "cache" / "modpacks"
        if not cache.is_dir() or not any(cache.glob("*.mrpack")):
            return
        todo = [i for i in self.app.manager.list()
                if i.kind == "craftd" and not record_path(i).exists() and i.mods_dir.is_dir()
                and any(i.mods_dir.iterdir())]
        if not todo:
            return

        def work(_p):
            return [i.id for i in todo if adopt(i, self.app.client, cache) is not None]

        def done(found):
            if found and self.current() and self.current().id in found:
                self._show(self.current())

        self.runner.run(work, on_done=done, on_error=lambda _m: None)

    def _find_missing_logos(self) -> None:
        """CurseForge modpacks installed before 1.7.1 can be missing their logo: get it in the background, once per
        instance (and never over an icon you picked)."""
        from ..log import log
        from ..packupdate import find_missing_logo, needs_logo
        if not getattr(self.app.client, "has_curseforge", False):
            return
        icons = self.app.folders.instance_icons
        todo = [i for i in self.app.manager.list() if i.kind == "craftd" and i.id not in icons and needs_logo(i)]
        if not todo:
            return
        packs, logos = self.app.home / "cache" / "modpacks", self.app.home / "cache" / "logos"

        def work(_p):
            found = {}
            for inst in todo:
                try:
                    logo = find_missing_logo(inst, self.app.client, packs, logos)
                except Exception as exc:  # offline, or CurseForge is down: tried again next time Craftd starts
                    log.warning("Couldn't get the logo for %s: %s", inst.name, exc)
                    continue
                if logo:
                    found[inst.id] = logo
            return found

        def done(found):
            changed = False
            for inst_id, logo in found.items():
                if inst_id in self.app.folders.instance_icons or self.app.manager.get(inst_id) is None:
                    continue  # you picked an icon, or deleted it, in the meantime
                try:
                    self.app.folders.set_instance_icon(inst_id, logo)
                    changed = True
                except (OSError, ValueError) as exc:
                    log.warning("Couldn't use the logo %s: %s", logo, exc)
            if changed:
                self.refresh_instances()

        self.runner.run(work, on_done=done, on_error=lambda _m: None)

    def change_version(self) -> None:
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
        own = self.app.instance_settings.get(inst)

        def copied(new):
            if not own.is_default:  # the copy keeps this instance's own settings
                self.app.instance_settings.set(new.id, own)
            icon = self.app.folders.icon_path(self.app.folders.instance_icons.get(inst.id, ""))
            if icon:  # and its icon, like a modpack's logo (1.7.1)
                try:
                    self.app.folders.set_instance_icon(new.id, icon)
                except (OSError, ValueError):
                    pass
            self.refresh_instances(select_id=new.id)

        self.runner.run(lambda p: (p(f"Copying {inst.name}…"), self.app.manager.copy(inst, name.strip()))[1],
                        on_done=copied,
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
        if self.shell is not None:
            self.shell.account_changed()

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

    # ---- the first start and the guide (1.8.0) -------------------------------------------------------------
    def start_up(self) -> None:
        """Called once, when Craftd's window opens: the setup the first time (or if it was closed halfway); after
        an update, an offer to take the tour."""
        from ..firststart import is_first_start
        self.offer_tour = True
        if self.app.settings.setup == "started" or (not self.app.settings.setup and is_first_start(self.app)):
            self.start_setup()
        else:
            self.update_tour_notice()
        self._update_timer.start()  # and again every few hours while Craftd is open
        QTimer.singleShot(2500, self.look_for_updates)  # once the window has settled

    # ---- updates (1.9.0) -----------------------------------------------------------------------------------------
    def look_for_updates(self) -> None:
        """Check every instance for updates in the background, for the badges on their tiles."""
        if self._looking or not self.app.settings.check_updates_on_start:
            return
        self._looking = True
        app, stop = self.app, self._stop_looking

        def done(more):
            self._looking = False
            if stop.is_set():
                return
            for inst in self.app.manager.list():
                self._show_updates(inst.id)
            names = [i.name for i in self.app.manager.list() if i.id in more]
            if names:
                shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
                self.notifier("updates", "Updates are ready", shown)

        def failed(_message):
            self._looking = False

        self.runner.run(lambda _p: app.updates.look_everywhere(app, stop), on_done=done, on_error=failed,
                        progress=lambda _t: None)

    def _show_updates(self, inst_id: str) -> None:
        """Put an instance's update badge on its tile (without rebuilding the grid), and its updates in the Mods tab."""
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == inst_id and item.data(ENTRY_ROLE)[0] == "instance":
                news = self.app.updates.text(inst_id)
                tip = [line for line in item.toolTip().split("\n") if not line.endswith((" is available", " mod update",
                                                                                         " mod updates"))]
                item.setToolTip("\n".join(tip + ([news] if news else [])))
                item.setData(UPDATES_ROLE, self.app.updates.count(inst_id))
        if self.current() and self.current().id == inst_id:
            self.mods_tab.use_updates()

    def start_setup(self) -> None:
        from .setup import SetupCover
        if self.cover is None:
            SetupCover(self).open()

    def start_guide(self, only: str | None = None, start: str | None = None) -> None:
        """The whole guide, one step of it (`only`), or its second part (start="first")."""
        from .guide import Guide
        if self.cover is None:
            self.tour_notice.hide()
            Guide(self, only=only, start=start).open()

    def save_settings(self) -> None:
        try:
            self.app.settings.save(self.app.home)
        except OSError:
            pass

    def update_tour_notice(self) -> None:
        """People who already used Craftd never see the setup: offer them the tour once. And after a guide without
        any instances, its second half once there is one."""
        s = self.app.settings
        text = ""
        if self.cover is None and self.offer_tour:
            if s.guide == "started" and self.instances:
                text = "You have your first instance. Want to see what you can do with it?"
            elif not s.setup and not s.guide:
                text = "New in 1.8.0: a quick tour of Craftd. It takes about a minute, and it's in Settings → Guide too."
        self.tour_label.setText(text)
        self.tour_notice.setVisible(bool(text))

    def _take_tour(self) -> None:
        half = self.app.settings.guide == "started"
        self.app.settings.setup = "done"
        self.start_guide(start="first" if half else None)

    def dismiss_tour(self) -> None:
        self.app.settings.setup = self.app.settings.guide = "done"
        self.save_settings()
        self.tour_notice.hide()

    def unlink_instance(self) -> None:
        inst = self.current()
        if inst and QMessageBox.question(
                self, "Craftd", f"Unlink {inst.name} from Craftd?\n\nIt stays in {inst.launcher_label}, "
                "untouched.") == QMessageBox.StandardButton.Yes:
            self.app.manager.remove(inst)
            self.app.folders.forget_instance(inst.id)
            self.app.activity.forget(inst.id)
            self.app.instance_settings.forget(inst.id)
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
            self.app.activity.forget(inst.id)
            self.app.instance_settings.forget(inst.id)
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
                self.notifier("updates", "Your waitlist has news", f"{total} waitlisted mod(s) now have builds.")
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
        dialog = SettingsDialog(self.app, self.themer, self, page=page)
        if dialog.exec():
            s = self.app.settings
            if s.layout != self.shell.name:  # Layout: a different layout
                self.apply_layout()
            else:  # Layout → Fine-tune
                self.list.set_mode(self.shell.grid_mode, s.tile_size)
                self.statusBar().setVisible(s.status_bar)
                self.shell.settings_changed()
                self.set_sidebar_side(self.layout_side(), save=False)
            self._update_discord()  # turned on or off while a game runs
            self.update_import_notice()  # a launcher folder may have been set
            self.carry_tab.set_instance(self.current())  # new Carry Over defaults show right away
            self.carry_tab.detected_for = None
            if self.tabs.currentWidget() is self.carry_tab:
                self.carry_tab.ensure_detected()
        self.update_account_button()
        then = dialog.then
        discard(dialog, dialog.runner, dialog.skins_panel.runner)
        if then:  # Settings → Guide: once Settings has closed
            then()

    def _set_brand_logo(self) -> None:
        from . import theme
        if self.brand_logo is None:  # not the Craftd layout
            return
        size = theme.logo_size_for_brand()
        self.brand_logo.setPixmap(theme.logo_pixmap(size))
        self.grip.set_size(24 if size <= 32 else 32)

    # ---- movable sidebar ----------------------------------------------------------------------------
    def set_sidebar_side(self, side: str, save: bool = True) -> None:
        """Put the sidebar (Classic: the side panel; Rail: the rail) on the left or the right. Saved unless
        save=False."""
        from ..settings import SIDE_SETTING
        side = "right" if side == "right" else "left"
        self.shell.set_side(side)
        self.sidebar_side = side
        attr = SIDE_SETTING[self.shell.name]
        if save and getattr(self.app.settings, attr) != side:
            setattr(self.app.settings, attr, side)
            try:
                self.app.settings.save(self.app.home)
            except OSError:
                pass
            self.statusBar().showMessage(f"Sidebar moved to the {side}. Drag the stone again to move it back.", 6000)

    def layout_side(self) -> str:
        """The side saved for the current layout (sidebar, side panel or rail)."""
        from ..settings import SIDE_SETTING
        return getattr(self.app.settings, SIDE_SETTING[self.shell.name])

    def _place_sidebar(self, side: str) -> None:
        """The Craftd layout: put the sidebar on that side of the splitter, keeping its width."""
        if self.isVisible() and not self.splitter.property("fresh"):  # keep the width it has now
            sizes = self.splitter.sizes()
            sidebar_w = sizes[self.splitter.indexOf(self.sidebar)]
            rest = max(sum(sizes) - sidebar_w, 0)
        else:  # not on screen yet: Qt only knows minimum sizes, so use the starting ones
            sidebar_w, rest = 290, 810
        self.splitter.insertWidget(0 if side == "left" else 1, self.sidebar)
        self.splitter.setStretchFactor(self.splitter.indexOf(self.sidebar), 0)  # a wider window widens the rest
        self.splitter.setStretchFactor(self.splitter.indexOf(self.stack), 1)
        self.splitter.setSizes([sidebar_w, rest] if side == "left" else [rest, sidebar_w])
        self.splitter.setProperty("fresh", False)

    def _set_settings_icon(self) -> None:
        """Mahir's gear, one art pixel per font pixel: 2× normally, 3× with Large text (1× with a system font)."""
        from . import pixelart, theme
        scale = max(1, round(theme.px("button") / 9)) if theme.is_pixel() else 1
        pm = pixelart.gear(scale, self.devicePixelRatioF(), on_stone=theme.is_dark())
        self.settings_btn.setIcon(QIcon(pm))
        self.settings_btn.setIconSize(pm.deviceIndependentSize().toSize())
        if hasattr(self, "inst_settings_btn"):  # made a little later in __init__
            self.inst_settings_btn.setIcon(QIcon(pm))
            self.inst_settings_btn.setIconSize(pm.deviceIndependentSize().toSize())

    def _retheme(self) -> None:
        self._set_brand_logo()  # 32px, or 48px with Large text
        self._set_settings_icon()
        if self.shell is not None:
            self.shell.retheme()  # Rail: its icons' black lines are gray in Netherite
            self.update_account_button()  # the square next to Sign In is drawn in the theme's color
        self.mods_tab.retheme()
        self.packs_tab.retheme()
        self.carry_tab.retheme()
        self.logs_tab.retheme()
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
        if self.cover is not None:
            self.cover.window_closing()
        self.notes_tab.save()
        self._game_timer.stop()  # a running game keeps going: it doesn't need Craftd
        self._update_timer.stop()
        self._stop_looking.set()
        self.notifier.hide_now()
        for inst_id, game in list(self.running.items()):  # count its playtime up to now
            self.app.activity.finished(inst_id, game.started)
        self.running.clear()
        self.app.discord.close()
        self.runner.wait(5000)
        super().closeEvent(event)


def run() -> int:
    qt_app = QApplication.instance() or QApplication(sys.argv)
    qt_app.setApplicationName("Craftd")
    from .theme import CraftdStyle
    qt_app.setStyle(CraftdStyle())  # Fusion without the always-on shortcut underlines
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
    from ..shortcuts import launch_arg
    from .single import SingleCraftd, hand_off, server_name
    launch_id = launch_arg(sys.argv[1:])  # started by a desktop shortcut
    name = server_name(data_dir())
    if hand_off(name, f"launch {launch_id}" if launch_id else "show"):
        return 0  # Craftd is already open: that window takes it from here
    setup(data_dir())
    core = Craftd()
    themer = ThemeManager(qt_app, core.settings)
    themer.apply()
    window = MainWindow(core, themer)
    single = SingleCraftd(name, window)
    single.message.connect(window.handle_message)
    window.fit_to_screen()
    window.show()
    window.start_up()  # the setup, the first time (1.8.0)
    if launch_id:
        QTimer.singleShot(400, lambda: window.handle_message(f"launch {launch_id}"))
    return qt_app.exec()
