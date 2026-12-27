"""Files dropped onto Craftd's window (1.6.4): what each one is, and bringing in Prism/MultiMC instance zips.

    modpack      .mrpack, or a zip with modrinth.index.json → installed as a new instance
    instance     a Prism / MultiMC "Export Instance" zip (mmc-pack.json inside) → a new Craftd instance
    curseforge   a CurseForge modpack zip (manifest.json) → installed as a new instance (1.7.0, with a key)
    mod          .jar → the selected instance's mods
    resourcepack zip with pack.mcmeta and assets/ → resource packs
    shaderpack   zip with a shaders/ folder → shaders
    datapack     zip with pack.mcmeta and data/ → goes inside a world
    world        zip or folder with level.dat → the selected instance's worlds
"""

from __future__ import annotations

import json
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

KINDS = ("modpack", "instance", "curseforge", "mod", "resourcepack", "shaderpack", "datapack", "world", "unknown")
LABELS = {"modpack": "modpack", "instance": "instance", "curseforge": "CurseForge modpack", "mod": "mod",
          "resourcepack": "resource pack", "shaderpack": "shader", "datapack": "data pack", "world": "world",
          "unknown": "file"}


@dataclass
class Dropped:
    path: Path
    kind: str

    @property
    def label(self) -> str:
        return LABELS[self.kind]


def _tops(names: list[str]) -> tuple[set[str], str]:
    """(the zip's paths with a single wrapping folder taken off, that folder + "/" or "")."""
    files = [n for n in names if not n.endswith("/")]
    firsts = {n.split("/", 1)[0] for n in names if n.strip("/")}
    if len(firsts) == 1 and all("/" in n for n in files):
        prefix = firsts.pop() + "/"
        return {n[len(prefix):] for n in names if n.startswith(prefix)}, prefix
    return set(names), ""


def classify(path: Path) -> Dropped:
    suffix = path.suffix.lower()
    if path.is_dir():
        if (path / "level.dat").is_file():
            return Dropped(path, "world")
        return Dropped(path, "unknown")
    if suffix == ".jar":
        return Dropped(path, "mod")
    if suffix == ".mrpack":
        return Dropped(path, "modpack")
    if suffix != ".zip":
        return Dropped(path, "unknown")
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            inner, prefix = _tops(names)
            if "modrinth.index.json" in names:
                return Dropped(path, "modpack")
            if "mmc-pack.json" in inner:
                return Dropped(path, "instance")
            if "manifest.json" in names:
                try:
                    if json.loads(zf.read("manifest.json")).get("manifestType") == "minecraftModpack":
                        return Dropped(path, "curseforge")
                except (ValueError, KeyError, UnicodeDecodeError):
                    pass
            inner = inner | set(names)  # with and without a wrapping folder ("shaders/" can be that folder)
            if "level.dat" in inner:
                return Dropped(path, "world")
            firsts = {n.split("/", 1)[0] for n in inner if n}
            if "shaders" in firsts:
                return Dropped(path, "shaderpack")
            if "pack.mcmeta" in inner:
                if "data" in firsts and "assets" not in firsts:
                    return Dropped(path, "datapack")
                return Dropped(path, "resourcepack")
    except (zipfile.BadZipFile, OSError):
        pass
    return Dropped(path, "unknown")


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        p = PurePosixPath(name)
        if p.is_absolute() or ".." in p.parts or ":" in name:
            raise ValueError("This zip has unsafe file paths in it.")
    zf.extractall(dest)


def import_instance_zip(manager, path: Path, work_dir: Path, progress=lambda _m: None):
    """Make a Craftd instance from a Prism or MultiMC "Export Instance" zip: its Minecraft version, loader, name
    and everything in its game folder (mods, worlds, settings)."""
    from .instances import read_prism_instance
    tmp = work_dir / f"import-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True, exist_ok=True)
    inst = None
    try:
        progress(f"Unpacking {path.name}…")
        with zipfile.ZipFile(path) as zf:
            _safe_extract(zf, tmp)
        root = next((p.parent for p in [tmp / "mmc-pack.json", *tmp.glob("*/mmc-pack.json")] if p.is_file()), None)
        info = read_prism_instance(root) if root else None
        if not info:
            raise ValueError(f"{path.name} isn't an instance Craftd can read (no Minecraft version in it).")
        inst = manager.create(info["name"], info["game_version"], info["loader"], info["loader_version"])
        src = info["game_dir"]
        if src.is_dir():
            progress(f"Copying {info['name']}'s files…")
            for item in src.iterdir():
                dest = inst.game_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
        return inst
    except BaseException:
        if inst is not None:
            manager.delete(inst)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
