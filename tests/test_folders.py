"""1.2.2: the sidebar icon grid, folders, and custom icons."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QInputDialog, QMessageBox  # noqa: E402

from craftd.folders import FolderStore, launcher_icon  # noqa: E402
from craftd.gui.grid import ENTRY_ROLE, ICON_ROLE  # noqa: E402
from craftd.gui.main_window import MainWindow  # noqa: E402
from test_gui import boxes, qapp, settle  # noqa: E402,F401


def png(path, size=16, color=(200, 30, 30)):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(*color))
    img.save(str(path))
    return path


def test_store(tmp_path):
    store = FolderStore(tmp_path)
    survival = store.create("Survival")
    store.move("a", survival.id)
    store.move("b", survival.id)
    tests = store.create("Tests")
    store.move("b", tests.id)  # an instance lives in one folder at a time
    again = FolderStore(tmp_path)
    assert [f.name for f in again.folders] == ["Survival", "Tests"]
    assert again.folder_of("a").name == "Survival" and again.folder_of("b").name == "Tests"
    again.rename(tests.id, "Testing")
    again.rekey_instance("b", "prism-b")
    assert again.folder_of("prism-b").name == "Testing"
    again.delete(survival.id)
    assert again.folder_of("a") is None  # back in the main grid, nothing deleted
    again.forget_instance("prism-b")
    assert FolderStore(tmp_path).folders[0].instances == []
    (tmp_path / "folders.json").write_text("{broken")
    assert FolderStore(tmp_path).folders == []  # a damaged file doesn't crash Craftd


def test_icons_are_copied(tmp_path):
    store = FolderStore(tmp_path / "home")
    f = store.create("Pixel")
    src = png(tmp_path / "my-icon.png")
    store.set_folder_icon(f.id, src)
    store.set_instance_icon("inst", src)
    src.unlink()  # deleting the original doesn't lose the icon
    assert store.icon_path(store.get(f.id).icon).is_file()
    assert store.icon_path(store.instance_icons["inst"]).is_file()
    old = store.icon_path(store.get(f.id).icon)
    store.reset_folder_icon(f.id)
    assert not old.exists() and store.get(f.id).icon == ""
    try:
        store.set_folder_icon(f.id, tmp_path / "notes.txt")
        raise AssertionError("a text file isn't an icon")
    except ValueError:
        pass


def test_launcher_icon(app, tmp_path):
    root = tmp_path / "PrismLauncher"
    inst_dir = root / "instances" / "FO"
    inst_dir.mkdir(parents=True)
    (inst_dir / "instance.cfg").write_text("[General]\niconKey=fabulously-optimized\nname=FO\n")
    (inst_dir / "mmc-pack.json").write_text(json.dumps({"components": [{"uid": "net.minecraft", "version": "26.3"}]}))
    (root / "icons").mkdir()
    png(root / "icons" / "fabulously-optimized.png", 64)
    inst = app.manager.link_prism(inst_dir)
    assert launcher_icon(inst).name == "fabulously-optimized.png"
    (inst_dir / "instance.cfg").write_text("iconKey=grass\nname=FO\n")  # a built-in Prism icon: not a file
    assert launcher_icon(inst) is None


def test_grid_and_folders(qapp, app, boxes, monkeypatch, tmp_path):
    a = app.manager.create("Alpha", "26.2", "fabric")
    b = app.manager.create("Bravo", "26.2", "fabric")
    c = app.manager.create("Charlie", "26.3", "fabric")
    win = MainWindow(app)
    win.resize(1100, 700)
    win.show()
    settle(qapp, win)
    assert [win.list.item(r).text() for r in range(win.list.count())] == ["Alpha", "Bravo", "Charlie"]
    assert not win.list.item(0).data(ICON_ROLE).isNull()  # the default grass block

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Survival", True))
    win.new_folder(with_instance=b.id)
    texts = [win.list.item(r).text() for r in range(win.list.count())]
    assert texts == ["Alpha", "Charlie", "Survival"]  # folders come after the instances
    assert win.list.item(2).data(ENTRY_ROLE)[0] == "folder"

    win.list.dropped_on_folder.emit(c.id, win.entries[2][1].id)  # drag Charlie onto the folder
    assert [win.list.item(r).text() for r in range(win.list.count())] == ["Alpha", "Survival"]

    win._tile_clicked(win.list.item(1))  # open the folder
    assert [win.list.item(r).text() for r in range(win.list.count())] == ["Bravo", "Charlie"]
    assert win.section.text() == "SURVIVAL" and not win.back_btn.isHidden()
    assert win.current().name == "Alpha"  # opening a folder doesn't change what's shown on the right
    win.list.setCurrentRow(1)
    assert win.current().name == "Charlie" and win.title.fullText() == "Charlie"

    menu = [x.text() for x in win.instance_menu(c).actions()]
    assert "Move to Folder" in menu and "Change Icon…" in menu
    win.move_to_folder(c.id, None)  # Out of the Folder
    assert [win.list.item(r).text() for r in range(win.list.count())] == ["Bravo"]

    win.back_btn.click()
    assert win.section.text() == "INSTANCES" and win.back_btn.isHidden()

    win.refresh_instances(select_id=b.id)  # selecting an instance in a folder opens that folder
    assert win.open_folder_id is not None and win.current().name == "Bravo"

    # custom icons: small pixel art stays sharp
    folder_id = app.folders.folders[0].id
    win.change_icon("folder", folder_id, png(tmp_path / "f.png", 8, (10, 200, 10)))
    win.change_icon("instance", b.id, png(tmp_path / "i.png", 16, (200, 10, 10)))
    pm = win.list.item(0).data(ICON_ROLE).toImage()
    assert pm.pixelColor(pm.width() // 2, pm.height() // 2).red() == 200
    win.show_folder(None)
    folder_item = next(win.list.item(r) for r in range(win.list.count())
                       if win.list.item(r).data(ENTRY_ROLE)[0] == "folder")
    img = folder_item.data(ICON_ROLE).toImage()
    assert img.pixelColor(img.width() // 2, img.height() // 2).green() == 200
    assert [x.text() for x in win.folder_menu(app.folders.folders[0]).actions() if x.text()] == [
        "Survival", "Open", "Rename Folder…", "Change Icon…", "Reset Icon", "Delete Folder…"]

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win.delete_folder(folder_id)
    assert [win.list.item(r).text() for r in range(win.list.count())] == ["Alpha", "Bravo", "Charlie"]
    assert a.root.exists() and b.root.exists()


def test_deleting_an_instance_cleans_up(qapp, app, monkeypatch):
    a = app.manager.create("Alpha", "26.2", "fabric")
    f = app.folders.create("Box")
    app.folders.move(a.id, f.id)
    win = MainWindow(app)
    win.refresh_instances(select_id=a.id)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win.delete_instance()
    assert app.folders.get(f.id).instances == []


def test_default_icons_are_editable_pngs(qapp, tmp_path, monkeypatch):
    """The defaults come from assets/icons/*.png (so they can be redrawn); the drawn pixel maps are the fallback."""
    from craftd.gui import grid
    for name in ("instance", "folder"):
        img = QImage(str(grid.ICONS_DIR / f"{name}.png"))
        assert (img.width(), img.height()) == (16, 16)
    red = png(tmp_path / "instance.png", 16, (220, 0, 0))
    monkeypatch.setattr(grid, "ICONS_DIR", tmp_path)
    pm = grid.default_instance_icon(48).toImage()
    assert pm.pixelColor(24, 24).red() == 220  # an edited PNG is used as-is
    assert not grid.default_folder_icon(48).isNull()  # folder.png missing here: the drawn one is used
    assert red.exists()
