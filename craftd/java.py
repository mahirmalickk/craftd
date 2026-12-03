"""Java for Minecraft: the same Java runtimes the official launcher uses, from Mojang's servers.

Each Minecraft version says which one it needs in its version JSON ("javaVersion": {"component":
"java-runtime-epsilon", "majorVersion": 25}). Mojang lists every runtime per platform in one index;
each runtime has a manifest of files with SHA-1s. Craftd keeps them under <data>/java/<component>/.

After a runtime is installed, a small marker remembers which manifest it came from, so launching
doesn't re-check every file. "Check Java" (or a newer runtime from Mojang) checks them all again.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .gamefiles import FileJob, GameFiles, GameFilesError, os_arch

RUNTIME_INDEX = ("https://launchermeta.mojang.com/v1/products/java-runtime/"
                 "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json")
LEGACY_COMPONENT = "jre-legacy"  # Java 8, for versions too old to say
INDEX_MAX_AGE = 24 * 3600  # re-read Mojang's list once a day
MARKER = ".craftd-runtime.json"
Progress = Callable[[str], None]


class JavaError(Exception):
    expected = True


def runtime_platform() -> str:
    """Mojang's name for this computer in the runtime index."""
    arch = os_arch()
    if sys.platform.startswith("win"):
        return {"arm64": "windows-arm64", "x86": "windows-x86"}.get(arch, "windows-x64")
    if sys.platform == "darwin":
        return "mac-os-arm64" if arch == "arm64" else "mac-os"
    return "linux-i386" if arch == "x86" else "linux"


def java_executable(runtime_dir: Path, platform_id: str | None = None) -> Path:
    """Where java is inside a runtime. On Windows it's javaw.exe: no console window behind the game."""
    platform_id = platform_id or runtime_platform()
    if platform_id.startswith("windows"):
        return runtime_dir / "bin" / "javaw.exe"
    if platform_id.startswith("mac-os"):
        return runtime_dir / "jre.bundle" / "Contents" / "Home" / "bin" / "java"
    return runtime_dir / "bin" / "java"


def required_component(details: dict) -> tuple[str, int]:
    """(component, major Java version) a Minecraft version needs."""
    jv = details.get("javaVersion") or {}
    return jv.get("component") or LEGACY_COMPONENT, int(jv.get("majorVersion") or 8)


@dataclass
class InstalledRuntime:
    component: str
    version: str
    path: Path
    size: int


class JavaRuntimes:
    def __init__(self, root: Path, games: GameFiles, platform_id: str | None = None):
        self.root = root
        self.games = games  # shares its session, proxy, timeout and verified downloads (Mojang hosts only)
        self.platform_id = platform_id or runtime_platform()
        self._index: dict | None = None

    # ---- Mojang's list of runtimes -------------------------------------------------------------------
    def index(self, refresh: bool = False) -> dict:
        cached = self.root / "all.json"
        if self._index is not None and not refresh:
            return self._index
        fresh_enough = cached.is_file() and time.time() - cached.stat().st_mtime < INDEX_MAX_AGE
        if fresh_enough and not refresh:
            try:
                self._index = json.loads(cached.read_text(encoding="utf-8"))
                return self._index
            except ValueError:
                pass
        try:
            self._index = self.games._get_json(RUNTIME_INDEX)
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(self._index), encoding="utf-8")
        except GameFilesError:
            if not cached.is_file():
                raise
            self._index = json.loads(cached.read_text(encoding="utf-8"))  # offline: the last list we got
        return self._index

    def entry(self, component: str) -> dict | None:
        runtimes = (self.index().get(self.platform_id) or {}).get(component) or []
        return runtimes[0] if runtimes else None

    # ---- what's here -----------------------------------------------------------------------------------
    def runtime_dir(self, component: str) -> Path:
        return self.root / component

    def _marker(self, component: str) -> dict:
        try:
            return json.loads((self.runtime_dir(component) / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def java_path(self, component: str) -> Path | None:
        """The installed java for a component, or None."""
        exe = java_executable(self.runtime_dir(component), self.platform_id)
        return exe if exe.is_file() and self._marker(component) else None

    def installed(self) -> list[InstalledRuntime]:
        out = []
        if not self.root.is_dir():
            return out
        for d in sorted(p for p in self.root.iterdir() if p.is_dir()):
            marker = self._marker(d.name)
            if marker:
                size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                out.append(InstalledRuntime(d.name, marker.get("version", "?"), d, size))
        return out

    # ---- getting one ---------------------------------------------------------------------------------
    def ensure(self, component: str, progress: Progress = lambda _m: None,
               cancel: threading.Event | None = None, step: Callable[[int, int], None] | None = None,
               verify: bool = False) -> Path:
        """Make sure <component> is installed and current; returns its java. Works offline once installed."""
        marker = self._marker(component)
        exe = java_executable(self.runtime_dir(component), self.platform_id)
        try:
            entry = self.entry(component)
        except GameFilesError:
            if marker and exe.is_file():
                return exe  # offline, but we have it
            raise
        if not entry:
            if marker and exe.is_file():
                return exe
            raise JavaError(f"Mojang doesn't have {component} for {self.platform_id}.")
        manifest_info = entry.get("manifest") or {}
        current = marker.get("manifest") == manifest_info.get("sha1") and exe.is_file()
        if current and not verify:
            if step:
                step(1000, 1000)
            return exe
        name = (entry.get("version") or {}).get("name", component)
        progress(f"Getting Java {name}…")
        manifest = self.games._get_json(manifest_info["url"])
        self._install(component, manifest, progress, cancel, step)
        (self.runtime_dir(component) / MARKER).write_text(json.dumps(
            {"component": component, "version": name, "manifest": manifest_info.get("sha1"),
             "platform": self.platform_id}), encoding="utf-8")
        if not exe.is_file():
            raise JavaError(f"Java {name} was downloaded, but {exe.name} isn't in it.")
        return exe

    def _install(self, component: str, manifest: dict, progress: Progress,
                 cancel: threading.Event | None, step: Callable[[int, int], None] | None) -> None:
        from .extras import human_size
        base = self.runtime_dir(component)
        files = manifest.get("files") or {}
        jobs, links, executables = [], [], []
        for rel, info in files.items():
            dest = (base / rel).resolve()
            if base.resolve() not in dest.parents and dest != base.resolve():
                raise JavaError(f"Refusing a Java file outside its folder: {rel}")
            kind = info.get("type")
            if kind == "directory":
                dest.mkdir(parents=True, exist_ok=True)
            elif kind == "link":
                links.append((dest, info.get("target", "")))
            elif kind == "file":
                raw = (info.get("downloads") or {}).get("raw") or {}
                if raw.get("url"):
                    job = FileJob(dest, raw["url"], raw.get("sha1"), raw.get("size", 0), "java")
                    if info.get("executable"):
                        executables.append(dest)
                    if not self.games._have(job):
                        jobs.append(job)
        total = sum(j.size for j in jobs) or 1
        got = 0
        if jobs:
            progress(f"Downloading Java: {len(jobs)} files, {human_size(total)}…")
            with ThreadPoolExecutor(max_workers=self.games.workers) as pool:  # a few hundred small files
                futures = [pool.submit(self.games._fetch, job, cancel) for job in jobs]
                try:
                    for fut in as_completed(futures):
                        got += fut.result()
                        if step:
                            step(min(999, int(got * 1000 / total)), 1000)
                except BaseException:
                    if cancel:
                        cancel.set()
                    for f in futures:
                        f.cancel()
                    raise
        if os.name != "nt":
            for path in executables:
                if path.is_file():
                    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            for dest, target in links:
                if not dest.exists() and target:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        dest.symlink_to(target)
                    except OSError:
                        pass
        if step:
            step(1000, 1000)
