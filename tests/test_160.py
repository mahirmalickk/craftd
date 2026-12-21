"""1.6.0: layouts. Craftd (the sidebar), Classic (like MultiMC/Prism) and Rail (like the Modrinth App), chosen
in Settings → Layout, with Fine-tune: each layout's side, tile size, the status bar and names under the rail."""

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import craftd.gui.main_window as mw  # noqa: E402
from craftd.gui.grid import ENTRY_ROLE, PLAY_ROLE, SUBTITLE_ROLE  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.settings import Settings  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def spin(n=5):
    for _ in range(n):
        qapp().processEvents()


@pytest.fixture(autouse=True)
def no_launchers(monkeypatch):
    monkeypatch.setattr(mw, "available", lambda settings: {})


def prism_instance(tmp_path, name="My Prism Pack", version="26.2"):
    root = tmp_path / "PrismLauncher" / "instances" / name.replace(" ", "")
    (root / "minecraft" / "mods").mkdir(parents=True)
    (root / "instance.cfg").write_text(f"[General]\nname={name}\n")
    (root / "mmc-pack.json").write_text(json.dumps({"components": [
        {"uid": "net.minecraft", "version": version},
        {"uid": "net.fabricmc.fabric-loader", "version": "0.17.0"}]}))
    return root


@pytest.fixture
def three(app, tmp_path):
    """Two Craftd instances, one linked from Prism, and a folder with one of them."""
    a = app.manager.create("Beta World", "26.3", "fabric")
    time.sleep(0.01)
    b = app.manager.create("Alpha Pack", "26.2", "vanilla")
    linked = app.manager.link_prism(prism_instance(tmp_path))
    folder = app.folders.create("Old ones")
    app.folders.move(b.id, folder.id)
    return a, b, linked, folder


def window(app, layout="craftd"):
    qapp()
    app.settings.layout = layout
    win = MainWindow(app)
    win.resize(1200, 760)
    win.show()
    spin()
    return win


def ids(win):
    return [win.list.item(i).data(ENTRY_ROLE) for i in range(win.list.count())]


# ---- settings ----------------------------------------------------------------------------------------------
def test_layout_settings_defaults_and_bad_values(tmp_path):
    s = Settings()
    assert (s.layout, s.tile_size, s.status_bar, s.rail_labels) == ("craftd", "medium", True, False)
    assert (s.sidebar_side, s.panel_side, s.rail_side) == ("left", "right", "left")
    (tmp_path / "settings.json").write_text(json.dumps({"layout": "zen", "tile_size": "huge", "panel_side": "up",
                                                         "rail_side": "down", "status_bar": "no"}))
    s = Settings.load(tmp_path)
    assert (s.layout, s.tile_size, s.panel_side, s.rail_side, s.status_bar) == ("craftd", "medium", "right", "left",
                                                                                  True)
    s.layout, s.tile_size, s.rail_labels = "rail", "large", True
    s.save(tmp_path)
    s = Settings.load(tmp_path)
    assert (s.layout, s.tile_size, s.rail_labels) == ("rail", "large", True)


def test_layout_page(app):
    from craftd.gui.dialogs import SettingsDialog
    win = window(app)
    app.settings.skin_editor_model_big = True  # saved elsewhere: Save mustn't forget it
    dlg = SettingsDialog(app, win.themer, win, page="Layout")
    assert dlg.PAGES[dlg.nav.currentRow()] == "Layout"
    assert list(dlg.layout_cards) == ["craftd", "classic", "rail"] and dlg.layout_choice() == "craftd"
    for card in dlg.layout_cards.values():
        card.grab()  # the drawings paint
    assert dlg.side_label.text() == "Sidebar side" and dlg.sidebar_side.currentData() == "left"
    assert not dlg.rail_labels.isEnabled()
    dlg.sidebar_side.setCurrentIndex(dlg.sidebar_side.findData("right"))  # the sidebar to the right…
    QApplication.sendEvent(dlg.layout_cards["classic"], QMouseEvent(  # clicking a card picks it
        QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert dlg.layout_choice() == "classic" and dlg.layout_cards["classic"].property("chosen") == "true"
    assert dlg.side_label.text() == "Side panel side" and dlg.sidebar_side.currentData() == "right"  # Classic's own
    dlg.sidebar_side.setCurrentIndex(dlg.sidebar_side.findData("left"))  # …and Classic's panel to the left
    dlg.layout_cards["rail"].radio.setChecked(True)
    assert dlg.side_label.text() == "Rail side" and dlg.rail_labels.isEnabled()
    dlg.rail_labels.setChecked(True)
    dlg.tile_size.setCurrentIndex(dlg.tile_size.findData("large"))
    dlg.status_bar.setChecked(False)
    dlg._save()
    s = Settings.load(app.home)
    assert (s.layout, s.sidebar_side, s.panel_side, s.rail_side) == ("rail", "right", "left", "left")
    assert (s.tile_size, s.status_bar, s.rail_labels, s.skin_editor_model_big) == ("large", False, True, True)


# ---- switching ---------------------------------------------------------------------------------------------
def test_switching_layouts_keeps_everything_working(app, three):
    a, b, linked, folder = three
    win = window(app)
    assert win.shell.name == "craftd" and win.list.mode == "sidebar" and win.splitter.indexOf(win.sidebar) == 0
    win.refresh_instances(select_id=a.id)
    for name, mode in (("classic", "wide"), ("rail", "cards"), ("craftd", "sidebar"), ("rail", "cards")):
        app.settings.layout = name
        win.apply_layout()
        spin()
        assert win.shell.name == name and win.list.mode == mode
        assert win.current().id == a.id and win.title.fullText() == "Beta World"
        assert win.list.isVisible() and win.launch_btn.isVisibleTo(win) or name == "rail"
        win.grab()
    app.settings.layout = "craftd"
    win.apply_layout()
    spin()
    assert win.stack.currentIndex() == 1 and win.splitter is not None and win.grip is not None
    assert win.tabs.isVisible() and win.launch_btn.isVisible() and win.remove_btn.isVisible()
    assert not win.more_btn.isVisible() and not win.search.isVisible()
    assert win.list.icon_size == 48  # Medium: the same tiles as before layouts


def test_open_settings_switches_the_layout(app, three, monkeypatch):
    win = window(app)

    class FakeSettings:
        def __init__(self, app_, themer, parent=None, page="General"):
            pass

        def exec(self):
            app.settings.layout = "rail"
            app.settings.tile_size = "small"
            return 1

    monkeypatch.setattr(mw, "SettingsDialog", FakeSettings)
    win.open_settings("Layout")
    assert win.shell.name == "rail" and win.list.tile == "small"

    class Fine(FakeSettings):
        def exec(self):
            app.settings.tile_size = "large"
            app.settings.status_bar = False
            app.settings.rail_side = "right"
            return 1

    monkeypatch.setattr(mw, "SettingsDialog", Fine)
    win.open_settings("Layout")
    assert win.shell.name == "rail" and win.list.tile == "large" and not win.statusBar().isVisible()
    assert win.shell.row.indexOf(win.shell.rail) == 1  # the rail went right


def test_status_bar_and_tile_sizes(app, three):
    app.settings.status_bar = False
    win = window(app)
    assert not win.statusBar().isVisible()
    for tile, icon in (("small", 32), ("medium", 48), ("large", 64)):
        win.list.set_mode("sidebar", tile)
        assert win.list.icon_size == icon, tile
        win.list.set_mode("wide", tile)
        assert win.list.icon_size == icon
        win.list.set_mode("cards", tile)
        assert win.list.icon_size == icon
        win.grab()


# ---- Classic ------------------------------------------------------------------------------------------------
def test_classic_layout(app, three, monkeypatch):
    a, b, linked, folder = three
    win = window(app, "classic")
    shell = win.shell
    assert win.list.mode == "wide" and win.stack is None
    body = shell.body
    assert body.indexOf(shell.panel) > body.indexOf(shell.center)  # the side panel on the right, like Prism
    win.refresh_instances(select_id=linked.id)
    assert shell.heading.text() == "My Prism Pack" and "Prism" in shell.sub.text()
    assert win.remove_btn.text() == "Unlink" and all(btn.isEnabled() for btn in shell.actions)
    win.set_sidebar_side("left")  # Settings → Side panel side
    assert body.indexOf(shell.panel) < body.indexOf(shell.center)
    assert Settings.load(app.home).panel_side == "left" and app.settings.sidebar_side == "left"
    # Folders menu
    shell._fill_folders()
    assert [act.text() for act in shell.folders_menu.actions() if act.text()] == ["All Instances", "Old ones",
                                                                                 "New Folder…"]
    next(act for act in shell.folders_menu.actions() if act.text() == "Old ones").trigger()
    assert win.open_folder_id == folder.id and [e[1] for e in ids(win)] == [b.id]
    win.show_folder(None)
    # search: every match, folders or not
    win.search.setText("pack")
    assert sorted(e[1] for e in ids(win)) == sorted([b.id, linked.id]) and win.section.text() == "2 FOUND"
    win.search.clear()
    assert ("folder", folder.id) in ids(win)


def test_classic_edit_instance_window(app, three, monkeypatch):
    a, *_ = three
    win = window(app, "classic")
    win.refresh_instances(select_id=a.id)
    shell = win.shell
    shell.actions[0].click()  # Edit Instance…
    spin()
    w = shell.window
    assert w.isVisible() and win.tabs.window() is w and win.title.text() == "Beta World"
    assert w.windowTitle() == "Edit Instance · Beta World" and not win.detail_icon.pixmap().isNull()
    w.close()
    spin()
    assert win.tabs.parent() is win.parking  # back, ready for next time
    shell.actions[2].click()  # Carry Over…
    assert w.isVisible() and win.tabs.currentWidget() is win.carry_tab
    shell.actions[4].click()  # Crash Help (1.6.3: in the Logs tab)
    assert win.tabs.currentWidget() is win.logs_tab and win.logs_tab.showing_crash_help()
    shell.actions[3].click()  # Game Log
    assert win.tabs.currentWidget() is win.logs_tab and not win.logs_tab.showing_crash_help()
    w.reject()
    win.edit_instance()  # the right-click menu's Edit Instance… opens it too, in this layout
    assert shell.window.isVisible()
    opened = []
    monkeypatch.setattr(mw.EditInstanceDialog, "exec", lambda self: opened.append(self) or 0)
    shell.window.version_btn.click()  # Version & Loader…
    assert len(opened) == 1
    app.settings.layout = "craftd"
    win.apply_layout()  # leaving the layout closes the window and takes the tabs back
    spin()
    assert shell.window is None and win.tabs.window() is win and win.tabs.isVisible()
    win.edit_instance()  # other layouts: version and loader
    assert len(opened) == 2


def test_classic_with_no_instances(app):
    win = window(app, "classic")
    assert win.shell.heading.text() == "No instance selected"
    assert not any(btn.isEnabled() for btn in win.shell.actions) and not win.remove_btn.isEnabled()
    win.shell.open_window()  # nothing to open
    assert win.shell.window is None


# ---- Rail ----------------------------------------------------------------------------------------------------
def test_rail_cards_and_pages(app, three):
    a, b, linked, folder = three
    win = window(app, "rail")
    shell = win.shell
    assert win.list.mode == "cards" and shell.page == "instances" and shell.buttons["instances"].isChecked()
    assert win.sort_key == "name"
    entries = ids(win)
    assert entries[:2] == [("instance", a.id), ("instance", linked.id)] and entries[-1] == ("folder", folder.id)
    item = win.list.item(1)
    assert item.data(SUBTITLE_ROLE) == "Fabric 26.2 · Prism" and item.data(PLAY_ROLE) == "play"
    assert win.list.item(2).data(SUBTITLE_ROLE) == "Folder · 1 instance" and not win.list.item(2).data(PLAY_ROLE)
    # click a card: its page
    rect = win.list.visualRect(win.list.model().index(0, 0))
    QApplication.sendEvent(win.list.viewport(), QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(rect.left() + 20,
                           rect.center().y()), QPointF(), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier))
    QApplication.sendEvent(win.list.viewport(), QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(rect.left() + 20,
                           rect.center().y()), QPointF(), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier))
    spin()
    assert shell.page == "instance" and win.current().id == a.id and shell.crumb_here.text() == "Beta World"
    assert shell.crumb.isEnabled() and win.more_btn.isVisible() and not win.detail_icon.pixmap().isNull()
    assert win.stack.currentIndex() == 1 and win.tabs.isVisible()
    shell.crumb.click()
    assert shell.page == "instances" and not shell.crumb_here.isVisible()
    # folders open in place
    win.show_folder(folder.id)
    assert [e[1] for e in ids(win)] == [b.id] and win.back_btn.isVisible() and win.section.text() == "OLD ONES"
    win.show_folder(None)


def test_rail_filters_search_and_sort(app, three):
    a, b, linked, folder = three
    win = window(app, "rail")
    shell = win.shell
    shell.chips["linked"].click()
    assert [e[1] for e in ids(win)] == [linked.id]
    shell.chips["craftd"].click()
    assert sorted(e[1] for e in ids(win)) == sorted([a.id, b.id])  # out of its folder too: it's a filter
    shell.chips["all"].click()
    win.search.setText("ALPHA")
    assert [e[1] for e in ids(win)] == [b.id]
    win.search.setText("26.3")  # the version counts too
    assert [e[1] for e in ids(win)] == [a.id]
    win.search.clear()
    shell.sort.setCurrentIndex(shell.sort.findData("newest"))
    assert [e[1] for e in ids(win) if e[0] == "instance"][0] == linked.id
    shell.sort.setCurrentIndex(shell.sort.findData("version"))
    assert [e[1] for e in ids(win) if e[0] == "instance"] == [a.id, linked.id]  # 26.3 before 26.2


def test_rail_play_button_and_more(app, three, monkeypatch):
    a, *_ = three
    win = window(app, "rail")
    played = []
    monkeypatch.setattr(win, "launch_or_stop", lambda inst=None: played.append(inst.id))
    index = win.list.model().index(0, 0)
    play = win.list._cards.play_rect(win.list.visualRect(index)).center()
    QApplication.sendEvent(win.list.viewport(), QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(play), QPointF(),
                           Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert played == [a.id] and win.shell.page == "instances"  # ▶ plays; it doesn't open the page
    shown = []
    real = win.instance_menu

    class Menu:  # the real menu, without waiting for a click
        def __init__(self, inst):
            self.menu = real(inst)

        def exec(self, pos):
            shown.append(([x.text() for x in self.menu.actions()], pos))

    monkeypatch.setattr(win, "instance_menu", Menu)
    win.shell.show_page("instance")
    win.more_btn.click()
    texts, pos = shown[0]
    assert "Rename…" in texts and "Delete…" in texts
    assert pos == win.more_btn.mapToGlobal(QPoint(0, win.more_btn.height()))  # under the button


def test_rail_running_game(app, three):
    a, *_ = three
    win = window(app, "rail")
    assert win.shell.playing.text() == "No game running"

    class Game:
        def poll(self):
            return None

    win.running[a.id] = Game()
    win._games_changed()
    assert win.shell.playing.text() == "Playing Beta World"
    item = next(win.list.item(i) for i in range(win.list.count()) if win.list.item(i).data(ENTRY_ROLE)[1] == a.id)
    assert item.data(PLAY_ROLE) == "stop" and "Playing" in item.data(SUBTITLE_ROLE)
    win.grab()
    win.running.clear()


def test_rail_side_and_labels(app, three):
    win = window(app, "rail")
    shell = win.shell
    narrow = shell.rail.width()
    assert shell.buttons["instances"].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    app.settings.rail_labels = True
    shell.settings_changed()
    spin()
    assert shell.buttons["instances"].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
    assert shell.rail.width() > narrow
    win.set_sidebar_side("right")
    assert shell.row.indexOf(shell.rail) == 1 and Settings.load(app.home).rail_side == "right"
    assert app.settings.sidebar_side == "left"  # the Craftd sidebar keeps its own side


def test_rail_icons(app):
    from craftd.gui import theme
    from craftd.gui.layouts import rail_icon
    from craftd.gui.theme import ThemeManager
    qapp()
    tm = ThemeManager(QApplication.instance(), Settings(theme="dark"))
    tm.apply()
    for name in ("instances", "browse", "skins", "new", "import"):
        pm = rail_icon(name)
        assert (pm.width(), pm.height()) == (32, 32), name
    plus = rail_icon("new").toImage()
    colors = {plus.pixelColor(x, y).name() for x in range(32) for y in range(32) if plus.pixelColor(x, y).alpha()}
    assert colors == {theme.color("muted")}  # Netherite: black lines → the theme's gray
    tm.apply(Settings(theme="light"))
    plus = rail_icon("new").toImage()
    colors = {plus.pixelColor(x, y).name() for x in range(32) for y in range(32) if plus.pixelColor(x, y).alpha()}
    assert colors == {"#000000"}  # Iron: as drawn
    lens = rail_icon("browse").toImage()
    assert any(lens.pixelColor(x, y) == QColor(94, 185, 255) for x in range(32) for y in range(32))  # colors kept
    tm.apply(Settings())


def test_rail_skins_and_browse_pages(app, three, monkeypatch):
    a, *_ = three
    win = window(app, "rail")
    shell = win.shell
    shell.buttons["skins"].click()
    spin()
    assert shell.page == "skins" and shell.skins is not None and shell.buttons["skins"].isChecked()
    assert shell.crumb.text() == "Skins"
    shell.buttons["browse"].click()
    spin()
    dlg = shell.browse
    assert shell.page == "browse" and dlg is not None and dlg.isVisible() and dlg.parent() is shell.browse_page
    dlg.reject()  # Esc doesn't close a page
    spin(10)
    assert dlg.isVisible()
    new = app.manager.create("From a Pack", "26.3", "fabric")
    dlg.installed = new
    dlg.accept()  # an install finished
    spin(10)
    assert shell.page == "instance" and win.current().id == new.id and not dlg.isHidden() and dlg.installed is None
    shell.buttons["instances"].click()
    assert shell.page == "instances"


def test_focus_tabs_in_each_layout(app, three):
    a, *_ = three
    for name in ("craftd", "classic", "rail"):
        win = window(app, name)
        win.refresh_instances(select_id=a.id)
        win.show_logs(crash_help=True)
        assert win.tabs.currentWidget() is win.logs_tab and win.logs_tab.showing_crash_help()
        assert win.tabs.isVisible(), name
        if name == "classic":
            win.shell.window.close()
        win.close()


def test_craftd_grip_saves_only_the_sidebar_side(app, three):
    win = window(app)
    win.set_sidebar_side("right")
    s = Settings.load(app.home)
    assert (s.sidebar_side, s.panel_side, s.rail_side) == ("right", "right", "left")


def test_layout_page_fits_without_scrolling_sideways(app):
    """1.6.0 fix: at the size Settings opens, all three cards fit (the Rail card was cut off)."""
    from PySide6.QtWidgets import QScrollArea
    from craftd.gui.dialogs import SettingsDialog
    win = window(app)
    dlg = SettingsDialog(app, win.themer, win, page="Layout")
    dlg.show()
    spin(10)
    page = dlg.layout_cards["rail"]
    area = next(a for a in dlg.findChildren(QScrollArea) if a.isAncestorOf(page))
    assert area.horizontalScrollBar().maximum() == 0
    rail = page.mapTo(area.viewport(), page.rect().topRight())
    assert rail.x() <= area.viewport().width()  # the Rail card's right edge is on screen
    for card in dlg.layout_cards.values():
        assert card.picture.height() == card.picture.heightForWidth(card.picture.width())
    dlg.close()
