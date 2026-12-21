"""1.5.0: Skins in Settings (a library, your skin and cape through Mojang's official services) and the 2D editor."""

import base64
import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from craftd import skins  # noqa: E402
from craftd.accounts import Account  # noqa: E402


def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def skin_image(color="#3366cc", slim=False, legacy=False) -> QImage:
    """A skin with every body area filled; a slim one leaves x 54–55 of the arm empty."""
    img = QImage(64, 32 if legacy else 64, QImage.Format.Format_ARGB32)
    img.fill(0)
    for x in range(64):
        for y in range(img.height()):
            in_layout = (y < 16 and 8 <= x < 32) or (y < 16 and 40 <= x < 64) or (16 <= y < 32 and x < 56) or \
                        (y >= 32 and x < 64)
            if in_layout:
                img.setPixelColor(x, y, QColor(color))
    if slim:
        for x in (54, 55):
            for y in range(20, 32):
                img.setPixelColor(x, y, QColor(0, 0, 0, 0))
    return img


def png_of(img: QImage) -> bytes:
    return skins.png_bytes(img)


@pytest.fixture
def signed_in(app):
    acc = Account(uuid="0f1e2d3c4b5a69788796a5b4c3d2e1f0", name="Arkooo", refresh_token="r", mc_token="mc-token-0",
                  mc_expires=time.time() + 86400, skin_url="http://textures.minecraft.net/texture/abc123",
                  skin_variant="CLASSIC")
    app.accounts.add(acc)
    return acc


# ---- images ------------------------------------------------------------------------------------------------
def test_load_checks_size():
    qapp()
    with pytest.raises(skins.SkinError, match="64×64"):
        skins.load_image(png_of(QImage(128, 128, QImage.Format.Format_ARGB32)))
    with pytest.raises(skins.SkinError):
        skins.load_image(b"not a png")


def test_legacy_skins_get_their_left_arm_and_leg():
    qapp()
    old = skin_image("#00aa00", legacy=True)
    old.setPixelColor(44, 20, QColor("#ff0000"))  # right arm, front, top-left pixel
    old.setPixelColor(4, 20, QColor("#0000ff"))  # right leg, front, top-left pixel
    new = skins.load_image(png_of(old))
    assert (new.width(), new.height()) == (64, 64)
    assert new.pixelColor(36 + 3, 52) == QColor("#ff0000")  # left arm front, mirrored: top-right pixel
    assert new.pixelColor(20 + 3, 52) == QColor("#0000ff")  # left leg front, mirrored
    assert new.pixelColor(44, 20) == QColor("#ff0000")  # the original stays


def test_slim_is_recognized():
    qapp()
    assert skins.looks_slim(skin_image(slim=True)) and not skins.looks_slim(skin_image())


# ---- the library -------------------------------------------------------------------------------------------
def test_library_add_rename_duplicate_delete(app, tmp_path):
    qapp()
    lib = app.skins
    a = lib.add(png_of(skin_image(slim=True)), "Knight", source="file")
    assert a.variant == "slim" and lib.path(a).is_file()
    b = lib.add(png_of(skin_image()), "Knight")
    assert b.name == "Knight (2)" and b.variant == "classic"
    with pytest.raises(skins.SkinError):
        lib.rename(b, "knight")
    lib.rename(b, "Wizard")
    c = lib.duplicate(b)
    assert c.name == "Wizard copy" and c.variant == "classic"
    lib.set_variant(c, "slim")
    again = skins.SkinLibrary(app.home)
    assert [(s.name, s.variant) for s in again.skins] == [("Knight", "slim"), ("Wizard", "classic"),
                                                          ("Wizard copy", "slim")]
    lib.delete(a)
    assert not lib.path(a).exists() and [s.name for s in skins.SkinLibrary(app.home).skins] == ["Wizard",
                                                                                                "Wizard copy"]
    out = tmp_path / "wizard.png"
    lib.export(b, out)
    assert skins.load_image(out.read_bytes()).pixelColor(10, 10) == QColor("#3366cc")
    assert lib.find_same(png_of(skin_image())) in (b, c)
    file = tmp_path / "my_cool_skin.png"
    file.write_bytes(png_of(skin_image("#ffffff", legacy=True)))
    d = lib.add_file(file)
    assert d.name == "my cool skin" and lib.image(d).height() == 64  # converted on the way in


def test_minecraft_launcher_saved_skins(tmp_path):
    qapp()
    data = {"customSkins": {
        "skin_1": {"name": "Pirate", "slim": True, "skinImage": "data:image/png;base64,"
                   + base64.b64encode(png_of(skin_image(slim=True))).decode()},
        "skin_2": {"name": "Broken", "skinImage": "data:image/png;base64,AAAA"},
        "skin_3": {"name": "", "slim": False, "skinImage": "data:image/png;base64,"
                   + base64.b64encode(png_of(skin_image(legacy=True))).decode()}}, "version": 1}
    (tmp_path / "launcher_custom_skins.json").write_text(json.dumps(data))
    found = skins.launcher_skins(tmp_path)
    assert [(n, v) for n, _png, v in found] == [("Pirate", "slim"), ("Launcher skin", "classic")]
    assert skins.launcher_skins(None) == [] and skins.launcher_skins(tmp_path / "nope") == []


# ---- your skin and cape ----------------------------------------------------------------------------------
def test_current_profile(app, servers, signed_in):
    prof = app.skin_service.current()
    assert prof.name == "Arkooo" and prof.variant == "classic" and prof.skin_url.endswith("abc123")
    assert [(c.name, c.active) for c in prof.capes] == [("Migrator", True), ("Vanilla", False)]
    assert prof.cape.id == "cape-1"
    assert app.skin_service.current_png(prof).startswith(b"\x89PNG")


def test_use_skin_uploads_it(app, servers, signed_in):
    qapp()
    png = png_of(skin_image("#aa0000", slim=True))
    prof = app.skin_service.use(png, "slim")
    variant, sent = servers.uploads[-1]
    assert variant == "slim" and skins.load_image(sent).pixelColor(10, 10) == QColor("#aa0000")
    assert prof.variant == "slim" and prof.skin_url.endswith("/up1")
    acc = app.accounts.active()
    assert acc.skin_url == prof.skin_url and acc.skin_variant == "SLIM"  # the face icon follows
    assert servers.seen_tokens[-1] == "Bearer mc-token-0"


def test_use_skin_errors(app, servers, signed_in):
    qapp()
    servers.skin_status = 429
    with pytest.raises(skins.SkinError, match="too many"):
        app.skin_service.use(png_of(skin_image()), "classic")
    servers.skin_status = 400
    with pytest.raises(skins.SkinError, match="Could not upload skin"):
        app.skin_service.use(png_of(skin_image()), "classic")


def test_not_signed_in(app):
    with pytest.raises(skins.SkinError, match="Sign in"):
        app.skin_service.current()


def test_capes(app, servers, signed_in):
    assert app.skin_service.set_cape("cape-2").cape.name == "Vanilla"
    assert app.skin_service.set_cape(None).cape is None
    assert all(c["state"] == "INACTIVE" for c in servers.capes)


def test_copy_a_players_skin(app, servers, signed_in):
    qapp()
    servers.textures["http://textures.minecraft.net/texture/jeb"] = png_of(skin_image("#00ff00", slim=True))
    name, png, variant = app.skin_service.player("JEB_")
    assert name == "jeb_" and variant == "slim" and skins.load_image(png).pixelColor(10, 10) == QColor("#00ff00")
    with pytest.raises(skins.SkinError, match="no Minecraft player"):
        app.skin_service.player("nobody_here")
    with pytest.raises(skins.SkinError, match="default skin"):
        app.skin_service.player("Notch")
    with pytest.raises(skins.SkinError, match="1–16"):
        app.skin_service.player("not a name!")


# ---- the Skins page ------------------------------------------------------------------------------------
def wait_for(runner, timeout=10):
    end = time.time() + timeout
    while runner.active and time.time() < end:
        qapp().processEvents()
        time.sleep(0.01)
    qapp().processEvents()


@pytest.fixture
def panel(app, servers, signed_in):
    qapp()
    from skin_art import adventurer
    from craftd.gui.skinpage import SkinsPanel
    servers.textures[servers.skin_url] = skins.png_bytes(adventurer())
    p = SkinsPanel(app)
    wait_for(p.runner)
    return p


def test_page_shows_your_skin_and_capes(panel):
    assert panel.who.text() == "ARKOOO'S SKIN" and panel.view.skin is not None and not panel.view.slim
    assert [panel.cape.itemText(i) for i in range(panel.cape.count())] == ["No cape", "Migrator", "Vanilla"]
    assert panel.cape.currentText() == "Migrator" and panel.view.cape is not None
    assert panel.empty.isVisible() is False or not panel.app.skins.skins  # empty note while the library is empty
    panel.grab()


def test_keep_current_then_use_a_library_skin(panel, servers):
    from skin_art import adventurer
    panel.keep_current()
    assert [s.name for s in panel.app.skins.skins] == ["Arkooo's skin"] and panel.in_use == panel.app.skins.skins[0].id
    assert "In use" in panel.list.item(0).text()
    panel.keep_current()  # twice: it's already there
    assert len(panel.app.skins.skins) == 1 and "already" in panel.status.text()
    blue = panel.app.skins.add(adventurer(True, "#2f5fb0"), "Royal Blue")
    panel.fill_library(select=blue.id)
    assert panel.selected() is blue and panel.use_btn.isEnabled() and panel.arms.currentData() == "slim"
    panel.use_selected()
    wait_for(panel.runner)
    variant, png = servers.uploads[-1]
    assert variant == "slim" and png == panel.app.skins.path(blue).read_bytes()
    assert panel.in_use == blue.id and panel.view.slim and "Royal Blue" in panel.status.text()
    assert "In use" in next(panel.list.item(i).text() for i in range(panel.list.count())
                            if panel.list.item(i).data(skins_role()) == blue.id)


def skins_role():
    from craftd.gui.skinpage import SKIN_ROLE
    return SKIN_ROLE


def test_change_cape(panel, servers):
    panel.cape.setCurrentIndex(2)
    panel._cape_chosen(2)
    wait_for(panel.runner)
    wait_for(panel.runner)
    assert [c["state"] for c in servers.capes] == ["INACTIVE", "ACTIVE"] and panel.cape.currentText() == "Vanilla"
    assert panel.status.text() == "Cape: Vanilla."
    panel._cape_chosen(0)
    wait_for(panel.runner)
    wait_for(panel.runner)
    assert all(c["state"] == "INACTIVE" for c in servers.capes) and panel.cape.currentIndex() == 0


def test_add_from_player_and_file(panel, servers, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QInputDialog
    from skin_art import adventurer
    servers.textures["http://textures.minecraft.net/texture/jeb"] = skins.png_bytes(adventurer(True, "#aa33aa"))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("jeb_", True))
    panel.add_from_player()
    wait_for(panel.runner)
    jeb = panel.app.skins.skins[-1]
    assert (jeb.name, jeb.variant, jeb.source) == ("jeb_", "slim", "player:jeb_") and panel.selected() is jeb
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("nobody_here", True))
    panel.add_from_player()
    wait_for(panel.runner)
    assert "no Minecraft player" in panel.status.text()
    good, bad = tmp_path / "Sky Pirate.png", tmp_path / "huge.png"
    good.write_bytes(skins.png_bytes(adventurer(False, "#33aaaa")))
    bad.write_bytes(skins.png_bytes(QImage(10, 10, QImage.Format.Format_ARGB32)))
    warned = []
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(good), str(bad)], ""))
    panel.add_from_file()
    assert [s.name for s in panel.app.skins.skins] == ["jeb_", "Sky Pirate"] and "huge.png" in warned[0]


def test_add_from_the_minecraft_launcher(panel, monkeypatch, tmp_path):
    from skin_art import adventurer
    from craftd import external
    mc = tmp_path / ".minecraft"
    mc.mkdir()
    entry = {"name": "Pirate", "slim": True,
             "skinImage": "data:image/png;base64," + base64.b64encode(skins.png_bytes(adventurer(True))).decode()}
    (mc / "launcher_custom_skins.json").write_text(json.dumps({"customSkins": {"a": entry}}))
    monkeypatch.setattr(external, "default_folder", lambda launcher: mc if launcher == "official" else None)
    panel.fill_library()
    assert panel.launcher_action.isEnabled()
    panel.add_from_launcher()
    assert [(s.name, s.variant, s.source) for s in panel.app.skins.skins] == [("Pirate", "slim", "launcher")]
    panel.add_from_launcher()
    assert len(panel.app.skins.skins) == 1 and "already" in panel.status.text()


def test_library_actions(panel, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
    from skin_art import adventurer
    skin = panel.app.skins.add(adventurer(), "Explorer")
    panel.fill_library(select=skin.id)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Ranger", True))
    panel.rename_selected()
    assert skin.name == "Ranger" and panel.list.item(0).text() == "Ranger"
    panel.arms.setCurrentIndex(1)
    panel._arms_chosen(1)
    assert skin.variant == "slim"
    panel.duplicate_selected()
    assert [s.name for s in panel.app.skins.skins] == ["Ranger", "Ranger copy"]
    out = tmp_path / "out.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    panel.export_selected()
    assert out.read_bytes() == panel.app.skins.path(panel.selected()).read_bytes()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    panel.delete_selected()
    assert [s.name for s in panel.app.skins.skins] == ["Ranger"]


def test_not_signed_in_page(app):
    qapp()
    from craftd.gui.skinpage import SkinsPanel
    p = SkinsPanel(app)
    assert p.who.text() == "NOT SIGNED IN" and p.sign_in_btn.isVisible() is False or not p.sign_in_btn.isHidden()
    assert not p.cape.isEnabled() and "Sign in" in p.status.text()
    from skin_art import adventurer
    s = app.skins.add(adventurer(), "Explorer")
    p.fill_library(select=s.id)
    assert not p.use_btn.isEnabled() and p.edit_btn.isEnabled()  # the library works without signing in


def test_settings_has_a_skins_page(app, servers, signed_in):
    qapp()
    from craftd.gui.dialogs import SettingsDialog
    from craftd.gui.main_window import MainWindow
    win = MainWindow(app)
    dlg = SettingsDialog(app, win.themer, win, page="Skins")
    assert dlg.PAGES[dlg.nav.currentRow()] == "Skins"
    wait_for(dlg.skins_panel.runner)
    assert dlg.skins_panel.shown_for == signed_in.uuid
    app.accounts.remove(signed_in.uuid)
    dlg.nav.setCurrentRow(0)
    dlg.nav.setCurrentRow(dlg.PAGES.index("Skins"))  # signed out meanwhile: the page catches up
    assert dlg.skins_panel.who.text() == "NOT SIGNED IN"


# ---- the editor ------------------------------------------------------------------------------------------
def test_spots_and_mirror():
    from craftd.gui.skineditor import mirrored, spot_map
    classic, slim = spot_map(False), spot_map(True)
    assert len(classic) == 2 * (6 * 64 + (2 * 8 * 12 + 2 * 4 * 12 + 2 * 8 * 4) + 4 * (4 * 4 * 12 + 2 * 16))
    assert (54, 20) in classic and (54, 20) not in slim  # slim arms leave the end of the strip empty
    head_front = classic[(9, 12)]
    assert (head_front.box.part, head_front.face, head_front.i) == ("head", "front", 1)
    assert mirrored(head_front, False) == (14, 12)  # the other eye
    right_arm_front = classic[(44, 25)]
    assert right_arm_front.box.part == "right_arm" and mirrored(right_arm_front, False) == (36 + 3, 52 + 5)
    side = classic[(40, 22)]  # right arm, its outside face
    assert side.face == "right" and mirrored(side, False) == (40 + 3, 52 + 2)  # left arm's outside face
    sleeve = classic[(44, 40)]  # outer layer stays on the outer layer
    assert sleeve.box.layer == "outer" and slim[mirrored(slim[(44, 40)], True)].box.layer == "outer"


@pytest.fixture
def editor(app):
    qapp()
    from skin_art import adventurer
    from craftd.gui.skineditor import SkinEditor
    skin = app.skins.add(adventurer(), "Explorer")
    ed = SkinEditor(app, skin=skin)
    ed.resize(1100, 720)
    return ed


def stroke(ed, *points, color=None):
    if color:
        ed.set_color(QColor(color))
    ed.begin_stroke()
    for t in points:
        ed.put(t, QColor(0, 0, 0, 0) if ed.tool == "eraser" else ed.color)
    ed.end_stroke()


def test_paint_only_on_the_chosen_layer(editor):
    ed = editor
    stroke(ed, (9, 12), (40, 9), (2, 2), color="#ff0000")  # face, hat (outer), outside the body
    assert ed.image.pixelColor(9, 12) == QColor("#ff0000")
    assert ed.image.pixelColor(40, 9).alpha() == 0 and ed.image.pixelColor(2, 2).alpha() == 0
    ed.outer_radio.setChecked(True)
    ed.set_color(QColor(0, 255, 0, 128))
    stroke(ed, (40, 9))
    assert ed.image.pixelColor(40, 9) == QColor(0, 255, 0, 128)  # the outer layer can be see-through
    ed.body_radio.setChecked(True)
    ed.set_color(QColor(0, 0, 255, 128))
    stroke(ed, (10, 12))
    assert ed.image.pixelColor(10, 12) == QColor(0, 0, 255)  # the body can't
    assert ed.dirty and ed.undo_btn.isEnabled() and ed.recent[0] == QColor(0, 0, 255, 128)


def test_mirror_eraser_shade_pick_fill(editor):
    ed = editor
    ed.mirror.setChecked(True)
    stroke(ed, (44, 25), color="#ff00ff")
    assert ed.image.pixelColor(44, 25) == ed.image.pixelColor(39, 57) == QColor("#ff00ff")
    ed.mirror.setChecked(False)
    ed.set_tool("eraser")
    stroke(ed, (44, 25))
    assert ed.image.pixelColor(44, 25).alpha() == 0 and ed.image.pixelColor(39, 57).alpha() == 255
    before = ed.image.pixelColor(20, 25)
    ed.begin_stroke()
    ed.shade((20, 25), lighter=False)
    ed.end_stroke()
    assert ed.image.pixelColor(20, 25).lightness() < before.lightness()
    ed.set_tool("picker")
    ed.pick((20, 25))
    assert ed.color == ed.image.pixelColor(20, 25) and ed.tool == "pencil"  # pick, then back to painting
    # fill the body's front (all one green) — it stops at the face's edge, so the sides stay
    ed.set_color(QColor("#123456"))
    green = ed.image.pixelColor(21, 22)
    ed.begin_stroke()
    ed.fill((21, 22))
    ed.end_stroke()
    assert ed.image.pixelColor(26, 23) == QColor("#123456") and ed.image.pixelColor(16, 22) == green
    assert ed.image.pixelColor(21, 30) != QColor("#123456")  # the belt was another color


def test_undo_redo(editor):
    ed = editor
    original = ed.image.copy()
    stroke(ed, (9, 12), color="#ff0000")
    stroke(ed, (10, 12), color="#00ff00")
    ed.undo()
    assert ed.image.pixelColor(10, 12) != QColor("#00ff00") and ed.image.pixelColor(9, 12) == QColor("#ff0000")
    ed.undo()
    assert ed.image == original and not ed.undo_btn.isEnabled()
    ed.redo()
    ed.redo()
    assert ed.image.pixelColor(10, 12) == QColor("#00ff00") and not ed.redo_btn.isEnabled()


def test_canvas_mouse(editor):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    ed = editor
    ed.show()
    qapp().processEvents()
    c = ed.canvas
    z, o = c.zoom(), c.origin()

    def at(x, y):
        return QPointF(o.x() + x * z + z / 2, o.y() + y * z + z / 2)

    def send(kind, pos, button=Qt.MouseButton.LeftButton):
        QApplication.sendEvent(c, QMouseEvent(kind, pos, c.mapToGlobal(pos), button,
                                              button if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton,
                                              Qt.KeyboardModifier.NoModifier))

    ed.set_color(QColor("#ff8800"))
    send(QEvent.Type.MouseButtonPress, at(20, 21))
    send(QEvent.Type.MouseMove, at(26, 21))  # a fast drag: every pixel in between gets painted
    send(QEvent.Type.MouseButtonRelease, at(26, 21))
    assert all(ed.image.pixelColor(x, 21) == QColor("#ff8800") for x in range(20, 27))
    assert len(ed.undo_stack) == 1  # one drag, one undo step
    send(QEvent.Type.MouseMove, at(9, 12), Qt.MouseButton.NoButton)
    send(QEvent.Type.MouseButtonPress, at(9, 12), Qt.MouseButton.RightButton)  # right-click picks
    assert ed.color == ed.image.pixelColor(9, 12)
    assert ed.where.text() == "Head · front (body) · x 9, y 12"  # what's under the mouse
    ed.grab()


def test_save_and_use(editor, app, servers, signed_in):
    ed = editor
    stroke(ed, (9, 12), color="#ff0000")
    ed.name.setText("Explorer v2")
    ed.arms.setCurrentIndex(1)
    ed.save_and_use()
    wait_for(ed._runner)
    skin = app.skins.get(ed.skin.id)
    assert (skin.name, skin.variant) == ("Explorer v2", "slim") and ed.saved is skin and ed.used and not ed.dirty
    assert skins.load_image(app.skins.path(skin).read_bytes()).pixelColor(9, 12) == QColor("#ff0000")
    variant, png = servers.uploads[-1]
    assert variant == "slim" and png == app.skins.path(skin).read_bytes()


def test_new_blank_skin_and_unsaved_question(app, monkeypatch):
    qapp()
    from PySide6.QtWidgets import QMessageBox
    from craftd.gui.skineditor import SkinEditor
    ed = SkinEditor(app, image=skins.blank_image(), name="Fresh")
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Cancel)
    ed.reject()
    assert asked and ed.result() == 0 and ed.saved is None  # Cancel: still open
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Save)
    ed.reject()
    assert ed.saved and app.skins.skins[0].name == "Fresh"
    infos = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))
    ed2 = SkinEditor(app, image=skins.blank_image(), name="Empty")
    ed2.save_and_use()
    assert "Paint the body first" in infos[0] and ed2.saved is None


def test_new_skin_dialog_reads_steve_from_the_game(app):
    qapp()
    import zipfile
    from skin_art import adventurer
    from craftd.gui.skineditor import NewSkinDialog
    dlg = NewSkinDialog(app)
    assert not dlg.radios["steve"].isEnabled() and "download" in dlg.radios["steve"].text()
    jar = app.games.root / "versions" / "26.3" / "26.3.jar"
    jar.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(jar, "w") as zf:  # stand-ins for the game's own files
        zf.writestr("assets/minecraft/textures/entity/player/wide/steve.png", skins.png_bytes(adventurer()))
        zf.writestr("assets/minecraft/textures/entity/player/slim/alex.png", skins.png_bytes(adventurer(True)))
    dlg = NewSkinDialog(app, current=skins.png_bytes(adventurer(False, "#ff0000")), current_variant="classic")
    assert dlg.radios["steve"].isEnabled() and dlg.radios["alex"].isEnabled() and dlg.radios["current"].isEnabled()
    dlg.radios["alex"].setChecked(True)
    dlg.name_edit.setText("My Alex")
    dlg._ok()
    assert dlg.variant == "slim" and dlg.name == "My Alex" and dlg.image.width() == 64


# ---- 1.5.0 fixes: the cape hangs behind you, and no shortcut underlines ---------------------------------------
def test_cape_hangs_behind_the_body():
    from craftd.gui.skinview import cape_faces
    faces = {f.name: f for f in cape_faces()}
    outside = faces["front"]  # the cape's picture
    assert outside.normal[2] < -0.9  # faces backwards
    corners = []
    for f in faces.values():
        x, y, w, h = f.rect
        for i, j in ((0, 0), (w, 0), (0, h), (w, h)):
            corners.append(tuple(f.origin[k] + f.du[k] * i + f.dv[k] * j for k in range(3)))
    assert max(c[2] for c in corners) <= -2 + 1e-6  # never inside the body (its back is at z = -2)
    assert min(c[2] for c in corners) < -5  # the bottom swings back
    assert 23.8 < max(c[1] for c in corners) <= 24 + 1e-6  # hangs from the shoulders, not above them
    top_left = outside.origin  # read from behind, the picture's left is on your left (the player's +x)
    assert top_left[0] > 4.9 and outside.du[0] < 0


def test_cape_shows_on_the_back_and_not_through_the_front():
    qapp()
    from skin_art import adventurer
    from craftd.gui.skinview import Camera, render
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter
    cape = QImage(64, 32, QImage.Format.Format_ARGB32)
    cape.fill(QColor("#ff00ff"))

    def magenta(yaw):
        out = QImage(200, 300, QImage.Format.Format_ARGB32)
        out.fill(QColor("#000000"))
        p = QPainter(out)
        render(p, adventurer(), QRectF(0, 0, 200, 300), Camera(yaw, 12), cape=cape)
        p.end()
        return sum(out.pixelColor(x, y) == QColor("#ff00ff") for x in range(0, 200, 2) for y in range(0, 300, 2))

    behind, front = magenta(180), magenta(0)
    assert behind > 2500  # from behind, the cape covers most of the back
    assert front < behind / 20  # from the front, only its edges beside the legs show, like in Minecraft


def test_no_always_on_shortcut_underlines():
    qapp()
    from PySide6.QtWidgets import QStyle
    from craftd.gui.theme import CraftdStyle
    style = CraftdStyle()
    assert style.styleHint(QStyle.StyleHint.SH_UnderlineShortcut) == 0
    assert style.baseStyle().name().lower() == "fusion"


def test_dragging_turns_the_model_the_way_the_mouse_goes():
    qapp()
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from skin_art import adventurer
    from craftd.gui.skinview import SkinView
    view = SkinView()
    view.resize(220, 300)
    view.set_skin(adventurer())

    def drag(dx, dy):
        start = QPointF(100, 150)
        for kind, pos, buttons in ((QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton),
                                   (QEvent.Type.MouseMove, start + QPointF(dx, dy), Qt.MouseButton.LeftButton),
                                   (QEvent.Type.MouseButtonRelease, start + QPointF(dx, dy), Qt.MouseButton.NoButton)):
            QApplication.sendEvent(view, QMouseEvent(kind, pos, view.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                                     buttons, Qt.KeyboardModifier.NoModifier))

    def front_x():  # where the middle of the player's chest is on screen (+ = right)
        return view.camera.rotate((0, 18, 2))[0]

    view.camera.yaw, view.camera.pitch = 0, 0
    drag(40, 0)
    assert front_x() > 0.5  # dragged right: the chest swings to the right
    view.camera.yaw = 0
    drag(-40, 0)
    assert front_x() < -0.5  # and left to the left
    view.camera.pitch = 0
    drag(0, 40)
    assert view.camera.rotate((0, 0, 2))[1] < 0  # dragged down: the front tips down, so you see more of the top
