"""1.8.2: blocky text boxes, dropdowns and number boxes with green arrows, and search bars that stop growing."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLineEdit, QSpinBox, QWidget  # noqa: E402

from craftd.gui import theme  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.widgets import SearchBox, add_search  # noqa: E402
from craftd.settings import Settings  # noqa: E402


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
def window(app, qapp):
    win = MainWindow(app)
    win.resize(1200, 740)
    win.show()
    pump(win)
    yield win
    win.close()
    shiboken6.delete(win)


def shown(widget, width=200):
    widget.setFixedWidth(width)
    widget.show()
    pump()
    widget.clearFocus()  # the one you're typing in has a green frame
    return widget.grab().toImage()


def number(value=5, low=0, high=10):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    return box


# ---- frames and arrows ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode, edge, inside", [("dark", "#787375", "#1b1718"), ("light", "#70665c", "#f3f3f3")])
def test_boxes_have_square_pixel_frames(qapp, mode, edge, inside):
    theme.ThemeManager(qapp, Settings(theme=mode)).apply()
    for make in (QLineEdit, QComboBox, number):
        img = shown(make())
        for x, y in ((0, 0), (1, 1), (0, img.height() - 1), (60, 0), (60, 1)):  # the corners aren't rounded
            assert img.pixelColor(x, y).name() == edge, (make, x, y)
        assert img.pixelColor(100, img.height() // 2).name() == inside


def test_the_box_youre_typing_in_has_a_green_frame(qapp):
    theme.ThemeManager(qapp, Settings(theme="dark")).apply()
    box = QLineEdit()
    shown(box)
    box.activateWindow()
    box.setFocus()
    pump()
    assert box.grab().toImage().pixelColor(0, 0).name() == "#5cb85c"


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_hints_are_gray(qapp, mode):
    theme.ThemeManager(qapp, Settings(theme=mode)).apply()
    box = QLineEdit()
    box.setPlaceholderText("Hint Hint Hint")
    img = shown(box)
    colors = {img.pixelColor(x, y).name() for x in range(10, 130) for y in range(8, img.height() - 8)}
    assert theme.PALETTES[mode]["faint"] in colors and theme.PALETTES[mode]["text"] not in colors


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_arrows_are_green_everywhere(qapp, mode):
    theme.ThemeManager(qapp, Settings(theme=mode)).apply()
    combo = QComboBox()
    combo.addItem("One")
    img = shown(combo)
    assert img.pixelColor(img.width() - 6, img.height() // 2).name() == "#5cb85c"
    assert img.pixelColor(img.width() - 11, img.height() // 2).name() == "#0d1a0d"  # the arrow
    img, h = shown(number()), 0
    h = img.height()
    assert img.pixelColor(img.width() - 6, h // 4).name() == "#5cb85c"
    assert img.pixelColor(img.width() - 6, h * 3 // 4).name() == "#5cb85c"


def test_an_arrow_that_cant_go_further_is_gray(qapp):
    theme.ThemeManager(qapp, Settings(theme="dark")).apply()
    img = shown(number(10))
    x, h = img.width() - 6, img.height()
    assert img.pixelColor(x, h // 4).name() == "#2e2a2b" and img.pixelColor(x, h * 3 // 4).name() == "#5cb85c"


def test_arrows_split_the_box_evenly_and_work(qapp):
    for scale in (1.0, 1.5):
        theme.ThemeManager(qapp, Settings(theme="dark", text_scale=scale)).apply()
        box = number()
        shown(box, 260)
        assert box.height() % 2 == 0
        spot = box.rect().topRight()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=spot + type(spot)(-10, box.height() // 4))
        assert box.value() == 6
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=spot + type(spot)(-10, box.height() * 3 // 4))
        assert box.value() == 5
    theme.ThemeManager(qapp, Settings(theme="dark")).apply()


def test_the_pictures_match_the_tool():
    PIL = pytest.importorskip("PIL.Image")
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "tools" / "make_field_art.py"
    spec = importlib.util.spec_from_file_location("make_field_art", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    for name, colors in {**tool.FIELDS, **tool.BUTTONS}.items():
        with PIL.open(tool.OUT / f"{name}.png") as img:
            assert img.convert("RGBA").tobytes() == tool.enlarged(tool.frame(*colors)).tobytes(), name


# ---- search bars ---------------------------------------------------------------------------------------------
def test_search_bar_stops_growing(qapp):
    theme.ThemeManager(qapp, Settings(theme="dark")).apply()
    holder, box = QWidget(), SearchBox()
    box.setPlaceholderText("Search instances")
    row = QHBoxLayout(holder)
    add_search(row, box)
    row.addWidget(QComboBox())
    holder.resize(1900, 60)
    holder.show()
    pump()
    wide = box.width()
    assert 300 < wide < 520
    holder.resize(3800, 60)
    pump()
    assert box.width() == wide and box.x() < 20  # it stays on the left
    holder.resize(340, 60)
    pump()
    assert box.width() < wide
    long = "Search CurseForge resource packs for 26.3 NeoForge"
    box.setPlaceholderText(long)
    assert box.maximumWidth() > box.fontMetrics().horizontalAdvance(long)  # the hint always fits


@pytest.mark.parametrize("layout", ["rail", "classic"])
def test_instances_search_in_a_wide_window(window, app, setup_262, layout):
    window.apply_layout(layout)
    window.resize(2400, 800)
    pump(window)
    assert window.search.isVisible() and window.search.width() < 520
    assert window.search.width() >= window.search.fontMetrics().horizontalAdvance(window.search.placeholderText())


def test_modpack_and_mod_search_in_a_wide_window(window, app, setup_262):
    from craftd.gui.browser import BrowseModsDialog
    from craftd.gui.modpacks import ModpacksDialog
    for dlg in (ModpacksDialog(app, window.runner, window), BrowseModsDialog(app, window.runner, setup_262, window)):
        dlg.resize(2200, 800)
        dlg.show()
        pump(window)
        assert dlg.search.width() == dlg.search.maximumWidth() < 700
        dlg.close()


# ---- windows that fit ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_new_instance_never_squeezes_its_rows(window, app, setup_262, scale):
    from craftd.gui.dialogs import NewInstanceDialog
    app.settings.text_scale = scale
    window.themer.apply(app.settings)
    window.refresh_instances()
    dlg = NewInstanceDialog(app, window)
    dlg.show()
    pump(window)
    for w in (dlg.name, dlg.version, dlg.loader, dlg.source):
        assert w.height() >= w.minimumSizeHint().height() and w.height() >= w.fontMetrics().height() + 8
    assert dlg.height() >= dlg.layout().totalHeightForWidth(dlg.width())
    assert dlg.snapshots.width() >= dlg.snapshots.sizeHint().width()
    dlg.close()
