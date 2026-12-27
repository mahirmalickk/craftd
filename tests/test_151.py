"""1.5.1: painting straight on the 3D model in the skin editor, Swap Views, and the color window's green arrows.
1.5.2: the model in the editor is a see-through wireframe, like Skindex."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from craftd.gui.skinview import Camera, place, texel_at  # noqa: E402
from skin_art import adventurer  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def spin():
    for _ in range(5):
        qapp().processEvents()


# ---- which skin pixel is under the mouse ------------------------------------------------------------------
def test_hit_test_front_view():
    skin = adventurer()
    rect = QRectF(0, 0, 200, 340)  # 10 screen px per model unit, model centred on y = 16
    placed = place(skin, rect, Camera(0, 0), layers=("base",))
    # head front: x -4..4, y 24..32; screen x = 100 + 10x, y = 170 - 10(y - 16)
    face, t = texel_at(placed, QPointF(100 - 35, 170 - 10 * (31.5 - 16)))  # its top-left pixel
    assert (face.box.part, face.name, t) == ("head", "front", (8, 8))
    _f, t = texel_at(placed, QPointF(100 + 35, 170 - 10 * (24.5 - 16)))
    assert t == (15, 15)  # bottom-right of the face
    _f, t = texel_at(placed, QPointF(100 - 75, 170 - 10 * (23.5 - 16)))  # the right arm (on your left), top left
    assert t == (44, 20)
    assert texel_at(placed, QPointF(5, 5)) is None  # empty space


def test_outer_layer_is_hit_first_unless_faded():
    skin = adventurer()
    rect = QRectF(0, 0, 200, 340)
    point = QPointF(100 - 35, 170 - 10 * (31.5 - 16))  # the forehead, under the hat
    face, t = texel_at(place(skin, rect, Camera(0, 0)), point)
    assert face.box.layer == "outer" and face.name == "front" and t == (40, 8)
    face, t = texel_at(place(skin, rect, Camera(0, 0), faded=("outer",)), point)  # painting the body
    assert face.box.layer == "base" and t == (8, 8)


def test_hidden_faces_are_not_hit():
    rect = QRectF(0, 0, 200, 340)
    placed = place(adventurer(), rect, Camera(180, 0), layers=("base",))  # from behind
    face, t = texel_at(placed, QPointF(100, 170 - 10 * (20 - 16)))
    assert (face.box.part, face.name) == ("body", "back") and 32 <= t[0] < 40


# ---- the editor ---------------------------------------------------------------------------------------------
@pytest.fixture
def editor(app):
    qapp()
    from craftd.gui.skineditor import SkinEditor
    skin = app.skins.add(adventurer(), "Explorer")
    ed = SkinEditor(app, skin=skin)
    ed.resize(1180, 760)
    ed.show()
    if not ed.model_big:
        ed.swap_views()
    spin()
    ed.preview.camera = Camera(0, 0)
    ed.preview.update()
    spin()
    return ed


def on_model(view, texel):
    """Where skin pixel texel shows on the model, in the view's coordinates."""
    for pl in view.placed():
        x, y, w, h = pl.face.rect
        if not pl.faded and x <= texel[0] < x + w and y <= texel[1] < y + h:
            point = pl.screen.map(QPointF(texel[0] - x + 0.5, texel[1] - y + 0.5))
            if view.texel_at(point) == texel:
                return point
    raise AssertionError(f"{texel} isn't visible")


def mouse(view, kind, pos, button=Qt.MouseButton.LeftButton, buttons=None, mods=Qt.KeyboardModifier.NoModifier):
    if buttons is None:
        buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    QApplication.sendEvent(view, QMouseEvent(kind, pos, view.mapToGlobal(pos), button, buttons, mods))


def click(view, pos, button=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    mouse(view, QEvent.Type.MouseButtonPress, pos, button, mods=mods)
    mouse(view, QEvent.Type.MouseButtonRelease, pos, button, mods=mods)


def test_click_paints_the_model(editor):
    ed, view = editor, editor.preview
    ed.set_color(QColor("#ff0000"))
    click(view, on_model(view, (20, 25)))  # the chest
    assert ed.image.pixelColor(20, 25) == QColor("#ff0000")
    assert len(ed.undo_stack) == 1 and ed.dirty
    ed.undo()
    assert ed.image.pixelColor(20, 25) != QColor("#ff0000")


def test_a_fast_drag_paints_every_pixel_in_between(editor):
    ed, view = editor, editor.preview
    ed.set_color(QColor("#0000ff"))
    a, b = on_model(view, (20, 22)), on_model(view, (27, 22))
    mouse(view, QEvent.Type.MouseButtonPress, a)
    mouse(view, QEvent.Type.MouseMove, b, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)  # one jump
    mouse(view, QEvent.Type.MouseButtonRelease, b)
    assert all(ed.image.pixelColor(x, 22) == QColor("#0000ff") for x in range(20, 28))
    assert len(ed.undo_stack) == 1  # one stroke, one undo


def test_painting_the_body_goes_through_the_hat(editor):
    ed, view = editor, editor.preview
    ed.set_color(QColor("#00ff00"))
    assert view.faded == ("outer",)
    click(view, on_model(view, (8, 8)))
    assert ed.image.pixelColor(8, 8) == QColor("#00ff00") and ed.image.pixelColor(40, 8) != QColor("#00ff00")
    ed.outer_radio.setChecked(True)
    assert view.faded == ()
    ed.set_color(QColor("#ffff00"))
    click(view, on_model(view, (40, 8)))
    assert ed.image.pixelColor(40, 8) == QColor("#ffff00")


def test_outer_layer_turns_the_outer_layer_on(editor):
    editor.show_outer.setChecked(False)
    editor.outer_radio.setChecked(True)
    assert editor.show_outer.isChecked() and "outer" in editor.preview.layers


def test_mirror_on_the_model(editor):
    ed, view = editor, editor.preview
    ed.mirror.setChecked(True)
    ed.set_color(QColor("#ff00ff"))
    click(view, on_model(view, (44, 25)))  # the right arm's front
    assert ed.image.pixelColor(44, 25) == ed.image.pixelColor(39, 57) == QColor("#ff00ff")


def test_right_click_picks_and_right_drag_turns(editor):
    ed, view = editor, editor.preview
    ed.set_color(QColor("#123456"))
    chest = on_model(view, (20, 25))
    click(view, chest, Qt.MouseButton.RightButton)
    assert ed.color == ed.image.pixelColor(20, 25) and not ed.undo_stack
    before = ed.image.copy()
    yaw = view.camera.yaw
    mouse(view, QEvent.Type.MouseButtonPress, chest, Qt.MouseButton.RightButton)
    mouse(view, QEvent.Type.MouseMove, chest + QPointF(60, 0), Qt.MouseButton.NoButton, Qt.MouseButton.RightButton)
    mouse(view, QEvent.Type.MouseButtonRelease, chest + QPointF(60, 0), Qt.MouseButton.RightButton)
    assert view.camera.yaw != yaw and ed.image == before  # turned, painted nothing, picked nothing new


def test_shade_on_the_model(editor):
    ed, view = editor, editor.preview
    ed.set_tool("shade")
    c = ed.image.pixelColor(20, 25)
    click(view, on_model(view, (20, 25)))
    darker = ed.image.pixelColor(20, 25)
    assert darker.lightness() < c.lightness()
    click(view, on_model(view, (20, 25)), mods=Qt.KeyboardModifier.ShiftModifier)  # Shift: lighter
    assert ed.image.pixelColor(20, 25).lightness() > darker.lightness()
    click(view, on_model(view, (20, 25)), Qt.MouseButton.RightButton)  # right-click: lighter too
    assert ed.image.pixelColor(20, 25).lightness() > darker.lightness()


def test_fill_and_pick_tools_on_the_model(editor):
    ed, view = editor, editor.preview
    ed.set_tool("fill")
    ed.set_color(QColor("#abcdef"))
    click(view, on_model(view, (21, 22)))
    assert ed.image.pixelColor(26, 23) == QColor("#abcdef")
    ed.set_tool("picker")
    click(view, on_model(view, (8, 8)))
    assert ed.color == ed.image.pixelColor(8, 8) and ed.tool == "pencil"


def test_clicking_beside_the_model_does_nothing(editor):
    ed, view = editor, editor.preview
    before = ed.image.copy()
    click(view, QPointF(3, 3))
    assert ed.image == before and not ed.undo_stack


def test_wheel_zooms_towards_the_mouse(editor):
    view = editor.preview
    chest = on_model(view, (20, 25))
    QApplication.sendEvent(view, QWheelEvent(chest, view.mapToGlobal(chest), QPoint(0, 0), QPoint(0, 240),
                                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                             Qt.ScrollPhase.NoScrollPhase, False))
    assert view.zoom > 1.3
    assert view.texel_at(chest) == (20, 25)  # still over the same pixel
    start = QPointF(10, 10)
    mouse(view, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.MiddleButton)
    mouse(view, QEvent.Type.MouseMove, start + QPointF(30, 0), Qt.MouseButton.NoButton, Qt.MouseButton.MiddleButton)
    mouse(view, QEvent.Type.MouseButtonRelease, start + QPointF(30, 0), Qt.MouseButton.MiddleButton)
    assert view.pan.x() != 0 and view.texel_at(chest + QPointF(30, 0)) == (20, 25)  # moved along
    editor.reset_btn.click()
    assert view.zoom == 1 and view.pan == QPointF(0, 0)


def test_hover_shows_on_both_views(editor):
    ed, view = editor, editor.preview
    ed.mirror.setChecked(True)
    mouse(view, QEvent.Type.MouseMove, on_model(view, (44, 25)), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
    assert ed.canvas.hover == (44, 25) and view.marks == [(44, 25), (39, 57)]
    assert ed.where.text() == "Right arm · front (body) · x 44, y 25"
    view.grab()  # the outlines draw
    ed.hover_at((9, 12))  # hovering the flat skin outlines it on the model too
    assert view.marks == [(9, 12), (14, 12)]
    ed.hover_at(None)
    assert view.marks == [] and ed.where.text() == ""


def test_swap_views_is_remembered(editor, app):
    ed = editor
    assert ed.model_big and ed.big_slot.indexOf(ed.preview) == 0 and ed.small_slot.indexOf(ed.canvas) == 0
    ed.swap_views()
    assert not ed.model_big and ed.big_slot.indexOf(ed.canvas) == 0 and ed.small_slot.indexOf(ed.preview) == 0
    from craftd.settings import Settings
    assert Settings.load(app.home).skin_editor_model_big is False
    ed.swap_views()
    assert Settings.load(app.home).skin_editor_model_big is True
    from craftd.gui.skineditor import SkinEditor
    again = SkinEditor(app, image=ed.image)
    assert again.model_big and again.big_slot.indexOf(again.preview) == 0
    ed.canvas.grab()  # the flat skin still draws when it's small


def test_color_window_has_green_arrows(editor):
    """Since 1.8.2 every number box has them, so they're in Craftd's own style sheet."""
    from craftd.gui.theme import PALETTES, UI_ART, build_stylesheet
    dlg = editor.color_dialog()
    sheet = build_stylesheet(PALETTES["dark"], "Monocraft", 1.0, True)
    assert "QSpinBox::up-button" in sheet and "arrow-button.png" in sheet and not dlg.styleSheet()
    for name in ("spin-up", "spin-down"):
        assert (UI_ART / f"{name}.png").is_file() and (UI_ART / f"{name}@2x.png").is_file()
        assert (UI_ART / f"{name}.png").as_posix() in sheet
    dlg.grab()


def test_skins_page_view_still_turns_with_the_left_button(app):
    qapp()
    from craftd.gui.skinview import SkinView
    view = SkinView()
    view.resize(220, 320)
    view.set_skin(adventurer())
    yaw = view.camera.yaw
    mouse(view, QEvent.Type.MouseButtonPress, QPointF(100, 150))
    mouse(view, QEvent.Type.MouseMove, QPointF(140, 150), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    mouse(view, QEvent.Type.MouseButtonRelease, QPointF(140, 150))
    assert view.camera.yaw != yaw and not view.editing


# ---- a blank skin still shows the model to paint on (1.5.2: a see-through wireframe, like Skindex) ------------
def test_blank_skin_shows_a_wireframe_on_the_model(app):
    qapp()
    from craftd import skins
    from craftd.gui.skineditor import SkinEditor
    ed = SkinEditor(app, image=skins.blank_image(), name="New skin")
    ed.resize(1180, 760)
    ed.show()
    spin()
    view = ed.preview
    view.camera = Camera(0, 0)
    assert view.grid and view.line_color is not None
    bg = view.grab().toImage().pixelColor(2, 2)

    def lines():
        shot = view.grab().toImage()
        return sum(shot.pixelColor(x, y) != bg for x in range(0, shot.width(), 2) for y in range(0, shot.height(), 2))

    with_grid = lines()
    ed.grid.setChecked(False)
    edges_only = lines()
    assert not view.grid and 0 < edges_only < with_grid / 2  # the faces' edges still outline the body
    ed.grid.setChecked(True)
    ed.set_color(QColor("#ff0000"))
    chest = on_model(view, (20, 25))
    click(view, chest)  # a see-through pixel can still be painted
    shot = view.grab().toImage()
    assert shot.pixelColor(int(chest.x()), int(chest.y())) == QColor("#ff0000")


def test_faces_turned_away_are_wireframe_only():
    rect = QRectF(0, 0, 200, 340)
    skin = adventurer()
    front_only = place(skin, rect, Camera(0, 0), layers=("base",))
    with_backs = place(skin, rect, Camera(0, 0), layers=("base",), backs=True)
    assert len(with_backs) > len(front_only) and all(not p.back for p in front_only)
    assert {p.face.name for p in with_backs if p.back} >= {"back", "bottom"}
    for point in (QPointF(100, 170 - 10 * (28 - 16)), QPointF(100, 170 - 10 * (18 - 16)), QPointF(80, 100)):
        assert texel_at(with_backs, point) == texel_at(front_only, point)  # you can't paint the far side through


def test_skins_page_model_has_no_wireframe():
    qapp()
    from craftd.gui.skinview import SkinView
    view = SkinView()
    assert not view.grid and view.line_color is None
    assert all(not p.back for p in place(adventurer(), QRectF(0, 0, 200, 340), Camera(), backs=False))


def test_recent_colors_dont_leave_old_swatches_showing(app):
    qapp()
    from craftd import skins
    from craftd.gui.skineditor import Swatch, SkinEditor
    ed = SkinEditor(app, image=skins.blank_image())
    ed.show()
    for c in ("#ff0000", "#00ff00", "#0000ff"):
        ed.set_color(QColor(c))
        ed.press((20, 22))
        ed.release()
        spin()
    recent = [w for w in ed.findChildren(Swatch) if w.isVisible() and w is not ed.color_btn and
              w.color.name() in ("#ff0000", "#00ff00", "#0000ff")]
    assert len(recent) == 3  # just the three in Recent, no leftovers from before
