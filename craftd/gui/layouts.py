"""Layouts (1.6.0): how the main window is arranged. Settings → Layout.

- Craftd: the sidebar with your instances, the selected one's details beside it (Craftd's own layout).
- Classic: a toolbar, a big grid and a side panel, like MultiMC and Prism. An instance's tabs open in their own
  window (Edit Instance…).
- Rail: an icon rail and pages, like the Modrinth App: Instances (cards), an instance's own page, Browse Modpacks
  and Skins.

The main window owns everything shared (the instance grid, the header's labels and buttons, the tabs, the
account and Settings buttons) and all of the behaviour. A layout only arranges those shared pieces, so every
layout works the same way. Switching layouts parks the shared pieces, builds the new arrangement around them,
and drops the old one.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QRadioButton,
    QSizePolicy, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from . import pixelart, theme
from .grid import default_folder_icon
from .widgets import add_search

RAIL_ART = Path(__file__).resolve().parent.parent / "assets" / "rail"


# ---- shared bits -------------------------------------------------------------------------------------------
def rail_icon(name: str, dpr: float = 1.0) -> QPixmap:
    """Mahir's rail icon at 32×32: 16×16 art doubled, 32×32 art as it is, whole device pixels either way.
    In Netherite its black lines take the theme's gray, like the Mods list's trash can, so they show on the
    dark rail. Instances uses Craftd's folder icon."""
    if name == "instances":
        img = default_folder_icon(16).toImage()
    else:
        img = QImage(str(RAIL_ART / f"{name}.png"))
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    if theme.is_dark():
        gray = QColor(theme.color("muted"))
        for x in range(img.width()):
            for y in range(img.height()):
                c = img.pixelColor(x, y)
                if c.alpha() and (c.red(), c.green(), c.blue()) == (0, 0, 0):
                    gray.setAlpha(c.alpha())
                    img.setPixelColor(x, y, gray)
    scale = max(1, 32 // max(1, img.width()))
    return pixelart._pixmap(img, scale, dpr)


def _clear(layout) -> None:
    """Take everything out of a layout without deleting shared widgets (the window parks those)."""
    while layout.count():
        item = layout.takeAt(0)
        if item.layout():
            _clear(item.layout())


class Shell:
    """One layout. build() returns the window's body; the hooks keep it in step with the window."""

    name = ""
    grid_mode = "sidebar"

    def __init__(self, win):
        self.win = win

    def build(self) -> QWidget:
        raise NotImplementedError

    def instance_shown(self, inst) -> None:
        """The selected instance changed (or None: there are none)."""

    def focus_tabs(self, tab: QWidget | None = None) -> None:
        """Show the instance's tabs (on `tab`), e.g. for Crash Help after a crash."""
        if tab is not None:
            self.win.tabs.setCurrentWidget(tab)

    def set_side(self, side: str) -> None:
        """Settings → Layout → side: which side the sidebar / side panel / rail is on."""

    def settings_changed(self) -> None:
        """Fine-tune options changed (rail names)."""

    def account_changed(self) -> None:
        pass

    def games_changed(self) -> None:
        pass

    def retheme(self) -> None:
        pass

    def instance_clicked(self, inst) -> None:
        """A click on an instance's tile or card (the window has already selected it)."""

    def show_instances(self) -> None:
        """Make sure the instances are on screen (Rail: its Instances page)."""

    def back(self) -> bool:
        """Esc: go back one step if this layout has somewhere to go back to (True if it did)."""
        return False

    def teardown(self) -> None:
        """Leaving this layout: close anything it opened."""


def sort_box(win) -> QComboBox:
    """Classic's and Rail's sort: name, your own order, last played, newest, Minecraft version. It's remembered."""
    box = QComboBox()
    for key, label in (("name", "Sort: Name"), ("mine", "Sort: My order"), ("played", "Sort: Last played"), ("newest", "Sort: Newest"),
                       ("version", "Sort: Minecraft version")):
        box.addItem(label, key)
    box.setCurrentIndex(max(box.findData(win.app.settings.instance_sort), 0))
    box.currentIndexChanged.connect(lambda _i: win.set_filter(sort=box.currentData()))
    return box


# ---- Craftd ------------------------------------------------------------------------------------------------
class CraftdShell(Shell):
    """Craftd's own layout: the sidebar (logo, instances, buttons) and the details beside it, in a splitter."""

    name = "craftd"
    grid_mode = "sidebar"

    def build(self) -> QWidget:
        from .sidebar import SidebarGrip
        win = self.win
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        win.sidebar = sidebar
        brand = QWidget()  # the official pixel logo + "Craftd"
        brand.setObjectName("BrandRow")
        brand_row = QHBoxLayout(brand)
        brand_row.setContentsMargins(2, 2, 2, 10)
        brand_row.setSpacing(12)
        win.brand_logo = QLabel()
        win.brand_logo.setObjectName("BrandLogo")
        win.brand_logo.setAccessibleName("Craftd logo")
        brand_text = QLabel("Craftd")
        brand_text.setObjectName("Brand")
        brand_row.addWidget(win.brand_logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addWidget(brand_text, 1, Qt.AlignmentFlag.AlignVCenter)
        win.grip = SidebarGrip(win)  # smooth stone: drag it to move the sidebar to the other side
        win.grip.moved.connect(win.set_sidebar_side)
        brand_row.addWidget(win.grip, 0, Qt.AlignmentFlag.AlignVCenter)
        win._set_brand_logo()
        section_row = QHBoxLayout()
        section_row.setContentsMargins(0, 0, 0, 0)
        section_row.addWidget(win.back_btn)
        section_row.addWidget(win.section, 1)
        new_btn = QPushButton("+ New Instance")
        new_btn.setProperty("primary", True)
        new_btn.setToolTip("Make a new instance (Ctrl+N)")
        new_btn.clicked.connect(win.new_instance)
        packs_btn = QPushButton("Browse Modpacks")
        packs_btn.clicked.connect(win.browse_modpacks)
        import_btn = QPushButton("Import from")
        import_btn.clicked.connect(win.import_from)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 12, 12, 12)
        side.addWidget(brand)
        side.addLayout(section_row)
        side.addWidget(win.list, 1)
        side.addWidget(win.play_last_btn)
        side.addWidget(new_btn)
        side.addWidget(packs_btn)
        side.addWidget(import_btn)
        side.addWidget(win.settings_btn)
        side.addWidget(win.account_btn)

        win.stack = win.build_stack()
        splitter = QSplitter()
        splitter.addWidget(sidebar)
        splitter.addWidget(win.stack)
        splitter.setSizes([290, 810])
        splitter.setChildrenCollapsible(False)
        splitter.setProperty("fresh", True)  # just made: no widths yet, so the sidebar starts at its usual width
        win.splitter = splitter
        return splitter

    def set_side(self, side: str) -> None:
        self.win._place_sidebar(side)

    def retheme(self) -> None:
        self.win._set_brand_logo()


# ---- Classic -----------------------------------------------------------------------------------------------
class InstanceWindow(QDialog):
    """Classic: an instance's tabs (Mods, Packs & Shaders, Worlds, …, Logs) in their own window, like
    Prism's Edit Instance. It borrows the main window's header labels and tabs while it's open."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Edit Instance")
        self.resize(980, 640)
        self.setModal(False)
        self.version_btn = QPushButton("Version && Loader…")
        self.version_btn.setToolTip("Change the Minecraft version or loader")
        self.version_btn.clicked.connect(win.change_version)
        self.header = QHBoxLayout()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 16, 20, 12)

    def borrow(self) -> None:
        """Put the shared header and tabs in this window."""
        win = self.win
        _clear(self.header)
        _clear(self.body)
        titles = QVBoxLayout()
        titles.addWidget(win.title)
        titles.addWidget(win.subtitle)
        self.header.addWidget(win.detail_icon)
        self.header.addLayout(titles, 1)
        self.header.addWidget(self.version_btn)
        self.body.addLayout(self.header)
        self.body.addWidget(win.tabs, 1)
        for w in (win.title, win.subtitle, win.detail_icon, win.tabs):
            w.show()

    def give_back(self) -> None:
        win = self.win
        for w in (win.title, win.subtitle, win.detail_icon, win.tabs):
            w.setParent(win.parking)

    def closeEvent(self, event) -> None:
        self.give_back()
        super().closeEvent(event)

    def reject(self) -> None:
        self.give_back()
        super().reject()


class ClassicShell(Shell):
    """Like MultiMC and Prism: a toolbar on top, a big grid of instances, and a side panel with the selected
    instance's actions. Edit Instance… opens its tabs in their own window."""

    name = "classic"
    grid_mode = "wide"

    def build(self) -> QWidget:
        win = self.win
        self.window: InstanceWindow | None = None
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("Toolbar")
        b = QHBoxLayout(bar)
        b.setContentsMargins(10, 8, 10, 8)
        b.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(theme.logo_pixmap(32))
        logo.setAccessibleName("Craftd logo")
        b.addWidget(logo)
        b.addSpacing(4)
        new_btn = QPushButton("+ New Instance")
        new_btn.setProperty("primary", True)
        new_btn.setToolTip("Make a new instance (Ctrl+N)")
        new_btn.clicked.connect(win.new_instance)
        b.addWidget(new_btn)
        for text, slot in (("Browse Modpacks", win.browse_modpacks), ("Import from", win.import_from)):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            b.addWidget(btn)
        self.folders_btn = QPushButton("Folders")
        self.folders_menu = QMenu(self.folders_btn)
        self.folders_menu.aboutToShow.connect(self._fill_folders)
        self.folders_btn.setMenu(self.folders_menu)
        b.addWidget(self.folders_btn)
        skins = QPushButton("Skins")
        skins.clicked.connect(lambda: win.open_settings("Skins"))
        b.addWidget(skins)
        b.addStretch(1)
        b.addWidget(win.account_btn)
        b.addWidget(win.settings_btn)
        v.addWidget(bar)

        self.body = QHBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        center = QWidget()
        mid = QVBoxLayout(center)
        mid.setContentsMargins(14, 10, 10, 8)
        head = QHBoxLayout()
        head.addWidget(win.back_btn)
        head.addWidget(win.section, 1)
        head.addWidget(win.play_last_btn)
        head.addWidget(win.search)
        self.sort = sort_box(win)
        head.addWidget(self.sort)
        mid.addLayout(head)
        mid.addWidget(win.list, 1)
        self.center = center

        panel = QFrame()
        panel.setObjectName("SidePanel")
        s = QVBoxLayout(panel)
        s.setContentsMargins(16, 16, 16, 12)
        s.setSpacing(7)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.heading = QLabel()
        self.heading.setObjectName("PanelTitle")
        self.heading.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.heading.setWordWrap(True)
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        self.sub.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.sub.setWordWrap(True)
        self.played = QLabel()  # playtime (1.6.1)
        self.played.setObjectName("Muted")
        self.played.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.played.setWordWrap(True)
        s.addWidget(self.icon)
        s.addWidget(self.heading)
        s.addWidget(self.sub)
        s.addWidget(self.played)
        s.addSpacing(8)
        s.addWidget(win.launch_btn)
        self.actions: list[QPushButton] = []
        for text, slot in (("Edit Instance…", self.open_window), ("Instance Settings…", win.instance_settings),
                           ("Carry Over…", lambda: self.open_window(win.carry_tab)),
                           ("Game Log", lambda: (self.open_window(win.logs_tab), win.logs_tab.show_game_log())),
                           ("Crash Help", lambda: (self.open_window(win.logs_tab), win.logs_tab.show_crash_help())),
                           ("Open Folder", win.open_folder), ("Share Instance…", win.share_instance),
                           ("Copy Instance…", win.copy_instance)):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _c=False, f=slot: f())
            s.addWidget(btn)
            self.actions.append(btn)
        s.addWidget(win.remove_btn)
        s.addStretch(1)
        self.panel = panel
        self._panel_width()
        self.edge = QFrame()
        self.edge.setFrameShape(QFrame.Shape.VLine)
        self.edge.setFixedWidth(1)
        self.edge.setStyleSheet(f"background: {theme.color('border')}; border: none;")
        self.body.addWidget(center, 1)
        self.body.addWidget(self.edge)
        self.body.addWidget(panel)
        v.addLayout(self.body, 1)
        win.stack = None
        win.sort_key = win.app.settings.instance_sort
        return root

    def _panel_width(self) -> None:
        """Wide enough for its longest button, also with Large text."""
        room = max(b.fontMetrics().horizontalAdvance(b.text()) for b in self.actions) + 24
        self.panel.setFixedWidth(max(260, room + 32))

    def retheme(self) -> None:
        self._panel_width()

    def back(self) -> bool:
        return False

    def set_side(self, side: str) -> None:
        for w in (self.center, self.edge, self.panel):
            self.body.removeWidget(w)
        # "Side panel side": the panel goes on the chosen side, the grid takes the rest
        order = (self.center, self.edge, self.panel) if side != "left" else (self.panel, self.edge, self.center)
        for w in order:
            self.body.addWidget(w, 1 if w is self.center else 0)

    def _fill_folders(self) -> None:
        win, menu = self.win, self.folders_menu
        menu.clear()
        all_ = menu.addAction("All Instances", lambda: win.show_folder(None))
        all_.setCheckable(True)
        all_.setChecked(win.open_folder_id is None)
        for f in win.app.folders.folders:
            a = menu.addAction(f.name, lambda fid=f.id: win.show_folder(fid))
            a.setCheckable(True)
            a.setChecked(win.open_folder_id == f.id)
        menu.addSeparator()
        menu.addAction("New Folder…", win.new_folder)

    def instance_shown(self, inst) -> None:
        win = self.win
        if inst:
            self.icon.setPixmap(win.instance_pixmap(inst, 64))
            win.detail_icon.setPixmap(win.instance_pixmap(inst, 64))  # the Edit Instance window's header
            self.heading.setText(inst.name)
            where = inst.launcher_label if inst.linked else "Craftd"
            self.sub.setText(f"Minecraft {inst.game_version}\n{inst.loader_text}\n{where}")
            self.played.setText(win.played_text(inst).replace(" · ", "\n"))
        else:
            self.icon.setPixmap(QPixmap())
            self.heading.setText("No instance selected")
            self.sub.setText("")
            self.played.setText("")
        for btn in self.actions:
            btn.setEnabled(inst is not None)
        win.remove_btn.setEnabled(inst is not None)
        if self.window is not None and self.window.isVisible():
            if inst is None:
                self.window.close()
            else:
                self.window.setWindowTitle(f"Edit Instance · {inst.name}")

    def open_window(self, tab: QWidget | None = None) -> None:
        win = self.win
        inst = win.current()
        if inst is None:
            return
        if self.window is None:
            self.window = InstanceWindow(win)
        if not self.window.isVisible():
            self.window.borrow()
        self.window.setWindowTitle(f"Edit Instance · {inst.name}")
        if tab is not None:
            win.tabs.setCurrentWidget(tab)
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def focus_tabs(self, tab: QWidget | None = None) -> None:
        self.open_window(tab)

    def instance_clicked(self, inst) -> None:
        pass

    def teardown(self) -> None:
        if self.window is not None:
            self.window.give_back()
            self.window.hide()
            self.window.deleteLater()
            self.window = None


# ---- Rail --------------------------------------------------------------------------------------------------
class RailShell(Shell):
    """Like the Modrinth App: an icon rail (Instances, Browse Modpacks, Skins | New Instance, Import from |
    Settings, account), a top bar, and pages: Instances as cards, an instance's own page, Browse Modpacks and
    Skins."""

    name = "rail"
    grid_mode = "cards"
    PAGES = ("instances", "instance", "browse", "skins")

    def build(self) -> QWidget:
        win = self.win
        self.browse = None  # Browse Modpacks and Skins are made the first time they're opened
        self.skins = None
        root = QWidget()
        self.row = QHBoxLayout(root)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)

        # the rail
        rail = QFrame()
        rail.setObjectName("Rail")
        r = QVBoxLayout(rail)
        r.setContentsMargins(8, 10, 8, 10)
        r.setSpacing(6)
        self.logo = QLabel()
        self.logo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.logo.setAccessibleName("Craftd logo")
        r.addWidget(self.logo)
        r.addSpacing(8)
        self.buttons: dict[str, QToolButton] = {}
        group = QButtonGroup(rail)
        group.setExclusive(True)
        for key, icon, label, tip in (("instances", "instances", "Instances", "Instances"),
                                      ("browse", "browse", "Modpacks", "Browse Modpacks"),
                                      ("skins", "skins", "Skins", "Skins")):
            btn = self._rail_button(icon, label, tip, checkable=True)
            btn.clicked.connect(lambda _c=False, k=key: self.show_page(k if k != "instances" else "instances"))
            group.addButton(btn)
            r.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = btn
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {theme.color('border')}; border: none;")
        self.line = line
        r.addWidget(line)
        for key, icon, label, tip, slot in (("new", "new", "New", "New Instance (Ctrl+N)", win.new_instance),
                                            ("import", "import", "Import", "Import from", win.import_from)):
            btn = self._rail_button(icon, label, tip)
            btn.clicked.connect(lambda _c=False, f=slot: f())
            r.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = btn
        r.addStretch(1)
        settings = self._rail_button(None, "Settings", "Settings")
        settings.clicked.connect(lambda: win.open_settings())
        self.buttons["settings"] = settings
        account = self._rail_button(None, "Account", "Account")
        account.clicked.connect(lambda: win.open_settings("Accounts"))
        self.buttons["account"] = account
        r.addWidget(settings, 0, Qt.AlignmentFlag.AlignHCenter)
        r.addWidget(account, 0, Qt.AlignmentFlag.AlignHCenter)
        self.rail = rail

        # the top bar and pages
        main = QWidget()
        m = QVBoxLayout(main)
        m.setContentsMargins(0, 0, 0, 0)
        m.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        t = QHBoxLayout(top)
        t.setContentsMargins(16, 8, 14, 8)
        t.setSpacing(6)
        self.crumb = QPushButton("Instances")
        self.crumb.setObjectName("Crumb")
        self.crumb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.crumb.setFlat(True)
        self.crumb.clicked.connect(lambda: self.show_page("instances"))
        self.crumb_sep = QLabel("/")
        self.crumb_here = QLabel("")
        t.addWidget(self.crumb)
        t.addWidget(self.crumb_sep)
        t.addWidget(self.crumb_here)
        t.addStretch(1)
        t.addWidget(win.play_last_btn)
        t.addSpacing(8)
        self.playing = QLabel("")
        t.addWidget(self.playing)
        m.addWidget(top)

        self.pages = QStackedWidget()
        # Instances: chips, search, sort, and the cards
        page = QWidget()
        p = QVBoxLayout(page)
        p.setContentsMargins(20, 16, 20, 12)
        p.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(win.back_btn)
        head.addWidget(win.section, 1)
        p.addLayout(head)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.chips: dict[str, QPushButton] = {}
        chips = QButtonGroup(page)
        for key, label in (("all", "All"), ("craftd", "Craftd"), ("linked", "Linked")):
            chip = QPushButton(label)
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setChecked(key == "all")
            chip.setToolTip({"all": "Every instance", "craftd": "Instances Craftd keeps",
                             "linked": "Instances linked from other launchers"}[key])
            chip.clicked.connect(lambda _c=False, k=key: win.set_filter(kind=k))
            chips.addButton(chip)
            tools.addWidget(chip)
            self.chips[key] = chip
        tools.addSpacing(10)
        add_search(tools, win.search)
        self.sort = sort_box(win)
        tools.addWidget(self.sort)
        p.addLayout(tools)
        p.addWidget(win.list, 1)
        self.pages.addWidget(page)
        # an instance's own page: the header (with its icon and More) and the tabs
        win.stack = win.build_stack(icon=True, more=True)
        self.pages.addWidget(win.stack)
        # Browse Modpacks and Skins: placeholders until first opened
        self.browse_page = QWidget()
        QVBoxLayout(self.browse_page).setContentsMargins(12, 8, 12, 8)
        self.skins_page = QWidget()
        QVBoxLayout(self.skins_page).setContentsMargins(20, 16, 20, 12)
        self.pages.addWidget(self.browse_page)
        self.pages.addWidget(self.skins_page)
        m.addWidget(self.pages, 1)

        self.main = main
        self.row.addWidget(rail)
        self.row.addWidget(main, 1)
        win.sort_key = win.app.settings.instance_sort
        self.retheme()
        self.settings_changed()
        self.show_page("instances")
        return root

    def _rail_button(self, icon: str | None, label: str, tip: str, checkable: bool = False) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("RailButton")
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setCheckable(checkable)
        btn.setText(label)
        btn.setIconSize(QSize(32, 32))
        btn.setProperty("rail_icon", icon or "")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    # ---- pages ----------------------------------------------------------------------------------------
    def show_page(self, key: str) -> None:
        win = self.win
        if key == "instance" and win.current() is None:
            key = "instances"
        if key == "browse":
            self._make_browse()
        elif key == "skins":
            self._make_skins()
        self.pages.setCurrentIndex(self.PAGES.index(key))
        self.page = key
        self.buttons["instances"].setChecked(key in ("instances", "instance"))
        self.buttons["browse"].setChecked(key == "browse")
        self.buttons["skins"].setChecked(key == "skins")
        inst = win.current()
        names = {"instances": "Instances", "browse": "Browse Modpacks", "skins": "Skins"}
        if key == "instance" and inst:
            self.crumb.setText("Instances")
            self.crumb.setEnabled(True)
            self.crumb_sep.show()
            self.crumb_here.setText(inst.name)
            self.crumb_here.show()
        else:
            self.crumb.setText(names.get(key, "Instances"))
            self.crumb.setEnabled(False)
            self.crumb_sep.hide()
            self.crumb_here.hide()

    def _make_browse(self) -> None:
        if self.browse is not None:
            return
        from .modpacks import ModpacksDialog
        win = self.win
        dlg = ModpacksDialog(win.app, win.runner, None)
        dlg.setWindowFlags(Qt.WindowType.Widget)  # a page here, not a window
        dlg.setMinimumSize(0, 0)
        # finishing (an install) or Esc would close a dialog; a page stays: show it again once Qt has hidden it
        dlg.accepted.connect(lambda: QTimer.singleShot(0, self._installed))
        dlg.rejected.connect(lambda: QTimer.singleShot(0, dlg.show))
        self.browse_page.layout().addWidget(dlg)
        dlg.show()
        self.browse = dlg

    def _installed(self) -> None:
        dlg, win = self.browse, self.win
        dlg.show()
        inst, dlg.installed = dlg.installed, None
        if inst is not None:
            win.refresh_instances(select_id=inst.id)
            win.statusBar().showMessage(f"Installed {inst.name}. Press ▶ Launch to play.", 15000)
            self.show_page("instance")

    def _make_skins(self) -> None:
        win = self.win
        if self.skins is None:
            from .skinpage import SkinsPanel
            self.skins = SkinsPanel(win.app, self.skins_page, load=False)
            self.skins.open_accounts.connect(lambda: win.open_settings("Accounts"))
            title = QLabel("Skins")
            title.setObjectName("DialogTitle")
            self.skins_page.layout().addWidget(title)
            self.skins_page.layout().addWidget(self.skins, 1)
        acc = win.app.accounts.active()
        if (acc.uuid if acc else None) != self.skins.shown_for or self.skins.shown_for is None:
            self.skins.load_current()

    # ---- hooks ----------------------------------------------------------------------------------------
    def instance_clicked(self, inst) -> None:
        if inst is not None:
            self.show_page("instance")

    def show_instances(self) -> None:
        if self.page != "instances":
            self.show_page("instances")

    def back(self) -> bool:
        if self.page != "instances":
            self.show_page("instances")
            return True
        return False

    def instance_shown(self, inst) -> None:
        win = self.win
        if inst:
            win.detail_icon.setPixmap(win.instance_pixmap(inst, 64))
        if getattr(self, "page", "") == "instance":
            self.show_page("instance")

    def focus_tabs(self, tab: QWidget | None = None) -> None:
        super().focus_tabs(tab)
        self.show_page("instance")

    def set_side(self, side: str) -> None:
        self.row.removeWidget(self.rail)
        self.row.removeWidget(self.main)
        if side == "right":
            self.row.addWidget(self.main, 1)
            self.row.addWidget(self.rail)
        else:
            self.row.addWidget(self.rail)
            self.row.addWidget(self.main, 1)
        edge = "border-left" if side == "right" else "border-right"
        self.rail.setStyleSheet(f"#Rail {{ {edge}: 1px solid {theme.color('border')}; }}")

    def settings_changed(self) -> None:
        labels = self.win.app.settings.rail_labels
        style = Qt.ToolButtonStyle.ToolButtonTextUnderIcon if labels else Qt.ToolButtonStyle.ToolButtonIconOnly
        width = 44
        if labels:
            fm = self.buttons["instances"].fontMetrics()
            width = max(44, max(fm.horizontalAdvance(b.text()) for b in self.buttons.values()) + 14)
        for btn in self.buttons.values():
            btn.setToolButtonStyle(style)
            btn.setFixedWidth(width)
            btn.setMinimumHeight(44)
        self.rail.setFixedWidth(width + 16)

    def account_changed(self) -> None:
        from .accounts import face_icon
        win = self.win
        acc = win.app.accounts.active()
        btn = self.buttons["account"]
        btn.setIcon(face_icon(win.app, acc, 24))
        btn.setIconSize(QSize(24, 24))
        btn.setText(acc.name if acc else "Sign In")
        btn.setToolTip(win.account_btn.toolTip())

    def games_changed(self) -> None:
        win = self.win
        running = [i for i in win.instances if i.id in win.running]
        self.playing.setText("No game running" if not running else f"Playing {running[0].name}" if len(running) == 1
                             else f"Playing {len(running)} games")

    def retheme(self) -> None:
        dpr = self.win.devicePixelRatioF()
        self.logo.setPixmap(theme.logo_pixmap(32))
        for key, btn in self.buttons.items():
            name = btn.property("rail_icon")
            if name:
                btn.setIcon(QIcon(rail_icon(name, dpr)))
        gear = pixelart.gear(2, dpr)
        self.buttons["settings"].setIcon(QIcon(gear))
        self.buttons["settings"].setIconSize(gear.deviceIndependentSize().toSize())
        self.line.setStyleSheet(f"background: {theme.color('border')}; border: none;")
        self.set_side(self.win.app.settings.rail_side)
        self.account_changed()

    def teardown(self) -> None:
        self.win.sort_key = None


SHELLS = {"craftd": CraftdShell, "classic": ClassicShell, "rail": RailShell}


# ---- Settings → Layout -------------------------------------------------------------------------------------
class LayoutPicture(QWidget):
    """A small drawing of a layout, in the theme's colors, for the Layout page."""

    W, H = 220, 138  # drawn at this size, then scaled to fit, so three cards fit a narrow Settings window

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setMinimumSize(QSize(140, 88))
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def sizeHint(self) -> QSize:
        return QSize(self.W, self.H)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return round(width * self.H / self.W)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = lambda role: QColor(theme.color(role))
        scale = min(self.width() / self.W, self.height() / self.H)
        p.translate((self.width() - self.W * scale) / 2, (self.height() - self.H * scale) / 2)
        p.scale(scale, scale)
        w, h = self.W, self.H
        win = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setPen(c("border"))
        p.setBrush(c("bg"))
        p.drawRect(win)
        p.setPen(Qt.PenStyle.NoPen)

        def box(x, y, bw, bh, role):
            p.fillRect(QRectF(x, y, bw, bh), c(role))

        def tiles(x, y, cols, rows, size, gap, first_selected=1):
            n = 0
            for j in range(rows):
                for i in range(cols):
                    box(x + i * (size + gap), y + j * (size + gap), size, size,
                        "accent" if n == first_selected else "faint")
                    n += 1

        def lines(x, y, lw, count, step=9):
            for k in range(count):
                box(x, y + k * step, lw * (0.9 if k % 2 else 1), 3, "raised")

        if self.key == "craftd":
            box(1, 1, 66, h - 2, "sidebar")
            box(8, 8, 36, 7, "accent")
            tiles(8, 22, 3, 2, 14, 5)
            for k in range(4):
                box(8, 84 + k * 12, 52, 8, "accent" if k == 0 else "raised")
            box(76, 9, 70, 9, "text")
            box(176, 9, 36, 9, "accent")
            box(76, 28, 136, 4, "raised")
            lines(76, 42, 136, 9)
        elif self.key == "classic":
            box(1, 1, w - 2, 20, "sidebar")
            box(8, 6, 30, 9, "accent")
            for k in range(3):
                box(44 + k * 26, 6, 22, 9, "raised")
            box(186, 6, 26, 9, "raised")
            tiles(10, 30, 6, 3, 14, 9, first_selected=1)
            box(160, 22, w - 161, h - 32, "surface")
            box(172, 30, 28, 22, "faint")
            box(166, 60, 40, 8, "accent")
            for k in range(5):
                box(166, 72 + k * 10, 40, 7, "raised")
            box(1, h - 10, w - 2, 9, "sidebar")
        else:  # rail
            box(1, 1, 24, h - 2, "sidebar")
            for k in range(3):
                box(6, 12 + k * 18, 14, 14, "accent" if k == 0 else "faint")
            box(6, 70, 14, 1, "border")
            for k in range(2):
                box(6, 78 + k * 18, 14, 14, "faint")
            box(26, 1, w - 27, 14, "sidebar")
            box(34, 22, 50, 8, "text")
            for k in range(3):
                box(34 + k * 26, 36, 22, 8, "accent" if k == 0 else "raised")
            for j in range(3):
                for i in range(2):
                    x, y = 34 + i * 92, 52 + j * 27
                    box(x, y, 86, 22, "selected" if (i, j) == (1, 0) else "surface")
                    box(x + 4, y + 4, 14, 14, "faint")
                    box(x + 22, y + 6, 36, 4, "text")
                    box(x + 70, y + 6, 11, 10, "accent")
        p.end()


class LayoutCard(QFrame):
    """One choice on the Layout page: its picture, a radio button with its name, and what it's like."""

    def __init__(self, key: str, title: str, note: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("LayoutCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picture = LayoutPicture(key)
        self.radio = QRadioButton(title)
        self.note = QLabel(note)
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.picture)
        lay.addWidget(self.radio)
        lay.addWidget(self.note)
        lay.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(160)

    def set_chosen(self, chosen: bool) -> None:
        self.setProperty("chosen", "true" if chosen else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.radio.setChecked(True)
        super().mousePressEvent(event)
