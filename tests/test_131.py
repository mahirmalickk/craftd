"""1.3.1: launching Fabric and Quilt; Craftd's own instances (no "Create in")."""

import json
import time

import pytest

from craftd.launch import LaunchError, can_launch
from craftd.modloader import LOADER_HOSTS, LoaderError, ModLoaders, library_key, maven_path, merge
from test_launch import fake_java, signed_in


def test_maven_paths():
    assert maven_path("net.fabricmc:fabric-loader:0.17.2") == \
        "net/fabricmc/fabric-loader/0.17.2/fabric-loader-0.17.2.jar"
    assert maven_path("org.lwjgl:lwjgl:3.3.3:natives-windows") == \
        "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3-natives-windows.jar"
    assert maven_path("a.b:c:1@zip").endswith("c-1.zip")
    assert library_key("org.ow2.asm:asm:9.8") == library_key("org.ow2.asm:asm:9.10.1") == "org.ow2.asm:asm"
    for bad in ("nope", "a:b", "a:../b:1", "a:b:1/../../x"):
        with pytest.raises(LoaderError):
            maven_path(bad)


def test_fabric_profile_and_libraries(app, mojang):
    loaders = ModLoaders(app.games)
    assert loaders.newest_stable("fabric", "26.3") == "0.17.2"  # 0.17.3 is newer but not stable
    assert loaders.newest_stable("quilt", "26.3") == "0.30.0-beta.2"  # Quilt marks none stable
    profile = loaders.ensure("fabric", "26.3", "0.17.2")
    assert profile["mainClass"] == "net.fabricmc.loader.impl.launch.knot.KnotClient"
    loader_jar = app.games.libraries_dir / maven_path("net.fabricmc:fabric-loader:0.17.2")
    assert loader_jar.is_file()
    # no hash in the profile for the loader jar: checked against Fabric's own .sha1 file instead
    assert (loader_jar.parent / (loader_jar.name + ".sha1")).is_file()
    # offline afterwards: nothing is fetched again
    mojang.calls.clear()
    ModLoaders(app.games).ensure("fabric", "26.3", "0.17.2")
    assert mojang.calls == []


def test_loader_downloads_are_checked(app, mojang):
    rel = maven_path("net.fabricmc:fabric-loader:0.17.3")
    mojang.corrupt.add("https://maven.fabricmc.net/" + rel)
    with pytest.raises(Exception, match="checksum|Couldn't download"):
        ModLoaders(app.games).ensure("fabric", "26.3", "0.17.3")
    assert not (app.games.libraries_dir / rel).exists()


def test_loader_hosts_only(app, mojang):
    url = "https://meta.fabricmc.net/v2/versions/loader/26.3/0.17.2/profile/json"
    body = json.loads(mojang.files[url])
    body["libraries"][0]["url"] = "https://evil.example.com/maven/"
    mojang.files[url] = json.dumps(body).encode()
    with pytest.raises(Exception, match="isn't from Fabric"):
        ModLoaders(app.games).ensure("fabric", "26.3", "0.17.2")
    assert "evil.example.com" not in LOADER_HOSTS


def test_unknown_build_is_explained(app):
    with pytest.raises(LoaderError, match="doesn't exist"):
        ModLoaders(app.games).profile("fabric", "26.3", "9.9.9")


def test_merge_puts_the_loader_on_top():
    vanilla = {"mainClass": "net.minecraft.client.main.Main",
               "arguments": {"game": ["--username", "${auth_player_name}"], "jvm": ["-cp", "${classpath}"]},
               "libraries": [{"name": "org.ow2.asm:asm:9.3", "downloads": {"artifact": {"path": "old/asm.jar"}}},
                             {"name": "com.mojang:brigadier:1.0", "downloads": {"artifact": {"path": "b.jar"}}}]}
    profile = {"id": "fabric-loader-0.17.2-26.3", "mainClass": "Knot",
               "arguments": {"game": [], "jvm": ["-DFabricMcEmu= net.minecraft.client.main.Main "]},
               "libraries": [{"name": "org.ow2.asm:asm:9.10.1", "url": "https://maven.fabricmc.net/"}]}
    m = merge(vanilla, profile)
    assert m["mainClass"] == "Knot"
    names = [lib["name"] for lib in m["libraries"]]
    assert names == ["org.ow2.asm:asm:9.10.1", "com.mojang:brigadier:1.0"]  # one ASM, the loader's
    assert m["arguments"]["jvm"][-1] == "-DFabricMcEmu= net.minecraft.client.main.Main "
    assert vanilla["mainClass"] == "net.minecraft.client.main.Main"  # the original isn't changed


def test_fabric_and_quilt_can_launch_forge_cant_yet(app):
    assert can_launch(app.manager.create("F", "26.3", "fabric")) is None
    assert can_launch(app.manager.create("Q", "26.3", "quilt")) is None
    assert "1.3.2" in can_launch(app.manager.create("N", "26.3", "neoforge"))


@pytest.mark.parametrize("loader,build,main", [
    ("fabric", "0.17.2", "net.fabricmc.loader.impl.launch.knot.KnotClient"),
    ("quilt", "0.30.0-beta.2", "org.quiltmc.loader.impl.launch.knot.KnotClient"),
])
def test_launch_a_loader_instance(app, tmp_path, loader, build, main):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create(f"{loader} 26.3", "26.3", loader, build)
    plan = app.launcher.prepare(inst)
    cmd = plan.command
    assert main in cmd and "net.minecraft.client.main.Main" not in cmd[:cmd.index(main) + 1]
    cp = cmd[cmd.index("-cp") + 1]
    assert f"{loader}-loader-{build}.jar" in cp and "intermediary-26.3.jar" in cp
    assert cp.count("asm-9.10.1.jar") == 1 and cp.rstrip().endswith("26.3.jar")  # the game jar last
    game = app.launcher.start(plan)
    end = time.time() + 20
    while game.poll() is None and time.time() < end:
        time.sleep(0.05)
    assert game.poll() == 0 and (inst.game_dir / "args.json").is_file()


def test_instance_without_a_loader_build_gets_the_newest_stable(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Old Fabric", "26.3", "fabric")  # made before Craftd kept track
    assert inst.loader_version is None
    plan = app.launcher.prepare(inst)
    assert "fabric-loader-0.17.2.jar" in plan.command[plan.command.index("-cp") + 1]
    assert app.manager.get(inst.id).loader_version == "0.17.2"  # remembered from now on


def test_fabric_for_a_version_it_doesnt_support(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    with pytest.raises(LaunchError, match="Fabric"):
        app.launcher.prepare(app.manager.create("F", "1.21.1", "fabric", "0.17.2"))


# ---- the window ----------------------------------------------------------------------------------------------
import os  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402


def _qapp():
    return QApplication.instance() or QApplication([])


def _settle(win, timeout=10):
    q, end = _qapp(), time.time() + timeout
    while time.time() < end:
        q.processEvents()
        if not win.runner.active:
            q.processEvents()
            return
        time.sleep(0.01)


def test_new_instance_window_starts_on_vanilla_and_has_no_create_in(app):
    from craftd.gui.dialogs import NewInstanceDialog
    _qapp()
    dlg = NewInstanceDialog(app)
    loaders = [dlg.loader.itemData(i) for i in range(dlg.loader.count())]
    assert loaders == ["vanilla", "fabric", "quilt"]  # NeoForge and Forge come back in 1.3.2
    assert dlg.loader.currentData() == "vanilla"
    dlg.version.setCurrentText("26.3")
    assert dlg.name.text() == "Vanilla 26.3"
    assert not hasattr(dlg, "launcher")


def test_import_notice_for_other_launchers(app, tmp_path):
    from craftd.gui.main_window import MainWindow
    from craftd.settings import Settings
    _qapp()
    mmc = tmp_path / "MultiMC" / "instances"
    for name in ("Survival", "Creative"):
        (mmc / name).mkdir(parents=True)
        (mmc / name / "mmc-pack.json").write_text(json.dumps({"components": [
            {"uid": "net.minecraft", "version": "26.3"}]}))
        (mmc / name / "instance.cfg").write_text(f"name={name}\n")
    app.settings.multimc_folder = str(mmc)
    win = MainWindow(app)
    _settle(win)
    assert not win.import_notice.isHidden()
    assert "2 instances in MultiMC" in win.import_label.text()
    win.dismiss_import_notice()
    assert win.import_notice.isHidden()
    assert len(Settings.load(app.home).dismissed_imports) == 2
    MainWindow(app)  # a new start: still dismissed
    (mmc / "New").mkdir()
    (mmc / "New" / "mmc-pack.json").write_text(json.dumps({"components": [{"uid": "net.minecraft", "version": "26.3"}]}))
    win.update_import_notice()
    assert not win.import_notice.isHidden() and "1 instance in MultiMC" in win.import_label.text()
    app.manager.link_prism(mmc / "New", "multimc")  # Import from brings it over
    win.update_import_notice()
    assert win.import_notice.isHidden()


def test_no_notice_without_other_launchers(app):
    from craftd.gui.main_window import MainWindow
    _qapp()
    win = MainWindow(app)
    assert win.import_notice.isHidden()


def test_launch_a_fabric_instance_from_the_window(app, tmp_path, monkeypatch):
    from craftd.gui.main_window import MainWindow
    from test_launch_gui import non_blocking_exec, wait
    _qapp()
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    inst = app.manager.create("Fabric 26.3", "26.3", "fabric", "0.17.2")
    win = MainWindow(app)
    win.refresh_instances(select_id=inst.id)
    _settle(win)
    assert win.launch_btn.isEnabled()
    non_blocking_exec(monkeypatch)
    win.launch()
    wait(lambda: (inst.game_dir / "args.json").is_file())
    args = json.loads((inst.game_dir / "args.json").read_text())
    assert "net.fabricmc.loader.impl.launch.knot.KnotClient" in args


def test_modpack_search_only_lists_launchable_loaders(app, fake):
    from craftd.gui.main_window import MainWindow
    from craftd.gui.modpacks import ModpacksDialog
    _qapp()
    win = MainWindow(app)
    dlg = ModpacksDialog(app, win.runner, win)
    _settle(win)
    assert [dlg.loader.itemData(i) for i in range(dlg.loader.count())] == [None, "fabric", "quilt"]
    assert fake.last_search["loaders"] == ["fabric", "quilt"]  # "Fabric or Quilt": no NeoForge/Forge packs yet


def test_saving_settings_keeps_dismissed_imports(app):
    from craftd.gui.dialogs import SettingsDialog
    from craftd.gui.main_window import MainWindow
    from craftd.settings import Settings
    _qapp()
    app.settings.dismissed_imports = ["/somewhere/Survival"]
    win = MainWindow(app)
    SettingsDialog(app, win.themer, win)._save()
    assert Settings.load(app.home).dismissed_imports == ["/somewhere/Survival"]
