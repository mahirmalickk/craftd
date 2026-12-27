"""Instances in the official Minecraft Launcher, the Modrinth App and the CurseForge app.

Craftd links them in place, the same way as Prism and MultiMC instances: the files stay where that launcher
keeps them and Craftd plays them with its own (official) game files. Craftd only reads these launchers' own
records (launcher_profiles.json, the Modrinth App's app.db, CurseForge's minecraftinstance.json) and never
writes to them: a rename or Edit Instance in Craftd is kept by Craftd for itself.

Where each launcher keeps things:
- Minecraft Launcher: .minecraft/launcher_profiles.json (and launcher_profiles_microsoft_store.json for the
  Microsoft Store/Xbox app) lists installations; each names a version in .minecraft/versions/<id>/<id>.json and
  maybe its own game folder (gameDir). Without one it plays in .minecraft itself.
- Modrinth App: an SQLite database, app.db, in its app folder. Since mid-2026 instances are in the `instances`
  table with their Minecraft version and loader in `instance_content_sets`; before that in `profiles`. Each
  instance's folder is profiles/<path> inside the app folder (or the folder chosen in its settings).
- CurseForge: <modding folder>/Instances/<name>/minecraftinstance.json, with the game files in the same folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

EXTERNAL = {"official": "Minecraft Launcher", "modrinth": "Modrinth App", "curseforge": "CurseForge"}
LOADER_NAMES = {"vanilla", "fabric", "quilt", "forge", "neoforge"}
CURSEFORGE_LOADER_TYPES = {1: "forge", 4: "fabric", 5: "quilt", 6: "neoforge"}  # CurseForge's ModLoaderType


@dataclass
class Found:
    """One instance in another launcher."""
    launcher: str  # "official", "modrinth" or "curseforge"
    key: str  # what identifies it: its folder, or for the Minecraft Launcher the profile id in that .minecraft
    name: str
    game_version: str
    loader: str
    loader_version: str | None
    game_dir: Path
    source: Path  # .minecraft, the Modrinth App's folder, or CurseForge's Instances folder
    profile: str = ""  # Minecraft Launcher installations: the profile id in launcher_profiles.json
    problem: str = ""  # why Craftd can't play it ("" = it can)
    icon: str = ""  # the picture that launcher shows: a file path, a data: URI or a web address ("" = none)

    @property
    def summary(self) -> str:
        """"1.21.1 · NeoForge 21.1.77"; just the Minecraft version when Craftd can't play it (the loader it
        uses isn't one Craftd knows, so naming one would be wrong)."""
        from .instances import LOADER_LABELS
        if self.problem:
            return self.game_version
        loader = LOADER_LABELS.get(self.loader, self.loader.title())
        return f"{self.game_version} · {loader}" + (f" {self.loader_version}" if self.loader_version else "")


def _home() -> Path:
    return Path.home()


def default_folder(launcher: str) -> Path | None:
    """Where the launcher keeps things on this computer, if it's there."""
    home = _home()
    if launcher == "official":
        if sys.platform.startswith("win"):
            candidates = [Path(os.environ.get("APPDATA", home)) / ".minecraft"]
        elif sys.platform == "darwin":
            candidates = [home / "Library" / "Application Support" / "minecraft"]
        else:
            candidates = [home / ".minecraft"]
    elif launcher == "modrinth":
        if sys.platform.startswith("win"):
            candidates = [Path(os.environ.get("APPDATA", home)) / "ModrinthApp"]
        elif sys.platform == "darwin":
            candidates = [home / "Library" / "Application Support" / "ModrinthApp"]
        else:
            base = os.environ.get("XDG_DATA_HOME", str(home / ".local" / "share"))
            candidates = [Path(base) / "ModrinthApp"]
    elif launcher == "curseforge":
        if sys.platform.startswith("win"):
            candidates = [home / "curseforge" / "minecraft" / "Instances"]
        else:
            candidates = [home / "Documents" / "curseforge" / "minecraft" / "Instances"]
    else:
        return None
    return next((c for c in candidates if looks_like(launcher, c)), None)


def external_folder(settings, launcher: str) -> Path | None:
    """The folder to read for the Minecraft Launcher, the Modrinth App or CurseForge: the one picked before, or
    where the launcher normally keeps things."""
    saved = getattr(settings, f"{launcher}_folder", "")
    if saved and looks_like(launcher, Path(saved)):
        return Path(saved)
    return default_folder(launcher)


def looks_like(launcher: str, folder: Path) -> bool:
    """Is this the right kind of folder for the launcher?"""
    try:
        if launcher == "official":
            return any((folder / f).is_file() for f in ("launcher_profiles.json",
                                                        "launcher_profiles_microsoft_store.json"))
        if launcher == "modrinth":
            return (folder / "app.db").is_file()
        if launcher == "curseforge":
            return folder.is_dir() and any((d / "minecraftinstance.json").is_file() for d in folder.iterdir()
                                           if d.is_dir())
    except OSError:
        return False
    return False


def normalize(launcher: str, folder: Path) -> Path:
    """The folder Craftd reads, from what someone picked: CurseForge's minecraft folder or one instance in it
    means its Instances folder; a Modrinth App instance folder means the app folder."""
    if launcher == "curseforge":
        if (folder / "minecraftinstance.json").is_file():
            return folder.parent
        if (folder / "Instances").is_dir():
            return folder / "Instances"
    if launcher == "modrinth" and not (folder / "app.db").is_file():
        for up in (folder.parent, folder.parent.parent):
            if (up / "app.db").is_file():
                return up
    return folder


def find(launcher: str, folder: Path, latest: dict | None = None) -> list[Found]:
    """Every instance in that launcher's folder. `latest` = {"release": id, "snapshot": id} for the Minecraft
    Launcher's "Latest release/snapshot" installations."""
    if launcher == "official":
        return read_official(folder, latest)
    if launcher == "modrinth":
        return read_modrinth(folder)
    if launcher == "curseforge":
        return read_curseforge(folder)
    return []


# ---- Minecraft Launcher -----------------------------------------------------------------------------------
def _neoforge_minecraft(build: str) -> str:
    """Which Minecraft a NeoForge build is for: 21.1.77 → 1.21.1, 21.0.x → 1.21, 26.3.0.119 → 26.3."""
    parts = build.split(".")
    if not parts[0].isdigit():
        return ""
    if int(parts[0]) >= 26:  # since Minecraft 26.1 the NeoForge version starts with the Minecraft version
        return ".".join(parts[:2]) + (f".{parts[2]}" if len(parts) > 3 and parts[2] not in ("0", "") else "")
    minor = parts[1] if len(parts) > 1 else "0"
    return f"1.{parts[0]}" + (f".{minor}" if minor != "0" else "")


_ID_PATTERNS = [
    (re.compile(r"^fabric-loader-(?P<lv>[^-]+)-(?P<mc>.+)$"), "fabric"),
    (re.compile(r"^quilt-loader-(?P<lv>[^-]+)-(?P<mc>.+)$"), "quilt"),
    (re.compile(r"^neoforge-(?P<lv>.+)$"), "neoforge"),
    (re.compile(r"^(?P<mc>[0-9][0-9.]*)-forge-(?P<lv>.+)$"), "forge"),
    (re.compile(r"^(?P<mc>[0-9][0-9.]*)-forge(?P=mc)-(?P<lv>.+?)(?:-(?P=mc))?$"), "forge"),
    (re.compile(r"^(?P<mc>[0-9][0-9.]*)-Forge(?P<lv>[0-9][0-9.]*)(?:-(?P=mc))?$"), "forge"),
]


def _arg(args: list, flag: str) -> str | None:
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args) and isinstance(args[i + 1], str):
            return args[i + 1]
    return None


def read_version_id(mc_dir: Path, version_id: str) -> tuple[str, str, str | None, str]:
    """(Minecraft version, loader, loader version, problem) for a version in .minecraft/versions."""
    data: dict = {}
    path = mc_dir / "versions" / version_id / f"{version_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    parent = data.get("inheritsFrom") or ""
    game_args = [a for a in (data.get("arguments") or {}).get("game", []) if isinstance(a, str)]
    libraries = [lib.get("name", "") for lib in data.get("libraries", []) if isinstance(lib, dict)]

    # what the loaders' own installers write
    for lib in libraries:
        group_artifact, _, version = lib.rpartition(":") if lib.count(":") == 2 else (lib, "", "")
        if parent and group_artifact == "net.fabricmc:fabric-loader":
            return parent, "fabric", version, ""
        if parent and group_artifact == "org.quiltmc:quilt-loader":
            return parent, "quilt", version, ""
    neo = _arg(game_args, "--fml.neoForgeVersion")
    if neo:
        mc = _arg(game_args, "--fml.mcVersion") or parent or _neoforge_minecraft(neo)
        return mc, "neoforge", neo, ""
    forge = _arg(game_args, "--fml.forgeVersion")
    if forge:
        return _arg(game_args, "--fml.mcVersion") or parent, "forge", forge, ""
    for lib in libraries:  # older Forge (1.12.2 and before): net.minecraftforge:forge:<mc>-<build>
        if lib.startswith("net.minecraftforge:forge:"):
            mc_build = lib.split(":")[2]
            mc, _, build = mc_build.partition("-")
            return parent or mc, "forge", build or mc_build, ""

    # no version file (or one Craftd doesn't recognize): go by how the installers name versions
    for pattern, loader in _ID_PATTERNS:
        m = pattern.match(version_id)
        if m:
            lv = m.group("lv")
            mc = m.groupdict().get("mc") or parent or (_neoforge_minecraft(lv) if loader == "neoforge" else "")
            return mc, loader, lv, "" if mc else "Its Minecraft version isn't listed"
    if parent:  # something else on top of Minecraft, like OptiFine
        what = "OptiFine" if "optifine" in version_id.lower() else f"the add-on in “{version_id}”"
        return parent, "vanilla", None, f"Uses {what}, which Craftd can't play yet"
    return version_id, "vanilla", None, ""


def read_official(mc_dir: Path, latest: dict | None = None) -> list[Found]:
    profiles: dict[str, dict] = {}
    for name in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
        try:
            data = json.loads((mc_dir / name).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for pid, prof in (data.get("profiles") or {}).items():
            if isinstance(prof, dict):
                profiles.setdefault(pid, prof)
    found = []
    for pid, prof in profiles.items():
        kind = prof.get("type") or "custom"
        vid = prof.get("lastVersionId") or ""
        problem = ""
        if kind in ("latest-release", "latest-snapshot") or vid in ("latest-release", "latest-snapshot"):
            which = "snapshot" if "snapshot" in (kind + vid) else "release"
            name = prof.get("name") or f"Latest {which}"
            mc = (latest or {}).get(which) or _newest_downloaded(mc_dir, which)
            loader, lv = "vanilla", None
            if not mc:
                problem = "Craftd needs to be online once to know the latest version"
        else:
            name = prof.get("name") or vid or pid
            mc, loader, lv, problem = read_version_id(mc_dir, vid) if vid else ("", "vanilla", None,
                                                                               "It doesn't name a version")
        game_dir = Path(prof["gameDir"]).expanduser() if prof.get("gameDir") else mc_dir
        if not game_dir.is_absolute():
            game_dir = mc_dir / game_dir
        icon = prof.get("icon") or ""  # a built-in name like "Grass", or a picture of your own as a data: URI
        found.append(Found("official", pid, name, mc or "?", loader, lv, game_dir, mc_dir, profile=pid,
                           problem=problem, icon=icon if icon.startswith("data:image/") else ""))
    found.sort(key=lambda f: (f.problem != "", f.name.lower()))
    return found


def _newest_downloaded(mc_dir: Path, which: str) -> str | None:
    """Offline fallback for "Latest release": the newest plain release in .minecraft/versions."""
    from .versions import numeric_key
    best = None
    try:
        for d in (mc_dir / "versions").iterdir():
            f = d / f"{d.name}.json"
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("inheritsFrom") or data.get("type") != ("snapshot" if which == "snapshot" else "release"):
                continue
            if best is None or numeric_key(d.name) > numeric_key(best):
                best = d.name
    except OSError:
        return None
    return best


# ---- Modrinth App -----------------------------------------------------------------------------------------
def _open_db(db: Path) -> tuple[sqlite3.Connection, Path | None]:
    """The Modrinth App's database, read-only. While the app is open it may be busy: then read a copy."""
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2)
        con.execute("SELECT name FROM sqlite_master LIMIT 1").fetchall()
        return con, None
    except sqlite3.Error:
        tmp = Path(tempfile.mkdtemp(prefix="craftd-modrinth-"))
        for suffix in ("", "-wal", "-shm"):
            src = db.with_name(db.name + suffix)
            if src.is_file():
                shutil.copy2(src, tmp / src.name)
        return sqlite3.connect(str(tmp / db.name), timeout=2), tmp


def read_modrinth(app_dir: Path) -> list[Found]:
    db = app_dir / "app.db"
    if not db.is_file():
        return []
    con, tmp = _open_db(db)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        root = app_dir
        if "settings" in tables:
            try:
                row = con.execute("SELECT custom_dir FROM settings LIMIT 1").fetchone()
                if row and row[0]:
                    root = Path(row[0])
            except sqlite3.Error:
                pass
        if "instances" in tables and "instance_content_sets" in tables:
            rows = con.execute(
                """SELECT i.path, i.name, c.game_version, c.loader, c.loader_version, i.icon_path
                     FROM instances i
                     LEFT JOIN instance_content_sets c ON c.id = COALESCE(
                         i.applied_content_set_id,
                         (SELECT s.id FROM instance_content_sets s WHERE s.instance_id = i.id
                           ORDER BY s.modified DESC LIMIT 1))""").fetchall()
        elif "profiles" in tables:
            rows = con.execute("SELECT path, name, game_version, mod_loader, mod_loader_version, icon_path "
                               "FROM profiles").fetchall()
        else:
            rows = []
    except sqlite3.Error:
        rows = []
    finally:
        con.close()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    found = []
    for path, name, mc, loader, lv, icon in rows:
        if not path:
            continue
        folder = root / "profiles" / path
        loader = (loader or "vanilla").lower()
        problem = "" if loader in LOADER_NAMES else f"Uses {loader}, which Craftd can't play"
        if not folder.is_dir():
            problem = "Its folder is missing (still installing?)"
        found.append(Found("modrinth", str(folder), name or path, mc or "?", loader if loader in LOADER_NAMES
                           else "vanilla", lv or None, folder, app_dir, problem=problem,
                           icon=icon if icon and Path(icon).is_file() else ""))
    found.sort(key=lambda f: (f.problem != "", f.name.lower()))
    return found


# ---- CurseForge -------------------------------------------------------------------------------------------
def read_curseforge_instance(folder: Path, source: Path | None = None) -> Found | None:
    try:
        data = json.loads((folder / "minecraftinstance.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    mc = data.get("gameVersion") or ""
    base = data.get("baseModLoader") or None
    loader, lv, problem = "vanilla", None, ""
    if base:
        name = (base.get("name") or "").strip()
        loader = CURSEFORGE_LOADER_TYPES.get(base.get("type"))
        prefix = name.split("-", 1)[0].lower()
        if loader is None:
            loader = prefix if prefix in LOADER_NAMES else None
        if loader is None:
            problem = f"Uses {name or 'a loader'}, which Craftd can't play"
            loader = "vanilla"
        else:
            rest = name.split("-", 1)[1] if "-" in name and prefix in LOADER_NAMES else ""
            if rest.endswith("-" + mc):  # fabric-0.16.10-1.21.4 → 0.16.10
                rest = rest[: -len(mc) - 1]
            lv = rest or base.get("forgeVersion") or None
        mc = mc or base.get("minecraftVersion") or ""
    if not mc:
        problem = problem or "Its Minecraft version isn't listed"
    # a picture chosen in CurseForge, else the modpack's logo
    own = data.get("profileImagePath") or ""
    pack = data.get("installedModpack") if isinstance(data.get("installedModpack"), dict) else {}
    logo = pack.get("thumbnailUrl") or ""
    if own and Path(own).is_file():
        icon = own
    elif logo.startswith(("https://", "http://")):
        icon = logo
    else:
        icon = ""
    return Found("curseforge", str(folder), data.get("name") or folder.name, mc or "?", loader, lv, folder,
                 source or folder.parent, problem=problem, icon=icon)


def read_curseforge(instances_dir: Path) -> list[Found]:
    found = []
    try:
        folders = sorted(d for d in instances_dir.iterdir() if d.is_dir())
    except OSError:
        return found
    for d in folders:
        item = read_curseforge_instance(d, instances_dir)
        if item:
            found.append(item)
    found.sort(key=lambda f: (f.problem != "", f.name.lower()))
    return found
