"""1.3.4: signed exit codes, Crash Help that points at Craftd (not Prism) with real mod names, a warning in
Change Version when another mod needs one exact version, and the new list look in Packs & Shaders."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from craftd.crash import diagnose  # noqa: E402
from craftd.launch import signed_exit_code  # noqa: E402
from fake_modrinth import make_jar  # noqa: E402


def qapp():
    return QApplication.instance() or QApplication([])


def settle(runner_owner, timeout=10):
    q, end = qapp(), time.time() + timeout
    runner = getattr(runner_owner, "runner", runner_owner)
    while time.time() < end:
        q.processEvents()
        if not runner.active:
            q.processEvents()
            return
        time.sleep(0.01)
    raise AssertionError("background work didn't finish")


# ---- exit codes ------------------------------------------------------------------------------------
def test_exit_codes_are_signed():
    assert signed_exit_code(4294967295) == -1
    assert signed_exit_code(3221225477) == -1073741819  # 0xC0000005, how Windows tools show it
    assert signed_exit_code(1) == 1 and signed_exit_code(0) == 0 and signed_exit_code(None) is None


def test_crashed_dialog_shows_the_signed_code(app, tmp_path):
    qapp()
    from craftd.gui.play import CrashedDialog
    from craftd.launch import GameProcess

    class Plan:
        inst = app.manager.create("T", "26.3", "neoforge")
        version = "26.3"
        log_path = tmp_path / "game.log"

    game = GameProcess.__new__(GameProcess)
    game.plan = Plan()
    game.tail = lambda lines=12: "boom"
    from PySide6.QtWidgets import QLabel
    dialog = CrashedDialog(game, signed_exit_code(4294967295))
    text = " ".join(label.text() for label in dialog.findChildren(QLabel))
    assert "exit code -1." in text and "4294967295" not in text


# ---- Crash Help --------------------------------------------------------------------------------------
MIXIN_REPORT = """---- Minecraft Crash Report ----
Description: Mod loading failures have occurred; consult the issue messages for more details.

org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError: An unexpected critical error was encountered
Caused by: org.spongepowered.asm.mixin.throwables.MixinApplyError: Mixin [sodium.mixins.json:core.LevelExtractorMixin from mod sodium] from phase [DEFAULT] in config [sodium.mixins.json] FAILED during APPLY
\tMod List:
\t\tclient-26.3.jar                                   |Minecraft                     |minecraft                     |26.3                |Manifest: a1:d4:5e
\t\tneoforge-26.3.0.119-client.jar                    |NeoForge                      |neoforge                      |26.3.0.119          |Manifest: NOSIGNATURE
\t\tsodium-neoforge-0.9.2+mc26.3.jar                  |Sodium                        |sodium                        |0.9.2+mc26.3        |Manifest: NOSIGNATURE
\t\tiris-neoforge-1.11.7+mc26.3.jar                   |Iris                          |iris                          |1.11.7+mc26.3       |Manifest: NOSIGNATURE
"""


def neo(app):
    inst = app.manager.create("Neo", "26.3", "neoforge")
    inst.loader_version = "26.3.0.119"
    return inst


def test_crash_report_mod_table_gives_real_names(app):
    d = diagnose(MIXIN_REPORT, neo(app))
    assert d.title == "Sodium doesn't fit this NeoForge version"
    assert d.explanation.startswith("Sodium 0.9.2+mc26.3 tried to hook into Minecraft")
    assert "  " not in d.title + d.explanation  # no double spaces


def test_no_mod_list_falls_back_to_the_jars(app):
    inst = neo(app)
    inst.mods_dir.mkdir(parents=True, exist_ok=True)
    (inst.mods_dir / "sodium-neoforge-0.9.2.jar").write_bytes(make_jar("sodium", "Sodium", "0.9.2+mc26.3", "neoforge"))
    text = MIXIN_REPORT.split("\tMod List:")[0]
    d = diagnose(text, inst)
    assert d.title == "Sodium doesn't fit this NeoForge version"
    assert "Sodium 0.9.2+mc26.3 tried" in d.explanation


def test_unknown_mod_has_no_double_space(app):
    d = diagnose(MIXIN_REPORT.split("\tMod List:")[0], neo(app))  # no list, no jars: only the id is known
    assert d.explanation.startswith("sodium tried to hook") and "  " not in d.explanation


def test_crash_help_points_at_craftd_not_prism(app):
    d = diagnose(MIXIN_REPORT, neo(app))
    tips = " ".join(d.suggestions)
    assert "Prism" not in tips and "Edit Instance" in tips and "Loader version" in tips
    loader = diagnose("Mod sodium requires neoforge 26.3.0.65 or above\nCurrently, neoforge is 26.3.0.30\n", neo(app))
    assert "Prism" not in loader.suggestions[0] and "Edit Instance" in loader.suggestions[0]
    mc = diagnose("Mod sodium requires minecraft [26.4,)\nCurrently, minecraft is 26.3\n", neo(app))
    assert mc.title == "sodium needs a different Minecraft version"  # no mod list or jar here: just the id
    assert mc.suggestions[0].startswith("Change the Minecraft version to [26.4,) in Edit Instance")
    assert mc.suggestions[0].endswith("→ Minecraft version).")
    memory = diagnose("java.lang.OutOfMemoryError: Java heap space", neo(app))
    assert memory.suggestions[0].startswith("In Settings → Memory")
    java = diagnose("has been compiled by a more recent version of the Java Runtime", neo(app))
    assert "Settings → Java" in java.suggestions[0] and "Prism" not in java.suggestions[0]
    fabric = diagnose("Mod 'Sodium' (sodium) 0.9.3 is incompatible with version 1.12.0 or earlier of mod 'Iris' "
                      "(iris), yet a conflicting version is present: 1.11.7!", neo(app))
    assert "trash can" in fabric.suggestions[1]


# ---- Change Version warns about exact pins ----------------------------------------------------------
@pytest.fixture
def pinned(app, fake):
    """Iris 1.11.7 needs exactly Sodium 0.9.2; Sodium 0.9.3 exists."""
    s092, _ = fake.add_version("sodium", "Sodium", "mc26.3-0.9.2-neoforge", ["26.3"], ["neoforge"])
    s093, _ = fake.add_version("sodium", "Sodium", "mc26.3-0.9.3-neoforge", ["26.3"], ["neoforge"])
    iris, _ = fake.add_version("iris", "Iris Shaders", "1.11.7+26.3-neoforge", ["26.3"], ["neoforge"],
                               deps=(("sodium", s092["id"]),))
    inst = app.manager.create("Neo", "26.3", "neoforge")
    fake.place(s092, inst.mods_dir)
    fake.place(iris, inst.mods_dir)
    mods = app.scanner.scan(inst)
    sodium = next(m for m in mods if m.project_id == "sodium")
    return inst, mods, sodium, s092, s093


def test_pinned_by_finds_iris(app, pinned):
    inst, mods, sodium, s092, _ = pinned
    found = app.installer.pinned_by([sodium], mods)
    assert [(d.title, t.title, vid) for d, t, vid in found] == [("Iris Shaders", "Sodium", s092["id"])]
    iris = next(m for m in mods if m.project_id == "iris")
    iris.enabled = False
    assert app.installer.pinned_by([sodium], mods) == []  # a turned-off mod doesn't need anything


def test_pinned_by_offline_is_quiet(app, fake, pinned):
    _inst, mods, sodium, *_ = pinned
    fake.online = False
    assert app.installer.pinned_by([sodium], mods) == []


def test_change_version_warns_and_asks(app, pinned, monkeypatch):
    qapp()
    from craftd.gui.dialogs import ChangeVersionDialog
    from craftd.gui.workers import Runner
    inst, mods, sodium, s092, s093 = pinned
    runner = Runner(lambda _m: None, lambda m: pytest.fail(m))
    dialog = ChangeVersionDialog(app, runner, inst, sodium, installed=mods)
    settle(runner)
    assert not dialog.pin_box.isHidden()
    note = dialog.pin_note.text()
    assert "Iris Shaders needs exactly Sodium mc26.3-0.9.2-neoforge (the one you have now)." in note
    rows = [dialog.list.item(i).text() for i in range(dialog.list.count())]
    assert any("0.9.2" in r and "installed" in r and "needed by Iris Shaders" in r for r in rows)
    assert dialog.broken_by(s093) == ["Iris Shaders"] and dialog.broken_by(s092) == []

    asked = []

    def cancel(box):
        asked.append(box.text())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", cancel)
    newer = next(i for i, v in enumerate(dialog.versions) if v["id"] == s093["id"])
    dialog.list.setCurrentRow(newer)
    dialog._pick()
    assert dialog.chosen_version is None and "Iris Shaders won't load" in asked[0]

    monkeypatch.setattr(QMessageBox, "clickedButton",
                        lambda box: next(b for b in box.buttons() if b.text() == "Install Anyway"))
    dialog._pick()
    assert dialog.chosen_version["id"] == s093["id"]


def test_change_version_without_pins_has_no_banner(app, fake):
    qapp()
    from craftd.gui.dialogs import ChangeVersionDialog
    from craftd.gui.workers import Runner
    inst = app.manager.create("F", "26.3", "fabric")
    fake.place(fake.v["sodium263"], inst.mods_dir)
    mods = app.scanner.scan(inst)
    runner = Runner(lambda _m: None, lambda m: pytest.fail(m))
    dialog = ChangeVersionDialog(app, runner, inst, mods[0], installed=mods)
    settle(runner)
    assert dialog.pin_box.isHidden()


# ---- Packs & Shaders: the new list ------------------------------------------------------------------
@pytest.fixture
def packs(app):
    qapp()
    import zipfile
    from craftd.gui.main_window import MainWindow
    inst = app.manager.create("P", "26.3", "fabric")
    rp = inst.game_dir / "resourcepacks"
    rp.mkdir(parents=True)
    for name in ("Faithful", "Bare Bones", "Stay True"):
        with zipfile.ZipFile(rp / f"{name}.zip", "w") as zf:
            zf.writestr("pack.mcmeta", "{}")
    win = MainWindow(app)
    win.resize(1100, 760)
    win.show()
    win.refresh_instances(select_id=inst.id)
    settle(win)
    win.tabs.setCurrentWidget(win.packs_tab)  # packs are listed when the tab is opened (1.9.1)
    settle(win)
    return win, inst


def click(table, row, col):
    pos = QPointF(table.visualRect(table.model().index(row, col)).center())
    QApplication.sendEvent(table.viewport(), QMouseEvent(QEvent.Type.MouseButtonPress, pos, table.viewport().mapToGlobal(pos),
                                                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                                         Qt.KeyboardModifier.NoModifier))


def test_pack_list_has_checkboxes_and_trash(packs, monkeypatch):
    win, inst = packs
    sec = win.packs_tab.resourcepacks
    t = sec.table
    assert [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())] == ["", "Name", "Size", "Kind", ""]
    assert t.c_switch is None and [t.item(r, 1).text() for r in range(3)] == ["Bare Bones", "Faithful", "Stay True"]
    assert t.item(1, 4).toolTip() == "Delete Faithful"
    assert not hasattr(sec, "remove_btn")
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    click(t, 1, 4)  # Faithful's trash can
    assert asked == ["Delete Faithful from P?"]
    assert sorted(p.name for p in (inst.game_dir / "resourcepacks").iterdir()) == ["Bare Bones.zip", "Stay True.zip"]
    settle(win)
    win.packs_tab.grab()


def test_pack_selection_bar(packs, monkeypatch):
    win, inst = packs
    sec = win.packs_tab.resourcepacks
    assert sec.top.currentIndex() == 0
    click(sec.table, 0, 1)
    click(sec.table, 2, 0)
    assert sec.top.currentIndex() == 1 and sec.selection_label.text() == "2 selected"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    sec.sel_remove_btn.click()
    assert [p.name for p in (inst.game_dir / "resourcepacks").iterdir()] == ["Faithful.zip"]
    settle(win)
    assert sec.top.currentIndex() == 0 and not sec.table.checked


def test_pack_right_click_targets(packs, monkeypatch):
    win, _ = packs
    sec = win.packs_tab.resourcepacks
    removed = []
    monkeypatch.setattr(sec, "remove_packs", lambda ps: removed.append([p.name for p in ps]))
    menus = []

    class Menu:
        def __init__(self, *_):
            self.actions = {}

        def addAction(self, text, fn):
            self.actions[text] = fn

        def exec(self, *_):
            menus.append(self)

    import craftd.gui.tabs as tabs
    monkeypatch.setattr(tabs, "QMenu", Menu)
    sec.table.set_checked([0, 1], True)
    t = sec.table
    sec._menu(t.visualRect(t.model().index(2, 1)).center())
    sec._menu(t.visualRect(t.model().index(0, 1)).center())
    menus[0].actions["Remove…"]()
    menus[1].actions["Remove…"]()
    assert "Show in Folder" in menus[0].actions and "Show in Folder" not in menus[1].actions
    assert removed == [["Stay True"], ["Bare Bones", "Faithful"]]


def test_switch_green_is_the_same_in_both_themes():
    from craftd.gui import theme
    assert theme.PALETTES["dark"]["switch_on"] == theme.PALETTES["light"]["switch_on"] == "#5cb85c"
