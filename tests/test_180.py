"""1.8.0: block buttons, the first-start setup and the guide."""

import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import shiboken6  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMenu, QMessageBox, QPushButton, QWidget  # noqa: E402

from craftd import firststart  # noqa: E402
from craftd.gui import blocks, pixelart, reveal, theme  # noqa: E402
from craftd.gui.guide import TOPICS, build_steps  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from craftd.settings import Settings  # noqa: E402
from craftd.sync import Status  # noqa: E402


def pump(win, ms=0, wait=True):
    q, end = QApplication.instance(), time.time() + 20
    while wait and win.runner.active and time.time() < end:
        q.processEvents()
        time.sleep(0.005)
    end = time.time() + ms / 1000
    while time.time() < end:
        q.processEvents()
        time.sleep(0.005)
    for _ in range(6):
        q.processEvents()


@pytest.fixture
def craftd_style():
    q = QApplication.instance() or QApplication([])
    old = q.style().objectName()
    q.setStyle(theme.CraftdStyle())
    yield q
    q.setStyle(old or "Fusion")


@pytest.fixture
def window(app, craftd_style, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(f"unexpected warning: {a[2]}"))
    app.settings.theme = "dark"
    win = MainWindow(app)
    win.resize(1200, 740)
    win.show()
    pump(win)
    yield win
    win.close()
    shiboken6.delete(win)  # or every later theme change restyles this window too


@pytest.fixture
def prism(fake):
    """Make Prism instances where Craftd looks for them."""
    from craftd.paths import Path
    root = Path.home() / ".local" / "share" / "PrismLauncher" / "instances"
    if os.name == "nt":
        root = Path(os.environ["APPDATA"]) / "PrismLauncher" / "instances"

    def make(name, version="26.2", loader="fabric", mods=()):
        d = root / name
        (d / "minecraft" / "mods").mkdir(parents=True)
        parts = [{"uid": "net.minecraft", "version": version}]
        if loader == "fabric":
            parts.append({"uid": "net.fabricmc.fabric-loader", "version": "0.17.0"})
        (d / "mmc-pack.json").write_text(json.dumps({"components": parts, "formatVersion": 1}))
        (d / "instance.cfg").write_text(f"name={name}\n")
        for key in mods:
            fake.place(fake.v[key], d / "minecraft" / "mods")
        return d
    return make


MODS = ("api262", "sodium262", "lithium262", "yacl262")


# ---- buttons -------------------------------------------------------------------------------------------------
def button(text="Browse", **props):
    b = QPushButton(text)
    b.setProperty("primary", props.get("primary", False))
    b.resize(160, 32)
    return b


def middle(btn):
    """The average color of the button's face, left of its text."""
    img = btn.grab().toImage()
    px = [img.pixelColor(x, y) for x in range(8, 24) for y in range(10, 22)]
    return tuple(sum(c) // len(px) for c in zip(*[(p.red(), p.green(), p.blue()) for p in px]))


def test_buttons_are_stone_quartz_and_green(craftd_style):
    themer = theme.ThemeManager(craftd_style, Settings(theme="dark"))
    themer.apply()
    b, main = button("Ok"), button("Ok", primary=True)
    r, g, bl = middle(b)
    assert abs(r - g) < 4 and abs(g - bl) < 4 and 95 < r < 130  # stone: plain gray
    r, g, bl = middle(main)
    assert g > r + 40 and g > bl + 40
    themer.apply(Settings(theme="light"))
    r, g, bl = middle(b)
    assert r > g > bl and r > 225 and r - bl < 25  # quartz: warm white
    r, g, bl = middle(main)
    assert g > r + 40
    themer.apply(Settings(theme="dark"))


def test_button_kinds(craftd_style):
    themer = theme.ThemeManager(craftd_style, Settings(theme="dark"))
    themer.apply()
    b = button()
    assert blocks.kind_of(b) == "stone"
    b.setCheckable(True)
    b.setChecked(True)
    assert blocks.kind_of(b) == "green"
    b.setEnabled(False)
    assert blocks.kind_of(b) == "stone-off"
    themer.apply(Settings(theme="light"))
    assert blocks.kind_of(b) == "quartz-off"
    assert blocks.shown_text("Packs && Shaders") == "Packs & Shaders" and blocks.shown_text("&Yes") == "Yes"
    link = button()
    link.setFlat(True)
    assert not blocks.is_block(link)  # Rail's "Instances /" stays a link
    themer.apply(Settings(theme="dark"))


def test_dialog_buttons_and_menus_are_blocks_too(craftd_style):
    themer = theme.ThemeManager(craftd_style, Settings(theme="dark"))
    themer.apply()
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    ok = box.button(QDialogButtonBox.StandardButton.Ok)
    box.grab()
    img = ok.grab().toImage()
    assert img.pixelColor(0, 0).name() == "#000000" and img.pixelColor(3, 3).lightness() > 130  # outline, light edge
    plain, menu = button("More"), button("More")
    menu.setMenu(QMenu(menu))
    assert plain.grab().toImage() != menu.grab().toImage()  # its arrow


def test_textures_repeat_and_are_the_same_every_time(craftd_style):
    for kind in blocks.BASE:
        rows = blocks._quartz(kind) if kind.startswith("quartz") else blocks._runs(kind)
        assert len(rows) == blocks.TILE_H and {len(r) for r in rows} == {blocks.TILE_W}
        again = blocks._quartz(kind) if kind.startswith("quartz") else blocks._runs(kind)
        assert rows == again
        assert all(0 <= v <= 255 for r in rows for c in r for v in c)
    assert blocks.tile("quartz", 2).width() == blocks.TILE_W * 2


def test_gear_is_lighter_on_stone(window):
    dark = pixelart.gear(1, 1.0, on_stone=True).toImage()
    usual = pixelart.gear(1, 1.0).toImage()
    assert dark.pixelColor(6, 1).lightness() > usual.pixelColor(6, 1).lightness() + 30
    assert dark.pixelColor(5, 0) == usual.pixelColor(5, 0)  # the outline stays black


@pytest.mark.parametrize("scale", [1.0, 1.5])
@pytest.mark.parametrize("layout", ["craftd", "classic", "rail"])
def test_no_button_cuts_its_text_off(window, app, layout, scale, setup_262):
    app.settings.text_scale = scale
    window.themer.apply(app.settings)
    window.apply_layout(layout)
    pump(window)
    px = blocks.art_pixel()
    for b in window.findChildren(QPushButton):
        text = blocks.shown_text(b.text())
        if not b.isVisible() or b.isFlat() or not text:
            continue
        need = b.fontMetrics().horizontalAdvance(text) + 4 * px + (0 if b.icon().isNull() else b.iconSize().width() + 8)
        assert need + (7 * px if b.menu() else 0) <= b.width(), text


# ---- the setup's logic ---------------------------------------------------------------------------------------
def test_first_start_only_with_nothing_saved(app):
    assert firststart.is_first_start(app)
    app.settings.save(app.home)
    assert not firststart.is_first_start(app)
    (app.home / "settings.json").unlink()
    app.manager.create("A", "26.2", "fabric")
    assert not firststart.is_first_start(app)


def test_finding_and_linking_launchers(app, prism):
    prism("Survival 26.2", mods=MODS)
    prism("Vanilla SMP", loader="vanilla")
    (found,) = firststart.find_launchers(app)
    assert found.label == "Prism" and [(i.name, i.summary, i.mods) for i in found.items] == [
        ("Survival 26.2", "26.2 · Fabric", 4), ("Vanilla SMP", "26.2 · Vanilla", 0)]
    linked, problems = firststart.link(found.items[:1])
    assert [i.name for i in linked] == ["Survival 26.2"] and not problems
    assert [i.name for i in firststart.find_launchers(app)[0].items] == ["Vanilla SMP"]  # only what's left


def test_new_instance_names():
    class Src:
        def __init__(self, name, version):
            self.name, self.game_version = name, version
    assert firststart.new_name(Src("Survival 26.2", "26.2"), "26.3") == "Survival 26.3"
    assert firststart.new_name(Src("Survival", "26.2"), "26.3") == "Survival (26.3)"
    assert firststart.new_name(Src("Pack 1.21.4", "1.21"), "26.3") == "Pack 1.21.4 (26.3)"  # another version's number


def test_carry_sources(app, setup_262, fake):
    assert [i.name for i in firststart.carry_sources(app)] == ["Survival 26.2"]
    app.manager.create("Mine", "26.3", "quilt")  # already on the newest, same family
    assert firststart.carry_sources(app) == []


def test_plan_and_carry_over(app, setup_262):
    (setup_262.game_dir / "options.txt").write_text("fov:1")
    plan = firststart.plan_carry(app, setup_262, "26.3")
    assert plan.count(Status.AVAILABLE) == 3 and plan.count(Status.UNAVAILABLE) == 1 and plan.count(Status.LOCAL) == 1
    assert len(app.manager.list()) == 1  # looking changes nothing
    result = firststart.carry_over(app, plan, with_worlds=False)
    assert result.instance.name == "Survival 26.3" and result.instance.game_version == "26.3"
    assert (result.installed, result.waitlisted, result.problems) == (3, 1, [])
    assert (result.instance.game_dir / "options.txt").read_text() == "fov:1"
    assert [e["title"] for e in app.carry.waitlist(result.instance)] == ["YetAnotherConfigLib"]
    # trying again after stopping halfway uses the same instance
    again = firststart.carry_over(app, plan, False, made=result.instance)
    assert again.instance.id == result.instance.id and len(app.manager.list()) == 2


def test_settings_remember_setup_and_guide(tmp_path):
    s = Settings(setup="done", guide="started")
    s.save(tmp_path)
    s = Settings.load(tmp_path)
    assert (s.setup, s.guide) == ("done", "started")


# ---- the setup's window --------------------------------------------------------------------------------------
def test_setup_from_start_to_finish(window, app, prism):
    prism("Survival 26.2", mods=MODS)
    prism("Vanilla SMP", loader="vanilla")
    window.start_up()
    setup = window.cover
    pump(window)
    assert setup is not None and setup.at == 0 and app.settings.setup == "started"
    setup.next()
    pump(window, 50)  # the fake servers sign in right away
    assert setup.at == 1 and app.accounts.active() is not None and setup.step.next_btn.isEnabled()
    assert setup.step.title.text() == f"Signed in as {app.accounts.active().name}"
    setup.next()
    pump(window)
    step = setup.step
    assert setup.at == 2 and len(step.chosen) == 2 and step.go_btn.text() == "Bring Them In"
    vanilla = next(i for f in step.found for i in f.items if i.name == "Vanilla SMP")
    step.chosen.discard(vanilla.ident)
    step.count()
    assert step.go_btn.text() == "Bring It In"
    step.go_btn.click()
    assert [i.name for i in setup.linked] == ["Survival 26.2"]
    assert app.settings.dismissed_imports == [vanilla.ident]  # you said no to it: no note about it later
    assert setup.at == 3
    setup.step.set_theme("light")
    assert not theme.is_dark() and app.settings.theme == "dark"  # shown, not saved yet
    setup.step.cards["rail"].radio.setChecked(True)
    setup.step._save()
    assert app.settings.theme == "light" and window.shell.name == "rail"
    pump(window)
    step = setup.step
    assert setup.at == 4 and step.title.text() == "Play 26.3 with your mods"
    assert step.summary.text() == "3 of 4 mods ready, 1 goes on the waitlist."
    step.make_btn.click()
    pump(window)
    assert setup.at == 5 and setup.carried.instance.name == "Survival 26.3"
    lines = setup.step.what_happened()
    assert lines[1] == "✓ 1 instance from Prism" and "with 3 mods, 1 on the waitlist" in lines[2]
    assert lines[3].startswith("✓ Rail layout")
    setup.done()
    assert window.cover is None and Settings.load(app.home).setup == "done"
    window.start_up()
    assert window.cover is None  # never again on its own


def test_every_step_can_be_skipped_and_nothing_changes(window, app, prism):
    prism("Survival 26.2", mods=MODS)
    app.auth.sign_in = lambda code, cancelled, progress: [time.sleep(0.01) for _ in iter(cancelled, True)] and None
    window.start_up()
    setup = window.cover
    pump(window, 30, wait=False)
    setup.next()
    pump(window, 60, wait=False)
    assert setup.step.code_label.text() == "ABCD-EFGH" and not setup.step.next_btn.isEnabled()
    setup.step.skip_btn.click()
    pump(window, 60, wait=False)
    setup.step.skip_btn.click()
    setup.step._skip()
    assert setup.at == 5 and window.instances == []  # nothing to carry over: that step is left out
    assert "Not signed in yet" in setup.step.what_happened()[0]
    setup.done()
    pump(window)
    assert not window.import_notice.isVisible()  # and no note about the instances you left out


def test_sign_in_that_fails_can_be_tried_again(window, app):
    real = app.auth.start_device_code

    def broken():
        raise RuntimeError("No internet")
    app.auth.start_device_code = broken
    window.start_setup()
    setup = window.cover
    setup.go(1)
    pump(window)
    step = setup.step
    assert step.title.text() == "Couldn't sign in" and step.status.text() == "No internet"
    assert not step.again_btn.isHidden() and step.open_btn.isHidden()
    app.auth.start_device_code = real
    step.again_btn.click()
    pump(window)
    assert step.title.text().startswith("Signed in as")


def test_carry_over_that_stops_halfway_doesnt_make_two_instances(window, app, setup_262):
    window.start_setup()
    setup = window.cover
    setup.go(4)
    pump(window)
    real, calls = app.carry.carry, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("disk full")
        return real(*a, **k)
    app.carry.carry = flaky
    setup.step.make_btn.click()
    pump(window)
    assert setup.step.make_btn.text() == "Try Again" and "disk full" in setup.step.summary.text()
    setup.step.make_btn.click()
    pump(window)
    assert setup.at == 5 and [i.name for i in app.manager.list()].count("Survival 26.3") == 1


def test_worlds_are_ticked_only_when_every_mod_comes(window, app, setup_262, monkeypatch):
    from craftd import worlds
    monkeypatch.setattr(worlds, "scan", lambda inst, sizes=True: [object(), object()])
    window.start_setup()
    window.cover.go(4)
    pump(window)
    step = window.cover.step
    assert "2 worlds" in step.worlds.text() and not step.worlds.isChecked() and not step.worlds_note.isHidden()


def test_closing_halfway_offers_the_setup_again(window, app):
    window.start_up()
    pump(window)
    assert Settings.load(app.home).setup == "started"
    window.cover.window_closing()
    window.cover.leave()
    window.start_up()
    assert window.cover is not None


def test_the_window_underneath_is_out_of_reach(window, app, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "new_instance", lambda: opened.append(1))
    window.start_setup()
    pump(window)
    QTest.keyClick(window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    for _ in range(8):  # Tab goes around inside the setup
        window.cover.focusNextPrevChild(True)
        assert window.cover.isAncestorOf(window.focusWidget())
    assert not opened
    window.handle_message("launch something")  # a desktop shortcut: not while it's being set up
    assert window.cover is not None


# ---- the animation -------------------------------------------------------------------------------------------
def test_one_by_one_times():
    assert reveal.total_ms(4) == 516  # 1.5 × the first mockup's 345
    assert reveal.total_ms(40) <= 720  # many rows never take long
    delays = [reveal.row_delay(n, 6) for n in range(6)]
    assert delays == sorted(delays) and delays[1] - delays[0] == 52
    assert reveal.ease(0) == 0 and reveal.ease(1) == 1 and reveal.ease(0.5) > 0.5


def test_animation_plays_and_a_click_goes_to_the_real_button(window):
    window.start_setup()
    setup = window.cover
    pump(window)
    setup.next()
    assert setup.reveal.playing and setup.reveal.isVisible()
    assert setup.reveal.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    setup.next()  # already on to the next one
    assert setup.at == 2 and setup.reveal.playing
    pump(window, 800)
    assert not setup.reveal.playing and not setup.reveal.isVisible()


def test_animation_respects_windows_setting(window, monkeypatch):
    monkeypatch.setattr(pixelart, "animations_enabled", lambda: False)
    window.start_setup()
    window.cover.next()
    assert not window.cover.reveal.playing and window.cover.at == 1


# ---- the guide -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("scale", [1.0, 1.5])
@pytest.mark.parametrize("layout", ["craftd", "classic", "rail"])
def test_guide_points_at_every_part_without_covering_it(window, app, setup_262, layout, scale):
    app.manager.create("Survival 26.3", "26.3", "fabric")
    app.settings.text_scale = scale
    window.themer.apply(app.settings)
    window.resize(1200, 740)
    window.apply_layout(layout)
    pump(window)
    window.start_guide()
    guide = window.cover
    assert [s.key for s in guide.steps] == ["look"] + [t[0] for t in TOPICS]
    for n, step in enumerate(guide.steps):
        assert guide.at == n
        pump(window)
        card = guide.card.geometry()
        assert window.rect().contains(card)
        assert (len(guide.spots) > 0) == (step.key != "look"), step.key
        if scale == 1.0:
            assert not any(card.intersects(r) for r in guide.spots), step.key
        QTest.keyClick(guide, Qt.Key.Key_Right)
    assert window.cover is None and app.settings.guide == "done"


def test_guide_without_instances_comes_back_for_the_rest(window, app):
    window.offer_tour = True
    app.settings.setup = "done"
    window.start_guide()
    assert [s.part for s in window.cover.steps] == ["start"] * 4
    window.cover.finish()
    assert app.settings.guide == "started" and not window.tour_notice.isVisible()
    app.manager.create("First", "26.3", "fabric")
    window.refresh_instances()
    assert window.tour_notice.isVisible() and "first instance" in window.tour_label.text()
    window.tour_btn.click()
    assert [s.part for s in window.cover.steps] == ["first"] * 5 and not window.tour_notice.isVisible()
    QTest.keyClick(window.cover, Qt.Key.Key_Escape)
    assert app.settings.guide == "done" and window.cover is None


def test_guide_puts_you_back_where_you_were(window, app, setup_262):
    vanilla = app.manager.create("Vanilla", "26.3", "vanilla")
    window.apply_layout("rail")
    window.refresh_instances(select_id=vanilla.id)
    window.shell.show_page("instance")
    window.tabs.setCurrentWidget(window.notes_tab)
    window.start_guide()
    assert window.current().id == setup_262.id  # it shows one with mods
    while window.cover is not None:
        window.cover.forward()
        pump(window)
    assert window.current().id == vanilla.id and window.tabs.currentWidget() is window.notes_tab
    assert window.shell.page == "instance"


def test_people_updating_get_an_offer_instead_of_the_setup(window, app, setup_262):
    window.refresh_instances()
    window.start_up()
    assert window.cover is None and window.tour_notice.isVisible() and "1.8.0" in window.tour_label.text()
    window.dismiss_tour()
    assert not window.tour_notice.isVisible() and Settings.load(app.home).guide == "done"
    window.start_up()
    assert not window.tour_notice.isVisible()


def test_settings_guide_page(window, app, setup_262):
    from craftd.gui.dialogs import SettingsDialog
    window.refresh_instances()
    dlg = SettingsDialog(app, window.themer, window, page="Guide")
    assert dlg.nav.currentItem().text() == "Guide" and set(dlg.guide_buttons) == {t[0] for t in TOPICS}
    dlg.guide_buttons["mods"].click()
    assert dlg.result() == 1 and dlg.then is not None
    dlg.then()
    assert [s.key for s in window.cover.steps] == ["mods"] and window.cover.card.next.text() == "Done"
    window.cover.forward()
    assert window.cover is None and app.settings.guide == ""  # one part isn't the whole guide
    dlg = SettingsDialog(app, window.themer, window, page="Guide")
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Run Setup Again").click()
    dlg.then()
    assert type(window.cover).__name__ == "SetupCover"


def test_guide_page_waits_for_an_instance(window, app):
    from craftd.gui.dialogs import SettingsDialog
    dlg = SettingsDialog(app, window.themer, window, page="Guide")
    assert dlg.guide_buttons["add"].isEnabled() and not dlg.guide_buttons["mods"].isEnabled()
    dlg.reject()


def test_a_shortcut_ends_the_guide_and_launches(window, app, setup_262, monkeypatch):
    launched = []
    monkeypatch.setattr(window, "launch", lambda inst: launched.append(inst.id))
    window.refresh_instances()
    window.start_guide()
    window.handle_message(f"launch {setup_262.id}")
    assert window.cover is None and launched == [setup_262.id]


def test_steps_mention_the_buttons_that_exist(window, app, setup_262):
    window.refresh_instances()
    names = {b.text().replace("&&", "&") for b in window.findChildren(QPushButton)}
    assert {"+ New Instance", "Browse Modpacks", "Import from", "Open Folder", "Check for Updates"} <= names
    for step in build_steps(window):
        assert all(isinstance(w, QWidget) or w.isValid() for w in step.spots()), step.key
