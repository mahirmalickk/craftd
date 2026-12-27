"""1.6.4: modpack updates, mod list export, drag and drop, desktop shortcuts, Settings that wrap."""

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from craftd import mrpack, packupdate


# ---- modpack updates -------------------------------------------------------------------------------------------
def pack_bytes(fake, name, number, mods, overrides=None, game="26.2", loader_version="0.17.2"):
    """An .mrpack whose mods are fake Modrinth versions (keys of fake.v)."""
    files = []
    for key in mods:
        v = fake.v[key]
        f = v["files"][0]
        files.append({"path": f"mods/{f['filename']}", "hashes": {"sha1": f["hashes"]["sha1"]},
                      "downloads": [f["url"]], "env": {"client": "required"}})
    index = {"formatVersion": 1, "game": "minecraft", "name": name, "versionId": number, "files": files,
             "dependencies": {"minecraft": game, "fabric-loader": loader_version}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("modrinth.index.json", json.dumps(index))
        for rel, data in (overrides or {}).items():
            zf.writestr(f"overrides/{rel}", data)
    return buf.getvalue()


@pytest.fixture
def packs(fake, tmp_path):
    """Version 1.0 and 2.0 of a modpack on the fake Modrinth."""
    one = pack_bytes(fake, "Optimized", "1.0", ["api262", "sodium262", "lithium262"],
                     {"config/sodium.json": '{"fps": 60}', "options.txt": "fov:70",
                      "config/old.json": "{}", "mods/extra-1.0.jar": "jar1"})
    two = pack_bytes(fake, "Optimized", "2.0", ["api263", "sodium263", "yacl262"],
                     {"config/sodium.json": '{"fps": 120}', "options.txt": "fov:80", "config/new.json": "{}",
                      "mods/extra-1.0.jar": "jar2"}, game="26.3", loader_version="0.18.0")
    v1 = fake.add_modpack("optimized", "Optimized", "1.0", one, ["26.2"], ["fabric"])
    v1["changelog"] = "First release"
    v2 = fake.add_modpack("optimized", "Optimized", "2.0", two, ["26.3"], ["fabric"])
    v2["changelog"] = "- Updated to **26.3**\n- Swapped Lithium for YACL"
    p1 = tmp_path / "optimized-1.0.mrpack"
    p1.write_bytes(one)
    return {"v1": v1, "v2": v2, "p1": p1}


def test_install_records_the_pack(app, fake, packs):
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    rec = packupdate.load_record(inst)
    assert (rec.name, rec.version, rec.project_id, rec.version_id) == ("Optimized", "1.0", "optimized", "optimized-1.0")
    assert len(rec.files) == 3 and rec.overrides["options.txt"] == hashlib.sha1(b"fov:70").hexdigest()
    newer, installed = packupdate.newer_versions(app.client, rec)
    assert [v["version_number"] for v in newer] == ["2.0"] and installed["id"] == "optimized-1.0"
    log = packupdate.changelog(newer, newer[0])
    assert "Swapped Lithium" in log and log.startswith("## ")


def test_update_keeps_what_you_changed(app, fake, packs, tmp_path):
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    gd = inst.game_dir
    (gd / "config" / "sodium.json").write_text('{"fps": 144}')  # your setting
    mine, _ = fake.add_version("mymod", "My Mod", "1.0", ["26.2", "26.3"], ["fabric"])
    fake.place(mine, gd / "mods")  # a mod you added
    sodium = gd / "mods" / fake.v["sodium262"]["files"][0]["filename"]
    sodium.rename(sodium.with_name(sodium.name + ".disabled"))  # you turned Sodium off
    rec = packupdate.load_record(inst)
    newer, _ = packupdate.newer_versions(app.client, rec)
    pack = packupdate.download_pack(app.client, newer[0], tmp_path / "cache")
    up = packupdate.plan(inst, rec, pack, app.client)
    assert up.game_change == ("26.2", "26.3") and up.loader_change == ("Fabric 0.17.2", "Fabric 0.18.0")
    assert ("fabric-api-0.120+26.2.jar", "fabric-api-0.125+26.3.jar") in up.updated
    assert ("sodium-0.7.0+26.2.jar", "sodium-0.7.2+26.3.jar") in up.updated
    assert ("extra-1.0.jar", "extra-1.0.jar") in up.updated  # a jar the pack ships inside it
    assert "yacl-3.7+26.2.jar" in up.added and "lithium-0.16+26.2.jar" in up.removed
    assert up.yours == ["mymod-1.0.jar"] and up.kept_changed == ["config/sodium.json"]
    assert "options.txt" in up.write and "config/new.json" in up.write
    assert any("Keeps the 1 mod you added" in line for line in up.summary())

    backed = []
    inst = packupdate.apply(inst, rec, up, app.client, app.manager, newer[0],
                            before_version_change=lambda: backed.append(True))
    names = sorted(p.name for p in (gd / "mods").iterdir())
    assert names == ["extra-1.0.jar", "fabric-api-0.125+26.3.jar", "mymod-1.0.jar", "sodium-0.7.2+26.3.jar.disabled",
                     "yacl-3.7+26.2.jar"]
    assert (gd / "mods" / "extra-1.0.jar").read_text() == "jar2"  # the pack's own override jar, updated
    assert (gd / "config" / "sodium.json").read_text() == '{"fps": 144}'  # yours, kept
    assert (gd / "options.txt").read_text() == "fov:80" and (gd / "config" / "old.json").is_file()
    assert inst.game_version == "26.3" and inst.loader_version == "0.18.0" and backed == [True]
    backup = inst.root / packupdate.BACKUP
    assert (backup / "mods" / "lithium-0.16+26.2.jar").is_file()
    assert (backup / "mods" / "sodium-0.7.0+26.2.jar.disabled").is_file() and (backup / "options.txt").is_file()
    rec2 = packupdate.load_record(inst)
    assert rec2.version == "2.0" and rec2.version_id == "optimized-2.0"
    assert packupdate.newer_versions(app.client, rec2)[0] == []
    # nothing left to do when planned again
    assert packupdate.plan(inst, rec2, pack, app.client).nothing_to_do
    assert not (inst.root / packupdate.STAGING).exists()


def test_a_deleted_pack_mod_stays_deleted(app, fake, packs, tmp_path):
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    (inst.game_dir / "mods" / fake.v["api262"]["files"][0]["filename"]).unlink()
    rec = packupdate.load_record(inst)
    pack = packupdate.download_pack(app.client, packs["v2"], tmp_path / "cache")
    up = packupdate.plan(inst, rec, pack, app.client)
    assert "mods/fabric-api-0.120+26.2.jar" in up.kept_removed
    packupdate.apply(inst, rec, up, app.client, app.manager, packs["v2"])
    assert not any(p.name.startswith("fabric-api") for p in (inst.game_dir / "mods").iterdir())


def test_cancelling_changes_nothing(app, fake, packs, tmp_path):
    import threading
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    before = sorted(p.name for p in (inst.game_dir / "mods").iterdir())
    rec = packupdate.load_record(inst)
    pack = packupdate.download_pack(app.client, packs["v2"], tmp_path / "cache")
    up = packupdate.plan(inst, rec, pack, app.client)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(packupdate.UpdateCancelled):
        packupdate.apply(inst, rec, up, app.client, app.manager, packs["v2"], cancel=cancel)
    assert sorted(p.name for p in (inst.game_dir / "mods").iterdir()) == before
    assert app.manager.get(inst.id).game_version == "26.2" and packupdate.load_record(inst).version == "1.0"


def test_packs_from_before_164_are_found_in_the_cache(app, fake, packs, tmp_path):
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    packupdate.record_path(inst).unlink()  # as if installed by 1.6.3
    assert packupdate.load_record(inst) is None
    cache = tmp_path / "cache"
    assert packupdate.adopt(inst, app.client, cache) is None  # nothing cached
    cache.mkdir()
    (cache / "optimized-1.0.mrpack").write_bytes(packs["p1"].read_bytes())
    rec = packupdate.adopt(inst, app.client, cache)
    assert rec.adopted and rec.version_id == "optimized-1.0" and packupdate.load_record(inst).project_id == "optimized"
    other = app.manager.create("Plain", "26.2", "fabric")
    assert packupdate.adopt(other, app.client, cache) is None  # its mods don't match


def test_record_is_only_for_craftd_instances(app, tmp_path):
    inst = app.manager.create("Plain", "26.2", "fabric")
    (inst.root / packupdate.RECORD).write_text("not json")
    assert packupdate.load_record(inst) is None


# ---- export mod list -------------------------------------------------------------------------------------------
from craftd.modlist_export import ListOptions, render  # noqa: E402


def test_mod_list_formats(app, setup_262):
    inst, _ = setup_262 if isinstance(setup_262, tuple) else (setup_262, None)
    mods = app.scanner.scan(inst)
    sodium = next(m for m in mods if m.title == "Sodium")
    sodium_off = sodium.path.with_name(sodium.path.name + ".disabled")
    sodium.path.rename(sodium_off)
    mods = app.scanner.scan(inst)
    md = render(inst, mods, ListOptions(fmt="markdown"))
    assert md.startswith(f"## {inst.name}: ") and "[Lithium](<https://modrinth.com/mod/lithium>) (0.16+26.2)" in md
    assert "Sodium" not in md  # turned off: left out unless asked
    with_off = render(inst, mods, ListOptions(fmt="markdown", turned_off=True, files=True))
    assert "Sodium" in with_off and "turned off" in with_off and "`sodium-0.7.0+26.2.jar.disabled`" in with_off
    text = render(inst, mods, ListOptions(fmt="text", links=False, versions=False))
    assert "- Lithium\n" in text and "modrinth.com" not in text
    csv_text = render(inst, mods, ListOptions(fmt="csv"))
    assert csv_text.splitlines()[0] == "Mod,Version,On,Modrinth"
    assert "Lithium,0.16+26.2,yes,https://modrinth.com/mod/lithium" in csv_text
    html_text = render(inst, mods, ListOptions(fmt="html"))
    assert '<li><a href="https://modrinth.com/mod/lithium">Lithium</a> (0.16+26.2)</li>' in html_text


# ---- dropped files ---------------------------------------------------------------------------------------------
from craftd import dropped  # noqa: E402


def zip_of(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def test_dropped_files_are_recognised(tmp_path, packs):
    world_dir = tmp_path / "My World"
    world_dir.mkdir()
    (world_dir / "level.dat").write_bytes(b"x")
    cases = {
        packs["p1"]: "modpack",
        zip_of(tmp_path / "pack-as-zip.zip", {"modrinth.index.json": "{}"}): "modpack",
        zip_of(tmp_path / "Prism export.zip", {"Survival/instance.cfg": "name=Survival",
                                               "Survival/mmc-pack.json": "{}"}): "instance",
        zip_of(tmp_path / "cf.zip", {"manifest.json": json.dumps({"manifestType": "minecraftModpack"})}): "curseforge",
        zip_of(tmp_path / "Faithful.zip", {"pack.mcmeta": "{}", "assets/minecraft/x.png": "x"}): "resourcepack",
        zip_of(tmp_path / "BSL.zip", {"BSL/shaders/final.fsh": "x"}): "shaderpack",
        zip_of(tmp_path / "dp.zip", {"pack.mcmeta": "{}", "data/x/functions/a.mcfunction": "say hi"}): "datapack",
        zip_of(tmp_path / "world.zip", {"Castle/level.dat": "x", "Castle/region/r.0.0.mca": "x"}): "world",
        zip_of(tmp_path / "random.zip", {"readme.txt": "hi"}): "unknown",
        tmp_path / "sodium.jar": "mod",
        world_dir: "world",
        tmp_path / "notes.txt": "unknown",
    }
    for path, kind in cases.items():
        if not path.exists():
            path.write_bytes(b"not really")
        assert dropped.classify(path).kind == kind, path.name


def test_prism_instance_zip_becomes_a_craftd_instance(app, tmp_path):
    pack = {"components": [{"uid": "net.minecraft", "version": "26.2"},
                           {"uid": "net.fabricmc.fabric-loader", "version": "0.17.2"}]}
    z = zip_of(tmp_path / "Survival.zip", {"Survival/instance.cfg": "[General]\nname=Survival Plus\n",
                                           "Survival/mmc-pack.json": json.dumps(pack),
                                           "Survival/.minecraft/mods/a.jar": "jar",
                                           "Survival/.minecraft/saves/Base/level.dat": "x",
                                           "Survival/.minecraft/options.txt": "fov:90"})
    inst = dropped.import_instance_zip(app.manager, z, app.home / "tmp")
    assert (inst.name, inst.game_version, inst.loader, inst.loader_version) == ("Survival Plus", "26.2", "fabric",
                                                                                "0.17.2")
    assert (inst.game_dir / "mods" / "a.jar").read_text() == "jar"
    assert (inst.game_dir / "saves" / "Base" / "level.dat").is_file()
    assert not any((app.home / "tmp").iterdir())  # the unpacked copy is gone
    bad = zip_of(tmp_path / "evil.zip", {"../evil.txt": "x", "mmc-pack.json": "{}"})
    with pytest.raises(ValueError):
        dropped.import_instance_zip(app.manager, bad, app.home / "tmp")
    assert [i.name for i in app.manager.list()] == ["Survival Plus"]


def test_worlds_from_zips_and_folders(app, tmp_path):
    from craftd import worlds
    inst = app.manager.create("W", "26.2", "vanilla")
    from tests.test_162 import level_dat
    level_dat(tmp_path / "src" / "Castle", "Castle")
    worlds.import_world(tmp_path / "src" / "Castle", inst)
    again = worlds.import_world(tmp_path / "src" / "Castle", inst)
    assert again.name == "Castle (2)"
    z = tmp_path / "castle.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in (tmp_path / "src" / "Castle").rglob("*"):
            zf.write(f, f"Castle/{f.relative_to(tmp_path / 'src' / 'Castle').as_posix()}")
    third = worlds.import_world(z, inst)
    assert third.name == "Castle (3)" and worlds.read_world(third).name == "Castle"  # not "(restored)"


# ---- desktop shortcuts -----------------------------------------------------------------------------------------
from craftd import shortcuts  # noqa: E402


def test_shortcut_command_and_file(app, tmp_path, monkeypatch):
    inst = app.manager.create('Survival: "Hard" Mode', "26.2", "fabric")
    cmd = shortcuts.launch_command(inst.id)
    assert cmd.args[-2:] == ["--launch", inst.id] and cmd.args[:2] == ["-m", "craftd"]
    assert (Path(cmd.workdir) / "craftd" / "__init__.py").is_file()
    assert shortcuts.file_name(inst.name) == "Survival_ _Hard_ Mode"
    assert shortcuts.launch_arg(["--launch", "abc"]) == "abc" and shortcuts.launch_arg(["--launch=x"]) == "x"
    assert shortcuts.launch_arg([]) is None
    monkeypatch.setattr(shortcuts.sys, "platform", "linux")
    path = shortcuts.create(inst, tmp_path / "Desktop", tmp_path / "icon.png")
    text = path.read_text()
    assert path.name == "Survival_ _Hard_ Mode.desktop" and os.access(path, os.X_OK)
    assert f"--launch {inst.id}" in text and "Icon=" in text and "Name=Survival" in text
    monkeypatch.setattr(shortcuts.sys, "frozen", True, raising=False)
    monkeypatch.setattr(shortcuts.sys, "executable", str(tmp_path / "Craftd.exe"))
    assert shortcuts.launch_command("x").args == ["--launch", "x"]


def test_mac_shortcut(app, tmp_path, monkeypatch):
    inst = app.manager.create("Mac", "26.2", "vanilla")
    monkeypatch.setattr(shortcuts.sys, "platform", "darwin")
    path = shortcuts.create(inst, tmp_path)
    assert path.suffix == ".command" and "--launch mac" in path.read_text() and os.access(path, os.X_OK)


# ---- in the window ---------------------------------------------------------------------------------------------
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from test_launch_gui import qapp, wait, window  # noqa: E402


def test_update_modpack_window(app, fake, packs, monkeypatch):
    qapp()
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    win = window(app, inst)
    assert "Optimized 1.0 modpack" in win.subtitle.fullText()
    menu = win.instance_menu(inst)
    assert any(a.text() == "Update Modpack…" for a in menu.actions())
    from craftd.gui.packupdate import UpdateModpackDialog
    rec = packupdate.load_record(inst)
    dlg = UpdateModpackDialog(app, win.runner, inst, rec, parent=win)
    wait(lambda: dlg.plan is not None)
    assert dlg.version.count() == 1 and "2.0" in dlg.version.currentText()
    assert "Swapped Lithium" in dlg.log.toPlainText()
    assert "Minecraft 26.2 → 26.3" in dlg.changes.text() and dlg.update_btn.isEnabled()
    dlg.start_update()
    wait(lambda: dlg.updated is not None)
    assert dlg.updated.game_version == "26.3" and packupdate.load_record(inst).version == "2.0"
    dlg.accept()
    win.refresh_instances(select_id=inst.id)
    assert "Optimized 2.0 modpack" in win.subtitle.fullText()


def test_update_waits_while_playing(app, fake, packs):
    qapp()
    inst = mrpack.install(app.manager, app.client, packs["p1"])
    win = window(app, inst)
    from craftd.gui.packupdate import UpdateModpackDialog
    dlg = UpdateModpackDialog(app, win.runner, inst, packupdate.load_record(inst), running=True, parent=win)
    wait(lambda: dlg.plan is not None)
    assert not dlg.update_btn.isEnabled() and "Close the game" in dlg.status.text()


def test_newest_already(app, fake, packs, tmp_path):
    qapp()
    p2 = tmp_path / "two.mrpack"
    p2.write_bytes(fake.blobs[packs["v2"]["files"][0]["url"]])
    inst = mrpack.install(app.manager, app.client, p2)
    win = window(app, inst)
    from craftd.gui.packupdate import UpdateModpackDialog
    dlg = UpdateModpackDialog(app, win.runner, inst, packupdate.load_record(inst), parent=win)
    wait(lambda: "newest version" in dlg.status.text())
    assert not dlg.update_btn.isEnabled()


def drop(win, paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    event = QDropEvent(QPoint(50, 50).toPointF(), Qt.DropAction.CopyAction, data, Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)
    win.dropEvent(event)


def test_dropping_files_on_the_window(app, fake, tmp_path, monkeypatch):
    qapp()
    inst = app.manager.create("Drop Zone", "26.2", "fabric")
    win = window(app, inst)
    notes = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: notes.append(a[2])))
    jar = tmp_path / "sodium-0.7.0+26.2.jar"
    jar.write_bytes(fake.blobs[fake.v["sodium262"]["files"][0]["url"]])
    rp = zip_of(tmp_path / "Faithful.zip", {"pack.mcmeta": "{}", "assets/a.png": "x"})
    shader = zip_of(tmp_path / "BSL.zip", {"shaders/final.fsh": "x"})
    from tests.test_162 import level_dat
    level_dat(tmp_path / "Castle", "Castle")
    cf = zip_of(tmp_path / "cf.zip", {"manifest.json": json.dumps({"manifestType": "minecraftModpack"})})
    drop(win, [jar, rp, shader, tmp_path / "Castle", cf])
    wait(lambda: not win.runner.active and (inst.game_dir / "saves" / "Castle").is_dir())
    assert (inst.game_dir / "mods" / jar.name).is_file()
    assert (inst.game_dir / "resourcepacks" / "Faithful.zip").is_file()
    assert (inst.game_dir / "shaderpacks" / "BSL.zip").is_file()
    assert notes and "no CurseForge key" in notes[-1]  # 1.7.0: needs a key


def test_dropping_a_modpack_installs_it(app, fake, packs, monkeypatch):
    qapp()
    inst = app.manager.create("Any", "26.2", "fabric")
    win = window(app, inst)
    opened = []
    monkeypatch.setattr(win, "import_mrpack", lambda path=None: opened.append(path))
    drop(win, [packs["p1"]])
    assert opened == [str(packs["p1"])]


def test_drop_hints(app, packs, tmp_path):
    from craftd.gui.dropzone import hint
    inst = app.manager.create("Hints", "26.2", "fabric")
    jar = tmp_path / "a.jar"
    jar.write_bytes(b"x")
    assert hint([dropped.classify(packs["p1"])], None) == ("Drop to install this modpack as a new instance", True)
    assert hint([dropped.classify(jar)], inst) == ("Drop to add this mod to Hints", True)
    assert hint([dropped.classify(jar)] * 2, inst) == ("Drop to add 2 mods to Hints", True)
    assert hint([dropped.classify(jar)], None)[1] is False
    assert hint([dropped.Dropped(tmp_path / "x.txt", "unknown")], inst)[1] is False


def test_a_second_start_hands_over(app, tmp_path):
    qapp()
    from craftd.gui.single import SingleCraftd, hand_off, server_name
    name = server_name(tmp_path)
    assert name == server_name(tmp_path) and name != server_name(tmp_path / "other")
    assert hand_off(name, "show") is False  # nothing listening yet
    got = []
    single = SingleCraftd(name)
    single.message.connect(got.append)
    assert single.listening

    import subprocess
    import sys
    code = ("import sys; from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]); "
            "from craftd.gui.single import hand_off; sys.exit(0 if hand_off(sys.argv[1], 'launch survival') else 3)")
    proc = subprocess.Popen([sys.executable, "-c", code, name], cwd=str(Path(__file__).resolve().parent.parent))
    wait(lambda: got or proc.poll() is not None)
    wait(lambda: got)
    assert proc.wait(20) == 0 and got == ["launch survival"]
    single.server.close()
    single.deleteLater()
    qapp().processEvents()


def test_shortcut_launches_in_the_open_window(app, monkeypatch):
    qapp()
    inst = app.manager.create("Shortcut", "26.2", "vanilla")
    other = app.manager.create("Other", "26.2", "vanilla")
    win = window(app, other)
    launched = []
    monkeypatch.setattr(win, "launch", lambda i=None, **k: launched.append(i.id))
    win.handle_message(f"launch {inst.id}")
    assert launched == [inst.id] and win.current().id == inst.id
    notes = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: notes.append(a[2])))
    win.handle_message("launch gone")
    assert "isn't in Craftd anymore" in notes[0]
    win.handle_message("show")
    assert launched == [inst.id]


def test_create_shortcut_from_the_menu(app, tmp_path, monkeypatch):
    qapp()
    from PySide6.QtCore import QStandardPaths
    inst = app.manager.create("Desk", "26.2", "vanilla")
    win = window(app, inst)
    assert any(a.text() == "Create Desktop Shortcut" for a in win.instance_menu(inst).actions())
    monkeypatch.setattr(QStandardPaths, "writableLocation", staticmethod(lambda _loc: str(tmp_path / "Desktop")))
    win.create_shortcut(inst)
    made = list((tmp_path / "Desktop").iterdir())
    assert [p.name for p in made] == ["Desk.desktop"] and "on your desktop" in win.statusBar().currentMessage()
    assert (app.home / "shortcuts" / f"{inst.id}.png").is_file()


def test_export_list_window(app, setup_262):
    qapp()
    inst = setup_262[0] if isinstance(setup_262, tuple) else setup_262
    win = window(app, inst)
    wait(lambda: win.mods_tab.export_btn.isEnabled())
    from craftd.gui.exportlist import ExportModListDialog
    dlg = ExportModListDialog(app, inst, win.mods_tab.mods, win)
    assert dlg.preview.toPlainText().startswith("## ")
    dlg.fmt.setCurrentIndex(dlg.fmt.findData("csv"))
    assert dlg.preview.toPlainText().startswith("Mod,Version")
    dlg.copy()
    assert QApplication.clipboard().text().startswith("Mod,Version")


def test_settings_text_wraps(app):
    qapp()
    from craftd.gui.dialogs import SettingsDialog
    inst = app.manager.create("Any", "26.2", "vanilla")
    win = window(app, inst)
    dlg = SettingsDialog(app, win.themer, win)
    dlg.resize(700, 600)
    dlg.show()
    wait(lambda: dlg.backup_worlds.width() > 0)
    for _ in range(5):
        qapp().processEvents()
    cb = dlg.backup_worlds
    assert cb.height() >= cb.heightForWidth(cb.width()) > cb.fontMetrics().height() + 4  # two lines
    page = cb.window().findChildren(__import__("PySide6.QtWidgets", fromlist=["QScrollArea"]).QScrollArea)[0]
    assert page.widget().minimumSizeHint().width() <= page.viewport().width()
    cb.click()
    assert not cb.isChecked()
    assert dlg.c_opts.shown_text() == "Options & server list, if it has none yet"
