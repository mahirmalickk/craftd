"""1.8.1: long mod lists, world sizes in the background, remembered searches, no shadow behind button text."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtWidgets import QApplication, QHeaderView, QPushButton  # noqa: E402

from craftd import sources, worlds  # noqa: E402
from craftd.gui import theme  # noqa: E402
from craftd.gui.dialogs import ChooseWorldsDialog  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.modlist import SOURCE, _RowDelegate  # noqa: E402
from craftd.settings import Settings  # noqa: E402


def pump(win):
    q, end = QApplication.instance(), time.time() + 20
    while win.runner.active and time.time() < end:
        q.processEvents()
        time.sleep(0.005)
    for _ in range(6):
        q.processEvents()


@pytest.fixture
def window(app):
    q = QApplication.instance() or QApplication([])
    q.setStyle(theme.CraftdStyle())
    win = MainWindow(app)
    win.resize(1200, 740)
    win.show()
    pump(win)
    yield win
    win.close()
    shiboken6.delete(win)


def make_worlds(inst, n=2, files=3):
    for i in range(n):
        region = inst.game_dir / "saves" / f"World {i}" / "region"
        region.mkdir(parents=True)
        (region.parent / "level.dat").write_bytes(b"")
        for k in range(files):
            (region / f"r.{k}.mca").write_bytes(b"x" * 1000)


# ---- long lists ----------------------------------------------------------------------------------------------
def test_a_long_mod_list_measures_each_row_only_a_few_times(window, app, fake, setup_262, monkeypatch):
    for i in range(120):
        fake.place(fake.add_version(f"many{i}", f"Many {i}", "1.0", ["26.2"], ["fabric"])[0], setup_262.mods_dir)
    window.refresh_instances(select_id=setup_262.id)
    pump(window)
    table, measured = window.mods_tab.table, []
    real = _RowDelegate.sizeHint
    monkeypatch.setattr(_RowDelegate, "sizeHint", lambda self, o, i: (measured.append(1), real(self, o, i))[1])
    window.mods_tab.reload()
    pump(window)
    assert table.rowCount() > 120
    assert len(measured) < table.rowCount() * 10  # it was hundreds of times each
    header = table.horizontalHeader()
    assert header.sectionResizeMode(SOURCE) == QHeaderView.ResizeMode.ResizeToContents
    assert header.sectionSize(SOURCE) >= header.sectionSizeHint(SOURCE)


def test_columns_fit_again_when_filling_goes_wrong(window):
    from craftd.gui.widgets import fills_table

    class Broken:
        table = window.mods_tab.table

        @fills_table
        def fill(self):
            assert self.table.horizontalHeader().sectionResizeMode(SOURCE) == QHeaderView.ResizeMode.Fixed
            raise ValueError
    with pytest.raises(ValueError):
        Broken().fill()
    assert Broken.table.horizontalHeader().sectionResizeMode(SOURCE) == QHeaderView.ResizeMode.ResizeToContents


# ---- world sizes ---------------------------------------------------------------------------------------------
def test_folder_size_and_scan_without_sizes(app, setup_262):
    make_worlds(setup_262)
    assert [w.size for w in worlds.scan(setup_262)] == [3000, 3000]
    assert [(w.name, w.size) for w in worlds.scan(setup_262, sizes=False)] == [("World 0", None), ("World 1", None)]
    assert worlds.folder_size(setup_262.game_dir / "nothing here") == 0


def test_window_never_measures_worlds_itself(window, app, setup_262, monkeypatch):
    import threading
    from craftd.gui.instsettings import InstanceSettingsDialog
    make_worlds(setup_262)
    new = app.manager.create("New", "26.3", "fabric")
    threads, real = [], worlds.folder_size
    monkeypatch.setattr(worlds, "folder_size", lambda p: (threads.append(threading.current_thread()), real(p))[1])
    window.refresh_instances(select_id=new.id)
    window.tabs.setCurrentWidget(window.carry_tab)
    InstanceSettingsDialog(app, setup_262, window).reject()
    assert window.carry_tab.x_worlds.text() == "Worlds (2)" and not threads
    pump(window)
    dlg = ChooseWorldsDialog(window.carry_tab.world_list, new, app.order, set(), window, runner=window.runner)
    assert "measuring…" in dlg.list.item(0).text()
    pump(window)
    assert dlg.list.item(0).text().endswith("2.9 KB") and len(threads) == 2
    assert threading.main_thread() not in threads
    # opened again: the sizes are known
    dlg = ChooseWorldsDialog(window.carry_tab.world_list, new, app.order, set(), window, runner=window.runner)
    assert "2.9 KB" in dlg.list.item(0).text() and len(threads) == 2


# ---- searches ------------------------------------------------------------------------------------------------
class Site:
    def __init__(self, hits=1):
        self.asked, self.count = [], hits

    def search(self, *args, **kwargs):
        self.asked.append((args, kwargs))
        return {"hits": [{"title": args[0]}] * self.count, "total_hits": self.count}


def test_recent_searches_are_remembered(monkeypatch):
    a, b, now = Site(), Site(), [1000.0]
    monkeypatch.setattr(sources.time, "monotonic", lambda: now[0])
    s = sources.Sources(a, b)
    first = s.search("sodium", ["fabric"], "26.2")
    s.search("sodium", ["fabric"], "26.2", source="curseforge")
    first["hits"][0]["title"] = "changed by a window"
    assert s.search("sodium", ["fabric"], "26.2")["hits"][0]["title"] == "sodium"  # its own copy
    assert len(a.asked) == 1 and len(b.asked) == 1  # each site asked once
    s.search("sodium", ["fabric"], "26.3")
    s.search("sodium", ["fabric"], "26.2", offset=30)
    assert len(a.asked) == 3  # other filters and pages are other searches
    now[0] += s.REMEMBER_SECONDS + 1
    s.search("sodium", ["fabric"], "26.2")
    assert len(a.asked) == 4  # asked again after a few minutes
    s.forget_searches()
    s.search("sodium", ["fabric"], "26.2")
    assert len(a.asked) == 5


def test_searches_that_failed_or_found_nothing_are_asked_again():
    nothing = Site(hits=0)
    s = sources.Sources(nothing)
    s.search("x")
    s.search("x")
    assert len(nothing.asked) == 2

    class Down:
        def search(self, *a, **k):
            raise OSError("offline")
    s = sources.Sources(Down())
    for _ in range(2):
        with pytest.raises(OSError):
            s.search("x")
    s.modrinth = Site()
    assert s.search("x")["total_hits"] == 1


def test_only_so_many_searches_are_kept():
    s = sources.Sources(Site())
    for i in range(s.REMEMBER_MOST + 20):
        s.search(str(i))
    assert len(s._searches) == s.REMEMBER_MOST


def test_clear_cache_forgets_searches(app):
    app.client.search("", ["fabric"], "26.2")
    assert app.client._searches
    app.clear_cache()
    assert not app.client._searches


# ---- looks ---------------------------------------------------------------------------------------------------
def test_no_shadow_behind_button_text(window):
    window.themer.apply(Settings(theme="dark"))
    b = QPushButton("Browse")
    b.resize(160, 32)
    with_text = b.grab().toImage()
    b.setText("")
    b.setAccessibleName("")
    dark = sum(1 for x in range(10, 150) for y in range(8, 24) if with_text.pixelColor(x, y).lightness() < 85)
    white = sum(1 for x in range(10, 150) for y in range(8, 24) if with_text.pixelColor(x, y).lightness() > 240)
    assert dark == 0 and white > 50


def test_sign_in_square_follows_the_theme(window, app):
    def color():
        return window.account_btn.icon().pixmap(24, 24).toImage().pixelColor(12, 12).name()
    window.themer.apply(Settings(theme="dark"))
    dark = color()
    window.themer.apply(Settings(theme="light"))
    assert color() != dark
    window.update_account_button()
    now = color()
    window.themer.apply(Settings(theme="dark"))
    assert color() == dark != now
