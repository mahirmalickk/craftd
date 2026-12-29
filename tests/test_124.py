"""1.2.4: movable sidebar, Packs & Shaders (tabs in Add from Modrinth + a Packs & Shaders tab)."""

import io
import json
import os
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from craftd import packs as packlib  # noqa: E402
from craftd.gui.browser import HIT_ROLE, BrowseModsDialog  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.gui.sidebar import STONE_FACE, smooth_stone_image  # noqa: E402
from craftd.settings import Settings  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def settle(win, timeout=10):
    q, end = qapp(), time.time() + timeout
    while time.time() < end:
        q.processEvents()
        if not win.runner.active:
            q.processEvents()
            return
        time.sleep(0.01)
    raise AssertionError("background work didn't finish")


def zip_bytes(name: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("pack.mcmeta", json.dumps({"pack": {"description": name}}))
    return buf.getvalue()


def add_pack(fake, pid, title, kind, game_versions=("26.3",), loaders=None):
    loaders = loaders or (["iris", "optifine"] if kind == "shader" else ["minecraft"])
    v, _ = fake.add_version(pid, title, "1.0", list(game_versions), loaders, content=zip_bytes(title))
    fake.projects_db[pid]["project_type"] = kind
    f = v["files"][0]
    f["filename"] = f"{title.replace(' ', '')}-1.0.zip"
    return v


@pytest.fixture
def catalog(fake):
    fake.v["comp"] = add_pack(fake, "complementary", "Complementary Reimagined", "shader")
    fake.v["bsl"] = add_pack(fake, "bsl", "BSL Shaders", "shader")
    fake.v["fresh"] = add_pack(fake, "fresh", "Fresh Animations", "resourcepack")
    fake.v["faithful"] = add_pack(fake, "faithful", "Faithful 32x", "resourcepack")
    fake.v["iris"], _ = fake.add_version("iris", "Iris Shaders", "1.9+26.3", ["26.3"], ["fabric", "neoforge"],
                                         deps=("sodium",))
    fake.v["oculus"], _ = fake.add_version("oculus", "Oculus", "1.8", ["1.20.1"], ["forge"])
    return fake


# ---- movable sidebar --------------------------------------------------------------------------------
def test_sidebar_side_setting_is_saved_and_checked(tmp_path):
    s = Settings()
    assert s.sidebar_side == "left"
    s.sidebar_side = "right"
    s.save(tmp_path)
    assert Settings.load(tmp_path).sidebar_side == "right"
    (tmp_path / "settings.json").write_text(json.dumps({"sidebar_side": "middle"}))
    assert Settings.load(tmp_path).sidebar_side == "left"


def test_grip_is_smooth_stone():
    img = smooth_stone_image()
    assert img.width() == img.height() == 16
    assert img.pixelColor(8, 13).name() == STONE_FACE  # the face is smooth stone gray
    assert img.pixelColor(0, 0).name() == "#7f7f7f"     # with a darker edge


def _mouse(widget, kind, pos, buttons):
    event = QMouseEvent(kind, QPointF(pos), QPointF(widget.mapToGlobal(pos)), Qt.MouseButton.LeftButton,
                        buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def test_drag_the_grip_to_move_the_sidebar(app):
    qapp()
    app.manager.create("A", "26.3", "fabric")
    win = MainWindow(app)
    win.resize(1100, 700)
    win.show()
    settle(win)
    assert win.splitter.indexOf(win.sidebar) == 0
    grip = win.grip
    held = Qt.MouseButton.LeftButton
    start = QPoint(5, 5)
    right = grip.mapFrom(win, QPoint(win.width() - 60, 300))
    _mouse(grip, QEvent.Type.MouseButtonPress, start, held)
    _mouse(grip, QEvent.Type.MouseMove, right, held)
    assert grip.dragging and grip.overlay.isVisible() and grip.overlay.hot  # the right side lights up
    _mouse(grip, QEvent.Type.MouseButtonRelease, right, Qt.MouseButton.NoButton)
    assert not grip.overlay.isVisible()
    assert win.sidebar_side == "right" and win.splitter.indexOf(win.sidebar) == 1
    assert win.sidebar.width() < win.stack.width()  # kept its width instead of taking half the window
    assert Settings.load(app.home).sidebar_side == "right"  # remembered

    # letting go on the same side moves nothing
    _mouse(grip, QEvent.Type.MouseButtonPress, start, held)
    _mouse(grip, QEvent.Type.MouseMove, grip.mapFrom(win, QPoint(win.width() - 40, 200)), held)
    assert not grip.overlay.hot
    _mouse(grip, QEvent.Type.MouseButtonRelease, grip.mapFrom(win, QPoint(win.width() - 40, 200)),
           Qt.MouseButton.NoButton)
    assert win.sidebar_side == "right"

    # a click without dragging doesn't move it either
    _mouse(grip, QEvent.Type.MouseButtonPress, start, held)
    _mouse(grip, QEvent.Type.MouseButtonRelease, start, Qt.MouseButton.NoButton)
    assert win.sidebar_side == "right"


def test_sidebar_side_from_settings_and_appearance_page(app):
    from craftd.gui.dialogs import SettingsDialog
    qapp()
    app.settings.sidebar_side = "right"
    win = MainWindow(app)
    assert win.splitter.indexOf(win.sidebar) == 1
    dlg = SettingsDialog(app, win.themer, win, page="Appearance")
    assert dlg.sidebar_side.currentData() == "right"
    dlg.sidebar_side.setCurrentIndex(dlg.sidebar_side.findData("left"))
    dlg._save()
    win.set_sidebar_side(app.settings.sidebar_side, save=False)  # what open_settings does after Save
    assert app.settings.sidebar_side == "left" and win.splitter.indexOf(win.sidebar) == 0
    assert Settings.load(app.home).sidebar_side == "left"


# ---- packs core -----------------------------------------------------------------------------------------
def test_installed_add_and_remove_packs(app, tmp_path):
    inst = app.manager.create("P", "26.3", "fabric")
    assert packlib.installed(inst, packlib.SHADERS) == []
    src = tmp_path / "Cool Shader.zip"
    src.write_bytes(zip_bytes("x"))
    (tmp_path / "notes.txt").write_text("hi")
    added, skipped = packlib.add_files(inst, packlib.SHADERS, [src, tmp_path / "notes.txt"])
    assert added == ["Cool Shader.zip"] and "not a .zip" in skipped[0]
    assert packlib.add_files(inst, packlib.SHADERS, [src])[1] == ["Cool Shader.zip (already there)"]
    unzipped = inst.game_dir / "shaderpacks" / "Unzipped"
    (unzipped / "shaders").mkdir(parents=True)
    (unzipped / "shaders" / "a.fsh").write_text("void main(){}")
    items = packlib.installed(inst, packlib.SHADERS)
    assert [p.name for p in items] == ["Cool Shader", "Unzipped"] and items[1].is_folder and items[0].size > 0
    for p in items:
        packlib.remove(p)
    assert packlib.installed(inst, packlib.SHADERS) == []


def test_pack_installer_downloads_into_the_right_folders(app, catalog):
    inst = app.manager.create("P", "26.3", "fabric")
    report = app.packs.install(inst, packlib.SHADERS, {"complementary": None}, {"complementary": "Complementary"})
    assert report.installed == ["Complementary 1.0"]
    assert (inst.game_dir / "shaderpacks" / "ComplementaryReimagined-1.0.zip").is_file()
    report = app.packs.install(inst, packlib.RESOURCE_PACKS, {"fresh": catalog.v["fresh"]}, {})
    assert (inst.game_dir / "resourcepacks" / "FreshAnimations-1.0.zip").is_file()
    assert app.packs.install(inst, packlib.SHADERS, {"complementary": None}, {}).skipped == ["complementary"]
    assert app.packs.installed_ids(inst, packlib.SHADERS) == {"complementary"}
    old = app.manager.create("Old", "1.20.1", "fabric")
    assert "no build for Minecraft 1.20.1" in app.packs.install(old, packlib.SHADERS, {"bsl": None}, {}).failed[0]


def test_shader_mod_iris_with_sodium_or_oculus_on_forge(app, catalog):
    inst = app.manager.create("F", "26.3", "fabric")
    assert not packlib.has_shader_mod(app.scanner.scan(inst))
    app.installer.auto_dependencies = False  # Iris always brings Sodium, whatever the setting
    report = packlib.PackInstaller.install_shader_mod(app.installer, inst)
    assert any(i.startswith("Iris") for i in report.installed) and any(i.startswith("Sodium") for i in report.installed)
    assert app.installer.auto_dependencies is False  # the setting is put back
    assert packlib.has_shader_mod(app.scanner.scan(inst))
    forge = app.manager.create("Forge", "1.20.1", "forge")
    assert packlib.shader_mod_name(forge) == "Oculus"
    report = packlib.PackInstaller.install_shader_mod(app.installer, forge)
    assert report.installed == ["Oculus 1.8"]
    none = app.manager.create("N", "26.2", "quilt")
    assert "no build for" in packlib.PackInstaller.install_shader_mod(app.installer, none).failed[0]


# ---- the Add from Modrinth tabs ------------------------------------------------------------------------------
def open_browser(app, monkeypatch, kind="mod", loader="fabric", gv="26.3"):
    qapp()
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
    inst = app.manager.create("T", gv, loader)
    win = MainWindow(app)
    settle(win)
    dlg = BrowseModsDialog(app, win.runner, inst, win, kind=kind)
    dlg.resize(1000, 700)
    dlg.show()
    settle(win)
    return win, inst, dlg


def titles(dlg):
    return [dlg.list.item(i).data(HIT_ROLE)["title"] for i in range(dlg.list.count())]


def test_shaders_tab_offers_iris_and_installs_into_shaderpacks(app, catalog, monkeypatch):
    win, inst, dlg = open_browser(app, monkeypatch, kind="shader")
    assert dlg.kind_tabs.tabText(dlg.kind_tabs.currentIndex()) == "Shaders"
    assert sorted(titles(dlg)) == ["BSL Shaders", "Complementary Reimagined"]  # shaders only, no mods
    assert dlg.title_label.text() == "Add shaders"
    assert [b.text() for b in dlg.chip_group.buttons()][:3] == ["All", "Realistic", "Semi-realistic"]
    assert dlg.notice.isVisible() and dlg.notice_btn.text() == "Also Install Iris + Sodium"
    dlg.toggle_queue("complementary")
    assert dlg.install_btn.text() == "Install 1 shader" and "shaderpacks" in dlg.queue_hint.fullText()
    dlg.install()
    settle(win)
    assert (inst.game_dir / "shaderpacks" / "ComplementaryReimagined-1.0.zip").is_file()
    assert dlg.packs_changed and not dlg.changed
    assert dlg.state_of("complementary") == "installed"
    dlg.install_shader_mod()
    settle(win)
    assert dlg.changed and dlg.has_shader_mod and "✓ Installed" in dlg.notice_label.text()
    assert {m.mod_id for m in app.scanner.scan(inst)} >= {"iris", "sodium"}


def test_switching_tabs_keeps_separate_queues(app, catalog, monkeypatch):
    win, inst, dlg = open_browser(app, monkeypatch)
    assert "Mod Menu" in titles(dlg) and "BSL Shaders" not in titles(dlg)
    dlg.toggle_queue("modmenu")
    dlg.kind_tabs.setCurrentIndex(1)  # Resource Packs
    settle(win)
    assert dlg.kind == "resourcepack" and sorted(titles(dlg)) == ["Faithful 32x", "Fresh Animations"]
    assert dlg.install_btn.text() == "Install" and not dlg.queue  # its own (empty) queue
    assert "16x" in [b.text() for b in dlg.chip_group.buttons()]
    assert not dlg.notice.isVisible()  # the Iris offer is only on the Shaders tab
    dlg.kind_tabs.setCurrentIndex(0)
    settle(win)
    assert dlg.queue == {"modmenu": None} and dlg.install_btn.text() == "Install 1 mod"


def test_vanilla_opens_on_resource_packs_and_cant_pick_mods(app, catalog, monkeypatch):
    win, inst, dlg = open_browser(app, monkeypatch, kind="mod", loader="vanilla")
    assert dlg.kind == "resourcepack" and not dlg.kind_tabs.isTabEnabled(0)
    dlg.kind_tabs.setCurrentIndex(2)
    settle(win)
    assert dlg.notice.isVisible() and not dlg.notice_btn.isVisible()  # explains, nothing to install


# ---- the Packs & Shaders tab -----------------------------------------------------------------------------------
def test_packs_tab_lists_removes_and_offers_iris(app, catalog, monkeypatch):
    qapp()
    inst = app.manager.create("Tab", "26.3", "fabric")
    (inst.game_dir / "resourcepacks").mkdir(parents=True)
    (inst.game_dir / "resourcepacks" / "Faithful.zip").write_bytes(zip_bytes("f"))
    (inst.game_dir / "shaderpacks").mkdir(parents=True)
    (inst.game_dir / "shaderpacks" / "BSL.zip").write_bytes(zip_bytes("b"))
    win = MainWindow(app)
    win.resize(1100, 760)
    win.show()
    win.refresh_instances(select_id=inst.id)
    settle(win)
    tab = win.packs_tab
    assert [win.tabs.tabText(i).replace("&&", "&") for i in range(win.tabs.count())][:2] == ["Mods", "Packs & Shaders"]
    assert tab.resourcepacks.count.text() == ""  # nothing is read before the tab is opened (1.9.1)
    win.tabs.setCurrentWidget(tab)
    settle(win)
    assert tab.resourcepacks.count.text() == "1 resource pack" and tab.shaders.count.text() == "1 shader"
    assert not tab.iris.isHidden() and tab.iris_btn.text() == "Add Iris + Sodium"
    tab.shaders.table.set_checked([0], True)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    tab.shaders._remove()
    settle(win)
    assert not (inst.game_dir / "shaderpacks" / "BSL.zip").exists() and tab.shaders.count.text() == "0 shaders"
    tab.install_shader_mod()
    settle(win)
    assert tab.iris.isHidden()  # Iris is there now
    assert any(m.mod_id == "iris" for m in win.mods_tab.mods)  # and the Mods tab shows it


def test_picking_a_queued_mod_doesnt_move_the_list(app, monkeypatch):
    """Bug (1.2.4): selecting a queued mod showed "Remove from queue", which widened the details panel and
    squeezed the list, so the + Add button moved out from under the mouse and the first click missed."""
    win, inst, dlg = open_browser(app, monkeypatch)
    dlg.resize(1077, 733)
    settle(win)
    first = dlg.list.item(0).data(HIT_ROLE)["project_id"]
    dlg.toggle_queue(first)
    dlg.list.setCurrentRow(0)
    settle(win)
    sizes = {dlg.list.size().toTuple()}
    for row in (1, 0, 1):
        dlg.list.setCurrentRow(row)
        settle(win)
        qapp().processEvents()
        sizes.add(dlg.list.size().toTuple())
    assert len(sizes) == 1


def test_adding_mods_keeps_the_list_the_same_size(app, monkeypatch):
    """1.2.5 follow-up: every + Add still nudged the list. The empty details panel was narrower than a filled
    one, and the queue text wrapped onto more lines as it grew, making the bar taller."""
    win, inst, dlg = open_browser(app, monkeypatch)
    dlg.resize(1077, 733)
    settle(win)
    sizes = {dlg.list.size().toTuple()}
    for row in range(dlg.list.count()):
        pid = dlg.list.item(row).data(HIT_ROLE)["project_id"]
        dlg.list.setCurrentRow(row)
        dlg.toggle_queue(pid)
        settle(win)
        qapp().processEvents()
        sizes.add(dlg.list.size().toTuple())
    assert dlg.queue and len(sizes) == 1
    assert dlg.queue_label.fullText().endswith(("more", dlg.titles[pid]))
    assert dlg.queue_hint.fullText() == "Anything they require is added automatically."
    dlg.clear_queue()
    qapp().processEvents()
    assert dlg.list.size().toTuple() in sizes
