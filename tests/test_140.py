"""1.4.0: Import from the Minecraft Launcher, the Modrinth App and CurseForge (linked in place, never written)."""

import json
import os
import sqlite3
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from craftd import external  # noqa: E402
from craftd.external import Found  # noqa: E402


# ---- fake launchers on disk, in their real formats --------------------------------------------------------
def write(path: Path, data, bom=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


def fake_minecraft(root: Path) -> Path:
    mc = root / ".minecraft"
    write(mc / "launcher_profiles.json", {"profiles": {
        "a1": {"type": "latest-release", "lastVersionId": "latest-release", "name": "", "icon": "Grass"},
        "b2": {"type": "custom", "name": "Plain 1.21.4", "lastVersionId": "1.21.4"},
        "c3": {"type": "custom", "name": "Fabric 1.21.4", "lastVersionId": "fabric-loader-0.16.10-1.21.4",
               "gameDir": str(root / "fabric-game")},
        "d4": {"type": "custom", "name": "NeoForge", "lastVersionId": "neoforge-21.1.77"},
        "e5": {"type": "custom", "name": "Old Forge", "lastVersionId": "1.20.1-forge-47.3.0"},
        "f6": {"type": "custom", "name": "OptiFine", "lastVersionId": "1.20.1-OptiFine_HD_U_I6"},
    }, "settings": {}, "version": 3})
    write(mc / "launcher_profiles_microsoft_store.json", {"profiles": {
        "g7": {"type": "custom", "name": "Quilt (Store)", "lastVersionId": "quilt-loader-0.27.1-1.21.1"},
        "b2": {"type": "custom", "name": "duplicate is ignored", "lastVersionId": "1.0"}}})
    write(mc / "versions" / "1.21.4" / "1.21.4.json", {"id": "1.21.4", "type": "release"})
    write(mc / "versions" / "1.21.3" / "1.21.3.json", {"id": "1.21.3", "type": "release"})
    write(mc / "versions" / "fabric-loader-0.16.10-1.21.4" / "fabric-loader-0.16.10-1.21.4.json", {
        "id": "fabric-loader-0.16.10-1.21.4", "inheritsFrom": "1.21.4",
        "libraries": [{"name": "net.fabricmc:intermediary:1.21.4"}, {"name": "net.fabricmc:fabric-loader:0.16.10"}]})
    write(mc / "versions" / "neoforge-21.1.77" / "neoforge-21.1.77.json", {
        "id": "neoforge-21.1.77", "inheritsFrom": "1.21.1",
        "arguments": {"game": ["--fml.neoForgeVersion", "21.1.77", "--fml.fmlVersion", "4.0.24",
                               "--fml.mcVersion", "1.21.1"]}})
    write(mc / "versions" / "1.20.1-OptiFine_HD_U_I6" / "1.20.1-OptiFine_HD_U_I6.json", {
        "id": "1.20.1-OptiFine_HD_U_I6", "inheritsFrom": "1.20.1", "libraries": [{"name": "optifine:OptiFine:1.20.1_HD_U_I6"}]})
    (mc / "mods").mkdir(parents=True, exist_ok=True)
    return mc


def fake_modrinth_app(root: Path, new_layout=True, custom_dir: Path | None = None) -> Path:
    app_dir = root / "ModrinthApp"
    app_dir.mkdir(parents=True)
    con = sqlite3.connect(app_dir / "app.db")
    con.execute("CREATE TABLE settings (id INTEGER, custom_dir TEXT NULL)")
    con.execute("INSERT INTO settings VALUES (0, ?)", (str(custom_dir) if custom_dir else None,))
    rows = [("fabulously-optimized", "Fabulously Optimized", "1.21.4", "fabric", "0.16.10"),
            ("my-neoforge", "My NeoForge", "1.21.1", "neoforge", "21.1.77"),
            ("plain", "Plain", "1.21.4", "vanilla", None),
            ("half-installed", "Half Installed", "1.21.4", "fabric", "0.16.10")]
    if new_layout:
        con.execute("""CREATE TABLE instances (id TEXT NOT NULL, path TEXT NOT NULL, applied_content_set_id TEXT NULL,
                       install_stage TEXT NOT NULL, launcher_feature_version TEXT NOT NULL, name TEXT NOT NULL,
                       icon_path TEXT NULL, created INTEGER NOT NULL, modified INTEGER NOT NULL, PRIMARY KEY (id))""")
        con.execute("""CREATE TABLE instance_content_sets (id TEXT NOT NULL, instance_id TEXT NOT NULL, name TEXT NOT NULL,
                       source_kind TEXT NOT NULL, status TEXT NOT NULL, game_version TEXT NOT NULL,
                       protocol_version INTEGER NULL, loader TEXT NOT NULL, loader_version TEXT NULL,
                       created INTEGER NOT NULL, modified INTEGER NOT NULL, PRIMARY KEY (id))""")
        for n, (path, name, mc, loader, lv) in enumerate(rows):
            applied = f"set{n}" if n != 1 else None  # one with no applied set: the newest one counts
            con.execute("INSERT INTO instances VALUES (?, ?, ?, 'installed', '1', ?, NULL, 0, 0)",
                        (f"i{n}", path, applied, name))
            con.execute("INSERT INTO instance_content_sets VALUES (?, ?, 'main', 'local', 'active', ?, NULL, ?, ?, 0, 5)",
                        (f"set{n}", f"i{n}", mc, loader, lv))
            if n == 0:  # an older content set that isn't the applied one
                con.execute("INSERT INTO instance_content_sets VALUES ('old0', 'i0', 'old', 'local', 'old', '1.20.1',"
                            " NULL, 'forge', '47.0', 0, 1)")
    else:
        con.execute("""CREATE TABLE profiles (path TEXT NOT NULL, install_stage TEXT NOT NULL, name TEXT NOT NULL,
                       icon_path TEXT NULL, game_version TEXT NOT NULL, mod_loader TEXT NOT NULL,
                       mod_loader_version TEXT NULL)""")
        for path, name, mc, loader, lv in rows:
            con.execute("INSERT INTO profiles VALUES (?, 'installed', ?, NULL, ?, ?, ?)", (path, name, mc, loader, lv))
    con.commit()
    con.close()
    profiles = (custom_dir or app_dir) / "profiles"
    for path, *_ in rows[:3]:
        (profiles / path / "mods").mkdir(parents=True)
        (profiles / path / "saves" / "World").mkdir(parents=True)
    return app_dir


def fake_curseforge(root: Path) -> Path:
    inst_dir = root / "curseforge" / "minecraft" / "Instances"

    def pack(folder, name, mc, base):
        write(inst_dir / folder / "minecraftinstance.json", {
            "name": name, "gameVersion": mc, "baseModLoader": base, "installPath": str(inst_dir / folder),
            "installedAddons": [], "isVanilla": base is None}, bom=True)
        (inst_dir / folder / "mods").mkdir(parents=True, exist_ok=True)

    pack("All the Mods 10", "All the Mods 10", "1.21.1",
         {"name": "neoforge-21.1.77", "forgeVersion": "21.1.77", "minecraftVersion": "1.21.1", "type": 6})
    pack("Fabric Pack", "Fabric Pack", "1.21.4",
         {"name": "fabric-0.16.10-1.21.4", "forgeVersion": "0.16.10", "minecraftVersion": "1.21.4", "type": 4})
    pack("RLCraft", "RLCraft", "1.12.2",
         {"name": "forge-14.23.5.2860", "forgeVersion": "14.23.5.2860", "minecraftVersion": "1.12.2", "type": 1})
    pack("Vanilla Plus", "Vanilla Plus", "1.21.4", None)
    pack("Odd", "Odd", "1.7.10", {"name": "liteloader-1.7.10", "type": 3})
    (inst_dir / "not an instance").mkdir()
    return inst_dir


# ---- reading --------------------------------------------------------------------------------------------------
def by_name(found):
    return {f.name: f for f in found}


def test_minecraft_launcher_installations(tmp_path):
    mc = fake_minecraft(tmp_path)
    found = by_name(external.read_official(mc, {"release": "26.3", "snapshot": "26.4-snapshot-1"}))
    assert found["Latest release"].game_version == "26.3" and found["Latest release"].loader == "vanilla"
    assert (found["Plain 1.21.4"].game_version, found["Plain 1.21.4"].loader) == ("1.21.4", "vanilla")
    fab = found["Fabric 1.21.4"]
    assert (fab.game_version, fab.loader, fab.loader_version) == ("1.21.4", "fabric", "0.16.10")
    assert fab.game_dir == tmp_path / "fabric-game" and found["Plain 1.21.4"].game_dir == mc
    neo = found["NeoForge"]
    assert (neo.game_version, neo.loader, neo.loader_version) == ("1.21.1", "neoforge", "21.1.77")
    forge = found["Old Forge"]  # no version file: by its name
    assert (forge.game_version, forge.loader, forge.loader_version) == ("1.20.1", "forge", "47.3.0")
    quilt = found["Quilt (Store)"]  # from the Microsoft Store launcher's file
    assert (quilt.game_version, quilt.loader, quilt.loader_version) == ("1.21.1", "quilt", "0.27.1")
    assert "OptiFine" in found["OptiFine"].problem
    assert "duplicate is ignored" not in found and all(f.source == mc for f in found.values())


def test_latest_release_offline_uses_the_newest_downloaded(tmp_path):
    found = by_name(external.read_official(fake_minecraft(tmp_path), None))
    assert found["Latest release"].game_version == "1.21.4" and not found["Latest release"].problem


@pytest.mark.parametrize("version_id, expected", [
    ("fabric-loader-0.16.10-1.21.4", ("1.21.4", "fabric", "0.16.10")),
    ("quilt-loader-0.27.1-1.21.1", ("1.21.1", "quilt", "0.27.1")),
    ("neoforge-21.1.77", ("1.21.1", "neoforge", "21.1.77")),
    ("neoforge-21.0.167", ("1.21", "neoforge", "21.0.167")),
    ("neoforge-26.3.0.119", ("26.3", "neoforge", "26.3.0.119")),
    ("1.20.1-forge-47.3.0", ("1.20.1", "forge", "47.3.0")),
    ("1.12.2-forge1.12.2-14.23.5.2860", ("1.12.2", "forge", "14.23.5.2860")),
    ("1.7.10-Forge10.13.4.1614-1.7.10", ("1.7.10", "forge", "10.13.4.1614")),
    ("1.21.4", ("1.21.4", "vanilla", None)),
])
def test_version_names_without_version_files(tmp_path, version_id, expected):
    mc, loader, lv, problem = external.read_version_id(tmp_path, version_id)
    assert (mc, loader, lv) == expected and not problem


def test_old_forge_from_its_libraries(tmp_path):
    write(tmp_path / "versions" / "custom" / "custom.json", {
        "id": "custom", "inheritsFrom": "1.12.2", "libraries": [{"name": "net.minecraftforge:forge:1.12.2-14.23.5.2860"}]})
    assert external.read_version_id(tmp_path, "custom")[:3] == ("1.12.2", "forge", "14.23.5.2860")


@pytest.mark.parametrize("new_layout", [True, False])
def test_modrinth_app_instances(tmp_path, new_layout):
    app_dir = fake_modrinth_app(tmp_path, new_layout)
    found = by_name(external.read_modrinth(app_dir))
    fo = found["Fabulously Optimized"]
    assert (fo.game_version, fo.loader, fo.loader_version) == ("1.21.4", "fabric", "0.16.10")
    assert fo.game_dir == app_dir / "profiles" / "fabulously-optimized" and fo.key == str(fo.game_dir)
    neo = found["My NeoForge"]
    assert (neo.game_version, neo.loader, neo.loader_version) == ("1.21.1", "neoforge", "21.1.77")
    assert found["Plain"].loader == "vanilla" and found["Plain"].loader_version is None
    assert "missing" in found["Half Installed"].problem


def test_modrinth_app_custom_folder(tmp_path):
    custom = tmp_path / "D-drive" / "Modrinth"
    app_dir = fake_modrinth_app(tmp_path, custom_dir=custom)
    found = by_name(external.read_modrinth(app_dir))
    assert found["Plain"].game_dir == custom / "profiles" / "plain" and not found["Plain"].problem


def test_modrinth_app_busy_database_is_read_from_a_copy(tmp_path, monkeypatch):
    app_dir = fake_modrinth_app(tmp_path)
    real = sqlite3.connect
    calls = []

    def busy_first(target, *a, **k):
        calls.append(target)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(target, *a, **k)

    monkeypatch.setattr(sqlite3, "connect", busy_first)
    assert len(external.read_modrinth(app_dir)) == 4
    assert "craftd-modrinth-" in str(calls[1])


def test_curseforge_instances(tmp_path):
    inst_dir = fake_curseforge(tmp_path)
    found = by_name(external.read_curseforge(inst_dir))
    atm = found["All the Mods 10"]
    assert (atm.game_version, atm.loader, atm.loader_version) == ("1.21.1", "neoforge", "21.1.77")
    assert atm.game_dir == inst_dir / "All the Mods 10"
    fab = found["Fabric Pack"]
    assert (fab.loader, fab.loader_version) == ("fabric", "0.16.10")  # "-1.21.4" left off
    assert (found["RLCraft"].loader, found["RLCraft"].loader_version) == ("forge", "14.23.5.2860")
    assert found["Vanilla Plus"].loader == "vanilla" and found["Vanilla Plus"].loader_version is None
    assert "liteloader" in found["Odd"].problem
    assert "not an instance" not in found


def test_folders_found_and_picked(tmp_path, monkeypatch):
    monkeypatch.setattr(external, "_home", lambda: tmp_path)
    monkeypatch.setattr(external.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert external.default_folder("official") is None
    fake_minecraft(tmp_path)
    (tmp_path / ".local" / "share").mkdir(parents=True)
    fake_modrinth_app(tmp_path / ".local" / "share")
    inst_dir = fake_curseforge(tmp_path / "Documents")
    assert external.default_folder("official") == tmp_path / ".minecraft"
    assert external.default_folder("modrinth") == tmp_path / ".local" / "share" / "ModrinthApp"
    assert external.default_folder("curseforge") == inst_dir
    # picking a nearby folder still finds the right one
    assert external.normalize("curseforge", inst_dir.parent) == inst_dir
    assert external.normalize("curseforge", inst_dir / "RLCraft") == inst_dir
    app_dir = tmp_path / ".local" / "share" / "ModrinthApp"
    assert external.normalize("modrinth", app_dir / "profiles" / "plain") == app_dir
    assert not external.looks_like("modrinth", tmp_path)


# ---- linking ----------------------------------------------------------------------------------------------
def test_link_list_and_never_write_their_files(app, tmp_path):
    inst_dir = fake_curseforge(tmp_path)
    before = (inst_dir / "Fabric Pack" / "minecraftinstance.json").read_bytes()
    found = app.manager.discover_external("curseforge", inst_dir)
    assert len(found) == 5
    fab = next(f for f in found if f.name == "Fabric Pack")
    inst = app.manager.link_external(fab)
    assert (inst.kind, inst.launcher, inst.linked, inst.launcher_label) == ("external", "curseforge", True, "CurseForge")
    assert (inst.game_version, inst.loader, inst.loader_version) == ("1.21.4", "fabric", "0.16.10")
    assert inst.game_dir == inst_dir / "Fabric Pack" and inst.mods_dir == inst_dir / "Fabric Pack" / "mods"
    assert app.manager.link_external(fab).id == inst.id  # linking twice is the same instance
    assert len(app.manager.discover_external("curseforge", inst_dir)) == 4  # linked ones are hidden
    with pytest.raises(ValueError):
        app.manager.link_external(next(f for f in found if f.name == "Odd"))

    renamed = app.manager.rename(inst, "My Fabric Pack")
    edited = app.manager.edit(renamed, "My Fabric Pack", "1.21.4", "fabric", "0.16.14")
    assert edited.name == "My Fabric Pack" and edited.loader_version == "0.16.14"
    assert (inst_dir / "Fabric Pack" / "minecraftinstance.json").read_bytes() == before  # CurseForge's file untouched
    with pytest.raises(ValueError):
        app.manager.delete(edited)
    app.manager.remove(edited)
    assert app.manager.get(inst.id) is None and (inst_dir / "Fabric Pack").is_dir()  # unlinked, not deleted


def test_follows_the_other_launcher(app, tmp_path):
    app_dir = fake_modrinth_app(tmp_path)
    plain = next(f for f in app.manager.discover_external("modrinth", app_dir) if f.name == "Plain")
    inst = app.manager.link_external(plain)
    con = sqlite3.connect(app_dir / "app.db")
    con.execute("UPDATE instances SET name='Plain Renamed' WHERE path='plain'")
    con.execute("UPDATE instance_content_sets SET game_version='1.21.5' WHERE instance_id='i2'")
    con.commit()
    con.close()
    again = app.manager.get(inst.id)
    assert (again.name, again.game_version) == ("Plain Renamed", "1.21.5")  # renamed in the Modrinth App: follows
    import shutil
    shutil.rmtree(app_dir / "profiles" / "plain")
    assert app.manager.get(inst.id) is None  # deleted in the Modrinth App: gone here too


def test_minecraft_launcher_latest_uses_saved_version_list(app, tmp_path):
    mc = fake_minecraft(tmp_path)
    write(app.home / "game" / "versions" / "version_manifest_v2.json",
          {"latest": {"release": "26.3", "snapshot": "26.4-pre1"}, "versions": []})
    latest = next(f for f in app.manager.discover_external("official", mc) if f.name == "Latest release")
    inst = app.manager.link_external(latest)
    assert inst.game_version == "26.3" and inst.game_dir == mc


def test_copy_makes_a_craftd_instance_without_the_launchers_files(app, tmp_path):
    mc = fake_minecraft(tmp_path)
    (mc / "saves" / "Home").mkdir(parents=True)
    (mc / "assets" / "indexes").mkdir(parents=True)
    plain = next(f for f in app.manager.discover_external("official", mc) if f.name == "Plain 1.21.4")
    inst = app.manager.link_external(plain)
    copy = app.manager.copy(inst, "Plain Copy")
    assert copy.kind == "craftd" and (copy.game_version, copy.loader) == ("1.21.4", "vanilla")
    names = sorted(p.name for p in copy.game_dir.iterdir())
    assert "saves" in names and "mods" in names
    assert not {"versions", "assets", "launcher_profiles.json", "launcher_profiles_microsoft_store.json"} & set(names)
    assert (mc / "versions").is_dir()  # the original is untouched


def test_external_instance_launches_in_its_own_folder(app, mojang, tmp_path):
    from craftd.accounts import Account
    app.accounts.add(Account(uuid="11" * 16, name="Mahir", refresh_token="r", mc_token="T",
                             mc_expires=time.time() + 86400))
    inst_dir = tmp_path / "Instances"
    write(inst_dir / "Fab" / "minecraftinstance.json", {
        "name": "Fab", "gameVersion": "26.3", "baseModLoader": {"name": "fabric", "type": 4}})
    inst = app.manager.link_external(external.read_curseforge(inst_dir)[0])
    assert inst.loader_version is None  # CurseForge didn't say which Fabric Loader
    plan = app.launcher.prepare(inst)
    assert plan.game_dir == inst_dir / "Fab"
    assert app.manager.get(inst.id).loader_version  # the build Craftd picked is kept for next time
    assert app.manager.get(inst.id).name == "Fab"  # …and nothing else is pinned


# ---- the window ---------------------------------------------------------------------------------------------
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def launchers(app, tmp_path, monkeypatch):
    """All three launchers in their usual places, Prism nowhere."""
    monkeypatch.setattr(external, "_home", lambda: tmp_path)
    monkeypatch.setattr(external.sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    mc = fake_minecraft(tmp_path)
    (tmp_path / ".local" / "share").mkdir(parents=True)
    app_dir = fake_modrinth_app(tmp_path / ".local" / "share")
    cf = fake_curseforge(tmp_path / "Documents")
    import craftd.gui.main_window as mw
    monkeypatch.setattr(mw, "available", lambda settings: {})
    return mc, app_dir, cf


def test_import_dialog_lists_them(app, launchers):
    qapp()
    from craftd.gui.dialogs import ImportDialog
    dlg = ImportDialog(app)
    for key in ("official", "modrinth", "curseforge"):
        row = dlg.rows[key]
        assert row.isEnabled() and "found automatically" in row.detail.text()
    dlg.rows["modrinth"].radio.setChecked(True)
    dlg._next()
    assert dlg.choice == "modrinth"
    assert "Coming soon" not in [w.text() for w in dlg.findChildren(type(dlg.rows["prism"].detail))]


def test_import_external_dialog_links_the_ticked_ones(app, launchers):
    qapp()
    from PySide6.QtCore import Qt
    from craftd.gui.dialogs import ImportExternalDialog
    _mc, _app_dir, cf = launchers
    dlg = ImportExternalDialog(app, launcher="curseforge")
    assert dlg.folder == cf
    rows = [dlg.list.item(i) for i in range(dlg.list.count())]
    texts = [r.text() for r in rows]
    odd = next(r for r in rows if r.text().startswith("Odd"))
    assert not (odd.flags() & Qt.ItemFlag.ItemIsEnabled) and "Craftd can't play" in odd.text()
    assert dlg.link_btn.text() == "Link 4"
    next(r for r in rows if r.text().startswith("RLCraft")).setCheckState(Qt.CheckState.Unchecked)
    assert dlg.link_btn.text() == "Link 3"
    dlg._link()
    assert sorted(i.name for i in dlg.linked) == ["All the Mods 10", "Fabric Pack", "Vanilla Plus"]
    assert any("1.21.1 · NeoForge 21.1.77" in t for t in texts)


def test_choose_folder_checks_it(app, launchers, tmp_path, monkeypatch):
    qapp()
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from craftd.gui.dialogs import ImportExternalDialog
    _mc, app_dir, _cf = launchers
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg = ImportExternalDialog(app, launcher="modrinth")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    dlg._choose()
    assert warned and "doesn't look like" in warned[0] and dlg.folder == app_dir
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(app_dir / "profiles" / "plain"))
    dlg._choose()
    assert dlg.folder == app_dir and app.settings.modrinth_folder == str(app_dir)


def test_notice_menu_and_header(app, launchers, monkeypatch):
    qapp()
    from craftd.gui.main_window import MainWindow
    mc, app_dir, cf = launchers
    win = MainWindow(app)
    win.update_import_notice()
    text = win.import_label.text()
    assert "6 instances in Minecraft Launcher, 3 instances in Modrinth App and 4 instances in CurseForge" in text
    win.dismiss_import_notice()
    win.update_import_notice()
    assert win.import_notice.isHidden()

    inst = app.manager.link_external(next(f for f in external.read_modrinth(app_dir) if f.name == "Plain"))
    win.refresh_instances(select_id=inst.id)
    assert win.remove_btn.text() == "Unlink" and "Linked Modrinth App instance" in win.subtitle.fullText()
    actions = [a.text() for a in win.instance_menu(inst).actions()]
    assert "Unlink from Craftd" in actions and "Delete…" not in actions
    assert "Move to Prism…" not in actions and "Move to MultiMC…" not in actions


def test_edit_instance_says_it_stays_in_craftd(app, launchers, monkeypatch):
    qapp()
    from craftd.loaders import LoaderVersion
    monkeypatch.setattr(app, "loader_versions", lambda *a, **k: [LoaderVersion("0.16.10", recommended=True)])
    from PySide6.QtWidgets import QLabel
    from craftd.gui.dialogs import EditInstanceDialog
    from craftd.gui.workers import Runner
    _mc, _app_dir, cf = launchers
    inst = app.manager.link_external(next(f for f in external.read_curseforge(cf) if f.name == "Fabric Pack"))
    dlg = EditInstanceDialog(app, inst, Runner(lambda _m: None, lambda m: None))
    labels = " ".join(label.text() for label in dlg.findChildren(QLabel))
    assert "CurseForge keeps its own settings for it, untouched" in labels


def test_cli_list_tags_linked(app, tmp_path):
    inst_dir = fake_curseforge(tmp_path)
    app.manager.link_external(external.read_curseforge(inst_dir)[0])
    assert any(i.launcher_label == "CurseForge" for i in app.manager.list())


# ---- modpack logos ----------------------------------------------------------------------------------------
def png(color="#ff0000", size=32) -> bytes:
    qapp()
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(data)


def tiny_mrpack(name="Cozy Pack") -> bytes:
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("modrinth.index.json", json.dumps({
            "formatVersion": 1, "game": "minecraft", "versionId": "1.0", "name": name, "files": [],
            "dependencies": {"minecraft": "26.3"}}))
    return out.getvalue()


def center_color(pm) -> str:
    img = pm.toImage()
    return img.pixelColor(img.width() // 2, img.height() // 2).name()


def test_find_logo(app, fake, tmp_path):
    from craftd import mrpack
    pack = tmp_path / "cozy.mrpack"
    pack.write_bytes(tiny_mrpack())
    fake.add_modpack("cozy-pack", "Cozy Pack", "1.0", pack.read_bytes(), ["26.3"], ["vanilla"])
    fake.projects_db["cozy-pack"]["icon_url"] = "https://cdn.modrinth.com/data/cozy-pack/icon.png"
    fake.blobs["https://cdn.modrinth.com/data/cozy-pack/icon.png"] = png()
    logo = mrpack.find_logo(fake, pack, tmp_path / "logos")
    assert logo and logo.suffix == ".png" and logo.read_bytes() == png()
    other = tmp_path / "shared.mrpack"  # made with Share Instance: not on Modrinth
    other.write_bytes(tiny_mrpack("Mine"))
    assert mrpack.find_logo(fake, other, tmp_path / "logos") is None
    fake.online = False
    assert mrpack.find_logo(fake, pack, tmp_path / "logos2") is None  # offline: no logo, no error


def test_modpack_file_install_uses_its_logo(app, fake, tmp_path, monkeypatch, install_windows):
    qapp()
    from craftd.gui import main_window as mw
    pack = tmp_path / "cozy.mrpack"
    pack.write_bytes(tiny_mrpack())
    fake.add_modpack("cozy-pack", "Cozy Pack", "1.0", pack.read_bytes(), ["26.3"], ["vanilla"])
    fake.projects_db["cozy-pack"]["icon_url"] = "https://cdn.modrinth.com/data/cozy-pack/icon.png"
    fake.blobs["https://cdn.modrinth.com/data/cozy-pack/icon.png"] = png("#00ff00")

    class Accept:
        def __init__(self, *a):
            pass

        def exec(self):
            return 1

        def values(self):
            return ""

    monkeypatch.setattr(mw, "InstallPackDialog", Accept)
    win = mw.MainWindow(app)
    win.import_mrpack(str(pack))
    end = time.time() + 10
    while win.runner.active and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    qapp().processEvents()
    inst = next(i for i in app.manager.list() if i.name == "Cozy Pack")
    assert inst.id in app.folders.instance_icons
    assert center_color(win.instance_pixmap(inst, 64)) == "#00ff00"


def test_linked_instances_show_their_launchers_picture(app, tmp_path):
    qapp()
    import base64
    from craftd.gui.main_window import MainWindow
    # Modrinth App: the icon file it keeps
    app_dir = fake_modrinth_app(tmp_path)
    icon = tmp_path / "ModrinthApp" / "caches" / "icons" / "fo.png"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(png("#0000ff"))
    con = sqlite3.connect(app_dir / "app.db")
    con.execute("UPDATE instances SET icon_path=? WHERE path='fabulously-optimized'", (str(icon),))
    con.commit()
    con.close()
    fo = app.manager.link_external(next(f for f in external.read_modrinth(app_dir) if f.name == "Fabulously Optimized"))
    assert fo.icon == str(icon)
    # Minecraft Launcher: a picture of your own, stored in the profile
    mc = fake_minecraft(tmp_path)
    data = json.loads((mc / "launcher_profiles.json").read_text())
    data["profiles"]["b2"]["icon"] = "data:image/png;base64," + base64.b64encode(png("#ffff00")).decode()
    data["profiles"]["c3"]["icon"] = "Furnace"  # built in: no picture to show, Craftd's grass block instead
    (mc / "launcher_profiles.json").write_text(json.dumps(data))
    found = by_name(external.read_official(mc))
    plain = app.manager.link_external(found["Plain 1.21.4"])
    fabric = app.manager.link_external(found["Fabric 1.21.4"])
    assert fabric.icon == ""
    # CurseForge: the modpack's logo on the web (cached), or a picture chosen in CurseForge
    inst_dir = fake_curseforge(tmp_path)
    url = "https://media.forgecdn.net/avatars/thumbnails/atm10.png"
    path = inst_dir / "All the Mods 10" / "minecraftinstance.json"
    cf = json.loads(path.read_text(encoding="utf-8-sig"))
    cf["installedModpack"] = {"name": "All the Mods 10", "thumbnailUrl": url}
    path.write_text(json.dumps(cf))
    own = tmp_path / "rl.png"
    own.write_bytes(png("#ff00ff"))
    path = inst_dir / "RLCraft" / "minecraftinstance.json"
    cf = json.loads(path.read_text(encoding="utf-8-sig"))
    cf["profileImagePath"] = str(own)
    cf["installedModpack"] = {"thumbnailUrl": url}
    path.write_text(json.dumps(cf))
    found = by_name(external.read_curseforge(inst_dir))
    atm = app.manager.link_external(found["All the Mods 10"])
    rl = app.manager.link_external(found["RLCraft"])
    assert atm.icon == url and rl.icon == str(own)  # your own picture wins over the pack's logo

    import hashlib
    cached = app.home / "cache" / "logos" / hashlib.sha1(url.encode()).hexdigest()
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(png("#00ffff"))  # as if downloaded before
    win = MainWindow(app)
    assert center_color(win.instance_pixmap(fo, 64)) == "#0000ff"
    assert center_color(win.instance_pixmap(plain, 64)) == "#ffff00"
    assert center_color(win.instance_pixmap(rl, 64)) == "#ff00ff"
    default = center_color(win.instance_pixmap(fabric, 64))
    end = time.time() + 5
    while win.logos is None or not win.logos.pixmaps.get(url):
        win.instance_pixmap(atm, 64)
        qapp().processEvents()
        time.sleep(0.01)
        assert time.time() < end
    assert center_color(win.instance_pixmap(atm, 64)) == "#00ffff" != default
    app.folders.set_instance_icon(atm.id, own)  # Change Icon… still wins
    assert center_color(win.instance_pixmap(atm, 64)) == "#ff00ff"



# ---- the install window ------------------------------------------------------------------------------------
def big_pack(fake, n=6):
    """An .mrpack with n mods on the fake Modrinth."""
    import hashlib
    import io
    import zipfile
    files = []
    for i in range(n):
        v, content = fake.add_version(f"mod{i}", f"Mod {i}", "1.0", ["26.3"], ["fabric"])
        f = v["files"][0]
        files.append({"path": f"mods/{f['filename']}", "hashes": {"sha1": hashlib.sha1(content).hexdigest()},
                      "downloads": [f["url"]], "fileSize": len(content)})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("modrinth.index.json", json.dumps({
            "formatVersion": 1, "game": "minecraft", "versionId": "1.0", "name": "Big Pack", "files": files,
            "dependencies": {"minecraft": "26.3", "fabric-loader": "0.17.2"}}))
    return out.getvalue()


def test_install_window_shows_progress_and_done(app, fake, tmp_path):
    qapp()
    from craftd.gui.dialogs import ModpackInstallDialog
    from craftd.gui.workers import Runner
    pack = tmp_path / "big.mrpack"
    pack.write_bytes(big_pack(fake))
    runner = Runner(lambda _m: None, lambda m: pytest.fail(m))
    seen = []
    dlg = ModpackInstallDialog(app, runner, "Big Pack", lambda _p: pack)
    dlg.bar.valueChanged.connect(lambda v: seen.append((v, dlg.bar.maximum())))
    assert dlg.heading.text() == "Installing Big Pack" and dlg.bar.maximum() == 0  # busy until it knows the count
    end = time.time() + 10
    while dlg.installed is None and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    assert dlg.installed and dlg.installed.name == "Big Pack" and len(list(dlg.installed.mods_dir.iterdir())) == 6
    assert (dlg.bar.value(), dlg.bar.maximum(), dlg.bar.format()) == (6, 6, "6 of 6 files")
    assert [v for v, m in seen if m == 6] == sorted(v for v, m in seen if m == 6)  # only ever fills up
    assert dlg.heading.text() == "Installed Big Pack" and dlg.note.isHidden()
    assert [b.text() for b in dlg.buttons.buttons()] == ["Done"]


def test_install_window_cancel_removes_the_half_made_instance(app, fake, tmp_path, monkeypatch):
    qapp()
    import threading
    from craftd.gui.dialogs import ModpackInstallDialog
    from craftd.gui.workers import Runner
    pack = tmp_path / "big.mrpack"
    pack.write_bytes(big_pack(fake))
    started, release = threading.Event(), threading.Event()
    real = fake.download

    def slow(url, dest, *a, **k):
        if "mod2" in url:  # pause on the third mod until Cancel is pressed
            started.set()
            release.wait(5)
        return real(url, dest, *a, **k)

    monkeypatch.setattr(fake, "download", slow)
    errors = []
    runner = Runner(lambda _m: None, errors.append)
    dlg = ModpackInstallDialog(app, runner, "Big Pack", lambda _p: pack)
    dlg.show()
    end = time.time() + 10
    while not started.is_set() and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    assert app.manager.list()  # half-made instance is there while it installs
    dlg.reject()  # Cancel
    release.set()
    end = time.time() + 10
    while runner.active and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    qapp().processEvents()
    assert dlg.cancel.is_set() and dlg.installed is None
    assert app.manager.list() == [] and errors == []  # removed again, and no error box


def test_install_window_failure_says_why(app, fake, tmp_path):
    qapp()
    from craftd.gui.dialogs import ModpackInstallDialog
    from craftd.gui.workers import Runner
    pack = tmp_path / "big.mrpack"
    pack.write_bytes(big_pack(fake))
    fake.online = False
    runner = Runner(lambda _m: None, lambda m: pytest.fail(m))
    dlg = ModpackInstallDialog(app, runner, "Big Pack", lambda _p: pack)
    end = time.time() + 10
    while runner.active and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    qapp().processEvents()
    assert dlg.status.text().startswith("Couldn't install the modpack:") and dlg.bar.format() == "Stopped"
    assert [b.text() for b in dlg.buttons.buttons()] == ["Close"] and app.manager.list() == []
