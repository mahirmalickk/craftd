"""1.9.0: resource packs, shaders and worlds from CurseForge (against the pretend CurseForge)."""

import io
import os
import time
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from craftd import packs as packlib
from craftd import worlds as worldlib
from test_162 import level_dat
from test_170 import cf, cfapp  # noqa: F401 - fixtures

FAITHFUL, LOCKED_PACK, GLOW, CASTLE, FUTURE, LOCKED_WORLD = 2001, 2002, 2003, 2004, 2005, 2006


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def world_zip(tmp_path, folder="Castle", name="Castle Escape", version="26.1", extra=None) -> bytes:
    data = (level_dat(tmp_path / f"w-{folder}-{version}", name, version=version) / "level.dat").read_bytes()
    base = f"{folder}/" if folder else ""
    return zipped({f"{base}level.dat": data, f"{base}region/r.0.0.mca": b"land", f"{base}session.lock": b"x", **(extra or {})})


@pytest.fixture
def shop(cf, tmp_path):  # noqa: F811
    pack = zipped({"pack.mcmeta": b"{}", "assets/a.png": b"faithful"})
    cf.add_mod(FAITHFUL, "Faithful 32x", "faithful-32x", class_id=12, downloads=900, category=(394, "32x"))
    cf.add_file(FAITHFUL, "1", ["26.2"], [], content=pack, file_name="Faithful 32x - 26.2.zip")
    cf.add_mod(LOCKED_PACK, "Secret Textures", "secret", class_id=12, downloads=800, distribute=False, category=(393, "16x"))
    cf.add_file(LOCKED_PACK, "1", ["26.2"], [], content=zipped({"pack.mcmeta": b"{1}"}), file_name="Secret.zip")
    cf.add_mod(GLOW, "Glow Shaders", "glow", class_id=6552, category=(6553, "Realistic"))
    cf.add_file(GLOW, "1", ["26.2"], ["forge"], content=zipped({"shaders/a.fsh": b"x"}), file_name="Glow.zip")
    cf.add_mod(CASTLE, "Castle Escape", "castle", class_id=17, downloads=700, category=(248, "Adventure"))
    cf.add_file(CASTLE, "1", ["26.1"], [], content=world_zip(tmp_path), file_name="Castle.zip")
    cf.add_file(CASTLE, "2", ["26.3"], [], content=world_zip(tmp_path, version="26.3"), file_name="Castle-new.zip")
    cf.add_mod(FUTURE, "Future Map", "future", class_id=17, downloads=600, category=(253, "Parkour"))
    cf.add_file(FUTURE, "1", ["26.3"], [], content=world_zip(tmp_path, "Future", "Future", "26.3"), file_name="Future.zip")
    cf.add_mod(LOCKED_WORLD, "Locked Map", "locked-map", class_id=17, downloads=500, distribute=False)
    f = cf.add_file(LOCKED_WORLD, "1", ["26.2"], [], content=world_zip(tmp_path, "Locked", "Locked", "26.2"),
                    file_name="Locked.zip")
    cf.locked_world = f
    return cf


def until_qt(check, seconds=5):
    from PySide6.QtWidgets import QApplication
    end = time.time() + seconds
    while not check() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert check()


def titles(dlg):
    from craftd.gui.browser import HIT_ROLE
    return [dlg.list.item(i).data(HIT_ROLE)["title"] for i in range(dlg.list.count())]


@pytest.fixture
def browse(cfapp, shop):  # noqa: F811
    from PySide6.QtWidgets import QApplication
    from craftd.gui.browser import BrowseModsDialog
    from craftd.gui.workers import Runner
    QApplication.instance() or QApplication([])
    inst = cfapp.manager.create("Survival", "26.2", "fabric", "0.17.3")
    opened = []

    def make(kind):
        runner = Runner(lambda _t: None, lambda m: pytest.fail(m))
        dlg = BrowseModsDialog(cfapp, runner, inst, kind=kind)
        opened.append((dlg, runner))
        until_qt(lambda: not dlg.loading and not runner.active)
        return dlg
    make.inst, make.app = inst, cfapp
    yield make
    for dlg, runner in opened:
        until_qt(lambda: not runner.active)
        dlg.close()


def settle(dlg):
    until_qt(lambda: not dlg.loading and not dlg.runner.active)


# ---- the engine -----------------------------------------------------------------------------------------------------------
def test_search_uses_curseforges_own_class_numbers(cfapp, shop):  # noqa: F811
    client = cfapp.client
    assert [h["title"] for h in client.search("", [], "26.2", source="curseforge", project_type="shader")["hits"]] == ["Glow Shaders"]
    for c in shop.classes:  # CurseForge says shaders have another number than expected
        if c["slug"] == "shaders":
            c["id"] = 7777
    shop.mods_db[GLOW]["classId"] = 7777
    client.forget_searches()
    cfapp.curseforge._classes = None
    found = client.search("", [], "26.2", source="curseforge", project_type="shader")["hits"]
    assert [(h["title"], h["project_type"]) for h in found] == [("Glow Shaders", "shader")]
    assert client.categories_cf("resourcepack") == ["16x", "32x", "64x", "Animated", "Font Packs"]


def test_install_pack_and_shader(cfapp, shop):  # noqa: F811
    inst = cfapp.manager.create("Survival", "26.2", "fabric", "0.17.3")
    for kind, mod in ((packlib.RESOURCE_PACKS, FAITHFUL), (packlib.SHADERS, GLOW)):
        pid = f"cf:{mod}"
        report = cfapp.packs.install(inst, kind, {pid: None}, {pid: "It"})
        assert not report.failed and len(report.installed) == 1
        assert cfapp.packs.installed_ids(inst, kind) == {pid}  # recognized again by its fingerprint
    assert (inst.game_dir / "resourcepacks" / "Faithful 32x - 26.2.zip").is_file()
    assert (inst.game_dir / "shaderpacks" / "Glow.zip").is_file()


def test_locked_pack_and_world_are_left_to_you(cfapp, shop, tmp_path):  # noqa: F811
    from craftd.manual import pick_up
    inst = cfapp.manager.create("Survival", "26.2", "fabric", "0.17.3")
    report = cfapp.packs.install(inst, packlib.RESOURCE_PACKS, {f"cf:{LOCKED_PACK}": None}, {})
    assert not report.installed and [m.filename for m in report.manual] == ["Secret.zip"]
    assert report.manual[0].page_url.startswith("https://www.curseforge.com/")
    report = cfapp.packs.install(inst, packlib.WORLDS, {f"cf:{LOCKED_WORLD}": None}, {f"cf:{LOCKED_WORLD}": "Locked Map"})
    item = report.manual[0]
    assert not item.done
    downloads = tmp_path / "dl"
    downloads.mkdir()
    (downloads / "Locked (1).zip").write_bytes(world_zip(tmp_path, "Locked", "Locked", "26.2"))
    item.sha1 = None  # the same map, zipped again here: go by its name
    (downloads / "Locked (1).zip").rename(downloads / "Locked.zip")
    assert pick_up([item], [downloads]) == [item] and item.done
    assert (inst.game_dir / "saves" / "Locked" / "level.dat").is_file()
    assert not (inst.game_dir / "saves" / "Locked.zip").exists()
    assert worldlib.downloaded(inst) == {f"cf:{LOCKED_WORLD}"}


def test_world_for_an_older_version_not_a_newer_one(cfapp, shop, tmp_path):  # noqa: F811
    inst = cfapp.manager.create("Survival", "26.2", "fabric", "0.17.3")
    pid = f"cf:{CASTLE}"
    assert [v["game_versions"] for v in cfapp.packs.versions(inst, packlib.WORLDS, pid)] == [["26.1"]]
    report = cfapp.packs.install(inst, packlib.WORLDS, {pid: None}, {pid: "Castle Escape"})
    assert report.installed == ["Castle Escape"]
    world = inst.game_dir / "saves" / "Castle"
    assert (world / "region" / "r.0.0.mca").read_bytes() == b"land" and not (world / "session.lock").exists()
    assert cfapp.packs.installed_ids(inst, packlib.WORLDS) == {pid}
    report = cfapp.packs.install(inst, packlib.WORLDS, {f"cf:{FUTURE}": None}, {f"cf:{FUTURE}": "Future Map"})
    assert report.failed == ["Future Map: no build for Minecraft 26.2"]
    # its page says 26.2, but it was saved in 26.3
    shop.add_file(FUTURE, "2", ["26.2"], [], content=world_zip(tmp_path, "Liar", "Liar", "26.3"), file_name="Liar.zip")
    report = cfapp.packs.install(inst, packlib.WORLDS, {f"cf:{FUTURE}": None}, {f"cf:{FUTURE}": "Future Map"})
    assert "newer than 26.2" in report.failed[0] and not (inst.game_dir / "saves" / "Liar").exists()


def test_world_zips_of_every_shape(app, tmp_path):
    inst = app.manager.create("W", "26.2", "vanilla")
    level = (level_dat(tmp_path / "lv", "L") / "level.dat").read_bytes()
    src = tmp_path / "My Map.zip"

    def add(files, name=""):
        src.write_bytes(zipped(files))
        return [p.name for p in worldlib.import_zip(src, inst, name=name)]
    assert add({"level.dat": level, "data/x": b"1"}) == ["My Map"]
    assert add({"level.dat": level}, name="Sky: Block") == ["Sky_ Block"]
    assert add({"readme.txt": b"hi", "Map v2/Sky/level.dat": level, "Map v2/Sky/region/a": b"1",
                "__MACOSX/Map v2/Sky/level.dat": b"junk"}) == ["Sky"]
    assert sorted(p.name for p in (inst.game_dir / "saves" / "Sky").iterdir()) == ["level.dat", "region"]
    assert add({"One/level.dat": level, "Two/level.dat": level, "One/old/level.dat": level}) == ["One", "Two"]
    assert add({"One/level.dat": level}) == ["One (2)"]
    for bad, why in (({"../level.dat": level}, "unsafe"), ({"a.txt": b""}, "no level.dat"),
                     ({f"{n}/level.dat": level for n in range(25)}, "25 worlds")):
        with pytest.raises(ValueError, match=why):
            add(bad)
    src.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="isn't a zip"):
        worldlib.import_zip(src, inst)
    assert not [p for p in (inst.game_dir / "saves").iterdir() if p.name.endswith("restoring")]


# ---- the window -----------------------------------------------------------------------------------------------------------
def test_switch_is_on_every_tab(browse):
    dlg = browse("resourcepack")
    dlg.show()
    assert [dlg.kind_tabs.tabText(i) for i in range(dlg.kind_tabs.count())] == ["Mods", "Resource Packs", "Shaders", "Worlds"]
    assert dlg.source_row.isVisible()
    dlg.source_btns["curseforge"].click()
    settle(dlg)
    assert titles(dlg) == ["Faithful 32x", "Secret Textures"]
    chips = [b.text() for b in dlg.chip_group.buttons()]
    assert chips == ["All", "16x", "32x", "64x", "Animated", "Font Packs"]  # CurseForge's own
    next(b for b in dlg.chip_group.buttons() if b.text() == "32x").click()
    settle(dlg)
    assert titles(dlg) == ["Faithful 32x"]
    dlg.toggle_queue(f"cf:{FAITHFUL}")
    dlg.install()
    settle(dlg)
    assert dlg.packs_changed and dlg.state_of(f"cf:{FAITHFUL}") == "installed"
    dlg.kind_tabs.setCurrentIndex(2)  # still CurseForge on the next tab
    settle(dlg)
    assert dlg.searching_curseforge and titles(dlg) == ["Glow Shaders"]
    dlg.source_btns["modrinth"].click()
    settle(dlg)
    assert "Vanilla-like" in [b.text() for b in dlg.chip_group.buttons()]


def test_worlds_tab(browse):
    dlg = browse("world")
    dlg.show()
    assert not dlg.source_row.isVisible() and dlg.searching_curseforge  # Modrinth has no worlds
    settle(dlg)
    assert titles(dlg) == ["Castle Escape", "Locked Map"]
    assert dlg.status.text() == "3 worlds on CurseForge · 1 for a newer Minecraft hidden"
    dlg.list.setCurrentRow(0)
    settle(dlg)
    assert dlg.detail.version.count() == 1 and dlg.detail.version.currentText().startswith("26.1")
    dlg.toggle_queue(f"cf:{CASTLE}")
    dlg.install()
    settle(dlg)
    assert (browse.inst.game_dir / "saves" / "Castle" / "level.dat").is_file()
    assert titles(dlg) == ["Locked Map"]


def test_no_worlds_tab_without_a_key(app):
    from PySide6.QtWidgets import QApplication
    from craftd.gui.browser import BrowseModsDialog
    from craftd.gui.workers import Runner
    QApplication.instance() or QApplication([])
    dlg = BrowseModsDialog(app, Runner(lambda _t: None, lambda _m: None), app.manager.create("A", "26.2", "fabric", "0.17.3"),
                           kind="resourcepack")
    settle(dlg)
    assert dlg.kind_tabs.count() == 3 and not dlg.searching_curseforge
    dlg.close()


def test_add_world_button(cfapp, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QApplication, QFileDialog
    from craftd.gui.main_window import MainWindow
    QApplication.instance() or QApplication([])
    win = MainWindow(cfapp)
    inst = cfapp.manager.create("Survival", "26.2", "vanilla")
    win.refresh_instances(select_id=inst.id)
    win.show()
    win.tabs.setCurrentWidget(win.worlds_tab)
    tab = win.worlds_tab
    tab.add_btn.click()
    assert [a.text() for a in tab._add_menu.actions()] == ["Browse CurseForge…", "From a Zip File…"]
    tab._add_menu.close()
    z = tmp_path / "map.zip"
    z.write_bytes(world_zip(tmp_path))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(z), ""))
    tab.add_world_file()
    until_qt(lambda: [w.name for w in tab.worlds] == ["Castle Escape"])
    win.close()


# ---- the check before launch, with old Forge ------------------------------------------------------------------------------
def test_old_forge_rules_come_from_mcmod_info_only(app):
    """RLCraft (2026-12-28): Spartan Shields and EnhancedVisuals for 1.12.2 carry a mods.toml for newer Minecraft. Forge
    for 1.12.2 never opens it, so it isn't a problem."""
    from craftd import compat, preflight
    inst = app.manager.create("RLCraft", "1.12.2", "forge", "14.23.5.2860")
    inst.mods_dir.mkdir(parents=True, exist_ok=True)

    def add(name, mid, deps):
        toml = f'modLoader="javafml"\nloaderVersion="[25,)"\n[[mods]]\nmodId="{mid}"\nversion="1"\ndisplayName="{name}"\n'
        for dep, versions in deps:
            toml += f'[[dependencies.{mid}]]\nmodId="{dep}"\nmandatory=true\nversionRange="{versions}"\nside="BOTH"\n'
        info = f'[{{"modid": "{mid}", "name": "{name}", "version": "1.5.4", "requiredMods": ["nothing"]}}]'
        (inst.mods_dir / f"{mid}.jar").write_bytes(zipped({"mcmod.info": info.encode(), "META-INF/mods.toml": toml.encode()}))
    add("Spartan Shields", "spartanshields", [("forge", "[25,)"), ("minecraft", "[1.13.2]")])
    add("EnhancedVisuals", "enhancedvisuals", [("creativecore", "[1.0,)")])
    (inst.mods_dir / "odd.jar").write_bytes(zipped({"mcmod.info": b"{broken"}))
    assert preflight.look(app, inst) == []
    assert app.installer.check_instance(inst) == []  # the Mods tab's check, too
    assert app.installer.environment_problems(inst, inst.mods_dir / "spartanshields.jar") == []
    metas = compat.read_mods(inst.mods_dir / "spartanshields.jar", "forge", "1.12.2")
    assert [(m.mod_id, m.name, m.version, m.deps) for m in metas] == [("spartanshields", "Spartan Shields", "1.5.4", [])]
    # the very same jars in newer Forge: there the rules do count
    newer = app.manager.create("New", "1.20.1", "forge", "47.4.0")
    newer.mods_dir.mkdir(parents=True, exist_ok=True)
    for p in inst.mods_dir.glob("*s.jar"):
        (newer.mods_dir / p.name).write_bytes(p.read_bytes())
    assert {i.kind for i in app.installer.check_instance(newer)} == {"minecraft", "missing"}


@pytest.mark.parametrize("loader,version,old", [
    ("forge", "1.12.2", True), ("forge", "1.7.10", True), ("forge", "1.6.4", True), ("forge", "1.13.2", False),
    ("forge", "1.20.1", False), ("forge", "26.2", False), ("fabric", "1.12.2", False), ("neoforge", "1.21.1", False)])
def test_which_forge_is_old(loader, version, old):
    from craftd.compat import old_forge
    assert old_forge(loader, version) is old
