"""1.9.1: moving instances around, sorting the mod list, ignoring compatibility problems, and less waiting."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from craftd import compat, preflight  # noqa: E402
from craftd.core import Craftd  # noqa: E402
from craftd.folders import FolderStore  # noqa: E402
from craftd.gui import dialogs  # noqa: E402
from craftd.gui.modlist import NAME, SWITCH, VERSION  # noqa: E402
from craftd.settings import Settings  # noqa: E402
from jars import fabric_jar, neoforge_jar, write  # noqa: E402
from test_190 import inst, jar, qapp, wait, window  # noqa: E402, F401


def spin(n=12):
    for _ in range(n):
        QApplication.processEvents()


# ---- the loader's own version rules ----------------------------------------------------------------------------
def neo(folder, game, version="21.1.77", overrides=None):
    return [i.message for i in compat.check_files(sorted(folder.glob("*.jar")), game, "neoforge", version, "NeoForge",
                                                  overrides=overrides)]


def test_a_mod_for_1_21_is_fine_on_1_21_1(tmp_path):
    """ATM10: 36 "problems" with a pack that runs. NeoForge itself takes 1.21 mods on 1.21.1."""
    write(tmp_path, "lights.jar", neoforge_jar("additional_lights", "2.1.9", deps=[
        ("minecraft", "required", "[1.21,1.21.1)"), ("neoforge", "required", "[21.0.1,21.1)")]))
    assert neo(tmp_path, "1.21.1") == []
    # the same rules on a version without that exception are still a problem
    assert neo(tmp_path, "1.21.4", "21.4.10")[0].startswith("Needs Minecraft 1.21 or newer and older than 1.21.1")


def test_a_real_mismatch_on_1_21_1_is_still_found(tmp_path):
    write(tmp_path, "new.jar", neoforge_jar("newmod", "1", deps=[("minecraft", "required", "[1.21.4,)")]))
    write(tmp_path, "loader.jar", neoforge_jar("loadermod", "1", deps=[("neoforge", "required", "[21.1.200,)")]))
    assert len(neo(tmp_path, "1.21.1")) == 2


def test_rules_a_modpack_turned_off(tmp_path):
    mods, game = tmp_path / "mods", tmp_path
    write(mods, "a.jar", neoforge_jar("a", "1", deps=[("b", "required", "[2,)"), ("c", "required", "[2,)")]))
    write(mods, "b.jar", neoforge_jar("b", "1"))
    write(mods, "c.jar", neoforge_jar("c", "1"))
    assert len(neo(mods, "1.21.1")) == 2
    (game / "config").mkdir()
    (game / "config" / "fml.toml").write_text('earlyWindowControl = true\n[dependencyOverrides]\na = ["-b", "+c"]\n')
    left = neo(mods, "1.21.1", overrides=compat.loader_overrides(game, "neoforge"))
    assert len(left) == 1 and "Needs C" in left[0]


def test_fabric_overrides(tmp_path):
    (tmp_path / "config").mkdir()
    f = tmp_path / "config" / "fabric_loader_dependencies.json"
    f.write_text(json.dumps({"version": 1, "overrides": {"a": {"-depends": {"minecraft": ""}, "+breaks": {"x": "*"}},
                                                         "b": {"breaks": {}}}}))
    off = compat.loader_overrides(tmp_path, "fabric")
    assert off == {"a": {("required", "minecraft")}, "b": {("breaks", "*")}}
    write(tmp_path, "a.jar", fabric_jar("a", "1", depends={"minecraft": "1.20.1"}))
    write(tmp_path, "b.jar", fabric_jar("b", "1", breaks={"a": "*"}))
    jars = sorted(tmp_path.glob("*.jar"))
    assert len(compat.check_files(jars, "1.21.1", "fabric", "0.17.0", "Fabric")) == 2
    assert compat.check_files(jars, "1.21.1", "fabric", "0.17.0", "Fabric", overrides=off) == []


@pytest.mark.parametrize("text", ["", "{", "[]", '{"overrides": []}', '{"overrides": {"a": 5}}', "dependencyOverrides = 3",
                                  "[dependencyOverrides]\na = 5"])
def test_broken_override_files_are_skipped(tmp_path, text):
    (tmp_path / "config").mkdir()
    for name in ("fml.toml", "fabric_loader_dependencies.json"):
        (tmp_path / "config" / name).write_text(text)
    for loader in ("neoforge", "fabric", "forge", "vanilla"):
        assert compat.loader_overrides(tmp_path, loader) == {}


# ---- ignoring problems -------------------------------------------------------------------------------------------
def broken(inst, *ids):
    for i in ids:
        (inst.mods_dir / f"{i}.jar").write_bytes(jar(i, "1", depends={"minecraft": "1.20.1"}))


def test_ignore_and_stop_ignoring(app, inst, window, monkeypatch):
    broken(inst, "aaa", "bbb")
    win = window()
    tab = win.mods_tab
    assert tab.problems.isVisible() and "2 problems that can stop" in tab.problems_label.text()
    assert not tab.quiet_btn.isVisible()
    tab.ignore_btn.click()
    assert not tab.problems.isVisible() and tab.quiet_btn.text() == "2 problems ignored" and tab.quiet_btn.isVisible()
    assert preflight.look(app, inst) == []  # nor before launch

    broken(inst, "ccc")  # a new problem still shows, alone
    tab.reload()
    wait(lambda: not win.runner.active)
    assert "1 problem that can stop" in tab.problems_label.text() and tab.quiet_btn.text() == "2 problems ignored"

    again = Craftd(home=app.home, client=app.client)  # still ignored after a restart
    kept, quiet = again.launch_checks.split(inst, tab.issues + tab.quiet)
    assert len(kept) == 1 and len(quiet) == 2

    def stop(self):
        assert self.action_btn.text() == "Stop Ignoring"
        self.action_btn.click()
        return True
    monkeypatch.setattr(dialogs.IssuesDialog, "exec", stop)
    tab.quiet_btn.click()
    assert "3 problems" in tab.problems_label.text() and not tab.quiet_btn.isVisible()


def test_ignore_all_in_the_problems_window(app, inst, window, monkeypatch):
    broken(inst, "aaa")
    win = window()

    def act(self):
        assert self.action_btn.text() == "Ignore All"
        self.action_btn.click()
        return True
    monkeypatch.setattr(dialogs.IssuesDialog, "exec", act)
    win.mods_tab.problems_btn.click()
    assert not win.mods_tab.problems.isVisible() and win.mods_tab.quiet_btn.isVisible()


def test_no_warning_after_the_game_ran_fine(app, inst, window):
    broken(inst, "aaa")
    app.launch_checks.remember(inst, "good")
    win = window()
    tab = win.mods_tab
    assert not tab.problems.isVisible() and tab.quiet_btn.text() == "1 problem hidden"
    broken(inst, "bbb")  # other mods than the ones it ran with: tell again
    tab.reload()
    wait(lambda: not win.runner.active)
    assert tab.problems.isVisible() and "2 problems" in tab.problems_label.text()


def test_ignoring_is_per_instance(app, inst):
    other = app.manager.create("Other", "26.2", "fabric", "0.17.0")
    broken(inst, "aaa")
    issues = app.installer.check_instance(inst, app.scanner.scan(inst))
    app.launch_checks.ignore(inst, issues)
    assert app.launch_checks.split(inst, issues) == ([], issues)
    assert app.launch_checks.split(other, issues) == (issues, [])
    assert app.launch_checks.needed(inst)  # ignoring some isn't the same as "this ran fine"


# ---- sorting mods ------------------------------------------------------------------------------------------------
def titles(tab):
    return [tab.table.item(r, NAME).text().split("\n")[0] for r in range(tab.table.rowCount())]


def header_click(table, column):
    h = table.horizontalHeader()
    pos = QPointF(h.sectionViewportPosition(column) + h.sectionSize(column) / 2, h.height() / 2)
    for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(h.viewport(), QMouseEvent(kind, pos, h.viewport().mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                                         held, Qt.KeyboardModifier.NoModifier))


@pytest.fixture
def three(inst):
    for i in ("alpha", "beta", "gamma"):
        (inst.mods_dir / f"{i}.jar").write_bytes(jar(i, "1"))
    (inst.mods_dir / "gamma.jar").rename(inst.mods_dir / "gamma.jar.disabled")
    return inst


def test_turned_off_mods_come_first_and_headers_sort(app, three, window):
    win = window()
    tab = win.mods_tab
    assert titles(tab) == ["Gamma", "Alpha", "Beta"]
    header_click(tab.table, SWITCH)
    assert titles(tab) == ["Alpha", "Beta", "Gamma"] and app.settings.mods_sort == "on"
    header_click(tab.table, NAME)
    assert titles(tab) == ["Alpha", "Beta", "Gamma"] and app.settings.mods_sort == "name"
    header_click(tab.table, NAME)
    assert titles(tab) == ["Gamma", "Beta", "Alpha"]
    assert Settings.load(app.home).mods_sort == "name-back"
    tab.updates = {next(m.sha1 for m in tab.mods if m.title == "Beta"): {"version_number": "2"}}
    header_click(tab.table, VERSION)
    assert titles(tab) == ["Beta", "Alpha", "Gamma"]  # the one with an update first


def test_a_flipped_mod_stays_under_the_mouse(app, three, window):
    win = window()
    tab = win.mods_tab
    tab.table.toggled.emit(next(m for m in tab.mods if m.title == "Beta"), False)
    wait(lambda: not win.runner.active)
    spin()
    assert not next(m for m in tab.mods if m.title == "Beta").enabled
    assert titles(tab) == ["Gamma", "Alpha", "Beta"]  # didn't jump
    tab._refresh()
    wait(lambda: not win.runner.active)
    assert titles(tab) == ["Beta", "Gamma", "Alpha"]


def test_bad_sort_settings_fall_back(app):
    app.settings.mods_sort, app.settings.instance_sort = "sideways", "upside-down"
    app.settings.save(app.home)
    s = Settings.load(app.home)
    assert (s.mods_sort, s.instance_sort) == ("off", "name")


# ---- moving instances ----------------------------------------------------------------------------------------------
class Drop:
    """A drag of the grid's own tile (Qt only fills in source() during a real drag)."""
    def __init__(self, grid, pos):
        self.grid, self.pos, self.accepted = grid, QPointF(pos), None

    def source(self): return self.grid
    def position(self): return self.pos
    def setDropAction(self, _a): pass  # noqa: N802
    def accept(self): self.accepted = True
    def acceptProposedAction(self): self.accepted = True  # noqa: N802
    def ignore(self): self.accepted = False


def at(grid, row, x=0.5, y=0.5):
    r = grid.visualItemRect(grid.item(row))
    return QPoint(round(r.left() + r.width() * x), round(r.top() + r.height() * y))


def drag(win, source, pos):
    grid = win.list
    grid.dragged_row = source
    grid.dragMoveEvent(Drop(grid, pos))
    shown = grid._drop
    grid.dropEvent(Drop(grid, pos))
    spin()
    assert grid.dragged_row == -1 and grid._drop is None and not grid._scroller.isActive()
    return shown


def shown(win):
    return [win.list.item(n).text().split("\n")[0] for n in range(win.list.count())]


@pytest.fixture
def five(app, inst, window):
    for n in ("B", "C", "D"):
        app.manager.create(n, "26.2", "fabric")
    folder = app.folders.create("Folder")
    win = window()
    spin()
    return win, folder


def test_drag_a_tile_to_another_spot(app, five):
    win, _ = five
    before = shown(win)
    assert before[-1] == "Folder" and len(before) == 5
    assert drag(win, 0, at(win.list, 2, 0.9)) == ("before", 3)
    want = [before[1], before[2], before[0], *before[3:]]
    assert shown(win) == want
    assert drag(win, 4, at(win.list, 0, 0.1)) == ("before", 0)  # folders move too
    want = ["Folder", *want[:4]]
    assert shown(win) == want
    win.refresh_instances()
    assert shown(win) == want
    assert FolderStore(app.home).order == app.folders.order and len(app.folders.order) == 5
    app.manager.create("New one", "26.2", "fabric")
    win.refresh_instances()
    assert shown(win) == [*want, "New one"]  # at the end


def test_the_grid_takes_drops(app, five):
    """Bug before 1.9.1: Qt turns drops off for a list whose tiles don't move freely, so nothing could be dropped."""
    win, _ = five
    for mode in ("sidebar", "wide", "cards"):
        win.list.set_mode(mode)
        assert win.list.viewport().acceptDrops() and win.list.dragEnabled()


def test_dropping_where_it_was_does_nothing(app, five):
    win, _ = five
    before = shown(win)
    assert drag(win, 1, at(win.list, 1)) is None
    assert drag(win, 1, at(win.list, 0, 0.9)) is None  # right after its neighbour: the same spot
    assert shown(win) == before and app.folders.order == []


def test_the_middle_of_a_folder_puts_it_in(app, five):
    win, folder = five
    before = shown(win)
    ident = win.entries[0][1].id
    assert drag(win, 0, at(win.list, 4)) == ("into", 4)
    assert app.folders.get(folder.id).instances == [ident] and shown(win) == before[1:]
    assert drag(win, 0, at(win.list, 3, 0.1)) == ("before", 3)  # the side: next to it


def test_order_inside_a_folder(app, five):
    win, folder = five
    ids = [e[1].id for e in win.entries[:3]]
    for i in ids:
        app.folders.move(i, folder.id)
    win.open_folder_id = folder.id
    win.refresh_instances()
    spin()
    names = shown(win)
    drag(win, 2, at(win.list, 0, 0.1))
    assert shown(win) == [names[2], names[0], names[1]] and app.folders.order == []


def test_no_moving_while_searching(app, five):
    win, _ = five
    win.set_filter(text="26")
    assert not win.list.can_arrange
    names = shown(win)
    assert drag(win, 0, at(win.list, 1, 0.9)) is None and shown(win) == names


def test_a_pinned_instance_stays_first(app, five):
    win, _ = five
    app.activity.set_pinned(win.entries[2][1].id, True)
    win.refresh_instances()
    wait(lambda: not win.runner.active)
    first = shown(win)[0]
    drag(win, 0, at(win.list, 3, 0.9))
    assert shown(win)[0] == first and "is pinned" in win.statusBar().currentMessage()


@pytest.mark.parametrize("layout", ["classic", "rail"])
def test_dragging_switches_to_my_order(app, inst, window, layout):
    for n in ("B", "C", "D"):
        app.manager.create(n, "26.2", "fabric")
    app.settings.layout = layout
    win = window()
    spin()
    assert win.sort_key == "name" and shown(win) == ["B", "C", "D", "Survival"]
    drag(win, 3, at(win.list, 0, 0.1, 0.1))
    assert shown(win) == ["Survival", "B", "C", "D"]
    assert win.sort_key == "mine" and win.shell.sort.currentText() == "Sort: My order"
    assert Settings.load(app.home).instance_sort == "mine"
    win.shell.sort.setCurrentIndex(0)
    assert shown(win) == ["B", "C", "D", "Survival"]  # and back, without losing it
    win.shell.sort.setCurrentIndex(win.shell.sort.findData("mine"))
    assert shown(win) == ["Survival", "B", "C", "D"]


def test_arranging_doesnt_read_the_mods_again(app, five, monkeypatch):
    win, folder = five
    scans = []
    real = app.scanner.scan
    monkeypatch.setattr(app.scanner, "scan", lambda *a, **k: scans.append(a) or real(*a, **k))
    current = win.current().id
    drag(win, 0, at(win.list, 2, 0.9))
    win.set_filter(text="b")
    win.set_filter(text="", sort="played")
    win.move_to_folder(win.entries[0][1].id, folder.id)
    spin()
    assert scans == [] and win.current().id == current == win.mods_tab.inst.id
    win.refresh_instances()
    wait(lambda: not win.runner.active)
    assert scans  # a real refresh still does


def test_reset_order(app, five):
    win, _ = five
    before = shown(win)
    drag(win, 0, at(win.list, 3, 0.9))
    assert shown(win) != before
    win.reset_order()
    assert shown(win) == before


def test_old_or_broken_folder_files_still_load(app):
    path = app.folders.path
    path.write_text(json.dumps({"format": 1, "folders": [], "instance_icons": {}}))
    assert FolderStore(app.home).order == []
    path.write_text(json.dumps({"format": 1, "folders": [], "instance_icons": {}, "order": ["a", 5, "a", None, "b"]}))
    assert FolderStore(app.home).order == ["a", "b"]


# ---- less waiting -------------------------------------------------------------------------------------------------
def test_a_mods_rules_are_read_once(tmp_path, monkeypatch):
    p = write(tmp_path, "a.jar", fabric_jar("a", "1"))
    os.utime(p, (1_700_000_000, 1_700_000_000))
    opened = []
    real = compat.zipfile.ZipFile

    class Counting(real):
        def __init__(self, f, *a, **k):
            opened.append(f)
            super().__init__(f, *a, **k)
    monkeypatch.setattr(compat.zipfile, "ZipFile", Counting)
    first = compat.read_mods(p, "fabric", "26.2")
    n = len(opened)
    assert n and compat.read_mods(p, "fabric", "26.2")[0].version == first[0].version and len(opened) == n
    p.write_bytes(fabric_jar("a", "22"))  # another file under the same name
    os.utime(p, (1_700_000_100, 1_700_000_100))
    assert compat.read_mods(p, "fabric", "26.2")[0].version == "22"


def test_packs_are_only_read_when_their_tab_is_open(app, inst, window, monkeypatch):
    from craftd import packs
    calls = []
    real = packs.installed
    monkeypatch.setattr(packs, "installed", lambda *a, **k: calls.append(a) or real(*a, **k))
    win = window()
    assert calls == []
    win.tabs.setCurrentWidget(win.packs_tab)
    wait(lambda: not win.runner.active)
    assert calls


def test_problem_text_isnt_cut_off(app, inst, window):
    broken(inst, "aaa", "bbb")
    app.settings.text_scale = 1.5
    win = window()
    for _ in range(2):
        for lbl in win.mods_tab.findChildren(QLabel):
            if lbl.isVisible() and lbl.wordWrap():
                assert lbl.height() >= lbl.heightForWidth(lbl.width()) - 1, lbl.text()
        win.mods_tab.ignore_btn.click()
        spin()
