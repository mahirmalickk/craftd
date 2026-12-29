"""1.3.3: the redesigned Mods list (select column, Version + file in one column, pixel switch, trash can)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from craftd.gui import modlist, pixelart  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.modlist import NAME, SELECT, SWITCH, TRASH, VERSION, FILE_ROLE  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def settle(win, timeout=10):
    q, end = qapp(), time.time() + timeout
    while time.time() < end:
        q.processEvents()
        if not win.runner.active:
            q.processEvents()
            return
        time.sleep(0.01)
    raise AssertionError("background work didn't finish")


def wait(ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        qapp().processEvents()
        time.sleep(0.005)


@pytest.fixture
def asked(monkeypatch):
    questions = []

    def yes(parent, title, text, *a, **k):
        questions.append(text)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: questions.append("WARN"))
    return questions


@pytest.fixture
def three(app, fake):
    qapp()
    inst = app.manager.create("T", "26.3", "fabric")
    for key in ("api263", "lithium263", "sodium263"):
        fake.place(fake.v[key], inst.mods_dir)
    win = MainWindow(app)
    win.resize(1100, 700)
    win.show()
    settle(win)
    return win, inst


def click(table, row, col, modifiers=Qt.KeyboardModifier.NoModifier, kind=QEvent.Type.MouseButtonPress):
    rect = table.visualRect(table.model().index(row, col))
    pos = QPointF(rect.center())
    ev = QMouseEvent(kind, pos, table.viewport().mapToGlobal(pos), Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, modifiers)
    QApplication.sendEvent(table.viewport(), ev)


def key(table, k, modifiers=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(table, QKeyEvent(QEvent.Type.KeyPress, k, modifiers))


def test_columns_and_cells(three):
    win, inst = three
    t = win.mods_tab.table
    assert [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())] == ["", "Mod", "Version", "Source", "On", ""]
    assert [t.item(r, NAME).text() for r in range(3)] == ["Fabric API", "Lithium", "Sodium"]
    assert t.item(2, VERSION).text() == "0.7.2+26.3" and t.item(2, VERSION).data(FILE_ROLE) == "sodium-0.7.2+26.3.jar"
    assert t.item(2, TRASH).toolTip() == "Delete Sodium" and t.item(2, SWITCH).toolTip() == "Turn off"
    assert not hasattr(win.mods_tab, "remove_btn")  # every row has a trash can now
    assert t.row_height >= 44
    win.mods_tab.grab()  # paints without errors


def test_checking_rows_and_the_selection_bar(three):
    win, _ = three
    tab, t = win.mods_tab, win.mods_tab.table
    assert tab.top.currentIndex() == 0
    click(t, 0, SELECT)
    assert [m.title for m in t.checked_mods()] == ["Fabric API"]
    assert tab.top.currentIndex() == 1 and tab.selection_label.text() == "1 selected"
    assert not tab.sel_enable_btn.isEnabled() and tab.sel_disable_btn.isEnabled()
    click(t, 2, NAME, Qt.KeyboardModifier.ShiftModifier)  # Shift-click anywhere in a row: a range
    assert len(t.checked_mods()) == 3 and tab.selection_label.text() == "3 selected"
    click(t, 1, VERSION)  # a plain click on a checked row unchecks just that one
    assert [m.title for m in t.checked_mods()] == ["Fabric API", "Sodium"]
    tab.sel_clear_btn.click()
    assert not t.checked and tab.top.currentIndex() == 0


def test_header_checkbox_and_keys(three):
    win, _ = three
    t = win.mods_tab.table
    t.horizontalHeader().sectionClicked.emit(SELECT)
    assert len(t.checked) == 3
    t.horizontalHeader().sectionClicked.emit(SELECT)
    assert not t.checked
    key(t, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert len(t.checked) == 3
    key(t, Qt.Key.Key_Escape)
    assert not t.checked
    win.mods_tab.grab()


def test_switch_slides_one_pixel_at_a_time(three, monkeypatch):
    win, inst = three
    monkeypatch.setattr(pixelart, "animations_enabled", lambda: True)
    t = win.mods_tab.table
    sodium = 2
    assert t.knob(sodium) == pixelart.KNOB_ON
    seen = set()
    click(t, sodium, SWITCH)
    end = time.time() + 1
    while time.time() < end and t._anims:
        qapp().processEvents()
        if t._anims:
            seen.add(t.knob(sodium))
        time.sleep(0.003)
    settle(win)
    assert seen <= set(range(pixelart.KNOB_OFF, pixelart.KNOB_ON + 1))
    assert len(seen) >= 3  # it passed through the middle instead of jumping
    assert t.knob(sodium) == pixelart.KNOB_OFF
    assert (inst.mods_dir / "sodium-0.7.2+26.3.jar.disabled").exists()
    assert t.item(sodium, SWITCH).toolTip() == "Turn on"


def test_switch_snaps_when_animations_are_off(three, monkeypatch):
    win, inst = three
    monkeypatch.setattr(pixelart, "animations_enabled", lambda: False)
    t = win.mods_tab.table
    t.flip(0)
    assert not t._anims and t.knob(0) == pixelart.KNOB_OFF
    settle(win)
    t.flip(0)  # straight back on, with the mod kept in step after the rename
    settle(win)
    assert (inst.mods_dir / "fabric-api-0.125+26.3.jar").exists()


def test_quick_flips_stay_in_step(three, monkeypatch, asked):
    win, inst = three
    monkeypatch.setattr(pixelart, "animations_enabled", lambda: True)
    t = win.mods_tab.table
    click(t, 1, SWITCH)
    click(t, 1, SWITCH, kind=QEvent.Type.MouseButtonDblClick)  # a fast second click flips it back
    settle(win)
    wait(250)
    assert (inst.mods_dir / "lithium-0.17+26.3.jar").exists()
    assert t.knob(1) == pixelart.KNOB_ON
    assert "WARN" not in asked  # no "file not found" box from two scans racing


def test_many_quick_flips_never_race(three, monkeypatch, asked):
    win, inst = three
    monkeypatch.setattr(pixelart, "animations_enabled", lambda: False)
    t = win.mods_tab.table
    for _ in range(7):  # an odd number of flips: Sodium ends up off
        t.flip(2)
        qapp().processEvents()
    settle(win)
    assert "WARN" not in asked
    assert (inst.mods_dir / "sodium-0.7.2+26.3.jar.disabled").exists()
    assert not win.mods_tab.mods[2].enabled and t.knob(2) == pixelart.KNOB_OFF


def test_scan_skips_a_file_that_vanishes(app, fake, monkeypatch):
    import craftd.mods as modsmod
    inst = app.manager.create("V", "26.3", "fabric")
    fake.place(fake.v["sodium263"], inst.mods_dir)
    fake.place(fake.v["lithium263"], inst.mods_dir)
    real = modsmod.sha1_file

    def vanishing(path):
        if path.name.startswith("lithium"):
            path.unlink()  # renamed by a switch flip between listing the folder and reading the file
        return real(path)

    monkeypatch.setattr(modsmod, "sha1_file", vanishing)
    assert [m.title for m in app.scanner.scan(inst)] == ["Sodium"]


def test_switch_art():
    qapp()
    from PySide6.QtGui import QColor
    on = pixelart.switch(pixelart.KNOB_ON, "#5cb85c", 1).toImage()
    off = pixelart.switch(pixelart.KNOB_OFF, "#5cb85c", 1).toImage()
    mid = pixelart.switch(5, "#5cb85c", 1).toImage()
    assert on.size().width() == 12 and on.size().height() == 6
    assert on.pixelColor(8, 2) == QColor("#000000") and on.pixelColor(2, 2) == QColor("#5cb85c")
    assert off.pixelColor(2, 2) == QColor("#000000") and off.pixelColor(9, 1) == QColor("#808080")
    assert mid.pixelColor(3, 1) == QColor("#5cb85c") and mid.pixelColor(9, 1) == QColor("#808080")  # filling up
    assert on.pixelColor(0, 0).alpha() == 0  # rounded corners
    big = pixelart.switch(pixelart.KNOB_ON, "#5cb85c", 4, 1.5)
    assert big.deviceIndependentSize().width() == 48 and big.width() == 72  # whole device pixels at 150%


def test_trash_asks_then_deletes_one(three, asked):
    win, inst = three
    t = win.mods_tab.table
    click(t, 0, SELECT)  # other checks don't matter to a row's own trash can
    click(t, 1, TRASH)
    settle(win)
    assert asked == ["Delete Lithium from T?"]
    assert sorted(p.name for p in inst.mods_dir.iterdir()) == ["fabric-api-0.125+26.3.jar", "sodium-0.7.2+26.3.jar"]
    assert [m.title for m in t.checked_mods()] == ["Fabric API"]  # checks survive the refresh


def test_remove_checked_from_bar_and_delete_key(three, asked):
    win, inst = three
    tab, t = win.mods_tab, win.mods_tab.table
    t.set_checked([0, 2], True)
    tab.sel_remove_btn.click()
    settle(win)
    assert "these 2 mods" in asked[0]
    assert [p.name for p in inst.mods_dir.iterdir()] == ["lithium-0.17+26.3.jar"]
    assert not t.checked and tab.top.currentIndex() == 0
    t.set_checked([0], True)
    key(t, Qt.Key.Key_Delete)
    settle(win)
    assert list(inst.mods_dir.iterdir()) == []


def test_selection_bar_enable_disable_and_update(three, fake, asked):
    win, inst = three
    tab, t = win.mods_tab, win.mods_tab.table
    t.set_checked([1, 2], True)
    tab.sel_disable_btn.click()
    settle(win)
    assert sorted(p.name for p in inst.mods_dir.iterdir()) == [
        "fabric-api-0.125+26.3.jar", "lithium-0.17+26.3.jar.disabled", "sodium-0.7.2+26.3.jar.disabled"]
    assert len(t.checked) == 2  # still checked after the rename (checks follow the name without .disabled)
    assert tab.sel_enable_btn.isEnabled() and not tab.sel_disable_btn.isEnabled()
    tab.sel_enable_btn.click()
    settle(win)
    fake.add_version("sodium", "Sodium", "0.7.3+26.3", ["26.3"], ["fabric"])
    tab.check_btn.click()
    settle(win)
    assert t.item(2, VERSION).text() == "0.7.2+26.3"
    assert t.item(2, VERSION).data(modlist.UPDATE_ROLE) == "0.7.3+26.3" and "0.7.3+26.3 available" in t.item(2, VERSION).toolTip()
    assert tab.sel_update_btn.isVisible() and tab.sel_update_btn.text() == "Update (1)"
    tab.sel_update_btn.click()
    settle(win)
    assert any(p.name.startswith("sodium-0.7.3") for p in inst.mods_dir.iterdir())


def test_right_click_targets(three, monkeypatch):
    win, _ = three
    tab, t = win.mods_tab, win.mods_tab.table
    menus = []
    monkeypatch.setattr(tab, "mod_menu", lambda mods: menus.append([m.title for m in mods]) or _NoMenu())
    t.set_checked([0, 1], True)
    tab._mod_menu(t.visualRect(t.model().index(2, NAME)).center())
    tab._mod_menu(t.visualRect(t.model().index(1, NAME)).center())
    assert menus == [["Sodium"], ["Fabric API", "Lithium"]]


class _NoMenu:
    def exec(self, *_):
        pass


def test_hover_and_retheme(three):
    win, _ = three
    t = win.mods_tab.table
    rect = t.visualRect(t.model().index(0, TRASH))
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(rect.center()), QPointF(rect.center()), Qt.MouseButton.NoButton,
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(t.viewport(), ev)
    assert t.hover == (0, TRASH)
    assert t.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor
    QApplication.sendEvent(t.viewport(), QEvent(QEvent.Type.Leave))
    assert t.hover == (-1, -1)
    win.themer.set_mode("light") if hasattr(win.themer, "set_mode") else None
    win.mods_tab.retheme()
    win.mods_tab.grab()


def test_vanilla_shows_an_empty_list(app):
    qapp()
    app.manager.create("Plain", "26.3", "vanilla")
    win = MainWindow(app)
    settle(win)
    assert win.mods_tab.table.rowCount() == 0 and not win.mods_tab.add_btn.isEnabled()


def test_settings_button_has_the_gear(app):
    qapp()
    from PySide6.QtGui import QColor
    from craftd.gui import theme
    win = MainWindow(app)
    btn = win.settings_btn
    assert btn.text().strip() == "Settings" and "⚙" not in btn.text()
    assert not btn.icon().isNull()
    art = pixelart.gear(1).toImage()
    assert (art.width(), art.height()) == (13, 13)
    assert art.pixelColor(6, 6).alpha() == 0  # the hole lets the button show through
    assert art.pixelColor(0, 6) == QColor("#000000")
    scale = round(theme.px("button") / 9) if theme.is_pixel() else 1
    assert btn.iconSize().width() == 13 * scale
