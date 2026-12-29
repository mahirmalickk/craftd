"""1.9.0: the check before launch, update badges, disk space and notifications."""

import io
import json
import os
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from craftd import preflight, storage  # noqa: E402
from craftd.gui import theme  # noqa: E402
from craftd.gui.grid import UPDATES_ROLE  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.play import LaunchDialog  # noqa: E402
from craftd.gui.problems import ProblemsDialog  # noqa: E402
from craftd.settings import Settings  # noqa: E402
from craftd.updates import CHECK_EVERY, Updates  # noqa: E402
from test_launch import fake_java, signed_in  # noqa: E402

DAY = 24 * 3600


def jar(mod_id, version, depends=None, breaks=None, conflicts=None, name=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("fabric.mod.json", json.dumps({
            "schemaVersion": 1, "id": mod_id, "name": name or mod_id.title(), "version": version,
            "depends": depends or {}, "breaks": breaks or {}, "conflicts": conflicts or {}}))
    return buf.getvalue()


def add(fake, pid, title, version, mc="26.2", deps=(), kind="release", **meta):
    return fake.add_version(pid, title, version, [mc], ["fabric"], deps=deps, version_type=kind,
                            content=jar(pid, version, name=title, **meta))[0]


def wait(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


@pytest.fixture
def qapp():
    q = QApplication.instance() or QApplication([])
    q.setStyle(theme.CraftdStyle())
    return q


@pytest.fixture
def inst(app):
    i = app.manager.create("Survival", "26.2", "fabric", "0.17.0")
    i.mods_dir.mkdir(parents=True, exist_ok=True)
    return i


@pytest.fixture
def window(app, qapp, inst):
    made = []

    def make():
        win = MainWindow(app)
        win.resize(1200, 740)
        win.show()
        win.refresh_instances(select_id=inst.id)
        wait(lambda: not win.runner.active)
        made.append(win)
        return win
    yield make
    for win in made:
        win.close()
        shiboken6.delete(win)


def names(inst):
    return sorted(p.name for p in inst.mods_dir.iterdir())


# ---- finding fixes -------------------------------------------------------------------------------------------------
def test_missing_mod_is_added_with_what_it_needs(app, fake, inst):
    add(fake, "base-lib", "Base Lib", "1.0")
    add(fake, "cool-api", "Cool API", "2.0", deps=("base-lib",), depends={"base-lib": "*"})
    fake.place(add(fake, "zoom", "Zoom", "1.0", deps=("cool-api",), depends={"cool-api": ">=2.0"}), inst.mods_dir)
    [found] = preflight.look(app, inst)
    assert found.error and found.message == "Needs Cool API, which isn't installed."
    assert found.fix.action == "add" and found.fix.label == "Add Cool API"
    preflight.apply(app, inst, found.fix)
    assert names(inst) == ["base-lib-1.0.jar", "cool-api-2.0.jar", "zoom-1.0.jar"]
    assert preflight.look(app, inst) == []


def test_two_mods_missing_the_same_one_share_a_fix(app, fake, inst):
    add(fake, "cool-api", "Cool API", "2.0")
    for pid in ("one", "two"):
        fake.place(add(fake, pid, pid.title(), "1.0", deps=("cool-api",), depends={"cool-api": "*"}), inst.mods_dir)
    a, b = preflight.look(app, inst)
    assert a.fix is b.fix


def test_too_old_mod_is_changed_to_one_that_fits(app, fake, inst):
    old = add(fake, "sodium-x", "Sodium X", "0.8.4")
    add(fake, "sodium-x", "Sodium X", "0.9.1")
    add(fake, "sodium-x", "Sodium X", "0.9.5")  # newest, but Iris doesn't accept it
    fake.place(old, inst.mods_dir)
    fake.place(add(fake, "iris-x", "Iris X", "1.0", depends={"sodium-x": ">=0.9.0 <0.9.4"}), inst.mods_dir)
    [found] = preflight.look(app, inst)
    assert found.fix.label == "Update Sodium X" and "0.8.4 is installed" in found.message
    preflight.apply(app, inst, found.fix)
    assert names(inst) == ["iris-x-1.0.jar", "sodium-x-0.9.1.jar"]
    assert preflight.look(app, inst) == []


def test_mod_for_another_minecraft_gets_the_right_build(app, fake, inst):
    wrong = add(fake, "cull", "Cull", "1.0", mc="26.1", depends={"minecraft": "26.1"})
    add(fake, "cull", "Cull", "1.1", mc="26.2", depends={"minecraft": "26.2"})
    fake.place(wrong, inst.mods_dir)
    [found] = preflight.look(app, inst)
    assert found.fix.action == "change"
    preflight.apply(app, inst, found.fix)
    assert names(inst) == ["cull-1.1.jar"] and preflight.look(app, inst) == []


def test_a_mod_that_is_only_turned_off_is_turned_on(app, fake, inst):
    api = fake.place(add(fake, "cool-api", "Cool API", "2.0"), inst.mods_dir)
    api.rename(api.with_name(api.name + ".disabled"))
    fake.place(add(fake, "zoom", "Zoom", "1.0", depends={"cool-api": "*"}), inst.mods_dir)
    [found] = preflight.look(app, inst)
    assert found.fix.label == "Turn On Cool API" and "turned off" in found.message
    preflight.apply(app, inst, found.fix)
    assert "cool-api-2.0.jar" in names(inst) and preflight.look(app, inst) == []
    # but not one that was just turned off because it can't run
    api.rename(api.with_name(api.name + ".disabled"))
    [found] = preflight.look(app, inst, turned_off={"cool-api-2.0.jar"})
    assert found.fix.action == "off" and found.fix.name == "Zoom"


def test_nothing_better_means_turn_off(app, fake, inst):
    (inst.mods_dir / "homemade.jar").write_bytes(jar("homemade", "1.0", depends={"nowhere": "*"}))
    [found] = preflight.look(app, inst)
    assert found.fix.action == "off" and found.fix.label == "Turn Off"
    preflight.apply(app, inst, found.fix)
    assert names(inst) == ["homemade.jar.disabled"] and preflight.look(app, inst) == []


def test_the_wrong_project_is_never_installed(app, fake, inst):
    """A project can have the short name a mod asks for and still be something else: the jar decides."""
    fake.add_version("cool-api", "Not It", "9.0", ["26.2"], ["fabric"], content=jar("something-else", "9.0"))
    (inst.mods_dir / "zoom.jar").write_bytes(jar("zoom", "1.0", depends={"cool-api": "*"}))
    [found] = preflight.look(app, inst)
    assert found.fix.action == "add"
    with pytest.raises(preflight.FixFailed):
        preflight.apply(app, inst, found.fix)
    assert names(inst) == ["zoom.jar"]


def test_offline_still_offers_turning_off(app, fake, inst):
    fake.place(add(fake, "zoom", "Zoom", "1.0", deps=("cool-api",), depends={"cool-api": "*"}), inst.mods_dir)
    app.scanner.scan(inst)
    fake.online = False
    [found] = preflight.look(app, inst)
    assert found.fix.action == "off"


def test_warnings_alone_dont_interrupt(app, fake, inst):
    fake.place(add(fake, "a", "A", "1.0", conflicts={"b": "*"}), inst.mods_dir)
    fake.place(add(fake, "b", "B", "1.0"), inst.mods_dir)
    assert [i.severity for i in app.installer.check_instance(inst)] == ["warning"]
    assert preflight.look(app, inst) == []


def test_same_mods_arent_checked_twice(app, fake, inst, tmp_path):
    checks = app.launch_checks
    fake.place(add(fake, "a", "A", "1.0"), inst.mods_dir)
    assert checks.needed(inst)
    checks.remember(inst, "good")
    assert not checks.needed(inst) and not preflight.LaunchChecks(app.home).needed(inst)
    p = fake.place(add(fake, "b", "B", "1.0"), inst.mods_dir)
    assert checks.needed(inst)
    p.rename(p.with_name(p.name + ".disabled"))  # off: the same mods as before
    assert not checks.needed(inst)
    assert not checks.needed(app.manager.create("Plain", "26.2", "vanilla"))


# ---- on screen -----------------------------------------------------------------------------------------------------
def quick_launch(monkeypatch):
    seen = []

    def run(self):
        seen.append(self)
        self.show()
        wait(lambda: self.game is not None or self.error is not None or not self.isVisible())
        return 1 if self.game else 0
    monkeypatch.setattr(LaunchDialog, "exec", run)
    return seen


def ready(app, tmp_path, code=0):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path, exit_code=code))


def test_fix_all_and_launch(app, fake, window, tmp_path, monkeypatch):
    ready(app, tmp_path)
    vanilla = app.manager.create("Checked", "26.3", "vanilla")  # (vanilla launches without a fake Fabric server...)
    add(fake, "cool-api", "Cool API", "2.0", mc="26.3")
    vanilla.mods_dir.mkdir(parents=True, exist_ok=True)
    problem = preflight.Found("Zoom", "Needs Cool API, which isn't installed.", True,
                              preflight.Fix("add", "Cool API", "", [fake.versions[-1]], "cool-api"))
    looks = [[problem], []]
    monkeypatch.setattr(preflight, "look", lambda *a, **k: looks.pop(0))
    monkeypatch.setattr(preflight, "apply", lambda app, inst, fix, progress: fixed.append(fix.label))
    monkeypatch.setattr(app.launch_checks, "needed", lambda _i: True)
    fixed, asked, dialogs = [], [], quick_launch(monkeypatch)

    def ask(self):
        asked.append(self)
        self.show()
        assert self.main_btn.text() == "Fix All and Launch" and self.anyway_btn.isVisible()
        self.main_btn.click()
        wait(lambda: not self.isVisible())
        return self.result()
    monkeypatch.setattr(ProblemsDialog, "exec", ask)
    win = window()
    win.refresh_instances(select_id=vanilla.id)
    win.launch()
    assert fixed == ["Add Cool API"] and len(asked) == 1 and len(dialogs) == 2 and not looks
    assert vanilla.id in win.running  # checked again, clean, and started
    wait(lambda: vanilla.id not in win.running)


def test_cancel_and_launch_anyway(app, fake, inst, window, monkeypatch):
    fake.place(add(fake, "zoom", "Zoom", "1.0", depends={"nowhere": "*"}), inst.mods_dir)
    win = window()
    opened = []

    def run(self):
        opened.append(self)
        self.show()
        wait(lambda: self.problems or self.error or not self.isVisible())
        return 0
    monkeypatch.setattr(LaunchDialog, "exec", run)
    answers = [ProblemsDialog.CANCEL, ProblemsDialog.ANYWAY]
    monkeypatch.setattr(ProblemsDialog, "exec", lambda self: answers.pop(0))
    win.launch()
    assert len(opened) == 1 and inst.id not in win.running and app.launch_checks.needed(inst)
    win.launch()
    assert len(opened) == 3 and not opened[2].problems  # straight on to launching (which stops at the sign-in)
    assert not app.launch_checks.needed(inst)
    app.settings.check_mods_before_launch = False
    (inst.mods_dir / "more.jar").write_bytes(jar("more", "1", depends={"nowhere2": "*"}))
    win.launch()
    assert len(opened) == 4 and not opened[3].problems


def test_a_good_run_is_remembered(app, inst, window, tmp_path, monkeypatch):
    ready(app, tmp_path)
    plain = app.manager.create("Plain", "26.3", "vanilla")
    win = window()
    quick_launch(monkeypatch)
    remembered = []
    monkeypatch.setattr(app.launch_checks, "remember", lambda i, what, state=None: remembered.append((i.id, what)))
    win.refresh_instances(select_id=plain.id)
    win.launch()
    wait(lambda: plain.id not in win.running)
    assert remembered == [(plain.id, "good")]


def problems(app, win, inst, *found):
    dlg = ProblemsDialog(app, win.runner, inst, list(found), win)
    dlg.show()
    QApplication.processEvents()
    return dlg


def test_turning_off_is_never_part_of_fix_all(app, fake, inst, window):
    fake.place(add(fake, "zoom", "Zoom", "1.0"), inst.mods_dir)
    fake.place(add(fake, "bad", "Bad", "1.0"), inst.mods_dir)
    off = preflight.Fix("off", "Bad", "bad-1.0.jar")
    new = add(fake, "cool-api", "Cool API", "2.0")
    grow = preflight.Fix("add", "Cool API", "", [new], "cool-api")
    win = window()
    dlg = problems(app, win, inst, preflight.Found("Zoom", "Needs Cool API", True, grow),
                   preflight.Found("Bad", "Doesn't fit", True, off))
    assert dlg.off_note.isVisible() and dlg.main_btn.text() == "Fix 1 of 2"
    dlg.main_btn.click()
    wait(lambda: not dlg.busy)
    assert dlg.isVisible() and "bad-1.0.jar" in names(inst) and "cool-api-2.0.jar" in names(inst)
    assert not dlg.main_btn.isVisible() and dlg.anyway_btn.isVisible()  # the last one is yours to decide
    dlg.cards[1].btn.click()
    wait(lambda: not dlg.busy)
    assert "bad-1.0.jar.disabled" in names(inst) and dlg.turned_off == {"bad-1.0.jar"}
    assert dlg.main_btn.text() == "Launch" and dlg.changed
    dlg.main_btn.click()
    assert dlg.result() == ProblemsDialog.AGAIN


def test_a_fix_that_fails_says_why(app, inst, window):
    dlg = problems(app, window(), inst, preflight.Found("Zoom", "Needs Cool API", True,
                                                       preflight.Fix("add", "Cool API", "", [], "cool-api")))
    dlg.main_btn.click()
    wait(lambda: not dlg.busy)
    assert "no build of Cool API that fits" in dlg.cards[0].message.text() and dlg.left()
    dlg.close()


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_problems_text_isnt_cut_off(app, inst, window, scale):
    win = window()
    win.themer.apply(Settings(theme="dark", text_scale=scale))
    fix = preflight.Fix("change", "Sodium", "s.jar", [{}], "sodium")
    dlg = problems(app, win, inst, *[preflight.Found("Iris Shaders", "Needs Sodium 0.9.1 or newer and older than 0.9.4, "
                                                     "but 0.8.4 is installed.", True, fix)] * 3)
    for label in dlg.findChildren(QLabel):
        if label.isVisible() and label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    dlg.close()
    win.themer.apply(Settings(theme="dark"))


# ---- updates -------------------------------------------------------------------------------------------------------
def test_updates_are_found_and_kept(app, fake, setup_262):
    add(fake, "sodium", "Sodium", "0.8+26.2")
    add(fake, "lithium", "Lithium", "0.2-beta", kind="beta")
    more = app.updates.look_everywhere(app)
    assert more == {setup_262.id: 1} and app.updates.text(setup_262.id) == "1 mod update"
    again = Updates(app.home)  # the next start
    assert again.count(setup_262.id) == 1 and again.fresh(setup_262)
    calls = len(fake.calls)
    assert again.look_everywhere(app) == {} and len(fake.calls) == calls  # nothing asked again for a few hours
    assert not again.fresh(setup_262, now=time.time() + CHECK_EVERY + 1)
    (setup_262.mods_dir / "new.jar").write_bytes(jar("new", "1"))
    assert not again.fresh(setup_262)


def test_a_modpack_counts_as_one(app, fake, setup_262):
    from craftd.packupdate import PackRecord, save_record
    old = fake.add_modpack("pack", "Cool Pack", "1.0", b"a", ["26.2"], ["fabric"])
    old = old[0] if isinstance(old, tuple) else old
    save_record(setup_262, PackRecord("Cool Pack", "1.0", "pack", "pack-1.0"))
    app.updates.look(app, setup_262)
    assert app.updates.count(setup_262.id) == 0
    fake.add_modpack("pack", "Cool Pack", "2.0", b"b", ["26.2"], ["fabric"])
    add(fake, "sodium", "Sodium", "0.8+26.2")
    app.updates.look(app, setup_262)
    assert app.updates.count(setup_262.id) == 1 and app.updates.text(setup_262.id) == "Cool Pack 2.0 is available"
    assert app.updates.mods(setup_262.id) == {}


def tile(win, inst):
    return next(win.list.item(i) for i in range(win.list.count())
                if win.list.item(i).data(Qt.ItemDataRole.UserRole) == inst.id)


def test_badge_shows_and_goes_after_updating(app, fake, setup_262, window):
    add(fake, "sodium", "Sodium", "0.8+26.2")
    win = window()
    win.refresh_instances(select_id=setup_262.id)
    wait(lambda: not win.runner.active)
    assert not tile(win, setup_262).data(UPDATES_ROLE)
    before = win.list.grab().toImage()
    win.look_for_updates()
    wait(lambda: not win._looking and not win.runner.active)
    assert tile(win, setup_262).data(UPDATES_ROLE) == 1 and "1 mod update" in tile(win, setup_262).toolTip()
    assert win.list.grab().toImage() != before
    assert win.mods_tab.update_btn.isVisible() and win.mods_tab.update_btn.text() == "Update All (1)"
    win.mods_tab.update_btn.click()
    wait(lambda: not win.runner.active and not tile(win, setup_262).data(UPDATES_ROLE))
    assert "mod update" not in tile(win, setup_262).toolTip() and not win.mods_tab.update_btn.isVisible()


def test_background_check_can_be_turned_off(app, fake, setup_262, window):
    app.settings.check_updates_on_start = False
    win = window()
    win.look_for_updates()
    assert not win._looking


@pytest.mark.parametrize("mode", ["small", "medium", "large"])
def test_badges_fit_every_tile_size(app, setup_262, window, mode):
    win = window()
    for layout in ("craftd", "classic", "rail"):
        win.apply_layout(layout)
        win.list.set_mode(win.shell.grid_mode, mode)
        app.updates.put(setup_262, {str(i): {"id": str(i)} for i in range(120)})
        win.refresh_instances()
        assert tile(win, setup_262).data(UPDATES_ROLE) == 120
        win.list.grab()
    win.apply_layout("craftd")


# ---- disk space ----------------------------------------------------------------------------------------------------
def fake_version(app, version, index, hashes):
    games = app.games
    d = games.versions_dir / version
    d.mkdir(parents=True)
    (d / f"{version}.json").write_text(json.dumps({"id": version, "assetIndex": {"id": index}}))
    (d / f"{version}.jar").write_bytes(b"x" * 1000)
    (games.assets_dir / "indexes").mkdir(parents=True, exist_ok=True)
    (games.assets_dir / "indexes" / f"{index}.json").write_text(
        json.dumps({"objects": {h: {"hash": h, "size": 10} for h in hashes}}))
    for h in hashes:
        p = games.assets_dir / "objects" / h[:2] / h
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"0123456789")


def test_unused_versions_leave_shared_files(app, inst):
    shared, old, new = "a" * 40, "b" * 40, "c" * 40
    fake_version(app, "26.1", "old", [shared, old])
    fake_version(app, "26.2", "new", [shared, new])  # Survival uses it
    d = app.games.versions_dir / "26.1-forge-1"
    d.mkdir()
    (d / "26.1-forge-1.json").write_text(json.dumps({"inheritsFrom": "26.1"}))
    use = storage.measure(app)
    item = next(c for c in use.cleanups if c.key == "versions")
    assert "26.1" in item.label and item.ticked
    storage.clean(app, [item], lambda _p: False)
    objects = app.games.assets_dir / "objects"
    assert app.games.installed_versions() == ["26.2"] and not d.exists()
    assert not (objects / "bb" / old).exists() and (objects / "aa" / shared).exists() and (objects / "cc" / new).exists()
    # a version being played is in use too
    fake_version(app, "26.1", "old", [old])
    assert storage.unused_versions(app, {"26.1"}) == ([], [])


def test_shared_files_stay_when_a_list_cant_be_read(app, inst):
    fake_version(app, "26.1", "old", ["b" * 40])
    fake_version(app, "26.2", "new", ["c" * 40])
    (app.games.assets_dir / "indexes" / "new.json").write_text("broken")
    _versions, paths = storage.unused_versions(app)
    assert not any("objects" in str(p) for p in paths)


def test_old_logs_and_backups(app, inst):
    now = time.time()
    logs, crashes, backups = inst.game_dir / "logs", inst.game_dir / "crash-reports", inst.game_dir / "backups"
    for d in (logs, crashes, backups):
        d.mkdir(parents=True)

    def make(path, days):
        path.write_bytes(b"x" * 100)
        os.utime(path, (now - days * DAY, now - days * DAY))
        return path
    old = [make(logs / "2026-01-01-1.log.gz", 30), make(crashes / "crash-1.txt", 30)]
    for name in ("latest.log", "debug.log"):
        make(logs / name, 30)
    make(logs / "yesterday.log.gz", 1)
    stamp = lambda days: time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(now - days * DAY))  # noqa: E731
    goes = make(backups / f"{stamp(90)}_World.zip", 90)
    make(backups / f"{stamp(60)}_World.zip", 60)  # old, but this world's newest: it stays
    make(backups / f"{stamp(80)}_Other.zip", 80)
    use = storage.measure(app, now=now)
    items = {c.key: c for c in use.cleanups}
    assert items["logs"].paths == sorted(old) and items["logs"].ticked
    assert items["backups"].paths == [goes] and items["backups"].to_trash and not items["backups"].ticked
    assert storage.old_logs(app, now, {inst.id}) == []  # it's being played
    binned = []
    freed, problems = storage.clean(app, [items["backups"]], lambda p: binned.append(p) or True)
    assert binned == [goes] and goes.exists() and freed == 100 and not problems  # only the bin may take it
    assert storage.clean(app, [items["backups"]], lambda _p: False)[1] == [goes.name] and goes.exists()


def test_cleanup_never_offers_worlds_mods_or_settings(app, setup_262):
    world = setup_262.game_dir / "saves" / "World"
    world.mkdir(parents=True)
    (world / "level.dat").write_bytes(b"x" * 5000)
    os.utime(world / "level.dat", (1, 1))
    app.settings.save(app.home)
    use = storage.measure(app)
    offered = [p for c in use.cleanups for p in c.paths]
    assert not any("saves" in p.parts or "mods" in p.parts or p.suffix == ".json" and "indexes" not in p.parts
                   for p in offered)
    storage.clean(app, use.cleanups, lambda _p: True)
    assert (world / "level.dat").exists() and len(app.scanner.scan(setup_262)) == 5
    assert (app.home / "settings.json").exists()
    assert abs(use.total - storage.folder_size(app.home)) < 200_000


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_storage_page(app, setup_262, window, monkeypatch, scale):
    from craftd.gui.dialogs import SettingsDialog
    app.scanner.scan(setup_262)
    app.cache.save()
    fake_version(app, "26.1", "old", ["b" * 40])
    win = window()
    win.themer.apply(Settings(theme="dark", text_scale=scale))
    dlg = SettingsDialog(app, win.themer, win, page="Storage")
    dlg.resize(940, 690)
    dlg.show()
    panel = dlg.storage_panel
    wait(lambda: panel.usage is not None)
    QApplication.processEvents()
    wait(lambda: panel.width() <= panel.parentWidget().parentWidget().width())  # nothing cut off on the right
    assert panel.total.text().startswith("Craftd is using") and panel.biggest.topLevelItemCount() == 2
    assert {i.key for i in panel.chosen()} == {"versions", "cache"} and panel.clean_btn.text().startswith("Clean Up ")
    for label in panel.findChildren(QLabel):
        if label.isVisible() and label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    panel.clean_up()
    assert "26.1" in asked[0] and app.games.installed_versions() == ["26.1"]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    panel.clean_up()
    wait(lambda: not panel.busy and "Done" in panel.result.text())
    assert app.games.installed_versions() == []
    dlg.reject()
    win.themer.apply(Settings(theme="dark"))


# ---- notifications -------------------------------------------------------------------------------------------------
def test_notifications_only_when_craftd_isnt_in_front(app, window, monkeypatch):
    win = window()
    shown, front = [], [True]
    monkeypatch.setattr(win.notifier, "in_front", lambda: front[0])
    monkeypatch.setattr(win.notifier, "_show", lambda title, text: shown.append(title) or True)
    assert not app.notify("installs", "Installed Sodium", "Survival")
    front[0] = False
    assert app.notify("installs", "Installed Sodium", "Survival") and shown == ["Installed Sodium"]
    app.settings.notify_installs = False
    assert not app.notify("installs", "Installed Iris", "Survival")
    assert app.notify("crashes", "Survival crashed", "") and app.notify("updates", "Updates are ready", "")


def test_settings_keep_the_new_choices(app, window):
    from craftd.gui.dialogs import SettingsDialog
    win = window()
    dlg = SettingsDialog(app, win.themer, win)
    boxes = {"check_mods_before_launch": dlg.check_mods, "notify_installs": dlg.notify_installs,
             "notify_crashes": dlg.notify_crashes, "notify_updates": dlg.notify_updates,
             "check_updates_on_start": dlg.check_updates}
    for box in boxes.values():
        assert box.isChecked()
        box.setChecked(False)
    dlg._save()
    saved = Settings.load(app.home)
    assert not any(getattr(saved, name) for name in boxes)
