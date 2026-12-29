"""Scanning an instance's mods folder and identifying each jar.

Every jar is fingerprinted (SHA-1) and looked up on Modrinth, so Craftd knows
which project a file belongs to no matter who installed it — Craftd, Prism, or
you dragging a file into the folder. Jars Modrinth doesn't know are looked up on
CurseForge by its own fingerprint (1.7.0); their ids start with "cf:". Results
are cached so rescans are instant.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import threading
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .instances import Instance
from .modrinth import ModrinthClient, ModrinthError

MISS_RECHECK_SECONDS = 24 * 3600  # re-ask Modrinth about unknown jars once a day


@dataclass
class LocalMod:
    path: Path
    sha1: str
    enabled: bool
    title: str
    project_id: str | None = None
    version_id: str | None = None
    version_number: str | None = None
    mod_id: str | None = None  # id from the jar's own metadata (fabric.mod.json etc.)
    icon_url: str | None = None
    page_url: str | None = None  # the project's web page (CurseForge mods carry theirs from the API)

    @property
    def filename(self) -> str:
        return self.path.name

    @property
    def key(self) -> str:
        """Stable identity for matching the same mod across instances."""
        if self.project_id:
            return self.project_id
        return f"local:{(self.mod_id or self.base_name).lower()}"

    @property
    def base_name(self) -> str:
        name = self.path.name
        return name[: -len(".disabled")] if name.endswith(".disabled") else name

    @property
    def on_modrinth(self) -> bool:
        return self.project_id is not None and not self.project_id.startswith("cf:")

    @property
    def on_curseforge(self) -> bool:
        return bool(self.project_id) and self.project_id.startswith("cf:")

    @property
    def web_page(self) -> str:
        """Where the mod lives online ("" for a local file)."""
        if self.on_curseforge:
            return self.page_url or f"https://www.curseforge.com/projects/{self.project_id[3:]}"
        return f"https://modrinth.com/mod/{self.project_id}" if self.project_id else ""

    @property
    def source(self) -> str:
        """"Modrinth", "CurseForge" or "Local file"."""
        return "CurseForge" if self.on_curseforge else "Modrinth" if self.project_id else "Local file"

    def locate(self) -> None:
        """If the jar was turned on/off since this was scanned, point at where the file is now."""
        if self.path.exists():
            return
        for name in (self.base_name, self.base_name + ".disabled"):
            if self.path.with_name(name).exists():
                self.path, self.enabled = self.path.with_name(name), not name.endswith(".disabled")
                return


RACY_NS = 2_000_000_000  # a file changed less than 2 s ago could change again with the same size and time


def settled(st) -> bool:
    """Is this file old enough that a cache keyed by its size and modified time can be trusted? (Two writes within
    the clock's resolution can leave both the same: git calls this "racy". Recent files are just read again.)"""
    return time.time_ns() - st.st_mtime_ns > RACY_NS


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def read_jar_metadata(path: Path) -> dict:
    """Best-effort {id, name, version} from a mod jar, for mods not on Modrinth."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "fabric.mod.json" in names:
                data = json.loads(zf.read("fabric.mod.json").decode("utf-8", "replace"), strict=False)
                return {"id": data.get("id"), "name": data.get("name"), "version": data.get("version")}
            if "quilt.mod.json" in names:
                data = json.loads(zf.read("quilt.mod.json").decode("utf-8", "replace"), strict=False)
                ql = data.get("quilt_loader", {})
                return {"id": ql.get("id"), "name": ql.get("metadata", {}).get("name"), "version": ql.get("version")}
            for toml_name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if toml_name in names:
                    data = tomllib.loads(zf.read(toml_name).decode("utf-8", "replace"))
                    mods = data.get("mods") or [{}]
                    m = mods[0]
                    return {"id": m.get("modId"), "name": m.get("displayName"), "version": m.get("version")}
            if "mcmod.info" in names:  # Forge mods for Minecraft 1.12.2 and older
                data = json.loads(zf.read("mcmod.info").decode("utf-8", "replace"), strict=False)
                mods = data.get("modList") if isinstance(data, dict) else data
                m = next((m for m in mods or [] if isinstance(m, dict)), {})
                version = m.get("version")
                return {"id": m.get("modid"), "name": m.get("name"),
                        "version": None if version and "$" in str(version) else version}  # "${version}": never filled in
    except (zipfile.BadZipFile, OSError, ValueError, KeyError, tomllib.TOMLDecodeError):
        pass
    return {}


def mod_files(mods_dir: Path) -> list[Path]:
    if not mods_dir.is_dir():
        return []
    return sorted(
        p for p in mods_dir.iterdir()
        if p.is_file() and (p.name.endswith(".jar") or p.name.endswith(".jar.disabled"))
    )


class HashCache:
    """sha1 -> Modrinth identity, and project_id -> title/icon, stored on disk.

    1.7.0: also each jar's SHA-1, metadata and CurseForge fingerprint by its path, size and modified time, so a
    rescan reads only the files that changed instead of hashing every jar again."""

    def __init__(self, path: Path):
        self.path = path
        self.hashes: dict[str, dict] = {}
        self.projects: dict[str, dict] = {}
        self.files: dict[str, dict] = {}  # str(path) -> {"size", "mtime", "sha1", "meta", "fp"}
        self._files_changed = False
        self.lock = threading.RLock()  # scans run in background threads, sometimes two at once
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.hashes = data.get("hashes", {})
                self.projects = data.get("projects", {})
                self.files = data.get("files", {})
            except (OSError, json.JSONDecodeError):
                pass
        self._saved = self._snapshot()

    def _snapshot(self) -> tuple[int, int]:
        return len(self.hashes), len(self.projects)

    def save(self, if_changed: bool = False) -> None:
        """Write it out. if_changed: skip the write when nothing new was learned (the scanner, every scan)."""
        with self.lock:
            if if_changed and not self._files_changed and self._snapshot() == self._saved and not self._dirty:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps({"hashes": self.hashes, "projects": self.projects, "files": self.files})
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            try:
                tmp.replace(self.path)  # never half a file, even if Craftd is closed mid-write
            except PermissionError:  # Windows: something (an antivirus) has it open right now
                self.path.write_text(text, encoding="utf-8")
                tmp.unlink(missing_ok=True)
            self._files_changed, self._dirty, self._saved = False, False, self._snapshot()

    _dirty = False

    # ---- files on disk ---------------------------------------------------------------------------------
    def _file_entry(self, path: Path) -> dict:
        """The cached entry for this file, emptied when it changed since (different size or modified time)."""
        with self.lock:
            st = path.stat()
            key = str(path)
            entry = self.files.get(key)
            if entry is None or entry.get("size") != st.st_size or entry.get("mtime") != st.st_mtime_ns \
                    or entry.get("racy"):
                entry = {"size": st.st_size, "mtime": st.st_mtime_ns}
                if not settled(st):
                    entry["racy"] = True  # use it for this scan only
                self.files[key] = entry
                self._files_changed = True
            return entry

    def _file_value(self, path: Path, field: str, compute):
        with self.lock:
            entry = self._file_entry(path)
            if field in entry:
                return entry[field]
        value = compute(path)  # outside the lock: another scan can keep going meanwhile
        with self.lock:
            entry[field] = value
            self._files_changed = True
        return value

    def file_sha1(self, path: Path) -> str:
        return self._file_value(path, "sha1", sha1_file)

    def file_meta(self, path: Path) -> dict:
        return self._file_value(path, "meta", read_jar_metadata)

    def file_fingerprint(self, path: Path) -> int:
        from .curseforge import fingerprint
        return self._file_value(path, "fp", fingerprint)

    def forget_missing(self, folders: list[Path], seen: set[str]) -> None:
        """Drop entries for files in these folders that aren't there anymore (deleted, renamed, turned on/off)."""
        with self.lock:
            prefixes = tuple(str(f) + os.sep for f in folders)
            gone = [k for k in self.files if k.startswith(prefixes) and k not in seen
                    and os.sep not in k[len(next(p for p in prefixes if k.startswith(p))):]]
            for k in gone:
                del self.files[k]
            if gone:
                self._files_changed = True

    def needs_lookup(self, sha1: str) -> bool:
        entry = self.hashes.get(sha1)
        if entry is None:
            return True
        return entry.get("miss", False) and time.time() - entry.get("checked", 0) > MISS_RECHECK_SECONDS

    def needs_cf_lookup(self, sha1: str) -> bool:
        """Modrinth doesn't know it, and CurseForge hasn't been asked (today)."""
        entry = self.hashes.get(sha1) or {}
        return entry.get("miss", False) and time.time() - entry.get("cf_checked", 0) > MISS_RECHECK_SECONDS

    def remember_version(self, sha1: str, version: dict) -> None:
        with self.lock:
            self._dirty = True
            self.hashes[sha1] = {
                "project_id": version["project_id"],
                "version_id": version["id"],
                "version_number": version.get("version_number"),
                "checked": time.time(),
            }

    def remember_miss(self, sha1: str) -> None:
        with self.lock:
            self._dirty = True
            old = self.hashes.get(sha1) or {}
            self.hashes[sha1] = {"miss": True, "checked": time.time(), **({"cf_checked": old["cf_checked"]}
                                                                          if old.get("cf_checked") else {})}

    def remember_cf_miss(self, sha1: str) -> None:
        with self.lock:
            self._dirty = True
            self.hashes.setdefault(sha1, {"miss": True, "checked": time.time()})["cf_checked"] = time.time()

    def remember_project(self, project: dict) -> None:
        with self.lock:
            self._dirty = True
            self.projects[project["id"]] = {
                "title": project.get("title"),
                "slug": project.get("slug"),
                "icon_url": project.get("icon_url"),
                "loaders": project.get("loaders"),
                **({"page_url": project["page_url"]} if project.get("page_url") else {}),
            }


class ModScanner:
    def __init__(self, client: ModrinthClient, cache: HashCache):
        self.client = client
        self.cache = cache
        self.offline = False  # set when the last lookup couldn't reach Modrinth

    def scan(self, inst: Instance) -> list[LocalMod]:
        return self.scan_many([inst])[inst.id]

    def scan_many(self, instances: list[Instance]) -> dict[str, list[LocalMod]]:
        files: dict[str, list[tuple[Path, str]]] = {}
        seen: set[str] = set()
        for inst in instances:
            files[inst.id] = []
            for p in mod_files(inst.mods_dir):
                try:
                    files[inst.id].append((p, self.cache.file_sha1(p)))  # hashed only if it changed
                    seen.add(str(p))
                except FileNotFoundError:
                    continue  # renamed (turned on/off) or deleted while we were looking: the next scan sees it
        self.cache.forget_missing([inst.mods_dir for inst in instances], seen)

        all_hashes = {h for entries in files.values() for _, h in entries}
        self._identify(all_hashes, {h: p for entries in files.values() for p, h in entries})

        result: dict[str, list[LocalMod]] = {}
        for inst in instances:
            mods = []
            for path, sha1 in files[inst.id]:
                entry = self.cache.hashes.get(sha1, {})
                project_id = entry.get("project_id")
                project = self.cache.projects.get(project_id, {}) if project_id else {}
                try:
                    meta = self.cache.file_meta(path)
                except OSError:
                    meta = {}
                title = project.get("title") or meta.get("name") or path.name.split(".jar")[0]
                mods.append(
                    LocalMod(
                        path=path, sha1=sha1, enabled=not path.name.endswith(".disabled"),
                        title=title, project_id=project_id, version_id=entry.get("version_id"),
                        version_number=entry.get("version_number") or meta.get("version"),
                        mod_id=meta.get("id"), icon_url=project.get("icon_url"),
                        page_url=project.get("page_url"),
                    )
                )
            result[inst.id] = sorted(mods, key=lambda m: m.title.lower())
        return result

    def _identify(self, hashes: set[str], paths: dict[str, Path] | None = None) -> None:
        unknown = [h for h in hashes if self.cache.needs_lookup(h)]
        self.offline = False
        try:
            if unknown:
                found = self.client.versions_from_hashes(unknown)
                for h in unknown:
                    if h in found:
                        self.cache.remember_version(h, found[h])
                    else:
                        self.cache.remember_miss(h)
            ask_cf = getattr(self.client, "has_curseforge", False) and paths
            cf_unknown = [h for h in hashes if ask_cf and h in paths and self.cache.needs_cf_lookup(h)]
            if cf_unknown:  # Modrinth didn't know these: maybe CurseForge does (by its own fingerprint)
                prints = {}
                for h in cf_unknown:
                    try:
                        prints[h] = self.cache.file_fingerprint(paths[h])
                    except OSError:
                        pass
                try:
                    found = self.client.identify_cf({h: paths[h] for h in cf_unknown}, prints)
                except ModrinthError:  # CurseForge down: ask again next scan, and keep going with Modrinth's
                    found = None
                for h in cf_unknown if found is not None else []:
                    if h in found:
                        self.cache.remember_version(h, found[h])
                    else:
                        self.cache.remember_cf_miss(h)
            needed = {
                e["project_id"] for h in hashes
                if (e := self.cache.hashes.get(h)) and e.get("project_id") and e["project_id"] not in self.cache.projects
            }
            if needed:
                for project in self.client.projects(sorted(needed)):
                    self.cache.remember_project(project)
        except ModrinthError:
            self.offline = True  # still return what the jars themselves tell us
        self.cache.save(if_changed=True)
