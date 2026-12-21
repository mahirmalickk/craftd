"""1.6.2: Worlds (with backups) & Servers, Screenshots and Notes for each instance."""

import gzip
import json
import os
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from craftd import nbt, screenshots, servers, worlds  # noqa: E402
from craftd.activity import Activity  # noqa: E402
from craftd.nbt import BYTE, COMPOUND, INT, LIST, LONG, STRING, Tag  # noqa: E402


def level_dat(path, name="My World", version="26.3", mode=0, hardcore=False, last=None, seed=123456789,
              cheats=False, modern=True):
    """A level.dat shaped like Minecraft's (only the tags Craftd reads, plus some it must keep)."""
    data = {
        "LevelName": Tag(STRING, name),
        "GameType": Tag(INT, mode),
        "hardcore": Tag(BYTE, 1 if hardcore else 0),
        "allowCommands": Tag(BYTE, 1 if cheats else 0),
        "LastPlayed": Tag(LONG, int((last or time.time()) * 1000)),
        "DataVersion": Tag(INT, 4400),
        "Version": Tag(COMPOUND, {"Name": Tag(STRING, version), "Id": Tag(INT, 4400)}),
        "GameRules": Tag(COMPOUND, {"keepInventory": Tag(STRING, "true")}),
        "ScheduledEvents": Tag(LIST, nbt.List(nbt.END, [])),
    }
    if modern:
        data["WorldGenSettings"] = Tag(COMPOUND, {"seed": Tag(LONG, seed)})
    else:
        data["RandomSeed"] = Tag(LONG, seed)
    path.mkdir(parents=True, exist_ok=True)
    (path / "level.dat").write_bytes(nbt.dumps(Tag(COMPOUND, {"Data": Tag(COMPOUND, data)}), gzipped=True))
    (path / "region").mkdir(exist_ok=True)
    (path / "region" / "r.0.0.mca").write_bytes(b"\0" * 5000)
    return path


def servers_dat(path, entries):
    items = []
    for e in entries:
        tags = {"name": Tag(STRING, e[0]), "ip": Tag(STRING, e[1])}
        if len(e) > 2 and e[2] is not None:
            tags["acceptTextures"] = Tag(BYTE, e[2])
        tags["hidden"] = Tag(BYTE, 0)
        items.append(tags)
    root = Tag(COMPOUND, {"servers": Tag(LIST, nbt.List(COMPOUND, items))})
    path.write_bytes(nbt.dumps(root))


# ---- NBT ----------------------------------------------------------------------------------------------------
def test_nbt_round_trips_exactly(tmp_path):
    root = Tag(COMPOUND, {
        "b": Tag(BYTE, -3), "s": Tag(nbt.SHORT, 300), "i": Tag(INT, -70000), "l": Tag(LONG, 2 ** 40),
        "f": Tag(nbt.FLOAT, 1.5), "d": Tag(nbt.DOUBLE, -2.25), "ba": Tag(nbt.BYTE_ARRAY, b"\x01\x02"),
        "str": Tag(STRING, "héllo ✓"), "ia": Tag(nbt.INT_ARRAY, [1, -2, 3]), "la": Tag(nbt.LONG_ARRAY, [2 ** 50]),
        "empty": Tag(LIST, nbt.List(nbt.END, [])), "ints": Tag(LIST, nbt.List(INT, [5, 6])),
        "nested": Tag(LIST, nbt.List(COMPOUND, [{"x": Tag(BYTE, 1)}, {}])),
    })
    raw = nbt.dumps(root, "root")
    name, back, gz = nbt.loads(raw)
    assert (name, gz) == ("root", False) and nbt.dumps(back, name) == raw
    assert nbt.plain(back)["nested"] == [{"x": 1}, {}] and nbt.plain(back)["str"] == "héllo ✓"
    zipped = nbt.dumps(root, gzipped=True)
    assert nbt.loads(zipped)[2] is True and gzip.decompress(zipped) == nbt.dumps(root)
    with pytest.raises(nbt.NBTError):
        nbt.loads(b"\x0a\x00\x00\x01")  # cut short
    with pytest.raises(nbt.NBTError):
        nbt.loads(b"\x08\x00\x00")  # not a compound


# ---- worlds --------------------------------------------------------------------------------------------------
@pytest.fixture
def inst(app):
    return app.manager.create("Survival", "26.3", "fabric")


def test_world_details(inst):
    saves = inst.game_dir / "saves"
    level_dat(saves / "World1", "Castle Build", mode=1, cheats=True, last=time.time() - 3600)
    level_dat(saves / "hc", "Hard Times", hardcore=True, version="26.2", modern=False, seed=-42)
    (saves / "broken").mkdir()
    (saves / "broken" / "level.dat").write_bytes(b"garbage")
    (saves / "not-a-world").mkdir()
    found = {w.folder: w for w in worlds.scan(inst)}
    assert set(found) == {"World1", "hc", "broken"}
    w = found["World1"]
    assert (w.name, w.mode, w.cheats, w.version, w.seed, w.readable) == ("Castle Build", "Creative", True, "26.3",
                                                                           123456789, True)
    assert abs(w.last_played - (time.time() - 3600)) < 5 and w.size > 5000 and w.icon is None
    h = found["hc"]
    assert (h.mode, h.seed, h.version) == ("Hardcore", -42, "26.2")
    assert found["broken"].readable is False and found["broken"].name == "broken"


def test_rename_keeps_everything_else(inst):
    path = level_dat(inst.game_dir / "saves" / "W", "Old Name")
    before = nbt.plain(nbt.load(path / "level.dat")[1])
    w = worlds.read_world(path)
    worlds.rename(w, "  New Name ")
    after = nbt.plain(nbt.load(path / "level.dat")[1])
    assert after["Data"].pop("LevelName") == "New Name" and before["Data"].pop("LevelName") == "Old Name"
    assert after == before  # every other tag as it was
    assert (path / "level.dat_old").is_file() and path.name == "W"  # Minecraft keeps the folder
    with pytest.raises(ValueError):
        worlds.rename(w, "   ")


def test_duplicate(inst):
    path = level_dat(inst.game_dir / "saves" / "Base", "Base")
    (path / "session.lock").write_bytes(b"x")
    w = worlds.read_world(path)
    copy = worlds.duplicate(w)
    again = worlds.duplicate(w, 'Bad:Name?')
    assert copy.name == "Base copy" and worlds.read_world(copy).name == "Base copy"
    assert not (copy / "session.lock").exists() and (copy / "region" / "r.0.0.mca").is_file()
    assert again.name == "Bad_Name_" and worlds.read_world(again).name == "Bad:Name?"
    assert worlds.duplicate(w).name == "Base copy (2)"


def test_backup_restore_and_prune(inst):
    path = level_dat(inst.game_dir / "saves" / "Home", "Home")
    (path / "session.lock").write_bytes(b"x")
    w = worlds.read_world(path)
    mine = worlds.backup(w, inst)
    assert mine.parent == inst.game_dir / "backups" and mine.name.endswith("_Home.zip")
    with zipfile.ZipFile(mine) as zf:
        names = zf.namelist()
    assert "Home/level.dat" in names and "Home/session.lock" not in names
    autos = []
    for n in range(5):
        autos.append(worlds.backup(w, inst, reason=f"before 26.{n}"))
        time.sleep(0.01)
    listed = worlds.list_backups(inst, w)
    assert len(listed) == 6 and sum(b.automatic for b in listed) == 5
    assert listed[0].reason.startswith("before 26.")
    removed = worlds.prune_automatic(inst, w, keep=3)
    assert len(removed) == 2 and mine.exists()  # your own backups are never pruned
    assert sum(b.automatic for b in worlds.list_backups(inst, w)) == 3
    restored = worlds.restore(mine, inst)
    assert restored.name == "Home (restored)" and worlds.read_world(restored).name == "Home (restored)"
    assert worlds.restore(mine, inst).name == "Home (restored) (2)"
    assert path.exists()  # the original is untouched


def test_restore_refuses_bad_zips(inst, tmp_path):
    bad = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("../escape/level.dat", b"x")
    with pytest.raises(ValueError):
        worlds.restore(bad, inst)
    other = tmp_path / "pics.zip"
    with zipfile.ZipFile(other, "w") as zf:
        zf.writestr("a/b.png", b"x")
    with pytest.raises(ValueError):
        worlds.restore(other, inst)
    flat = tmp_path / "flat.zip"  # level.dat at the top: the zip's name becomes the world's folder
    level_dat(tmp_path / "src", "Flat")
    with zipfile.ZipFile(flat, "w") as zf:
        zf.write(tmp_path / "src" / "level.dat", "level.dat")
    assert worlds.restore(flat, inst).name == "flat (restored)"


def test_backup_all_before_a_version_change(inst):
    for n in range(2):
        level_dat(inst.game_dir / "saves" / f"W{n}", f"W{n}")
    for v in ("26.1", "26.2", "26.3", "26.4"):
        made = worlds.backup_all(inst, f"before {v}", keep=3)
        assert len(made) == 2
        time.sleep(1.05)  # backups are named by the second
    for n in range(2):
        w = worlds.read_world(inst.game_dir / "saves" / f"W{n}")
        assert [b.reason for b in worlds.list_backups(inst, w)] == ["before 26.4", "before 26.3", "before 26.2"]


# ---- servers -------------------------------------------------------------------------------------------------
def test_servers_read_edit_write(inst):
    path = inst.game_dir / "servers.dat"
    servers_dat(path, [("Hypixel", "mc.hypixel.net", None), ("Friends", "1.2.3.4:25566", 1), ("Off", "x.org", 0)])
    original = path.read_bytes()
    found = servers.load(inst)
    assert [(s.name, s.address, s.packs) for s in found] == [("Hypixel", "mc.hypixel.net", "prompt"),
                                                            ("Friends", "1.2.3.4:25566", "enabled"),
                                                            ("Off", "x.org", "disabled")]
    servers.save(inst, found)
    assert path.read_bytes() == original  # nothing changed: the same bytes (the "hidden" tags kept)
    found[0].name, found[2].packs = "Hypixel Network", "prompt"
    found.append(servers.Server("New", servers.clean_address(" minecraft://play.example.com/ ")))
    servers.save(inst, [found[3], found[0], found[2]])
    again = servers.load(inst)
    assert [(s.name, s.address, s.packs) for s in again] == [("New", "play.example.com", "prompt"),
                                                            ("Hypixel Network", "mc.hypixel.net", "prompt"),
                                                            ("Off", "x.org", "prompt")]
    assert again[1].extra["hidden"].value == 0 and list(again[1].extra)[:2] == ["name", "ip"] and (inst.game_dir / "servers.dat_old").read_bytes() != b""


def test_servers_from_nothing(inst):
    assert servers.load(inst) == []
    servers.save(inst, [servers.Server("A", "a.net", "enabled", icon=b"\x89PNG fake")])
    s = servers.load(inst)[0]
    assert (s.name, s.packs, s.icon) == ("A", "enabled", b"\x89PNG fake")


# ---- screenshots and notes ---------------------------------------------------------------------------------
def test_screenshots_newest_first(inst):
    d = inst.game_dir / "screenshots"
    d.mkdir(parents=True)
    for n, name in enumerate(("2026-12-01_10.00.00.png", "2026-12-02_10.00.00.png", "notes.txt", "x.jpg")):
        (d / name).write_bytes(b"x" * (n + 1))
        os.utime(d / name, (1000 + n, 1000 + n))
    assert [s.path.name for s in screenshots.scan(inst)] == ["x.jpg", "2026-12-02_10.00.00.png",
                                                             "2026-12-01_10.00.00.png"]


def test_notes(app, inst, tmp_path):
    act = app.activity
    assert act.notes(inst) == ""
    act.set_notes(inst.id, "Seed for the village: 1234\nBring beds")
    assert Activity(app.home).notes(inst) == "Seed for the village: 1234\nBring beds"
    root = tmp_path / "PrismLauncher" / "instances" / "P"
    (root / "minecraft").mkdir(parents=True)
    (root / "instance.cfg").write_text('[General]\nname=P\nnotes="Line one\\nLine two, with a comma"\n')
    (root / "mmc-pack.json").write_text(json.dumps({"components": [{"uid": "net.minecraft", "version": "26.2"}]}))
    linked = app.manager.link_prism(root)
    assert act.notes(linked) == "Line one\nLine two, with a comma"  # Prism's notes to start with
    act.set_notes(linked.id, "")
    assert act.notes(linked) == ""  # emptied on purpose: Prism's don't come back
    assert "notes=" in (root / "instance.cfg").read_text()  # Prism's file untouched


# ---- the window ----------------------------------------------------------------------------------------------
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QFile  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

import craftd.gui.dialogs as dialogs  # noqa: E402
import craftd.gui.main_window as mw  # noqa: E402
import craftd.gui.worldtabs as wt  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def settle(win, rounds=40):
    for _ in range(rounds):
        win.runner.wait(5000)
        qapp().processEvents()
        if not win.runner.active:
            break
    qapp().processEvents()


@pytest.fixture
def win(app, inst, monkeypatch):
    monkeypatch.setattr(mw, "available", lambda settings: {})
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda path: (__import__("shutil").rmtree(path)
                                                                         if os.path.isdir(path) else os.remove(path))
                                                            or True))
    level_dat(inst.game_dir / "saves" / "Base", "Main Base", last=2_000)
    level_dat(inst.game_dir / "saves" / "Farm", "Farm World", last=1_000)
    servers_dat(inst.game_dir / "servers.dat", [("Friends", "smp.example.net"), ("Hub", "mc.example.org")])
    qapp()
    w = mw.MainWindow(app)
    w.resize(1200, 760)
    w.show()
    qapp().processEvents()
    yield w
    w.close()


def open_tab(win, tab):
    win.tabs.setCurrentWidget(tab)
    qapp().processEvents()
    settle(win)


def test_all_tabs_fit_at_the_default_size(win):
    bar = win.tabs.tabBar()
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())][2:5] == ["Worlds", "Screenshots", "Notes"]
    assert bar.sizeHint().width() <= win.tabs.width()


def test_worlds_tab_lists_and_loads_lazily(win):
    tab = win.worlds_tab
    assert tab.table.topLevelItemCount() == 0  # nothing read until it's opened
    open_tab(win, tab)
    assert [tab.table.topLevelItem(i).text(0) for i in range(2)] == ["Main Base", "Farm World"]  # last played first
    assert tab.count.text() == "2 worlds"
    assert [tab.server_table.topLevelItem(i).text(1) for i in range(2)] == ["smp.example.net", "mc.example.org"]
    assert not tab.rename_btn.isEnabled()  # nothing selected yet


def test_world_actions(win, inst, monkeypatch):
    tab = win.worlds_tab
    open_tab(win, tab)
    tab.table.setCurrentItem(tab.table.topLevelItem(1))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Wheat Farm", True)))
    tab.rename_selected()
    settle(win)
    assert {tab.table.topLevelItem(i).text(0) for i in range(2)} == {"Main Base", "Wheat Farm"}

    tab.table.setCurrentItem(tab.table.findItems("Main Base", wt.Qt.MatchFlag.MatchExactly)[0])
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Main Base copy", True)))
    tab.copy_selected()
    settle(win)
    assert tab.table.topLevelItemCount() == 3

    tab.table.setCurrentItem(tab.table.findItems("Main Base", wt.Qt.MatchFlag.MatchExactly)[0])
    tab.backup_selected()
    settle(win)
    w = tab.selected_world()
    assert len(worlds.list_backups(inst, w)) == 1

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    tab.table.setCurrentItem(tab.table.findItems("Main Base copy", wt.Qt.MatchFlag.MatchExactly)[0])
    tab.delete_selected()
    settle(win)
    assert tab.table.topLevelItemCount() == 2
    assert not (inst.game_dir / "saves" / "Main Base copy").exists()


def test_backups_dialog_restores_as_a_new_world(win, inst, monkeypatch):
    tab = win.worlds_tab
    open_tab(win, tab)
    tab.table.setCurrentItem(tab.table.topLevelItem(0))
    tab.backup_selected()
    settle(win)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    dlg = wt.BackupsDialog(tab, tab.selected_world())
    assert dlg.table.topLevelItemCount() == 1
    dlg.table.setCurrentItem(dlg.table.topLevelItem(0))
    dlg.restore()
    settle(win)
    assert dlg.restored
    assert (inst.game_dir / "saves" / "Base (restored)" / "level.dat").is_file()
    assert (inst.game_dir / "saves" / "Base" / "level.dat").is_file()  # the original is untouched


def test_servers_add_edit_move_remove(win, inst, monkeypatch):
    tab = win.worlds_tab
    open_tab(win, tab)

    def fake_exec(values):
        def run(dlg):
            dlg.name.setText(values[0])
            dlg.address.setText(values[1])
            dlg._ok()
            return dlg.result()
        return run

    monkeypatch.setattr(wt.ServerDialog, "exec", fake_exec(("Local", "minecraft://192.168.1.20:25565")))
    tab.add_server()
    assert [s.address for s in servers.load(inst)] == ["smp.example.net", "mc.example.org", "192.168.1.20:25565"]
    assert tab._server_row() == 2

    tab.move_server(-1)
    assert [s.name for s in servers.load(inst)] == ["Friends", "Local", "Hub"]

    monkeypatch.setattr(wt.ServerDialog, "exec", fake_exec(("Home", "192.168.1.20")))
    tab.edit_server()
    assert servers.load(inst)[1].name == "Home"

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    tab.remove_server()
    assert [s.name for s in servers.load(inst)] == ["Friends", "Hub"]


def test_server_dialog_wants_an_address(win):
    dlg = wt.ServerDialog(win, servers.Server("Minecraft Server", ""))
    dlg.address.setText("   ")
    dlg._ok()
    assert dlg.result() == 0 and not dlg.error.isHidden()


def test_changing_worlds_waits_while_the_game_runs(win, inst):
    tab = win.worlds_tab
    open_tab(win, tab)
    tab.table.setCurrentItem(tab.table.topLevelItem(0))
    tab.server_table.setCurrentItem(tab.server_table.topLevelItem(0))
    win.running[inst.id] = object()
    tab.update_buttons()
    assert not tab.rename_btn.isEnabled() and not tab.delete_btn.isEnabled()
    assert not tab.add_server_btn.isEnabled() and not tab.remove_server_btn.isEnabled()
    assert tab.backup_btn.isEnabled() and tab.copy_btn.isEnabled()  # reading is fine
    assert not tab.running_note.isHidden()
    win.running.clear()
    tab.update_buttons()
    assert tab.rename_btn.isEnabled()


def test_screenshots_tab(win, inst, monkeypatch):
    folder = inst.game_dir / "screenshots"
    folder.mkdir(parents=True)
    for n in range(3):
        img = QImage(64, 36, QImage.Format.Format_RGB32)
        img.fill(0x336699 + n)
        img.save(str(folder / f"2026-12-1{n}_10.00.00.png"))
        os.utime(folder / f"2026-12-1{n}_10.00.00.png", (1_000 + n, 1_000 + n))
    tab = win.shots_tab
    open_tab(win, tab)
    assert tab.grid.count() == 3
    assert not tab.delete_btn.isEnabled()
    tab.grid.item(0).setSelected(True)
    tab.grid.item(1).setSelected(True)
    assert tab.delete_btn.isEnabled()
    tab.copy_selected()
    assert not QApplication.clipboard().image().isNull()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    tab.delete_selected()
    settle(win)
    assert tab.grid.count() == 1
    assert len(list(folder.iterdir())) == 1


def test_notes_save_by_themselves(win, app, inst):
    other = app.manager.create("Creative", "26.3", "vanilla")
    win.refresh_instances(select_id=inst.id)
    tab = win.notes_tab
    open_tab(win, tab)
    tab.edit.setPlainText("Base at 120 64 -300")
    tab._timer.timeout.emit()
    assert app.activity.notes(inst) == "Base at 120 64 -300"
    tab.edit.setPlainText("Nether portal by spawn")  # switching instances saves too
    win.refresh_instances(select_id=other.id)
    qapp().processEvents()
    assert app.activity.notes(inst) == "Nether portal by spawn"
    assert tab.edit.toPlainText() == ""


def test_edit_instance_backs_up_worlds_first(win, app, inst, monkeypatch):
    app.settings.backup_worlds_on_version_change = True
    dlg = dialogs.EditInstanceDialog(app, inst, win.runner, win)
    assert dlg.world_count == 2
    dlg.mc.setCurrentText("26.2")
    dlg._update_warning()
    assert "older than 26.3" in dlg.warning.text() and "2 worlds will be backed up" in dlg.warning.text()
    edits = []
    monkeypatch.setattr(app.manager, "edit", lambda *a: edits.append(a) or inst)
    dlg._backup_then_apply(inst.name, "26.2", "vanilla", None)
    settle(win)
    assert edits and dlg.result_instance is inst
    for w in worlds.scan(inst):
        assert [b.reason for b in worlds.list_backups(inst, w)] == ["before 26.2"]


def test_no_backup_when_turned_off(win, app, inst):
    app.settings.backup_worlds_on_version_change = False
    dlg = dialogs.EditInstanceDialog(app, inst, win.runner, win)
    dlg.mc.setCurrentText("26.4")
    dlg._update_warning()
    assert "backed up" not in dlg.warning.text()
