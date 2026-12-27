"""Minecraft's own files (v2, step 2): the game jar, libraries and assets for any version, from Mojang.

Where they come from (the same places the official launcher and Prism use):
    piston-meta.mojang.com                 the version list, and each version's details (version JSON)
    piston-data.mojang.com                 game jars, asset indexes, logging configs
    libraries.minecraft.net                libraries (LWJGL, Mojang's own, ...)
    resources.download.minecraft.net       assets: sounds, languages, textures (named by their SHA-1)

Where they go: Craftd's data folder / game /
    versions/<id>/<id>.json, <id>.jar      the version JSON and the game itself
    libraries/<maven path>                 libraries
    assets/indexes/<id>.json               which assets a version uses
    assets/objects/<ab>/<abcdef...>        the assets themselves
    assets/log_configs/<file>              log4j config the game is started with

Every file has a size and SHA-1 from Mojang, and each one is checked. Files already here are skipped. Copies
already on this computer (Prism's or the official launcher's folders) are copied instead of downloaded, then
checked the same way. Only Mojang's hosts are used.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

from .log import log
from .modrinth import USER_AGENT, apply_proxy

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
ASSET_BASE = "https://resources.download.minecraft.net"
MOJANG_HOSTS = {"piston-meta.mojang.com", "piston-data.mojang.com", "launchermeta.mojang.com", "launcher.mojang.com",
                "libraries.minecraft.net", "resources.download.minecraft.net"}
Progress = Callable[[str], None]


class GameFilesError(Exception):
    expected = True  # network trouble, bad file: one line in the log, not a crash


class DownloadCancelled(GameFilesError):
    pass


def os_name() -> str:
    """The OS name Mojang's library rules use."""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "osx"
    return "linux"


def os_arch() -> str:
    m = platform.machine().lower()
    if m in ("arm64", "aarch64"):
        return "arm64"
    return "x86" if m in ("x86", "i386", "i686") else "x86_64"


def os_version() -> str:
    """The OS version Mojang's rules compare against (e.g. Windows "10.0.22631")."""
    if sys.platform.startswith("win"):
        return platform.version()
    if sys.platform == "darwin":
        return platform.mac_ver()[0]
    return platform.release()


def _version_tuple(text: str) -> tuple[int, ...]:
    parts = []
    for bit in re.split(r"[.\-_]", text or ""):
        if not bit.isdigit():
            break
        parts.append(int(bit))
    return tuple(parts)


def _os_matches(cond: dict, os_id: str, arch: str, version: str) -> bool:
    if cond.get("name") and cond["name"] != os_id:
        return False
    if cond.get("arch") and cond["arch"] != arch:
        return False
    if cond.get("version"):  # older JSONs: a regex, e.g. "^10\\.5\\.\\d$"
        try:
            if not re.search(cond["version"], version or ""):
                return False
        except re.error:
            return False
    rng = cond.get("versionRange")  # newer JSONs: {"min": "10.0.17134"} / {"max": ...}
    if rng:
        have = _version_tuple(version)
        if not have:
            return False
        if rng.get("min") and have < _version_tuple(rng["min"]):
            return False
        if rng.get("max") and have > _version_tuple(rng["max"]):
            return False
    return True


def rules_allow(rules: list | None, os_id: str | None = None, arch: str | None = None,
                features: dict | None = None, version: str | None = None) -> bool:
    """Mojang's rules: the last matching rule decides; no rules means allowed.

    Rules can test the OS (name, arch, version) and launcher "features" (demo mode, custom resolution,
    quick play...). Libraries never use features; for launch arguments, a feature Craftd doesn't
    turn on (features=None or missing) makes that rule not match."""
    if not rules:
        return True
    os_id, arch = os_id or os_name(), arch or os_arch()
    version = os_version() if version is None else version
    allowed = False
    for rule in rules:
        wanted = rule.get("features")
        if wanted is not None:
            have = features or {}
            if any(bool(have.get(k)) != bool(v) for k, v in wanted.items()):
                continue
        cond = rule.get("os") or {}
        if cond and not _os_matches(cond, os_id, arch, version):
            continue
        allowed = rule.get("action") == "allow"
    return allowed


@dataclass
class FileJob:
    path: Path
    url: str
    sha1: str | None
    size: int = 0
    kind: str = "file"  # "client", "library", "native", "asset", "index", "logging"


@dataclass
class GamePlan:
    """Everything one Minecraft version needs on disk."""
    version: str
    details: dict
    jobs: list[FileJob] = field(default_factory=list)

    @property
    def total_size(self) -> int:
        return sum(j.size for j in self.jobs)

    def count(self, kind: str) -> int:
        return sum(1 for j in self.jobs if j.kind == kind)


@dataclass
class DownloadReport:
    version: str
    downloaded: int = 0
    reused: int = 0  # copied from Prism's / the official launcher's folders
    already_here: int = 0
    bytes_downloaded: int = 0

    def summary(self) -> str:
        from .extras import human_size
        parts = [f"All of Minecraft {self.version}'s files are here"]
        bits = []
        if self.downloaded:
            bits.append(f"downloaded {self.downloaded} file(s), {human_size(self.bytes_downloaded)}")
        if self.reused:
            bits.append(f"reused {self.reused} from your other launchers")
        if self.already_here:
            bits.append(f"{self.already_here} already here")
        return parts[0] + (": " + ", ".join(bits) if bits else "") + "."


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def other_launcher_roots() -> list[Path]:
    """Folders where Prism / the official launcher keep libraries and assets: copies to reuse."""
    roots = []
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            roots += [Path(appdata) / ".minecraft", Path(appdata) / "PrismLauncher"]
    elif sys.platform == "darwin":
        support = Path.home() / "Library" / "Application Support"
        roots += [support / "minecraft", support / "PrismLauncher"]
    else:
        roots += [Path.home() / ".minecraft", Path.home() / ".local" / "share" / "PrismLauncher"]
    return [r for r in roots if r.is_dir()]


class GameFiles:
    step_interval = 0.05  # seconds between progress-bar updates

    def __init__(self, root: Path, session: requests.Session | None = None, timeout: float = 30,
                 reuse_roots: list[Path] | None = None, workers: int = 8):
        self.root = root
        self.session = session or requests.Session()
        if hasattr(self.session, "headers"):
            self.session.headers.update({"User-Agent": USER_AGENT})
        self.timeout = timeout
        self.reuse_roots = other_launcher_roots() if reuse_roots is None else reuse_roots
        self.workers = workers
        self._manifest: dict | None = None
        # 1.7.0: files already checked against Mojang's SHA-1, by path, size and modified time, so a launch doesn't
        # read and hash the whole client jar and every library again (only files that changed are hashed)
        self._checked: dict[str, list] | None = None
        self._checked_changed = False
        self._checked_lock = threading.Lock()

    def configure_network(self, proxy: str = "system", host: str = "", port: int = 8080, timeout: float = 20) -> None:
        self.timeout = max(timeout, 30)
        if isinstance(self.session, requests.Session):
            apply_proxy(self.session, proxy, host, port)

    # ---- paths -------------------------------------------------------------------------------------
    @property
    def versions_dir(self) -> Path:
        return self.root / "versions"

    @property
    def libraries_dir(self) -> Path:
        return self.root / "libraries"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    def client_jar(self, version: str) -> Path:
        return self.versions_dir / version / f"{version}.jar"

    # ---- talking to Mojang -------------------------------------------------------------------------
    def _check_host(self, url: str, hosts: set[str] | None = None, who: str = "Mojang") -> None:
        if urlparse(url).scheme != "https" or urlparse(url).hostname not in (hosts or MOJANG_HOSTS):
            raise GameFilesError(f"Refusing a download that isn't from {who}: {url}")

    def _get_json(self, url: str, hosts: set[str] | None = None, who: str = "Mojang") -> dict:
        try:
            return json.loads(self._get_bytes(url, hosts, who))
        except ValueError as exc:
            raise GameFilesError(f"{who} sent something that isn't valid JSON") from exc

    def _get_bytes(self, url: str, hosts: set[str] | None = None, who: str = "Mojang") -> bytes:
        self._check_host(url, hosts, who)
        try:
            resp = self.session.request("GET", url, timeout=self.timeout)
        except requests.RequestException as exc:
            raise GameFilesError(f"Couldn't reach {who}'s servers. Check your internet connection. "
                                 f"({exc.__class__.__name__})") from exc
        if resp.status_code != 200:
            raise GameFilesError(f"{who}'s servers answered {resp.status_code} for {urlparse(url).path}")
        return resp.content

    def manifest(self, refresh: bool = False) -> dict:
        """The list of every Minecraft version. Saved so it works offline for versions already downloaded."""
        cached = self.versions_dir / "version_manifest_v2.json"
        if self._manifest is not None and not refresh:
            return self._manifest
        try:
            self._manifest = self._get_json(MANIFEST_URL)
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(self._manifest), encoding="utf-8")
        except GameFilesError:
            if not cached.is_file():
                raise
            self._manifest = json.loads(cached.read_text(encoding="utf-8"))
        return self._manifest

    def version_details(self, version: str) -> dict:
        """The version JSON: which jar, libraries, assets and Java a version needs."""
        path = self.versions_dir / version / f"{version}.json"
        entry = next((v for v in self.manifest().get("versions", []) if v.get("id") == version), None)
        if path.is_file() and (not entry or not entry.get("sha1") or self.sha1_of(path) == entry["sha1"]):
            return json.loads(path.read_text(encoding="utf-8"))
        if not entry:
            raise GameFilesError(f"Mojang doesn't list a Minecraft version called {version}")
        raw = self._get_bytes(entry["url"])
        if entry.get("sha1") and hashlib.sha1(raw).hexdigest() != entry["sha1"]:
            raise GameFilesError(f"Minecraft {version}'s details didn't match Mojang's checksum")
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise GameFilesError("Mojang sent something that isn't valid JSON") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)  # exactly as Mojang sent it, so its checksum still matches next time
        return data

    # ---- what a version needs ----------------------------------------------------------------------
    def plan(self, version: str, os_id: str | None = None, arch: str | None = None) -> GamePlan:
        details = self.version_details(version)
        p = GamePlan(version, details)
        client = (details.get("downloads") or {}).get("client")
        if not client:
            raise GameFilesError(f"Minecraft {version} has no game jar to download")
        p.jobs.append(FileJob(self.client_jar(version), client["url"], client.get("sha1"), client.get("size", 0),
                              "client"))

        os_id = os_id or os_name()
        seen: set[Path] = set()
        for lib in details.get("libraries", []):
            if not rules_allow(lib.get("rules"), os_id, arch):
                continue
            downloads = lib.get("downloads") or {}
            art = downloads.get("artifact")
            if art and art.get("url"):
                dest = self.libraries_dir / art["path"]
                if dest not in seen:
                    seen.add(dest)
                    p.jobs.append(FileJob(dest, art["url"], art.get("sha1"), art.get("size", 0), "library"))
            # older versions: platform natives as a "classifier" of the library (extracted at launch)
            natives_key = (lib.get("natives") or {}).get(os_id)
            if natives_key:
                bits = "32" if (arch or os_arch()) == "x86" else "64"
                nat = (downloads.get("classifiers") or {}).get(natives_key.replace("${arch}", bits))
                if nat and nat.get("url"):
                    dest = self.libraries_dir / nat["path"]
                    if dest not in seen:
                        seen.add(dest)
                        p.jobs.append(FileJob(dest, nat["url"], nat.get("sha1"), nat.get("size", 0), "native"))

        logging_file = (((details.get("logging") or {}).get("client") or {}).get("file")) or {}
        if logging_file.get("url"):
            p.jobs.append(FileJob(self.assets_dir / "log_configs" / logging_file["id"], logging_file["url"],
                                  logging_file.get("sha1"), logging_file.get("size", 0), "logging"))

        index_info = details.get("assetIndex") or {}
        if index_info.get("url"):
            index_path = self.assets_dir / "indexes" / f"{index_info['id']}.json"
            index = self._asset_index(index_path, index_info)
            objects = {}
            for obj in (index.get("objects") or {}).values():
                h = obj.get("hash", "")
                if len(h) == 40:
                    objects[h] = obj.get("size", 0)
            for h, size in sorted(objects.items()):
                p.jobs.append(FileJob(self.assets_dir / "objects" / h[:2] / h, f"{ASSET_BASE}/{h[:2]}/{h}", h, size,
                                      "asset"))
        return p

    def _asset_index(self, path: Path, info: dict) -> dict:
        if not (path.is_file() and (not info.get("sha1") or self.sha1_of(path) == info["sha1"])):
            self._fetch(FileJob(path, info["url"], info.get("sha1"), info.get("size", 0), "index"))
        return json.loads(path.read_text(encoding="utf-8"))

    # ---- getting the files -------------------------------------------------------------------------
    # ---- remembering checked files ------------------------------------------------------------------
    @property
    def _checked_file(self) -> Path:
        return self.root / "checked-files.json"

    def _checked_map(self) -> dict[str, list]:
        with self._checked_lock:
            if self._checked is None:
                try:
                    self._checked = json.loads(self._checked_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    self._checked = {}
            return self._checked

    def _remember(self, path: Path, sha1: str) -> None:
        try:
            st = path.stat()
        except OSError:
            return
        if time.time_ns() - st.st_mtime_ns < 2_000_000_000:
            return  # just written: hashed once more next time, when its time can be trusted
        checked = self._checked_map()
        with self._checked_lock:
            checked[str(path)] = [st.st_size, st.st_mtime_ns, sha1]
            self._checked_changed = True

    def sha1_of(self, path: Path) -> str:
        """The file's SHA-1, hashed only if it changed since Craftd last hashed it."""
        st = path.stat()
        entry = self._checked_map().get(str(path))
        if entry and entry[0] == st.st_size and entry[1] == st.st_mtime_ns:
            return entry[2]
        sha1 = _sha1(path)
        self._remember(path, sha1)
        return sha1

    def save_checked(self) -> None:
        with self._checked_lock:
            if not self._checked_changed or self._checked is None:
                return
            # forget files that are gone, so the list doesn't grow forever
            self._checked = {k: v for k, v in self._checked.items() if Path(k).exists()}
            text = json.dumps(self._checked)
            self._checked_changed = False
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self._checked_file.with_name(self._checked_file.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self._checked_file)
        except OSError:
            pass  # only a speed-up: next time the files are hashed again

    def _have(self, job: FileJob) -> bool:
        if not job.path.is_file():
            return False
        if job.size and job.path.stat().st_size != job.size:
            return False
        if job.kind == "asset":  # assets are named by their hash and never change: the size check is enough
            return True
        return not job.sha1 or self.sha1_of(job.path) == job.sha1

    def _reuse(self, job: FileJob) -> bool:
        """Copy the file from Prism's or the official launcher's folder, if it's there and matches."""
        if job.kind == "asset":
            rel = Path("assets") / job.path.relative_to(self.assets_dir)
        elif job.kind in ("library", "native"):
            rel = Path("libraries") / job.path.relative_to(self.libraries_dir)
        else:
            return False
        for root in self.reuse_roots:
            src = root / rel
            if src.is_file() and (not job.size or src.stat().st_size == job.size) \
                    and (not job.sha1 or _sha1(src) == job.sha1):
                job.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = job.path.with_name(job.path.name + ".craftd-tmp")
                shutil.copyfile(src, tmp)
                tmp.replace(job.path)
                if job.sha1:
                    self._remember(job.path, job.sha1)
                return True
        return False

    def _fetch(self, job: FileJob, cancel: threading.Event | None = None, hosts: set[str] | None = None,
               who: str = "Mojang") -> int:
        self._check_host(job.url, hosts, who)
        job.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = job.path.with_name(job.path.name + ".craftd-tmp")
        last_error = None
        for attempt in range(3):
            if cancel and cancel.is_set():
                raise DownloadCancelled("Download cancelled.")
            h, got = hashlib.sha1(), 0
            try:
                with self.session.request("GET", job.url, stream=True, timeout=self.timeout) as resp:
                    if resp.status_code != 200:
                        raise GameFilesError(f"{resp.status_code} for {job.path.name}")
                    with open(tmp, "wb") as out:
                        for chunk in resp.iter_content(1 << 16):
                            if cancel and cancel.is_set():
                                raise DownloadCancelled("Download cancelled.")
                            out.write(chunk)
                            h.update(chunk)
                            got += len(chunk)
                if job.sha1 and h.hexdigest() != job.sha1:
                    raise GameFilesError(f"{job.path.name} didn't match {who}'s checksum")
                tmp.replace(job.path)
                if job.kind != "asset":
                    self._remember(job.path, h.hexdigest())
                return got
            except DownloadCancelled:
                tmp.unlink(missing_ok=True)
                raise
            except (requests.RequestException, GameFilesError, OSError) as exc:
                tmp.unlink(missing_ok=True)
                last_error = exc
                time.sleep(0.5 * (attempt + 1))
        raise GameFilesError(f"Couldn't download {job.path.name}: {last_error}")

    def download(self, version: str, progress: Progress = lambda _m: None,
                 cancel: threading.Event | None = None,
                 step: Callable[[int, int], None] | None = None) -> DownloadReport:
        """Make sure everything Minecraft <version> needs is here. Safe to run again: only what's missing is fetched.

        step(done, total) reports overall progress in thousandths (0..1000), for a bar that starts empty
        and fills steadily: a little for reading the file list, then every file counts once it's here,
        whether it was already here, copied from another launcher, or downloaded (by size)."""
        from .extras import human_size
        total_units = 1000
        last_step = [-1, 0.0]

        def report_step(value: float, force: bool = False) -> None:
            if not step:
                return
            v = max(0, min(total_units, int(value)))
            now = time.monotonic()
            if v != last_step[0] and (force or now - last_step[1] > self.step_interval or v == total_units):
                last_step[0], last_step[1] = v, now
                step(v, total_units)

        report_step(0, force=True)
        progress(f"Reading Minecraft {version}'s file list…")
        plan = self.plan(version)
        report = DownloadReport(version)
        start = 20  # 2% for reading the list
        report_step(start, force=True)
        n = max(len(plan.jobs), 1)
        per_file = (total_units - start) / n
        settled = [0]  # files that are here now (already, copied or downloaded)

        def check() -> None:
            if cancel and cancel.is_set():
                raise DownloadCancelled("Download cancelled.")

        todo = []
        progress(f"Checking Minecraft {version}'s files…")
        for job in plan.jobs:
            check()
            if self._have(job):
                report.already_here += 1
                settled[0] += 1
                report_step(start + settled[0] * per_file)
            else:
                todo.append(job)
        if todo:
            progress(f"Checking your other launchers for {len(todo)} file(s)…")
        missing = []
        for job in todo:
            check()
            if self._reuse(job):
                report.reused += 1
                settled[0] += 1
                report_step(start + settled[0] * per_file)
            else:
                missing.append(job)

        total_bytes = sum(j.size for j in missing)
        base = start + settled[0] * per_file
        share = len(missing) * per_file  # the rest of the bar, spread by size
        lock, done, last = threading.Lock(), [0], [0.0]
        if missing:
            progress(f"Downloading Minecraft {version}: {len(missing)} file(s), {human_size(total_bytes)}…")
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                futures = [pool.submit(self._fetch, job, cancel) for job in missing]
                try:
                    for fut in as_completed(futures):
                        got = fut.result()
                        with lock:
                            done[0] += 1
                            report.bytes_downloaded += got
                            if total_bytes:
                                frac = min(report.bytes_downloaded / total_bytes, 1.0)
                            else:
                                frac = done[0] / len(missing)
                            report_step(base + share * frac)
                            now = time.monotonic()
                            if now - last[0] > 0.2 or done[0] == len(missing):
                                last[0] = now
                                progress(f"Downloading Minecraft {version}: {done[0]}/{len(missing)} files · "
                                         f"{human_size(report.bytes_downloaded)} of {human_size(total_bytes)}")
                except BaseException:
                    if cancel:
                        cancel.set()  # stop the other downloads quickly
                    for f in futures:
                        f.cancel()
                    raise
            report.downloaded = len(missing)
        report_step(total_units, force=True)
        self.save_checked()
        log.info("Game files for %s: %d downloaded, %d reused, %d already here", version, report.downloaded,
                 report.reused, report.already_here)
        return report

    def installed_versions(self) -> list[str]:
        """Versions whose game jar is downloaded."""
        if not self.versions_dir.is_dir():
            return []
        return sorted(d.name for d in self.versions_dir.iterdir() if (d / f"{d.name}.jar").is_file())

    def disk_usage(self) -> int:
        if not self.root.is_dir():
            return 0
        return sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file())
