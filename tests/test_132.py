"""1.3.2: launching NeoForge and Forge with their official installers (a fake installer and a fake java here)."""

import json
import time

import pytest

from craftd.forge import FORGE_HOSTS, ForgeInstalls, installer_urls
from craftd.launch import LaunchError
from craftd.modloader import LoaderError
from test_launch import fake_java, signed_in


def test_installer_urls():
    assert installer_urls("neoforge", "26.3", "26.3.0.17") == [
        "https://maven.neoforged.net/releases/net/neoforged/neoforge/26.3.0.17/neoforge-26.3.0.17-installer.jar"]
    assert installer_urls("neoforge", "1.20.1", "47.1.106")[0].endswith("/forge/1.20.1-47.1.106/forge-1.20.1-47.1.106-installer.jar")
    assert installer_urls("forge", "26.3", "63.0.4")[0] == (
        "https://maven.minecraftforge.net/net/minecraftforge/forge/26.3-63.0.4/forge-26.3-63.0.4-installer.jar")
    assert all(u.split("/")[2] in FORGE_HOSTS for loader in ("neoforge", "forge")
               for u in installer_urls(loader, "26.3", "1"))


@pytest.mark.parametrize("loader,build,main,vid", [
    ("neoforge", "26.3.0.17", "net.neoforged.fml.startup.Client", "neoforge-26.3.0.17"),
    ("forge", "63.0.4", "net.minecraftforge.bootstrap.ForgeBootstrap", "26.3-forge-63.0.4"),
])
def test_launch_neoforge_and_forge(app, mojang, tmp_path, loader, build, main, vid):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create(f"{loader} 26.3", "26.3", loader, build)
    said, steps = [], []
    plan = app.launcher.prepare(inst, progress=said.append, step=lambda d, t: steps.append(d))
    assert steps == sorted(steps) and steps[-1] == 1000
    assert any("Installing" in m for m in said)  # the official installer ran
    assert (app.games.versions_dir / vid / f"{vid}.json").is_file()
    assert (app.games.root / "launcher_profiles.json").is_file()
    cmd = plan.command
    assert main in cmd and "--launchTarget" in cmd
    assert "-DignoreList=client-extra,26.3.jar" in cmd  # the vanilla jar on the classpath is the one ignored
    cp = cmd[cmd.index("-cp") + 1]
    assert f"-{build}-client.jar" in cp and cp.rstrip().endswith("26.3.jar")
    game = app.launcher.start(plan)
    end = time.time() + 20
    while game.poll() is None and time.time() < end:
        time.sleep(0.05)
    assert game.poll() == 0

    # next launch: the installer doesn't run again, and nothing is downloaded
    mojang.calls.clear()
    said.clear()
    app.launcher.prepare(inst, progress=said.append)
    assert not any("Installing" in m for m in said)
    assert not [c for c in mojang.calls if "maven" in c]


def test_installer_runs_again_if_its_files_are_gone(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Neo", "26.3", "neoforge", "26.3.0.17")
    app.launcher.prepare(inst)
    jar = app.games.libraries_dir / "net/neoforged/neoforge/26.3.0.17/neoforge-26.3.0.17-client.jar"
    jar.unlink()
    said = []
    app.launcher.prepare(inst, progress=said.append)
    assert jar.is_file() and any("Installing" in m for m in said)


def test_installer_is_checked(app, mojang, tmp_path):
    url = ("https://maven.neoforged.net/releases/net/neoforged/neoforge/26.3.0.17/"
           "neoforge-26.3.0.17-installer.jar")
    mojang.corrupt.add(url)
    with pytest.raises(Exception, match="checksum|Couldn't download"):
        ForgeInstalls(app.games).installer("neoforge", "26.3", "26.3.0.17", lambda m: None)


def test_unknown_build_is_explained(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    with pytest.raises(LaunchError, match="Couldn't find the Forge 99.9.9 installer"):
        app.launcher.prepare(app.manager.create("F", "26.3", "forge", "99.9.9"))


def test_old_forge_is_explained(app, mojang, tmp_path):
    from fake_mojang import sha1, zip_of
    jar = zip_of({"install_profile.json": json.dumps({"install": {"target": "1.12.2-forge"}, "versionInfo": {}})})
    url = "https://maven.minecraftforge.net/net/minecraftforge/forge/1.12.2-14.23.5.2860/forge-1.12.2-14.23.5.2860-installer.jar"
    mojang.files[url] = jar
    mojang.files[url + ".sha1"] = sha1(jar).encode()
    path = ForgeInstalls(app.games).installer("forge", "1.12.2", "14.23.5.2860", lambda m: None)
    with pytest.raises(LoaderError, match="before Minecraft 1.13"):
        ForgeInstalls.version_id(path, "Forge")


def test_failing_installer_shows_why(app, mojang, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    mojang.add_forge("26.3", "63.0.5", flags=["--something-else"])  # neither spelling works
    with pytest.raises(LaunchError, match="can't install without its window"):
        app.launcher.prepare(app.manager.create("F", "26.3", "forge", "63.0.5"))
    log = app.games.root / "loaders" / "forge" / "26.3" / "63.0.5-install.log"
    assert "not a recognized option" in log.read_text()


def test_new_instance_and_modpacks_offer_every_loader_again(app, fake):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from craftd.gui.dialogs import NewInstanceDialog
    from craftd.gui.main_window import MainWindow
    from craftd.gui.modpacks import ModpacksDialog
    QApplication.instance() or QApplication([])
    dlg = NewInstanceDialog(app)
    assert [dlg.loader.itemData(i) for i in range(dlg.loader.count())] == [
        "vanilla", "fabric", "quilt", "neoforge", "forge"]
    assert dlg.loader.currentData() == "vanilla"  # still starts on Vanilla
    win = MainWindow(app)
    packs = ModpacksDialog(app, win.runner, win)
    assert [packs.loader.itemData(i) for i in range(packs.loader.count())] == [
        None, "fabric", "quilt", "neoforge", "forge"]
    assert packs.loader.itemText(0) == "Any loader"
