"""1.8.3: blocky lists, panels, menus, checkboxes and radio buttons (frames.py)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QLabel, QListWidget, QListWidgetItem, QMenu,  # noqa: E402
                               QPlainTextEdit, QRadioButton, QTableWidget, QTreeWidget)

from craftd.gui import dialogs, frames, theme  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.settings import Settings  # noqa: E402

GREEN = {"dark": "#5cb85c", "light": "#1d612b"}


def pump(win=None):
    q, end = QApplication.instance(), time.time() + 20
    while win is not None and win.runner.active and time.time() < end:
        q.processEvents()
        time.sleep(0.005)
    for _ in range(6):
        q.processEvents()


@pytest.fixture
def qapp():
    q = QApplication.instance() or QApplication([])
    q.setStyle(theme.CraftdStyle())
    return q


@pytest.fixture
def window(app, qapp, setup_262):
    win = MainWindow(app)
    win.resize(1200, 740)
    win.show()
    win.refresh_instances(select_id=setup_262.id)
    pump(win)
    yield win
    win.close()
    shiboken6.delete(win)


def look(qapp, mode="dark", scale=1.0):
    theme.ThemeManager(qapp, Settings(theme=mode, text_scale=scale)).apply()


def shown(widget, w=160, h=100):
    widget.resize(w, h)
    widget.show()
    pump()
    widget.clearFocus()
    return widget.grab().toImage()


def corners(img):
    w, h = img.width() - 1, img.height() - 1
    return {img.pixelColor(x, y).name() for x, y in ((0, 0), (1, 1), (w, 0), (0, h), (w, h))}


# ---- lists and panels ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["dark", "light"])
def test_lists_are_square_and_sunken(qapp, mode):
    look(qapp, mode)
    edge, surface = frames.FRAMES[f"sunken-{mode}"][0], theme.PALETTES[mode]["surface"]
    plain = QListWidget()
    plain.setObjectName("Plain")
    for w in (plain, QTableWidget(0, 1), QTreeWidget(), QPlainTextEdit()):
        img = shown(w)
        assert corners(img) == {edge}, type(w).__name__
        assert img.pixelColor(80, 70).name() == surface, type(w).__name__


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("name, kind", [("OptionRow", "raised"), ("LayoutCard", "raised"), ("SetupBox", "raised"),
                                        ("FolderBox", "raised"), ("DetailPanel", "raised"), ("QueueBar", "raised"),
                                        ("WarnBanner", "warning"), ("Banner", "chosen"), ("GuideCard", "chosen")])
def test_panels_are_square(qapp, mode, name, kind):
    look(qapp, mode)
    panel = QFrame()
    panel.setObjectName(name)
    assert corners(shown(panel)) == {frames.FRAMES[f"{kind}-{mode}"][0]}


def test_the_chosen_card_has_a_green_frame(qapp):
    look(qapp)
    for name, prop in (("OptionRow", "selected"), ("LayoutCard", "chosen")):
        card = QFrame()
        card.setObjectName(name)
        card.setProperty(prop, "true")
        img = shown(card)
        assert corners(img) == {GREEN["dark"]} and img.pixelColor(80, 50).name() == theme.PALETTES["dark"]["selected"]


def test_menus_are_square(qapp):
    look(qapp)
    menu = QMenu()
    menu.addAction("Launch")
    menu.popup(QPoint(0, 0))
    pump()
    assert corners(menu.grab().toImage()) == {frames.FRAMES["raised-dark"][0]}
    menu.close()


def test_nothing_is_rounded_anymore():
    for mode in ("dark", "light"):
        assert "radius" not in theme.build_stylesheet(theme.PALETTES[mode], "Monocraft", 1.0, True)


def test_a_painted_frame_matches_the_style_sheets(qapp):
    """Rail's cards and the instance tiles are painted; the rest are style sheet pictures."""
    for mode in ("dark", "light"):
        for scale in (1.0, 1.5):
            look(qapp, mode, scale)
            panel = QFrame()
            panel.setObjectName("SetupBox")
            styled = shown(panel, 60, 40).convertToFormat(QImage.Format.Format_RGB32)
            img = QImage(60, 40, QImage.Format.Format_RGB32)
            p = QPainter(img)
            frames.draw_frame(p, QRect(0, 0, 60, 40), "raised", theme.color("surface"))
            p.end()
            for x, y in ((0, 0), (30, 0), (30, frames.pixel()), (frames.pixel(), 20), (59, 20), (30, 39),
                         (30, 39 - frames.pixel()), (59 - frames.pixel(), 20), (30, 20)):
                a, b = styled.pixelColor(x, y), img.pixelColor(x, y)
                assert all(abs(u - v) <= 2 for u, v in zip(a.getRgb(), b.getRgb())), (mode, scale, x, y)
    look(qapp)


# ---- checkboxes and radio buttons ------------------------------------------------------------------------------
def painted_check(state, hot=False):
    side = frames.check_side()
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(QColor(theme.color("bg")))
    p = QPainter(img)
    frames.draw_check(p, QPoint(side // 2, side // 2), state, hot)
    p.end()
    return img


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_checkboxes_show_a_tick(qapp, mode, scale):
    look(qapp, mode, scale)
    a, white = frames.pixel(), "#ffffff"
    for state, want in ((Qt.CheckState.Checked, frames.CHECK), (Qt.CheckState.PartiallyChecked, frames.DASH)):
        box = QCheckBox()
        box.setTristate(True)
        box.setCheckState(state)
        box.setFixedHeight(9 * a)
        img = shown(box, 60, 9 * a)
        ticks = [[img.pixelColor(x * a + a // 2, y * a + a // 2).name() == white for x in range(9)] for y in range(9)]
        assert ticks == [[ch == "#" for ch in row] for row in want]
        mine = painted_check("on" if state == Qt.CheckState.Checked else "some")  # the mod list's own
        assert [[mine.pixelColor(x * a + a // 2, y * a + a // 2).name() == white for x in range(9)]
                for y in range(9)] == ticks
    look(qapp)


def test_a_grayed_out_checkbox_still_shows_its_tick(qapp):
    """Before 1.8.3 it looked empty."""
    look(qapp)
    seen = []
    for on in (True, False):
        box = QCheckBox()
        box.setChecked(on)
        box.setEnabled(False)
        box.setFixedHeight(18)
        seen.append(shown(box, 40, 18))
    ink = frames.CHECKS["disabled-dark"][4]
    assert ink in {seen[0].pixelColor(x, y).name() for x in range(18) for y in range(18)}
    assert ink not in {seen[1].pixelColor(x, y).name() for x in range(18) for y in range(18)}


def test_radio_buttons_stay_round(qapp):
    """So you can tell "pick one" from "tick any"."""
    look(qapp)
    radio = QRadioButton()
    radio.setChecked(True)
    radio.setFixedHeight(18)
    img = shown(radio, 40, 18)
    assert img.pixelColor(0, 0).name() == theme.PALETTES["dark"]["bg"]
    assert img.pixelColor(8, 0).name() == "#000000" and img.pixelColor(8, 8).name() == "#ffffff"


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_list_rows_leave_room_for_their_checkbox(qapp, scale):
    look(qapp, "dark", scale)
    view = QListWidget()
    view.setObjectName("Plain")
    for i in range(3):
        item = QListWidgetItem("███")
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked)
        view.addItem(item)
    img = shown(view, 300, 200)
    row = view.visualItemRect(view.item(0))
    assert row.height() >= frames.check_side() + 4  # the boxes don't touch
    y = view.viewport().y() + row.center().y()
    left = next(x for x in range(6, 300) if img.pixelColor(x, y).name() == "#000000")
    assert img.pixelColor(left + frames.check_side() - 1, y).name() == "#000000"  # nothing on top of the box
    look(qapp)


def test_mod_list_makes_room_for_bigger_checkboxes(window):
    table = window.mods_tab.table
    small = table.columnWidth(table.c_select)
    window.themer.apply(Settings(theme="dark", text_scale=1.5))
    pump(window)
    assert table.columnWidth(table.c_select) == frames.check_side() + 26 > small
    window.themer.apply(Settings(theme="dark"))
    pump(window)
    assert table.columnWidth(table.c_select) == small


# ---- text isn't cut off ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_no_cut_off_text(app, window, setup_262, scale):
    window.themer.apply(Settings(theme="dark", text_scale=scale))
    made = [dialogs.ShareDialog(app, setup_262, window.runner, window), dialogs.ImportDialog(app, window),
            dialogs.ImportPrismDialog(app, window), dialogs.ImportExternalDialog(app, window)]
    for dlg in made:
        dlg.show()
        pump(window)
        for label in dlg.findChildren(QLabel):
            if label.isVisible() and label.text() and label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), (type(dlg).__name__, label.text())
        dlg.close()
        shiboken6.delete(dlg)
    window.themer.apply(Settings(theme="dark"))


def test_settings_page_list_never_scrolls_sideways(app, window):
    for scale in (1.0, 1.5):
        window.themer.apply(Settings(theme="dark", text_scale=scale))
        dlg = dialogs.SettingsDialog(app, window.themer, window)
        dlg.resize(900, 420)
        dlg.show()
        pump(window)
        assert not dlg.nav.horizontalScrollBar().isVisible()
        dlg.close()
        shiboken6.delete(dlg)
    window.themer.apply(Settings(theme="dark"))


def test_every_picture_matches_the_tool():
    pil = pytest.importorskip("PIL.Image")
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "tools" / "make_field_art.py"
    spec = importlib.util.spec_from_file_location("make_field_art", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    made = tool.pictures()
    assert set(made) == {p.stem for p in tool.OUT.glob("*.png")}
    for name, want in made.items():
        with pil.open(tool.OUT / f"{name}.png") as img:
            assert img.convert("RGBA").tobytes() == want.tobytes(), name
    css = theme.build_stylesheet(theme.PALETTES["dark"], "x", 1.0, True) \
        + theme.build_stylesheet(theme.PALETTES["light"], "x", 1.0, True)
    import re
    assert {Path(u).stem for u in re.findall(r'url\("([^"]+)"\)', css)} <= set(made)  # none missing
