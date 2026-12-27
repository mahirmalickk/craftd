"""1.7.1: CurseForge modpacks show their own logo in the Instances area."""

import pytest

from test_140 import center_color, png
from test_170 import PACK, _qapp, _settle, cf, cf_pack_bytes, cfapp, cfpacks  # noqa: F401  (fixtures)

LOGO = "https://media.forgecdn.net/avatars/thumbnails/1/2/256/256/cozy.png"


@pytest.fixture
def logo(cf, cfpacks):  # noqa: F811
    cf.mods_db[PACK]["logo"] = {"thumbnailUrl": LOGO, "url": LOGO}
    cf.blobs[LOGO] = png("#ff0000")
    return LOGO


def no_fingerprints(cf):  # noqa: F811
    """CurseForge not recognizing modpack zips by fingerprint."""
    real = cf.request

    def request(method, url, **kw):
        if "/v1/fingerprints/" in url:
            kw = {**kw, "json": {"fingerprints": []}}
        return real(method, url, **kw)
    cf.request = request


def window(app):
    _qapp()
    from craftd.gui.main_window import MainWindow
    win = MainWindow(app)
    _settle(win)
    return win


def install_like_170(app, pack, known=True):
    """An instance as 1.7.0 left it: a record, no icon, and (known=False) no idea which project it is."""
    from craftd import mrpack, packupdate
    inst = mrpack.install(app.manager, app.client, pack)
    rec = packupdate.load_record(inst)
    if not known:
        rec.project_id = rec.version_id = ""
        packupdate.save_record(inst, rec)
    return inst


def is_red(win, inst):
    return center_color(win.instance_pixmap(inst, 48)) == "#ff0000"


def test_browse_install_sets_the_logo(cfapp, cf, logo, monkeypatch):  # noqa: F811
    from craftd import packupdate
    from craftd.gui.dialogs import ModpackInstallDialog
    from craftd.gui.modpacks import ModpacksDialog
    no_fingerprints(cf)  # Browse Modpacks knows what you picked: nothing has to be recognized
    win = window(cfapp)
    dlg = ModpacksDialog(cfapp, win.runner, win)
    dlg.show()
    _settle(win)
    dlg.set_source("curseforge")
    _settle(win)
    dlg.list.setCurrentRow(0)
    _settle(win)
    monkeypatch.setattr(ModpackInstallDialog, "exec", lambda self: _settle(win))
    cf.calls.clear()
    dlg.install()
    inst = dlg.installed
    assert inst is not None and is_red(win, inst)
    rec = packupdate.load_record(inst)
    assert rec.project_id == f"cf:{PACK}" and rec.logo


def test_dropped_zip_is_recognized_without_fingerprints(cfapp, cf, cfpacks, logo, tmp_path):  # noqa: F811
    from craftd import mrpack, packupdate
    no_fingerprints(cf)
    inst = mrpack.install(cfapp.manager, cfapp.client, cfpacks["p1"])
    rec = packupdate.load_record(inst)
    assert rec.project_id == f"cf:{PACK}" and rec.version_id == f"cf:f{cfpacks['v1']['id']}"
    found = mrpack.find_logo(cfapp.client, cfpacks["p1"], tmp_path / "logos", rec.project_id)
    assert found and found.read_bytes() == png("#ff0000")


def test_same_name_but_different_file_is_not_claimed(cfapp, cf, cfpacks, logo, tmp_path):  # noqa: F811
    from craftd import mrpack, packupdate
    mine = tmp_path / "mine.zip"  # my own pack that happens to be called Cozy Pack too
    mine.write_bytes(cf_pack_bytes(cf, [cf.f["jei"]], "9.9"))
    inst = mrpack.install(cfapp.manager, cfapp.client, mine)
    assert packupdate.load_record(inst).project_id == ""


def test_installed_packs_get_their_logo_at_start(cfapp, cf, cfpacks, logo):  # noqa: F811
    from craftd import packupdate
    inst = install_like_170(cfapp, cfpacks["p1"])
    win = window(cfapp)
    assert is_red(win, inst) and packupdate.load_record(inst).logo
    win.reset_icon("instance", inst.id)  # Reset Icon stays reset
    assert not is_red(window(cfapp), inst)


def test_unknown_pack_is_found_from_the_download_cache(cfapp, cf, cfpacks, logo):  # noqa: F811
    from craftd import packupdate
    inst = install_like_170(cfapp, cfpacks["p1"], known=False)
    no_fingerprints(cf)
    cache = cfapp.home / "cache" / "modpacks"
    cache.mkdir(parents=True)
    (cache / "Cozy-Pack-1.0.zip").write_bytes(cfpacks["one"])
    (cache / "broken.zip").write_bytes(b"not a zip")
    assert is_red(window(cfapp), inst)
    assert packupdate.load_record(inst).project_id == f"cf:{PACK}"  # so Update Modpack works too


def test_own_icon_is_kept(cfapp, cf, cfpacks, logo, tmp_path):  # noqa: F811
    inst = install_like_170(cfapp, cfpacks["p1"])
    own = tmp_path / "own.png"
    own.write_bytes(png("#0000ff"))
    cfapp.folders.set_instance_icon(inst.id, own)
    assert center_color(window(cfapp).instance_pixmap(inst, 48)) == "#0000ff"


def test_offline_tries_again_next_start(cfapp, cf, cfpacks, logo, caplog):  # noqa: F811
    inst = install_like_170(cfapp, cfpacks["p1"])
    cf.online = False
    assert not is_red(window(cfapp), inst)
    assert "Couldn't get the logo for Cozy Pack" in caplog.text  # in craftd.log, not a popup
    cf.online = True
    assert is_red(window(cfapp), inst)


def test_pack_without_a_logo_is_asked_once(cfapp, cf, cfpacks):  # noqa: F811
    inst = install_like_170(cfapp, cfpacks["p1"])
    window(cfapp)
    cf.calls.clear()
    assert not is_red(window(cfapp), inst)
    assert not any(c[1] == f"/v1/mods/{PACK}" for c in cf.calls)


def test_logos_never_get_the_key(cfapp, cf, cfpacks, logo, fake):  # noqa: F811
    install_like_170(cfapp, cfpacks["p1"])
    window(cfapp)
    assert "x-api-key" not in fake.download_headers[LOGO]


def test_updating_keeps_the_logo_settled(cfapp, cf, cfpacks, logo):  # noqa: F811
    from craftd import packupdate
    inst = install_like_170(cfapp, cfpacks["p1"])
    packupdate.logo_done(inst)
    rec = packupdate.load_record(inst)
    newer, _installed = packupdate.newer_versions(cfapp.client, rec)
    pack = packupdate.download_pack(cfapp.client, newer[0], cfapp.home / "cache" / "modpacks")
    up = packupdate.plan(inst, rec, pack, cfapp.client)
    inst = packupdate.apply(inst, rec, up, cfapp.client, cfapp.manager, newer[0])
    assert packupdate.load_record(inst).logo


def test_copy_keeps_the_logo(cfapp, cf, cfpacks, logo, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QInputDialog
    inst = install_like_170(cfapp, cfpacks["p1"])
    win = window(cfapp)
    win.refresh_instances(select_id=inst.id)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("The Copy", True))
    win.copy_instance()
    _settle(win)
    copy = next(i for i in cfapp.manager.list() if i.name == "The Copy")
    assert is_red(win, copy)
