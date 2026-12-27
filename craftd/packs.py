"""Resource packs and shaders: what an instance has, installing them from Modrinth, removing them.

Resource packs go in the instance's resourcepacks folder and shaders in shaderpacks, as .zip files.
Shaders only work with a shader mod: Iris (Fabric, Quilt, NeoForge; it needs Sodium) or Oculus (Forge).
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .installer import InstallReport
from .instances import Instance
from .modrinth import ModrinthClient, ModrinthError, primary_file

Progress = Callable[[str], None]


def _noop(_: str) -> None:
    pass


@dataclass(frozen=True)
class PackKind:
    key: str            # Modrinth project_type: "resourcepack" or "shader"
    folder: str         # folder inside the instance's game folder
    noun: str           # "resource pack" / "shader"
    plural: str
    loaders: tuple      # Modrinth "loaders" a build must list (empty = any)


RESOURCE_PACKS = PackKind("resourcepack", "resourcepacks", "resource pack", "resource packs", ())
SHADERS = PackKind("shader", "shaderpacks", "shader", "shaders", ("iris", "optifine"))  # Iris loads OptiFine-style packs
KINDS = {k.key: k for k in (RESOURCE_PACKS, SHADERS)}

# Shader mods. Iris is on Fabric, Quilt and NeoForge; Oculus is the Forge port.
IRIS, SODIUM, OCULUS = "iris", "sodium", "oculus"  # Modrinth slugs
SHADER_MOD_IDS = {"YL57xq9U", "GchcoXML"}           # Modrinth project ids of Iris and Oculus
SHADER_MOD_JAR_IDS = {"iris", "oculus"}             # ids inside the jars, for mods added as files


@dataclass
class InstalledPack:
    path: Path
    size: int

    @property
    def name(self) -> str:
        return self.path.stem if self.path.is_file() else self.path.name

    @property
    def is_folder(self) -> bool:
        return self.path.is_dir()


def pack_dir(inst: Instance, kind: PackKind) -> Path:
    return inst.game_dir / kind.folder


def _size(path: Path) -> int:
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


def installed(inst: Instance, kind: PackKind) -> list[InstalledPack]:
    """The packs in an instance: .zip files and unzipped folders, A to Z."""
    folder = pack_dir(inst, kind)
    if not folder.is_dir():
        return []
    items = [p for p in folder.iterdir() if (p.is_file() and p.suffix.lower() == ".zip") or p.is_dir()]
    return [InstalledPack(p, _size(p)) for p in sorted(items, key=lambda p: p.name.lower())]


def remove(pack: InstalledPack) -> None:
    if pack.path.is_dir():
        shutil.rmtree(pack.path)
    else:
        pack.path.unlink(missing_ok=True)


def add_files(inst: Instance, kind: PackKind, paths) -> tuple[list[str], list[str]]:
    """Copy .zip packs from the computer into the instance. Returns (added, skipped)."""
    folder = pack_dir(inst, kind)
    added, skipped = [], []
    for raw in paths:
        src = Path(raw)
        if not (src.is_file() and src.suffix.lower() == ".zip"):
            skipped.append(f"{src.name} (not a .zip file)")
            continue
        dest = folder / src.name
        if dest.exists():
            skipped.append(f"{src.name} (already there)")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        added.append(src.name)
    return added, skipped


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def has_shader_mod(mods) -> bool:
    """Is Iris or Oculus among these mods (enabled)?"""
    return any(m.enabled and (m.project_id in SHADER_MOD_IDS or (m.mod_id or "").lower() in SHADER_MOD_JAR_IDS)
               for m in mods)


def shader_mod_name(inst: Instance) -> str:
    return "Oculus" if inst.loader == "forge" else "Iris + Sodium"


class PackInstaller:
    def __init__(self, client: ModrinthClient, cache=None):
        self.client = client
        self.cache = cache  # a mods.HashCache: packs are hashed again only when they change
        self.stable_first = True  # Settings → Mods

    def versions(self, inst: Instance, kind: PackKind, project_id: str) -> list[dict]:
        return self.client.project_versions(project_id, list(kind.loaders) or None, [inst.game_version])

    def resolve(self, inst: Instance, kind: PackKind, project_id: str) -> dict | None:
        versions = self.versions(inst, kind, project_id)
        if not versions:
            return None
        if not self.stable_first:
            return versions[0]
        return next((v for v in versions if v.get("version_type") == "release"), versions[0])

    def installed_ids(self, inst: Instance, kind: PackKind) -> set[str]:
        """Modrinth project ids of the .zip packs already in the instance (folders can't be looked up)."""
        hashes = {}
        for p in installed(inst, kind):
            if p.path.is_file():
                try:
                    hashes[self.cache.file_sha1(p.path) if self.cache else sha1_file(p.path)] = p
                except OSError:
                    pass
        if self.cache:
            self.cache.save(if_changed=True)
        if not hashes:
            return set()
        try:
            found = self.client.versions_from_hashes(list(hashes))
        except ModrinthError:
            return set()
        return {v["project_id"] for v in found.values() if v.get("project_id")}

    def install(self, inst: Instance, kind: PackKind, queue: dict[str, dict | None], titles: dict[str, str],
                progress: Progress = _noop) -> InstallReport:
        """queue: {project_id: chosen version or None for the best one}."""
        report = InstallReport()
        folder = pack_dir(inst, kind)
        for pid, version in queue.items():
            title = titles.get(pid, pid)
            try:
                if version is None:
                    progress(f"Finding the best build of {title}…")
                    version = self.resolve(inst, kind, pid)
                if not version:
                    report.failed.append(f"{title}: no build for Minecraft {inst.game_version}")
                    continue
                f = primary_file(version)
                dest = folder / f["filename"]
                if dest.exists():
                    report.skipped.append(title)
                    continue
                progress(f"Downloading {title} {version.get('version_number', '')}…")
                self.client.download(f["url"], dest, f.get("hashes", {}).get("sha1"))
                report.installed.append(f"{title} {version.get('version_number', '')}".strip())
            except ModrinthError as exc:
                report.failed.append(f"{title}: {exc}")
        return report

    @staticmethod
    def install_shader_mod(installer, inst: Instance, progress: Progress = _noop) -> InstallReport:
        """Add Iris (which brings Sodium) or, on Forge, Oculus. Dependencies are always pulled in here:
        Iris without Sodium doesn't start."""
        candidates = [OCULUS] if inst.loader == "forge" else [IRIS, OCULUS]
        version = None
        for slug in candidates:
            progress(f"Finding {slug.capitalize()} for {inst.summary}…")
            version = installer.resolve_project(inst, slug)
            if version:
                break
        if not version:
            report = InstallReport()
            report.failed.append(f"{shader_mod_name(inst)}: no build for {inst.summary} yet")
            return report
        before = installer.auto_dependencies
        installer.auto_dependencies = True
        try:
            return installer.install_versions(inst, [version], progress)
        finally:
            installer.auto_dependencies = before
