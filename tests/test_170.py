"""1.7.0: CurseForge mods and modpacks next to Modrinth (always against a fake CurseForge, never the real one)."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from craftd import curseforge
from craftd.auth import MicrosoftAuth
from craftd.core import Craftd
from craftd.curseforge import CurseForgeError, fingerprint_bytes
from craftd.curseforge import load_key as real_load_key  # before conftest swaps it out
from craftd.manual import ManualFile, add_file, pick_up
from fake_curseforge import FakeCurseForge
from fake_modrinth import make_jar

JEI, CLOTH, CREATE, OPTIFINE_LIKE = 238222, 348521, 328085, 900001


@pytest.fixture
def cf(fake):
    c = FakeCurseForge(fake.blobs)
    c.add_mod(JEI, "Just Enough Items", "jei", downloads=9000, author="mezz")
    c.add_mod(CLOTH, "Cloth Config API", "cloth-config", downloads=5000, author="shedaniel")
    c.add_mod(CREATE, "Create", "create", downloads=8000, author="simibubi")
    c.add_mod(OPTIFINE_LIKE, "Fancy Locked Mod", "fancy-locked", distribute=False, author="secretive")
    c.f = {}
    c.f["cloth"] = c.add_file(CLOTH, "15.0.1", ["26.2"], ["fabric", "forge"])
    c.f["jei_old"] = c.add_file(JEI, "19.0.0", ["26.2"], ["fabric"])
    c.f["jei_beta"] = c.add_file(JEI, "19.1.0-beta", ["26.2"], ["fabric"], release=2)
    c.f["jei"] = c.add_file(JEI, "19.0.5", ["26.2"], ["fabric"], deps=[(CLOTH, 3)])
    c.f["jei_forge"] = c.add_file(JEI, "19.0.5-forge", ["26.2"], ["forge"])
    c.f["create"] = c.add_file(CREATE, "6.0.0", ["26.1"], ["forge"])
    c.f["locked"] = c.add_file(OPTIFINE_LIKE, "1.0", ["26.2"], ["fabric"])
    c.changelogs[c.f["jei"]["id"]] = "<ul><li>Fixed <b>recipes</b></li><li>Faster search</li></ul>"
    return c


@pytest.fixture
def cfapp(tmp_path, fake, cf, servers, mojang):
    from craftd.gamefiles import GameFiles
    a = Craftd(home=tmp_path / "home", client=fake, curseforge=cf.client(), auth=MicrosoftAuth(session=servers),
               games=GameFiles(tmp_path / "home" / "game", session=mojang, reuse_roots=[], workers=4))
    a.refresh_game_versions()
    return a


def place_cf(cf, key, folder):
    f = cf.f[key]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f["fileName"]).write_bytes(cf.blobs[f["downloadUrl"] or _url(cf, f)])
    return folder / f["fileName"]


def _url(cf, f):
    fid = f["id"]
    return f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{f['fileName']}"


# ---- the key ---------------------------------------------------------------------------------------------------
def test_tests_never_get_a_real_key(tmp_path):
    assert curseforge.load_key() == ""
    a = Craftd(home=tmp_path / "home")
    assert a.curseforge is None and not a.client.has_curseforge


def test_load_key_order(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "craftd._baked", None)  # no key baked into this copy
    key_file = tmp_path / "curseforge.key"
    monkeypatch.setattr(curseforge, "KEY_FILES", [key_file])
    assert real_load_key() == ""
    key_file.write_text("from-file\nsecond line ignored\n")
    assert real_load_key() == "from-file"
    monkeypatch.setenv("CRAFTD_CURSEFORGE_KEY", "  from-env  ")
    assert real_load_key() == "from-env"


def test_key_is_never_committed():
    from pathlib import Path
    ignore = (Path(__file__).resolve().parent.parent / ".gitignore").read_text()
    assert "curseforge.key" in ignore and "craftd/_baked.py" in ignore


# ---- the fingerprint ---------------------------------------------------------------------------------------------
def test_fingerprint_matches_curseforge_reference():
    # MurmurHash2 (seed 1) of the bytes without tabs, newlines, carriage returns and spaces
    assert fingerprint_bytes(b"") == 1540447798
    data = b"hello world\n\tthis is\r\na jar"
    assert fingerprint_bytes(data) == fingerprint_bytes(data.replace(b" ", b"").replace(b"\n", b"")
                                                        .replace(b"\t", b"").replace(b"\r", b""))
    assert fingerprint_bytes(b"abc") != fingerprint_bytes(b"abd")


# ---- the client ---------------------------------------------------------------------------------------------------
def test_ping_and_refused_key(cf):
    client = cf.client()
    assert "Minecraft" in client.ping()
    cf.refuse = True
    with pytest.raises(CurseForgeError, match="403"):
        client.ping()


def test_requests_carry_the_key(cf):
    seen = {}
    real = cf.request

    def spy(method, url, **kw):
        seen.update(cf.headers)
        return real(method, url, **kw)
    cf.request = spy
    cf.client().ping()
    assert seen.get("x-api-key") == "test-key"


def test_search_is_modrinth_shaped(cfapp):
    res = cfapp.client.search("", ["fabric"], "26.2", source="curseforge")
    titles = [h["title"] for h in res["hits"]]
    assert titles[0] == "Just Enough Items"  # most downloads first
    assert "Create" not in titles  # 26.1 Forge only
    hit = res["hits"][0]
    assert hit["project_id"] == f"cf:{JEI}" and hit["author"] == "mezz"
    assert hit["page_url"].startswith("https://www.curseforge.com/")
    assert res["total_hits"] >= 1


def test_search_modrinth_by_default(cfapp, fake):
    res = cfapp.client.search("sodium", ["fabric"], "26.2")
    assert any(h["project_id"] == "sodium" for h in res["hits"])


def test_project_versions_filters_loader_and_game(cfapp, cf):
    versions = cfapp.client.project_versions(f"cf:{JEI}", ["fabric"], ["26.2"])
    numbers = [v["version_number"] for v in versions]
    assert "19.0.5-forge" not in " ".join(numbers)
    assert versions[0]["id"] == f"cf:f{cf.f['jei']['id']}"  # newest first
    v = versions[0]
    assert v["project_id"] == f"cf:{JEI}" and v["loaders"] == ["fabric"] and v["game_versions"] == ["26.2"]
    assert v["files"][0]["url"] == cf.f["jei"]["downloadUrl"]
    assert v["dependencies"] == [{"project_id": f"cf:{CLOTH}", "version_id": None, "dependency_type": "required"}]
    assert any(x["version_type"] == "beta" for x in versions)


def test_project_has_description(cfapp):
    p = cfapp.client.project(f"cf:{JEI}")
    assert p["title"] == "Just Enough Items" and "Just Enough Items" in p["body"]
    assert p["source"] == "curseforge"


def test_changelog_html_becomes_markdown(cfapp, cf):
    v = cfapp.client.version(f"cf:f{cf.f['jei']['id']}")
    text = cfapp.client.changelog(v)
    assert "Fixed" in text and "Faster search" in text and "<li>" not in text


def test_blocked_file_has_no_url(cfapp, cf):
    v = cfapp.client.project_versions(f"cf:{OPTIFINE_LIKE}", ["fabric"], ["26.2"])[0]
    assert v["files"][0]["url"] is None and v["blocked"]
    assert v["page_url"]


def test_without_a_key_curseforge_ids_fail_cleanly(app):
    with pytest.raises(CurseForgeError, match="no CurseForge key"):
        app.client.project("cf:1")
    assert app.client.identify_cf({}) == {}
    assert app.client.projects(["cf:1"]) == []


# ---- identifying jars ---------------------------------------------------------------------------------------------
def test_scanner_finds_curseforge_mods_by_fingerprint(cfapp, cf, fake):
    inst = cfapp.manager.create("Mixed", "26.2", "fabric")
    fake.place(fake.v["sodium262"], inst.mods_dir)
    place_cf(cf, "jei", inst.mods_dir)
    (inst.mods_dir / "private.jar").write_bytes(make_jar("private", "Private", "1.0"))
    mods = {m.title: m for m in cfapp.scanner.scan(inst)}
    jei = mods["Just Enough Items"]
    assert jei.on_curseforge and not jei.on_modrinth and jei.source == "CurseForge"
    assert jei.project_id == f"cf:{JEI}" and jei.version_id == f"cf:f{cf.f['jei']['id']}"
    assert jei.web_page == "https://www.curseforge.com/minecraft/mc-mods/jei"
    assert mods["Sodium"].source == "Modrinth" and mods["Sodium"].web_page.endswith("/sodium")
    private = next(m for m in mods.values() if m.filename == "private.jar")
    assert private.source == "Local file" and private.web_page == ""


def test_scanner_asks_curseforge_once(cfapp, cf):
    inst = cfapp.manager.create("Mixed", "26.2", "fabric")
    (inst.mods_dir / "private.jar").write_bytes(make_jar("private", "Private", "1.0"))
    cfapp.scanner.scan(inst)
    asked = sum(1 for c in cf.calls if c[1] == "/v1/fingerprints/432")
    cfapp.scanner.scan(inst)
    assert sum(1 for c in cf.calls if c[1] == "/v1/fingerprints/432") == asked == 1


def test_curseforge_down_keeps_modrinth_results(cfapp, cf, fake):
    inst = cfapp.manager.create("Mixed", "26.2", "fabric")
    fake.place(fake.v["sodium262"], inst.mods_dir)
    place_cf(cf, "jei", inst.mods_dir)
    cf.online = False
    mods = {m.filename: m for m in cfapp.scanner.scan(inst)}
    assert not cfapp.scanner.offline
    assert any(m.source == "Modrinth" for m in mods.values())
    cf.online = True  # asked again next time, since it wasn't a real "not found"
    mods = {m.title: m for m in cfapp.scanner.scan(inst)}
    assert mods["Just Enough Items"].on_curseforge


# ---- installing ---------------------------------------------------------------------------------------------------
def test_install_curseforge_mod_with_dependency(cfapp, cf):
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    report = cfapp.installer.install_projects(inst, [f"cf:{JEI}"])
    names = sorted(p.name for p in inst.mods_dir.iterdir())
    assert cf.f["jei"]["fileName"] in names and cf.f["cloth"]["fileName"] in names
    assert len(report.installed) == 2 and not report.failed
    mods = {m.title: m for m in cfapp.scanner.scan(inst)}
    assert mods["Cloth Config API"].on_curseforge
    assert not any(c[1] == "/v1/fingerprints/432" for c in cf.calls)  # remembered while installing


def test_blocked_mod_goes_to_manual_list(cfapp, cf):
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    report = cfapp.installer.install_projects(inst, [f"cf:{OPTIFINE_LIKE}"])
    assert not report.installed and not report.failed
    assert len(report.manual) == 1
    item = report.manual[0]
    assert item.filename == cf.f["locked"]["fileName"] and item.folder == inst.mods_dir
    assert item.page_url and item.sha1 == cf.f["locked"]["hashes"][0]["value"]
    assert "Download yourself from CurseForge" in report.summary()
    assert not any(p.suffix == ".jar" for p in inst.mods_dir.iterdir())


def test_manual_pick_up_from_downloads(tmp_path, cf):
    downloads, mods = tmp_path / "Downloads", tmp_path / "mods"
    downloads.mkdir()
    data = cf.blobs[_url(cf, cf.f["locked"])]
    item = ManualFile("Fancy", cf.f["locked"]["fileName"], "https://x", hashlib.sha1(data).hexdigest(), mods)
    assert pick_up([item], [downloads]) == []
    stem = cf.f["locked"]["fileName"][:-4]
    (downloads / f"{stem} (1).jar").write_bytes(b"something else")
    (downloads / f"{stem} (2).jar").write_bytes(data)  # the browser renamed a second download
    assert pick_up([item], [downloads]) == [item]
    assert item.done and (mods / item.filename).read_bytes() == data
    assert pick_up([item], [downloads]) == []


def test_manual_add_checks_the_file(tmp_path):
    good = tmp_path / "x.jar"
    good.write_bytes(b"good")
    bad = tmp_path / "y.jar"
    bad.write_bytes(b"bad")
    old = tmp_path / "mods" / "x-old.jar"
    old.parent.mkdir()
    old.write_bytes(b"old")
    item = ManualFile("X", "x.jar", "", hashlib.sha1(b"good").hexdigest(), tmp_path / "mods", replaces=old)
    assert add_file([item], bad) is None
    assert add_file([item], good) is item
    assert (tmp_path / "mods" / "x.jar").exists() and not old.exists()


def test_update_curseforge_mod(cfapp, cf):
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    place_cf(cf, "jei_old", inst.mods_dir)
    mods = cfapp.scanner.scan(inst)
    updates = cfapp.installer.check_updates(inst, mods)
    jei = next(m for m in mods if m.on_curseforge)
    new = updates[jei.sha1]
    assert new["id"] == f"cf:f{cf.f['jei']['id']}"  # the newest release, not the beta
    cfapp.installer.update(inst, jei, new)
    names = [p.name for p in inst.mods_dir.iterdir()]
    assert cf.f["jei"]["fileName"] in names and cf.f["jei_old"]["fileName"] not in names


def test_update_blocked_mod_needs_manual(cfapp, cf):
    from craftd.installer import NeedsManualDownload
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    old = place_cf(cf, "locked", inst.mods_dir)
    newer = cf.add_file(OPTIFINE_LIKE, "1.1", ["26.2"], ["fabric"])
    mods = cfapp.scanner.scan(inst)
    mod = next(m for m in mods if m.on_curseforge)
    updates = cfapp.installer.check_updates(inst, mods)
    with pytest.raises(NeedsManualDownload) as info:
        cfapp.installer.update(inst, mod, updates[mod.sha1])
    item = info.value.item
    assert item.filename == newer["fileName"] and item.replaces == old
    assert old.exists()  # nothing removed until the new file is in


def test_carry_over_moves_curseforge_mods(cfapp, cf):
    src = cfapp.manager.create("Old", "26.2", "fabric")
    place_cf(cf, "jei_old", src.mods_dir)
    newer = cf.add_file(JEI, "20.0.0", ["26.3"], ["fabric"])
    target = cfapp.manager.create("New", "26.3", "fabric")
    found = cfapp.carry.detect(target, [src])
    jei = next(c for c in found if c.project_id == f"cf:{JEI}")
    report = cfapp.carry.carry(target, [jei])
    assert newer["fileName"] in [p.name for p in target.mods_dir.iterdir()]
    assert report.installed


def test_mod_list_links_curseforge(cfapp, cf):
    from craftd.modlist_export import ListOptions, render
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    place_cf(cf, "jei", inst.mods_dir)
    text = render(inst, cfapp.scanner.scan(inst), ListOptions(fmt="markdown"))
    assert "https://www.curseforge.com/minecraft/mc-mods/jei" in text


def test_share_includes_curseforge_jars_as_files(cfapp, cf, fake, tmp_path):
    from craftd import mrpack
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    fake.place(fake.v["sodium262"], inst.mods_dir)
    place_cf(cf, "jei", inst.mods_dir)
    out = tmp_path / "pack.mrpack"
    report = mrpack.export(cfapp.scanner, cfapp.client, inst, out, mrpack.ShareOptions(), "0.17.2")
    assert report.linked == ["Sodium"] and "Just Enough Items" in report.included_jars
    with zipfile.ZipFile(out) as zf:
        assert f"overrides/mods/{cf.f['jei']['fileName']}" in zf.namelist()


def test_bake_key_round_trip(tmp_path, monkeypatch):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("bake_key", Path(__file__).resolve().parent.parent / "tools" / "bake_key.py")
    bake_key = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bake_key)
    monkeypatch.setattr(bake_key, "KEY_FILE", tmp_path / "curseforge.key")
    monkeypatch.setattr(bake_key, "BAKED", tmp_path / "_baked.py")
    assert bake_key.main([]) == 0 and not (tmp_path / "_baked.py").exists()  # no key: Modrinth-only build
    (tmp_path / "curseforge.key").write_text("$2a$10$secretKEY\n")
    bake_key.main([])
    text = (tmp_path / "_baked.py").read_text()
    assert "secretKEY" not in text
    spec2 = importlib.util.spec_from_file_location("craftd._baked", tmp_path / "_baked.py")
    baked = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(baked)
    assert baked.CURSEFORGE_KEY == "$2a$10$secretKEY"
    monkeypatch.setitem(sys.modules, "craftd._baked", baked)
    monkeypatch.setattr(curseforge, "KEY_FILES", [])
    assert real_load_key() == "$2a$10$secretKEY"
    bake_key.main(["--clean"])
    assert not (tmp_path / "_baked.py").exists()


def test_waitlisted_curseforge_mod_becomes_ready(cfapp, cf):
    src = cfapp.manager.create("Old", "26.2", "fabric")
    place_cf(cf, "cloth", src.mods_dir)
    target = cfapp.manager.create("New", "26.3", "fabric")
    cand = next(c for c in cfapp.carry.detect(target, [src]) if c.project_id == f"cf:{CLOTH}")
    assert cand.status.name == "UNAVAILABLE"
    cfapp.carry.carry(target, [cand])
    assert cfapp.carry.check_waitlist(target) == []
    cf.add_file(CLOTH, "16.0.0", ["26.3"], ["fabric"])
    ready = cfapp.carry.check_waitlist(target)
    assert [c.title for c in ready] == ["Cloth Config API"]


# ---- the GUI --------------------------------------------------------------------------------------------------
def _qapp():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _settle(win, timeout=10):
    import time
    q, end = _qapp(), time.time() + timeout
    while time.time() < end:
        q.processEvents()
        if not win.runner.active:
            q.processEvents()
            return
        time.sleep(0.01)
    raise AssertionError("background work didn't finish")


def _browser(app, monkeypatch, gv="26.2"):
    _qapp()
    from PySide6.QtWidgets import QMessageBox
    from craftd.gui.browser import BrowseModsDialog
    from craftd.gui.main_window import MainWindow
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
    inst = app.manager.create("T", gv, "fabric")
    win = MainWindow(app)
    _settle(win)
    dlg = BrowseModsDialog(app, win.runner, inst, win)
    dlg.resize(1000, 700)
    dlg.show()
    _settle(win)
    return win, inst, dlg


def _titles(dlg):
    from craftd.gui.browser import HIT_ROLE
    return [dlg.list.item(i).data(HIT_ROLE)["title"] for i in range(dlg.list.count())]


def test_browser_switches_to_curseforge(cfapp, cf, monkeypatch):
    win, inst, dlg = _browser(cfapp, monkeypatch)
    assert dlg.source_row.isVisible() and "Sodium" in _titles(dlg)
    dlg.source_btns["curseforge"].click()
    _settle(win)
    assert dlg.source == "curseforge" and "CurseForge" in dlg.search.placeholderText()
    assert _titles(dlg)[0] == "Just Enough Items" and "Sodium" not in _titles(dlg)
    dlg.list.setCurrentRow(0)
    _settle(win)
    assert dlg.detail.link_btn.text() == "CurseForge ↗" and "Just Enough Items" in dlg.detail.body.toPlainText()
    assert "♥" not in dlg.detail.stats.text()
    dlg.toggle_queue(f"cf:{JEI}")
    dlg.source_btns["modrinth"].click()
    _settle(win)
    dlg.toggle_queue("sodium")
    assert dlg.install_btn.text() == "Install 2 mods"  # one queue for both sites
    dlg.install()
    _settle(win)
    names = {p.name for p in inst.mods_dir.iterdir()}
    assert {cf.f["jei"]["fileName"], cf.f["cloth"]["fileName"]} <= names
    assert any(n.startswith("sodium") for n in names)


def test_browser_category_chip_on_curseforge(cfapp, cf, monkeypatch):
    cf.add_mod(555, "Fast Thing", "fast-thing", category=(6814, "Performance"))
    cf.add_file(555, "1.0", ["26.2"], ["fabric"])
    win, inst, dlg = _browser(cfapp, monkeypatch)
    dlg.set_source("curseforge")
    _settle(win)
    chip = next(b for b in dlg.chip_group.buttons() if b.text() == "Optimization")
    chip.click()
    _settle(win)
    assert _titles(dlg) == ["Fast Thing"]


def test_browser_without_key_has_no_switch(app, monkeypatch):
    win, inst, dlg = _browser(app, monkeypatch)
    assert not dlg.source_row.isVisible()
    dlg.set_source("curseforge")
    assert dlg.source == "modrinth"


def test_resource_packs_can_come_from_curseforge_too(cfapp, monkeypatch):  # since 1.9.0 (test_192.py)
    win, inst, dlg = _browser(cfapp, monkeypatch)
    dlg.set_source("curseforge")
    _settle(win)
    dlg.kind_tabs.setCurrentIndex(1)
    _settle(win)
    assert dlg.source_row.isVisible() and dlg.searching_curseforge
    assert dlg.search.placeholderText().startswith("Search CurseForge resource packs")
    dlg.close()
    win.close()


def test_blocked_mod_opens_manual_window(cfapp, cf, monkeypatch, tmp_path):
    from craftd.gui import manualdl
    opened = []
    monkeypatch.setattr(manualdl.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(manualdl, "download_folders", lambda: [tmp_path])
    win, inst, dlg = _browser(cfapp, monkeypatch)
    dlg.set_source("curseforge")
    _settle(win)
    dlg.toggle_queue(f"cf:{OPTIFINE_LIKE}")
    dlg.install()
    _settle(win)
    box = dlg._manual_dialog
    assert box.isVisible() and box.close_btn.text() == "Close"
    box.open_all()
    assert opened and "curseforge.com" in opened[0]
    (tmp_path / cf.f["locked"]["fileName"]).write_bytes(cf.blobs[_url(cf, cf.f["locked"])])
    box.scan()
    assert (inst.mods_dir / cf.f["locked"]["fileName"]).is_file()
    assert box.close_btn.text() == "Done" and box.status[0].text() == "✓ Added"


def test_mods_tab_shows_curseforge(cfapp, cf, monkeypatch):
    _qapp()
    from craftd.gui.main_window import MainWindow
    inst = cfapp.manager.create("T", "26.2", "fabric")
    place_cf(cf, "jei", inst.mods_dir)
    win = MainWindow(cfapp)
    _settle(win)
    tab = win.mods_tab
    mod = next(m for m in tab.mods if m.on_curseforge)
    actions = [a.text() for a in tab.mod_menu([mod]).actions() if a.text()]
    assert "View on CurseForge ↗" in actions and "Change Version…" in actions
    assert tab.add_btn.text() == "Add Mods…"


# ---- CurseForge modpacks ----------------------------------------------------------------------------------------
PACK = 777001


def cf_pack_bytes(cf, files, version="1.0", game="26.2", loader="fabric-0.17.2", overrides=None,
                  folder="overrides", optional=()):
    manifest = {"minecraft": {"version": game, "modLoaders": [{"id": loader, "primary": True}]},
                "manifestType": "minecraftModpack", "manifestVersion": 1, "name": "Cozy Pack", "version": version,
                "author": "packmaker", "overrides": folder,
                "files": [{"projectID": cf.files_db[f["id"]]["modId"], "fileID": f["id"], "required": True}
                          for f in files] + [{"projectID": f["modId"], "fileID": f["id"], "required": False}
                                             for f in optional]}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("modlist.html", "<ul></ul>")
        for rel, data in (overrides or {}).items():
            zf.writestr(f"{folder}/{rel}", data)
    return buf.getvalue()


@pytest.fixture
def cfpacks(cf, tmp_path):
    cf.add_mod(PACK, "Cozy Pack", "cozy-pack", class_id=4471, author="packmaker")
    one = cf_pack_bytes(cf, [cf.f["jei"], cf.f["cloth"]], "1.0", overrides={"config/jei.toml": "a=1",
                                                                            "options.txt": "fov:70"},
                        optional=[cf.f["jei_beta"]])
    newer_cloth = cf.add_file(CLOTH, "15.1.0", ["26.2"], ["fabric"])
    two = cf_pack_bytes(cf, [cf.f["jei"], newer_cloth, cf.f["locked"]], "2.0",
                        overrides={"config/jei.toml": "a=2", "options.txt": "fov:70"})
    v1 = cf.add_file(PACK, "1.0", ["26.2"], [], content=one, file_name="Cozy-Pack-1.0.zip")
    v2 = cf.add_file(PACK, "2.0", ["26.2"], [], content=two, file_name="Cozy-Pack-2.0.zip")
    cf.changelogs[v2["id"]] = "<p>Swapped in <b>Fancy Locked Mod</b></p>"
    p1 = tmp_path / "Cozy-Pack-1.0.zip"
    p1.write_bytes(one)
    return {"one": one, "two": two, "v1": v1, "v2": v2, "p1": p1, "cloth2": newer_cloth}


def test_cf_manifest_reading(cfapp, cf, cfpacks):
    from craftd import cfpack, mrpack
    assert cfpack.is_cf_pack(cfpacks["p1"]) and not mrpack.is_mrpack(cfpacks["p1"])
    index = mrpack.open_index(cfapp.client, cfpacks["p1"])
    assert (index.name, index.version, index.game_version, index.loader, index.loader_version) == \
        ("Cozy Pack", "1.0", "26.2", "fabric", "0.17.2")
    assert sorted(f.path for f in index.files) == sorted(f"mods/{cf.f[k]['fileName']}" for k in ("jei", "cloth"))
    assert all(f.url and f.sha1 for f in index.files)  # the optional beta is left out
    assert cfpack.loader_of({"minecraft": {"modLoaders": [{"id": "neoforge-21.1.77"}]}}) == ("neoforge", "21.1.77")
    with pytest.raises(mrpack.PackError, match="can't run"):
        cfpack.loader_of({"minecraft": {"modLoaders": [{"id": "rift-1.0"}]}})


def test_cf_pack_needs_a_key(app, cf, cfpacks):
    from craftd import mrpack
    with pytest.raises(mrpack.PackError, match="no CurseForge key"):
        mrpack.open_index(app.client, cfpacks["p1"])


def test_cf_pack_paths_cant_escape(cfapp, cf, tmp_path):
    from craftd import mrpack
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"manifestType": "minecraftModpack", "overrides": "../evil",
                                                 "minecraft": {"version": "26.2", "modLoaders": []}, "files": []}))
        zf.writestr("overrides/../../escape.txt", "x")
    with pytest.raises(mrpack.PackError, match="isn't allowed"):  # a bad folder name falls back to overrides/,
        with zipfile.ZipFile(bad) as zf:                          # and every path in it is still checked
            mrpack.override_entries(zf)


def test_install_cf_pack(cfapp, cf, cfpacks):
    from craftd import mrpack, packupdate
    manual = []
    inst = mrpack.install(cfapp.manager, cfapp.client, cfpacks["p1"], manual=manual)
    assert inst.loader == "fabric" and inst.loader_version == "0.17.2" and inst.game_version == "26.2"
    names = {p.name for p in inst.mods_dir.iterdir()}
    assert names == {cf.f["jei"]["fileName"], cf.f["cloth"]["fileName"]} and not manual
    assert (inst.game_dir / "config" / "jei.toml").read_text() == "a=1"
    assert not (inst.game_dir / "modlist.html").exists()
    rec = packupdate.load_record(inst)
    assert rec.project_id == f"cf:{PACK}" and rec.version_id == f"cf:f{cfpacks['v1']['id']}"
    assert set(rec.overrides) == {"config/jei.toml", "options.txt"}


def test_update_cf_pack(cfapp, cf, cfpacks):
    from craftd import mrpack, packupdate
    inst = mrpack.install(cfapp.manager, cfapp.client, cfpacks["p1"])
    rec = packupdate.load_record(inst)
    newer, installed = packupdate.newer_versions(cfapp.client, rec)
    assert installed["id"] == f"cf:f{cfpacks['v1']['id']}" and [v["id"] for v in newer] == [f"cf:f{cfpacks['v2']['id']}"]
    log = packupdate.changelog(newer, newer[0], cfapp.client)
    assert "Fancy Locked Mod" in log and "<b>" not in log
    pack = packupdate.download_pack(cfapp.client, newer[0], cfapp.home / "cache" / "modpacks")
    up = packupdate.plan(inst, rec, pack, cfapp.client)
    assert up.updated and any(cf.f["locked"]["fileName"] == a for a in up.added)
    inst = packupdate.apply(inst, rec, up, cfapp.client, cfapp.manager, newer[0])
    names = {p.name for p in inst.mods_dir.iterdir()}
    assert cfpacks["cloth2"]["fileName"] in names and cf.f["cloth"]["fileName"] not in names
    assert cf.f["locked"]["fileName"] not in names  # blocked: the user downloads it
    assert [m.filename for m in up.manual] == [cf.f["locked"]["fileName"]]
    assert (inst.game_dir / "config" / "jei.toml").read_text() == "a=2"
    assert packupdate.load_record(inst).version_id == f"cf:f{cfpacks['v2']['id']}"


def test_cf_pack_with_blocked_mod_lists_it(cfapp, cf, tmp_path):
    from craftd import mrpack
    pack = tmp_path / "locked.zip"
    pack.write_bytes(cf_pack_bytes(cf, [cf.f["jei"], cf.f["locked"]]))
    manual = []
    inst = mrpack.install(cfapp.manager, cfapp.client, pack, manual=manual)
    assert [m.filename for m in manual] == [cf.f["locked"]["fileName"]]
    assert manual[0].folder == inst.mods_dir and "curseforge.com" in manual[0].page_url
    assert manual[0].title == "Fancy Locked Mod"


def test_dropped_cf_zip_hint(cf):
    from craftd.dropped import Dropped
    from craftd.gui.dropzone import hint
    d = [Dropped(Path("x.zip"), "curseforge")]
    assert hint(d, None, curseforge=True) == ("Drop to install this CurseForge modpack as a new instance", True)
    assert hint(d, None, curseforge=False)[1] is False


def test_browse_modpacks_curseforge(cfapp, cf, cfpacks, monkeypatch):
    _qapp()
    from craftd.gui.main_window import MainWindow
    from craftd.gui.modpacks import ModpacksDialog
    win = MainWindow(cfapp)
    _settle(win)
    dlg = ModpacksDialog(cfapp, win.runner, win)
    dlg.show()
    _settle(win)
    assert dlg.source_row.isVisible()
    dlg.set_source("curseforge")
    _settle(win)
    assert dlg.list.count() == 1 and "Cozy Pack" in dlg.list.item(0).text()
    assert dlg.link_btn.text() == "View on CurseForge ↗"
    dlg.list.setCurrentRow(0)
    _settle(win)
    assert dlg.shown_versions and dlg.shown_versions[0]["id"] == f"cf:f{cfpacks['v2']['id']}"


# ---- speed-ups (1.7.0) ------------------------------------------------------------------------------------------
def _age(path, seconds=60):
    """Make a file look written a while ago (so size + modified time can be trusted)."""
    import os
    import time
    t = time.time() - seconds
    os.utime(path, (t, t))


def test_fingerprint_python_and_compiled_agree():
    import os
    from craftd.curseforge import _murmur2_python, _fast_murmur2
    data = os.urandom(100_003).translate(None, bytes([9, 10, 13, 32]))
    if _fast_murmur2 is None:
        pytest.skip("murmurhash2 isn't installed")
    for chunk in (b"", b"a", b"ab", b"abc", b"abcd", data):
        assert _murmur2_python(chunk) == _fast_murmur2(chunk, 1)


def test_rescan_hashes_only_changed_jars(cfapp, fake, monkeypatch):
    from craftd import mods as modlib
    inst = cfapp.manager.create("Speed", "26.2", "fabric")
    fake.place(fake.v["sodium262"], inst.mods_dir)
    other = inst.mods_dir / "private.jar"
    other.write_bytes(make_jar("private", "Private", "1.0"))
    for p in inst.mods_dir.iterdir():
        _age(p)
    cfapp.scanner.scan(inst)
    calls = []
    real = modlib.sha1_file
    monkeypatch.setattr(modlib, "sha1_file", lambda p: calls.append(p.name) or real(p))
    cfapp.scanner.scan(inst)
    assert calls == []  # nothing changed: nothing hashed
    other.write_bytes(make_jar("private", "Private Two", "2.0"))  # changed (and fresh: never trusted yet)
    mods = {m.filename: m for m in cfapp.scanner.scan(inst)}
    assert calls == ["private.jar"] and mods["private.jar"].title == "Private Two"
    other.write_bytes(make_jar("private", "Private Six", "6.0"))  # same size, same instant: still caught
    mods = {m.filename: m for m in cfapp.scanner.scan(inst)}
    assert mods["private.jar"].title == "Private Six"


def test_file_cache_survives_restart_and_forgets_deleted(cfapp, fake, tmp_path):
    from craftd.mods import HashCache
    inst = cfapp.manager.create("Speed", "26.2", "fabric")
    jar = fake.place(fake.v["sodium262"], inst.mods_dir)
    _age(jar)
    cfapp.scanner.scan(inst)
    again = HashCache(cfapp.cache.path)
    assert str(jar) in again.files and again.files[str(jar)]["sha1"]
    jar.unlink()
    cfapp.scanner.scan(inst)
    assert str(jar) not in HashCache(cfapp.cache.path).files


def test_game_files_not_hashed_again(tmp_path, monkeypatch):
    from craftd import gamefiles
    g = gamefiles.GameFiles(tmp_path / "game", reuse_roots=[])
    lib = tmp_path / "game" / "libraries" / "x.jar"
    lib.parent.mkdir(parents=True)
    lib.write_bytes(b"library bytes")
    _age(lib)
    sha = g.sha1_of(lib)
    g.save_checked()
    calls = []
    real = gamefiles._sha1
    monkeypatch.setattr(gamefiles, "_sha1", lambda p: calls.append(p) or real(p))
    g2 = gamefiles.GameFiles(tmp_path / "game", reuse_roots=[])
    assert g2.sha1_of(lib) == sha and calls == []
    lib.write_bytes(b"changed library!!")
    assert g2.sha1_of(lib) != sha and len(calls) == 1


def test_curseforge_updates_in_few_requests(cfapp, cf):
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    newest = set()
    for i in range(12):
        cf.add_mod(8000 + i, f"Many {i}", f"many-{i}")
        old = cf.add_file(8000 + i, "1.0", ["26.2"], ["fabric"])
        newest.add(f"cf:f{cf.add_file(8000 + i, '2.0', ['26.2'], ['fabric'])['id']}")
        fid = old["id"]
        (inst.mods_dir / old["fileName"]).write_bytes(
            cf.blobs[f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{old['fileName']}"])
    mods = cfapp.scanner.scan(inst)
    cf.calls.clear()
    updates = cfapp.installer.check_updates(inst, mods)
    assert {v["id"] for v in updates.values()} == newest
    assert len(cf.calls) <= 3  # the mods' latest files, then those files: not one request per mod


def test_instance_list_sees_edits(cfapp):
    inst = cfapp.manager.create("Old name", "26.2", "fabric")
    cfapp.manager.list()
    cfapp.manager.rename(inst, "New name")
    assert "New name" in [i.name for i in cfapp.manager.list()]


def test_icons_are_made_once(tmp_path):
    _qapp()
    from PySide6.QtGui import QImage
    from craftd.gui import grid
    pic = tmp_path / "icon.png"
    img = QImage(8, 8, QImage.Format.Format_ARGB32)
    img.fill(0xFF00FF00)
    img.save(str(pic))
    a, b = grid.icon_from_file(pic, 48), grid.icon_from_file(pic, 48)
    assert a is b and not a.isNull()
    img.fill(0xFFFF0000)
    img.save(str(pic))
    import os
    os.utime(pic, ns=(os.stat(pic).st_atime_ns, os.stat(pic).st_mtime_ns + 5_000_000))
    assert grid.icon_from_file(pic, 48) is not a  # a new picture: made again


# ---- CurseForge's download servers want the key (since July 2026) --------------------------------------------
def test_curseforge_downloads_send_the_key(cfapp, cf, fake):
    inst = cfapp.manager.create("CF", "26.2", "fabric")
    cfapp.installer.install_projects(inst, [f"cf:{JEI}", "sodium"])
    sent = fake.download_headers
    cf_urls = [u for u in sent if "forgecdn.net" in u]
    assert cf_urls and all(sent[u].get("x-api-key") == "test-key" for u in cf_urls)
    assert all("x-api-key" not in h for u, h in sent.items() if "forgecdn.net" not in u)  # never to Modrinth


def test_key_never_follows_a_redirect_to_another_site(tmp_path):
    from craftd.modrinth import ModrinthClient

    class Resp:
        def __init__(self, status, location=None, body=b""):
            self.status_code, self.body = status, body
            self.headers = {"Location": location} if location else {"Content-Length": str(len(body))}

        def raise_for_status(self):
            pass

        def iter_content(self, _n):
            yield self.body

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    seen = []

    class Session:
        headers = {}

        def get(self, url, headers=None, **kw):
            seen.append((url, dict(headers or {})))
            if "edge.forgecdn.net" in url:
                return Resp(302, "https://mediafilez.forgecdn.net/files/1/2/a.jar")
            if "mediafilez" in url:
                return Resp(302, "https://elsewhere.example.com/a.jar")
            return Resp(200, body=b"jar bytes")

    client = ModrinthClient(session=Session())
    client.download("https://edge.forgecdn.net/files/1/2/a.jar", tmp_path / "a.jar",
                    headers={"x-api-key": "secret"}, header_hosts=("forgecdn.net",))
    assert (tmp_path / "a.jar").read_bytes() == b"jar bytes"
    assert [h.get("x-api-key") for _u, h in seen] == ["secret", "secret", None]
