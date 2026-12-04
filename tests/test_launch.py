"""1.3.0: Java from Mojang and launching vanilla Minecraft (with fake Mojang, Microsoft and a fake "java")."""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from craftd.accounts import Account
from craftd.gamefiles import rules_allow
from craftd.java import JavaRuntimes, java_executable, required_component, runtime_platform
from craftd.launch import LaunchError, LaunchOptions, build_command, can_launch, classpath, extract_natives, _redact
from craftd.settings import Settings

ACC = Account(uuid="11" * 16, name="Mahir", refresh_token="r", mc_token="MC-TOKEN", mc_expires=time.time() + 86400)


def signed_in(app, acc=ACC):
    app.accounts.add(Account(**{**acc.__dict__}))
    return app.accounts.active()


# ---- rules -----------------------------------------------------------------------------------------------------
def test_rules_with_features_and_os_version_ranges():
    zgc = [{"action": "allow", "os": {"name": "osx"}}, {"action": "allow", "os": {"name": "linux"}},
           {"action": "allow", "os": {"name": "windows", "versionRange": {"min": "10.0.17134"}}}]
    g1 = [{"action": "allow", "os": {"name": "windows", "versionRange": {"max": "10.0.17134"}}}]
    assert rules_allow(zgc, "windows", "x86_64", version="10.0.22631")
    assert not rules_allow(g1, "windows", "x86_64", version="10.0.22631")  # never both garbage collectors
    assert rules_allow(g1, "windows", "x86_64", version="10.0.17000") and not rules_allow(zgc, "windows", "x86_64",
                                                                                           version="10.0.17000")
    assert rules_allow(zgc, "linux", "x86_64", version="6.8")
    demo = [{"action": "allow", "features": {"is_demo_user": True}}]
    assert not rules_allow(demo, "windows", "x86_64") and rules_allow(demo, "windows", "x86_64", {"is_demo_user": True})
    old_mac = [{"action": "allow"}, {"action": "disallow", "os": {"name": "osx", "version": r"^10\.5\.\d$"}}]
    assert rules_allow(old_mac, "osx", "x86_64", version="14.5") and not rules_allow(old_mac, "osx", "x86_64",
                                                                                      version="10.5.8")


# ---- Java ------------------------------------------------------------------------------------------------------
def test_java_runtime_downloads_once_and_works_offline(app, mojang):
    rt = app.java
    assert rt.installed() == [] and rt.java_path("java-runtime-delta") is None
    steps = []
    java = rt.ensure("java-runtime-delta", step=lambda d, t: steps.append(d))
    assert java == java_executable(app.home / "java" / "java-runtime-delta") and java.is_file()
    assert steps[-1] == 1000
    if os.name != "nt":
        assert os.access(java, os.X_OK)  # marked executable
        assert (app.home / "java" / "java-runtime-delta" / "lib" / "legal").is_symlink()
    [installed] = rt.installed()
    assert (installed.component, installed.version) == ("java-runtime-delta", "21.0.13") and installed.size > 0
    # second time: nothing downloaded
    mojang.calls.clear()
    assert rt.ensure("java-runtime-delta") == java
    assert not [c for c in mojang.calls if "objects" in c]
    # offline (index older than a day can't be refreshed): still works
    offline = JavaRuntimes(rt.root, type(app.games)(app.games.root, session=_Down(), reuse_roots=[]))
    assert offline.ensure("java-runtime-delta") == java


def test_java_updates_when_mojang_has_a_newer_one(app, mojang):
    app.java.ensure("java-runtime-delta")
    mojang.add_java("java-runtime-delta", "21.0.14")
    app.java._index = None
    (app.java.root / "all.json").unlink()
    app.java.ensure("java-runtime-delta")
    assert app.java.installed()[0].version == "21.0.14"


def test_java_refuses_files_outside_its_folder(app, mojang):
    import craftd.java as javamod
    bad = json.dumps({"files": {"../evil.txt": {"type": "file", "downloads": {"raw": {
        "url": "https://piston-data.mojang.com/x", "sha1": None, "size": 1}}}}}).encode()
    mojang.files["https://piston-meta.mojang.com/v1/packages/bad/manifest.json"] = bad
    entry = [{"manifest": {"sha1": "bad", "url": "https://piston-meta.mojang.com/v1/packages/bad/manifest.json"},
              "version": {"name": "evil"}}]
    app.java._index = {app.java.platform_id: {"java-runtime-evil": entry}}
    with pytest.raises(javamod.JavaError):
        app.java.ensure("java-runtime-evil")


def test_platform_and_component_names():
    assert runtime_platform() in ("windows-x64", "windows-arm64", "windows-x86", "linux", "linux-i386", "mac-os",
                                  "mac-os-arm64")
    assert java_executable(Path("r"), "windows-x64").name == "javaw.exe"  # no console window behind the game
    assert java_executable(Path("r"), "mac-os-arm64").parts[-5:] == ("jre.bundle", "Contents", "Home", "bin", "java")
    assert required_component({"javaVersion": {"component": "java-runtime-epsilon", "majorVersion": 25}}) == \
        ("java-runtime-epsilon", 25)
    assert required_component({}) == ("jre-legacy", 8)  # very old versions don't say


class _Down:
    headers = {}

    def request(self, *a, **k):
        import requests
        raise requests.ConnectionError("offline")


# ---- the command line ---------------------------------------------------------------------------------------------
def test_modern_command_line(app, tmp_path):
    app.games.download("26.3")
    details = app.games.version_details("26.3")
    nat = tmp_path / "natives"
    cmd = build_command(details, version="26.3", java=Path("/j/bin/java"), game_dir=tmp_path / "game",
                        games=app.games, natives_dir=nat, account=ACC,
                        options=LaunchOptions(max_memory_mb=6144, min_memory_mb=1024, jvm_args="-Dfoo=bar"),
                        os_id="windows", arch="x86_64", os_ver="10.0.22631")
    assert cmd[0] == "/j/bin/java"
    main = cmd.index("net.minecraft.client.main.Main")
    jvm, game = cmd[1:main], cmd[main + 1:]
    assert "-XX:+UseZGC" in jvm and "-XX:+UseG1GC" not in jvm and "-XstartOnFirstThread" not in jvm
    # our memory comes after Mojang's -Xmx4G, so it wins, and before -cp so "-cp <classpath>" stays together
    assert jvm.index("-Xmx6144M") > jvm.index("-Xmx4G") and jvm.index("-Dfoo=bar") < jvm.index("-cp")
    assert jvm[jvm.index("-cp") + 1].count(";") >= 3  # Windows classpath separator
    assert f"-Djava.library.path={nat}/java" in jvm and "-Dminecraft.launcher.brand=Craftd" in jvm
    assert jvm[0].startswith("-Dlog4j.configurationFile=") and jvm[0].endswith("client-1.12.xml")
    cp = jvm[jvm.index("-cp") + 1].split(";")
    assert cp[-1].endswith(str(Path("versions/26.3/26.3.jar"))) and any("natives-windows" in p for p in cp)
    assert not any("natives-linux" in p for p in cp)
    assert game[game.index("--username") + 1] == "Mahir" and game[game.index("--accessToken") + 1] == "MC-TOKEN"
    assert game[game.index("--gameDir") + 1] == str(tmp_path / "game")
    assert "--demo" not in game and "--width" not in game and "--quickPlayPath" not in game
    assert not any("${" in part for part in cmd)  # every placeholder filled
    sized = build_command(details, version="26.3", java=Path("j"), game_dir=tmp_path, games=app.games,
                          natives_dir=nat, account=ACC, options=LaunchOptions(width=1280, height=720),
                          os_id="linux", arch="x86_64", os_ver="6.8")
    assert sized[sized.index("--width") + 1] == "1280"
    assert ":" in sized[sized.index("-cp") + 1]


def test_old_command_line_and_natives(app, tmp_path):
    app.games.download("1.12.2", )
    details = app.games.version_details("1.12.2")
    os_id = "windows" if os.name == "nt" else "linux"
    nat = tmp_path / "natives"
    assert extract_natives(details, app.games, nat, os_id, "x86_64") == 1
    assert (nat / ("lwjgl64.dll" if os_id == "windows" else "liblwjgl64.so")).is_file()
    assert not (nat / "META-INF").exists()
    cmd = build_command(details, version="1.12.2", java=Path("java"), game_dir=tmp_path / "g", games=app.games,
                        natives_dir=nat, account=ACC, options=LaunchOptions(), os_id=os_id, arch="x86_64",
                        os_ver="10.0.22631")
    assert f"-Djava.library.path={nat}" in cmd and "--userType" in cmd and cmd[cmd.index("--userType") + 1] == "msa"
    assert cmd[cmd.index("--userProperties") + 1] == "{}"
    cp = cmd[cmd.index("-cp") + 1]
    assert "lwjgl-platform" not in cp and "objc-bridge" not in cp  # natives unpacked, macOS-only skipped
    assert not any("${" in part for part in cmd)


def test_bad_java_arguments_are_explained(app, tmp_path):
    app.games.download("26.3")
    with pytest.raises(LaunchError, match="Java arguments"):
        build_command(app.games.version_details("26.3"), version="26.3", java=Path("j"), game_dir=tmp_path,
                      games=app.games, natives_dir=tmp_path, account=ACC,
                      options=LaunchOptions(jvm_args='-Dx="unclosed'), os_id="linux", arch="x86_64", os_ver="6")


def test_token_hidden_in_the_log():
    assert "MC-TOKEN" not in " ".join(_redact(["java", "--accessToken", "MC-TOKEN", "token:MC-TOKEN:abc"]))


# ---- launching ------------------------------------------------------------------------------------------------------
def test_every_loader_can_launch(app):
    for loader in ("vanilla", "fabric", "quilt", "neoforge", "forge"):
        assert can_launch(app.manager.create(loader, "26.3", loader)) is None


def test_launch_needs_an_account(app):
    inst = app.manager.create("V", "26.3", "vanilla")
    with pytest.raises(LaunchError) as err:
        app.launcher.prepare(inst)
    assert err.value.needs_sign_in


FAKE_INSTALLER = """
def install(jar, flag, root):
    import json, os, sys, zipfile
    with zipfile.ZipFile(jar) as zf:
        plan = json.loads(zf.read("fake-install.json"))
    if flag not in plan["flags"]:
        print("joptsimple.UnrecognizedOptionException: " + flag.lstrip("-") + " is not a recognized option")
        return 1
    if not os.path.isfile(os.path.join(root, "launcher_profiles.json")):
        print("There is no minecraft launcher profile in " + root)
        return 1
    for rel, text in plan["files"].items():
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text)
        print("Downloading library from " + rel)
    print("  MainClass: net.neoforged.installertools.ConsoleTool")
    print("The client installed successfully")
    return 0
"""


def fake_java(tmp_path, exit_code=0) -> Path:
    """A stand-in for java: records its arguments and prints like Minecraft. Run with -jar on a (fake)
    NeoForge/Forge installer, it "installs" what the installer lists, like the real one would."""
    script = tmp_path / ("fake_java.py")
    script.write_text(
        "import json, os, sys\n" + FAKE_INSTALLER +
        "if sys.argv[1:2] == ['-jar']:\n"
        "    sys.exit(install(sys.argv[2], sys.argv[3], sys.argv[4]))\n"
        "open(os.path.join(os.getcwd(), 'args.json'), 'w').write(json.dumps(sys.argv[1:]))\n"
        "print('[Render thread/INFO]: Setting user: ' + sys.argv[sys.argv.index('--username') + 1])\n"
        f"sys.exit({exit_code})\n")
    if os.name == "nt":
        launcher = tmp_path / "fake_java.bat"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        launcher = tmp_path / "fake_java"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        launcher.chmod(0o755)
    return launcher


def run(app, inst):
    plan = app.launcher.prepare(inst)
    game = app.launcher.start(plan)
    end = time.time() + 20
    while game.poll() is None and time.time() < end:
        time.sleep(0.05)
    return plan, game


def test_launch_vanilla_with_mojangs_java(app, tmp_path, monkeypatch):
    signed_in(app)
    inst = app.manager.create("Vanilla 26.3", "26.3", "vanilla")
    steps = []
    plan = app.launcher.prepare(inst, step=lambda d, t: steps.append(d))
    assert steps[0] == 0 and steps[-1] == 1000 and steps == sorted(steps)
    assert plan.java == app.java.java_path("java-runtime-delta")  # Mojang's Java, downloaded on the way
    assert app.games.client_jar("26.3").is_file()
    assert plan.command[0] == str(plan.java) and plan.game_dir == inst.game_dir
    assert plan.log_path.parent == app.home / "logs"


def test_launch_starts_the_game_and_logs_it(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(fake_java(tmp_path))
    app.settings.max_memory_mb = 3072
    inst = app.manager.create("Vanilla", "26.3", "vanilla")
    plan, game = run(app, inst)
    assert game.poll() == 0
    args = json.loads((inst.game_dir / "args.json").read_text())  # ran in the instance's game folder
    assert "-Xmx3072M" in args and args[args.index("--username") + 1] == "Mahir"
    text = plan.log_path.read_text()
    assert "Setting user: Mahir" in text and "MC-TOKEN" not in text  # the token never lands in the log


def test_launch_refreshes_an_expiring_token(app, servers, tmp_path):
    signed_in(app, Account(uuid=servers.uuid, name=servers.name, refresh_token="r", mc_token="OLD",
                           mc_expires=time.time() - 10))
    app.settings.java_path = str(fake_java(tmp_path))
    plan = app.launcher.prepare(app.manager.create("V", "26.3", "vanilla"))
    fresh = app.accounts.active()
    assert fresh.mc_token != "OLD" and fresh.mc_expires > time.time()
    assert plan.command[plan.command.index("--accessToken") + 1] == fresh.mc_token


def test_launch_offline_uses_the_saved_token(app, servers, tmp_path, monkeypatch):
    signed_in(app, Account(uuid=servers.uuid, name=servers.name, refresh_token="r", mc_token="SAVED",
                           mc_expires=time.time() - 10))
    app.settings.java_path = str(fake_java(tmp_path))
    from craftd.auth import AuthError
    monkeypatch.setattr(app.auth, "refresh", lambda *a, **k: (_ for _ in ()).throw(AuthError("offline")))
    said = []
    plan = app.launcher.prepare(app.manager.create("V", "26.3", "vanilla"), progress=said.append)
    assert plan.command[plan.command.index("--accessToken") + 1] == "SAVED"
    assert any("saved sign-in" in m for m in said)


def test_expired_sign_in_asks_to_sign_in_again(app, servers, monkeypatch):
    signed_in(app)
    from craftd.auth import AuthError
    monkeypatch.setattr(app.auth, "refresh",
                        lambda *a, **k: (_ for _ in ()).throw(AuthError("expired", needs_sign_in=True)))
    with pytest.raises(LaunchError) as err:
        app.launcher.prepare(app.manager.create("V", "26.3", "vanilla"))
    assert err.value.needs_sign_in and app.accounts.active().needs_sign_in


def test_missing_custom_java_is_explained(app, tmp_path):
    signed_in(app)
    app.settings.java_path = str(tmp_path / "nope" / "java.exe")
    with pytest.raises(LaunchError, match="Settings → Java"):
        app.launcher.prepare(app.manager.create("V", "26.3", "vanilla"))


def test_memory_settings_are_checked(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"max_memory_mb": 10, "min_memory_mb": 99999}))
    s = Settings.load(tmp_path)
    assert s.max_memory_mb == 1024 and s.min_memory_mb == 1024
