"""Launching Minecraft: turn a version JSON, an account and an instance into a running game.

1. Game files are checked (and anything missing downloaded) with GameFiles.
2. The right Java comes from Mojang (java.py), or the one set in Settings → Java.
3. The account's Minecraft token is refreshed if it's about to expire.
4. The command line is built from the version JSON: JVM arguments, the classpath (every library for
   this OS + the game jar), the main class, then the game arguments, with ${placeholders} filled in.
5. Java starts in the instance's game folder. Its output goes to a log file, so the game keeps running
   (and never blocks on a full pipe) even if Craftd is closed.

Vanilla (1.3.0), Fabric and Quilt (1.3.1: their profile is merged on top, see modloader.py), NeoForge and
Forge (1.3.2: their official installer runs once, then its version JSON is merged on top, see forge.py).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .accounts import Account
from .auth import CLIENT_ID, AuthError
from .gamefiles import GameFiles, GameFilesError, os_arch, os_name, os_version, rules_allow
from .instances import Instance
from .java import JavaError, JavaRuntimes, required_component

log = logging.getLogger(__name__)
Progress = Callable[[str], None]
Step = Callable[[int, int], None]

LAUNCHER_NAME = "Craftd"
SUPPORTED_LOADERS = {"vanilla", "fabric", "quilt", "neoforge", "forge"}
NEXT_LOADER_VERSION: dict[str, str] = {}  # loaders that come in a later version (none right now)
_PLACEHOLDER = re.compile(r"\$\{([^}]+)\}")


class LaunchError(Exception):
    expected = True

    def __init__(self, message: str, needs_sign_in: bool = False):
        super().__init__(message)
        self.needs_sign_in = needs_sign_in


def can_launch(inst: Instance) -> str | None:
    """None if Craftd can launch this instance, else why not (in plain words)."""
    if inst.loader in SUPPORTED_LOADERS:
        return None
    when = NEXT_LOADER_VERSION.get(inst.loader)
    soon = f" That comes in Craftd {when}." if when else ""
    return f"Craftd can't launch {inst.loader_label} instances yet.{soon}"


@dataclass
class LaunchOptions:
    max_memory_mb: int = 4096
    min_memory_mb: int = 512
    java_path: str = ""  # "" = Mojang's Java for each version
    jvm_args: str = ""  # extra arguments, e.g. "-XX:+UseZGC"
    width: int = 0  # 0 = Minecraft's own default window size
    height: int = 0


@dataclass
class LaunchPlan:
    inst: Instance
    version: str
    java: Path
    command: list[str]
    game_dir: Path
    log_path: Path
    account_name: str
    env: dict = field(default_factory=dict)


# ---- building the command line -------------------------------------------------------------------------------
def _fill(text: str, values: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def _arguments(entries: list, values: dict, features: dict, os_id: str, arch: str, version: str) -> list[str]:
    out: list[str] = []
    for entry in entries or []:
        if isinstance(entry, str):
            out.append(_fill(entry, values))
            continue
        if not rules_allow(entry.get("rules"), os_id, arch, features, version):
            continue
        value = entry.get("value")
        for v in ([value] if isinstance(value, str) else value or []):
            out.append(_fill(v, values))
    return out


def classpath(details: dict, games: GameFiles, version: str, os_id: str | None = None,
              arch: str | None = None, os_ver: str | None = None) -> list[Path]:
    """Every library this OS needs (as jars on the classpath), then the game jar. Old-style "natives"
    classifiers aren't on it: they're unpacked into the natives folder instead."""
    paths: list[Path] = []
    seen: set[Path] = set()
    for lib in details.get("libraries", []):
        if not rules_allow(lib.get("rules"), os_id, arch, None, os_ver):
            continue
        art = (lib.get("downloads") or {}).get("artifact")
        if art and art.get("path"):
            p = games.libraries_dir / art["path"]
            if p not in seen:
                seen.add(p)
                paths.append(p)
    paths.append(games.client_jar(version))
    return paths


def extract_natives(details: dict, games: GameFiles, dest: Path, os_id: str | None = None,
                    arch: str | None = None) -> int:
    """Unpack old-style native libraries (.dll/.so/.dylib) for versions before 1.19. Returns how many files."""
    os_id = os_id or os_name()
    bits = "32" if (arch or os_arch()) == "x86" else "64"
    count = 0
    for lib in details.get("libraries", []):
        key = (lib.get("natives") or {}).get(os_id)
        if not key or not rules_allow(lib.get("rules"), os_id, arch):
            continue
        nat = ((lib.get("downloads") or {}).get("classifiers") or {}).get(key.replace("${arch}", bits))
        if not nat or not nat.get("path"):
            continue
        jar = games.libraries_dir / nat["path"]
        exclude = tuple((lib.get("extract") or {}).get("exclude") or ["META-INF/"])
        with zipfile.ZipFile(jar) as zf:
            for member in zf.infolist():
                name = member.filename
                if member.is_dir() or name.startswith(exclude) or ".." in Path(name).parts:
                    continue
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.is_file() or target.stat().st_size != member.file_size:
                    with zf.open(member) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                count += 1
    return count


def prepare_assets(details: dict, games: GameFiles, game_dir: Path) -> Path:
    """Very old versions read assets by name, not by hash: copy them where they look. Returns ${game_assets}."""
    info = details.get("assetIndex") or {}
    index_path = games.assets_dir / "indexes" / f"{info.get('id', 'legacy')}.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return games.assets_dir
    if index.get("map_to_resources"):
        target = game_dir / "resources"
    elif index.get("virtual"):
        target = games.assets_dir / "virtual" / info.get("id", "legacy")
    else:
        return games.assets_dir
    for name, obj in (index.get("objects") or {}).items():
        h = obj.get("hash", "")
        src = games.assets_dir / "objects" / h[:2] / h
        dst = target / name
        if ".." in Path(name).parts or not src.is_file():
            continue
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    return target


def build_command(details: dict, *, version: str, java: Path, game_dir: Path, games: GameFiles,
                  natives_dir: Path, account: Account, options: LaunchOptions, game_assets: Path | None = None,
                  os_id: str | None = None, arch: str | None = None, os_ver: str | None = None) -> list[str]:
    os_id, arch = os_id or os_name(), arch or os_arch()
    os_ver = os_version() if os_ver is None else os_ver
    sep = ";" if os_id == "windows" else ":"
    cp = classpath(details, games, version, os_id, arch, os_ver)
    asset_index = (details.get("assetIndex") or {}).get("id", "legacy")
    logging_info = ((details.get("logging") or {}).get("client") or {})
    features = {"has_custom_resolution": bool(options.width and options.height)}
    values = {
        "auth_player_name": account.name,
        "version_name": version,
        "game_directory": str(game_dir),
        "assets_root": str(games.assets_dir),
        "game_assets": str(game_assets or games.assets_dir),
        "assets_index_name": asset_index,
        "auth_uuid": account.uuid.replace("-", ""),
        "auth_access_token": account.mc_token,
        "auth_session": f"token:{account.mc_token}:{account.uuid.replace('-', '')}",
        "auth_xuid": str(account.extra.get("xuid", "0")),
        "clientid": CLIENT_ID,
        "user_type": "msa",
        "user_properties": "{}",
        "version_type": details.get("type", "release"),
        "natives_directory": str(natives_dir),
        "launcher_name": LAUNCHER_NAME,
        "launcher_version": __version__,
        "classpath": sep.join(str(p) for p in cp),
        "classpath_separator": sep,
        "library_directory": str(games.libraries_dir),
        "resolution_width": str(options.width),
        "resolution_height": str(options.height),
    }
    args = details.get("arguments")
    if args:  # 1.13 and newer
        jvm = _arguments(args.get("jvm", []), values, features, os_id, arch, os_ver)
        game = _arguments(args.get("game", []), values, features, os_id, arch, os_ver)
    else:  # older: one string of game arguments, and the launcher supplies the JVM basics
        jvm = []
        if os_id == "windows":
            jvm.append("-XX:HeapDumpPath=MojangTricksIntelDriversForPerformance_javaw.exe_minecraft.exe.heapdump")
        if os_id == "osx":
            jvm.append("-XstartOnFirstThread")
        if arch == "x86":
            jvm.append("-Xss1M")
        jvm += [_fill(a, values) for a in details.get("craftdExtraJvm", [])]  # a mod loader's, if any
        jvm += [f"-Djava.library.path={natives_dir}", f"-Dminecraft.launcher.brand={LAUNCHER_NAME}",
                f"-Dminecraft.launcher.version={__version__}", "-cp", values["classpath"]]
        game = [_fill(a, values) for a in (details.get("minecraftArguments") or "").split()]
        if features["has_custom_resolution"]:
            game += ["--width", str(options.width), "--height", str(options.height)]
    if logging_info.get("argument") and (logging_info.get("file") or {}).get("id"):
        config = games.assets_dir / "log_configs" / logging_info["file"]["id"]
        if config.is_file():
            jvm.insert(0, logging_info["argument"].replace("${path}", str(config)))
    # Craftd's memory and extra arguments go last, so they win over the version's defaults (e.g. -Xmx4G)
    ours = [f"-Xms{options.min_memory_mb}M", f"-Xmx{options.max_memory_mb}M"]
    try:
        ours += shlex.split(options.jvm_args, posix=os_id != "windows") if options.jvm_args.strip() else []
    except ValueError as exc:
        raise LaunchError(f"Settings → Java → Java arguments has a problem: {exc}") from exc
    if "-cp" in jvm:  # keep "-cp <classpath>" together, with ours before it
        i = jvm.index("-cp")
        jvm = jvm[:i] + ours + jvm[i:]
    else:
        jvm += ours
    main = details.get("mainClass")
    if not main:
        raise LaunchError(f"Minecraft {version}'s version file has no main class.")
    return [str(java)] + jvm + [main] + game


# ---- the running game -------------------------------------------------------------------------------------
def signed_exit_code(code: int | None) -> int | None:
    """Windows reports exit codes as unsigned 32-bit numbers: 4294967295 is really -1. Show them signed."""
    if code is not None and code > 0x7FFFFFFF:
        return code - 0x100000000
    return code


class GameProcess:
    """A running Minecraft. Its output goes to a file (it can outlive Craftd)."""

    def __init__(self, plan: LaunchPlan, popen: subprocess.Popen, log_file):
        self.plan = plan
        self.popen = popen
        self._log_file = log_file
        self.started = time.time()
        self.stopped_by_user = False

    @property
    def pid(self) -> int:
        return self.popen.pid

    def poll(self) -> int | None:
        code = self.popen.poll()
        if code is not None and self._log_file and not self._log_file.closed:
            self._log_file.close()
        return signed_exit_code(code)

    def stop(self) -> None:
        self.stopped_by_user = True
        try:
            self.popen.terminate()
        except OSError:
            pass

    def tail(self, lines: int = 40) -> str:
        try:
            text = self.plan.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join(text.splitlines()[-lines:])


class Launcher:
    def __init__(self, app):
        self.app = app

    @property
    def games(self) -> GameFiles:
        return self.app.games

    @property
    def java(self) -> JavaRuntimes:
        return self.app.java

    def options(self) -> LaunchOptions:
        s = self.app.settings
        return LaunchOptions(max_memory_mb=s.max_memory_mb, min_memory_mb=min(s.min_memory_mb, s.max_memory_mb),
                             java_path=s.java_path, jvm_args=s.jvm_args)

    def account(self, progress: Progress) -> Account:
        store = self.app.accounts
        acc = store.active()
        if not acc:
            raise LaunchError("Sign in with your Microsoft account first: Settings → Accounts → Add Account.",
                              needs_sign_in=True)
        if acc.needs_sign_in:
            raise LaunchError(f"{acc.name} needs to sign in again: Settings → Accounts.", needs_sign_in=True)
        try:
            fresh = self.app.auth.refresh(acc, progress=progress)
        except AuthError as exc:
            if exc.needs_sign_in:
                acc.needs_sign_in = True
                store.save()
                raise LaunchError(str(exc), needs_sign_in=True) from exc
            if acc.mc_token:  # offline or Microsoft is down: the old token still starts the game
                log.warning("Couldn't refresh %s's sign-in (%s); launching with the saved one", acc.name, exc)
                progress("Couldn't reach Microsoft: starting with your saved sign-in (servers may not work).")
                return acc
            raise LaunchError(str(exc)) from exc
        if fresh is not acc:
            store.add(fresh, make_active=True)
        return fresh

    def prepare(self, inst: Instance, progress: Progress = lambda _m: None,
                cancel: threading.Event | None = None, step: Step | None = None) -> LaunchPlan:
        """Everything before starting Java. step() reports 0..1000 across the whole thing."""
        why = can_launch(inst)
        if why:
            raise LaunchError(why)
        version = inst.game_version
        report = (lambda lo, hi: (lambda d, t: step(lo + (hi - lo) * d // max(t, 1), 1000))) if step else \
            (lambda lo, hi: None)
        if step:
            step(0, 1000)
        account = self.account(progress)
        progress(f"Checking Minecraft {version}'s files…")
        try:
            self.games.download(version, progress=progress, cancel=cancel, step=report(10, 500))
            details = self.games.version_details(version)
        except GameFilesError as exc:
            raise LaunchError(str(exc)) from exc
        options = self.options()
        if options.java_path:
            java = Path(options.java_path).expanduser()
            if not java.is_file():
                raise LaunchError(f"The Java set in Settings → Java isn't there anymore: {java}")
        else:
            component, major = required_component(details)
            progress(f"Checking Java {major}…")
            try:
                java = self.java.ensure(component, progress=progress, cancel=cancel, step=report(500, 750))
            except (GameFilesError, JavaError) as exc:
                raise LaunchError(f"Couldn't get Java {major}: {exc}") from exc
        if inst.loader != "vanilla":  # after Java: NeoForge's and Forge's installers need it
            try:
                details = self._with_loader(inst, details, java, progress, cancel, report(750, 980))
            except GameFilesError as exc:
                raise LaunchError(str(exc)) from exc
        if cancel and cancel.is_set():
            raise LaunchError("Cancelled.")
        game_dir = inst.game_dir
        game_dir.mkdir(parents=True, exist_ok=True)
        natives = self.games.root / "natives" / version
        for sub in ("", "java", "jna", "lwjgl", "netty"):
            (natives / sub).mkdir(parents=True, exist_ok=True)
        progress("Getting ready…")
        try:
            extract_natives(details, self.games, natives)
        except (OSError, zipfile.BadZipFile) as exc:
            raise LaunchError(f"Couldn't unpack Minecraft's native libraries: {exc}") from exc
        game_assets = prepare_assets(details, self.games, game_dir)
        command = build_command(details, version=version, java=java, game_dir=game_dir, games=self.games,
                                natives_dir=natives, account=account, options=options, game_assets=game_assets)
        logs = self.app.home / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", inst.name).strip("-") or "instance"
        if step:
            step(1000, 1000)
        return LaunchPlan(inst, version, java, command, game_dir, logs / f"game-{safe}.log", account.name)

    def _with_loader(self, inst: Instance, details: dict, java: Path, progress: Progress, cancel, step) -> dict:
        """The instance's loader on top of Minecraft. Uses the instance's loader build; one that doesn't say
        (made before Craftd kept track) gets the newest stable one, saved so it stays the same."""
        from .forge import ForgeInstalls
        from .modloader import ModLoaders, merge
        build = inst.loader_version
        if not build:
            progress(f"Finding the newest {inst.loader_label} for Minecraft {inst.game_version}…")
            if inst.loader in ("fabric", "quilt"):
                build = ModLoaders(self.games).newest_stable(inst.loader, inst.game_version)
            else:
                try:
                    build = self.app.default_loader_version(inst.loader, inst.game_version)
                except ValueError as exc:
                    raise LaunchError(f"{exc}. Pick a {inst.loader_label} build in Edit Instance.") from exc
            if build and inst.kind in ("craftd", "external"):  # keep playing the same build from now on
                try:
                    if inst.kind == "external":
                        self.app.manager._set_overrides(inst, loader_version=build)  # only the build: names etc.
                        # keep following the other launcher
                    else:
                        self.app.manager.set_loader_version(inst, build)
                except (OSError, AttributeError, ValueError, StopIteration):
                    pass
        if inst.loader in ("fabric", "quilt"):
            profile = ModLoaders(self.games).ensure(inst.loader, inst.game_version, build, progress=progress,
                                                    cancel=cancel, step=step)
        else:
            profile = ForgeInstalls(self.games).ensure(inst.loader, inst.game_version, build, java,
                                                       progress=progress, cancel=cancel, step=step)
        return merge(details, profile)

    def start(self, plan: LaunchPlan) -> GameProcess:
        log_file = open(plan.log_path, "wb")
        header = f"Craftd {__version__} starting Minecraft {plan.version} for {plan.inst.name} as {plan.account_name}\n"
        log_file.write(header.encode())
        log_file.write(("Command: " + " ".join(_redact(plan.command)) + "\n\n").encode(errors="replace"))
        log_file.flush()
        kwargs = {}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = 0x08000000 | 0x00000200  # no console window; own process group
        else:
            kwargs["start_new_session"] = True  # keeps running if Craftd closes
        env = dict(os.environ)
        env.pop("JAVA_TOOL_OPTIONS", None)  # a system-wide setting there can break the game
        env.update(plan.env)
        try:
            popen = subprocess.Popen(plan.command, cwd=plan.game_dir, stdout=log_file, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, env=env, **kwargs)
        except OSError as exc:
            log_file.close()
            raise LaunchError(f"Couldn't start Java ({plan.java}): {exc}") from exc
        log.info("Started Minecraft %s for %s (pid %s)", plan.version, plan.inst.name, popen.pid)
        return GameProcess(plan, popen, log_file)


def _redact(command: list[str]) -> list[str]:
    """The command for the log, without the access token."""
    out, hide = [], False
    for part in command:
        out.append("********" if hide else part)
        hide = part == "--accessToken"
    return [re.sub(r"token:[^:]+:", "token:********:", p) for p in out]


def system_memory_mb() -> int | None:
    """How much RAM this computer has, for Settings → Memory. None if unknown."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys // (1024 * 1024))
            return None
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3)
            return int(out.stdout.strip()) // (1024 * 1024)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None
