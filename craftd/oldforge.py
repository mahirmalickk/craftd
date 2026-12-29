"""Forge for Minecraft 1.12.2 and older (1.9.0).

Forge used to be simpler: it patches the game while it starts, so nothing has to be built beforehand. Its installer
only puts a jar and some libraries in place, and it can't do that without its window. So Craftd does those steps
itself, from what the official installer says inside:

* Up to 1.12.2's build 2847, install_profile.json holds everything: "versionInfo" is the version JSON, and "install"
  names Forge's own jar, which is packed inside the installer.
* 1.12.2's last builds (2851 and up) have a version.json like newer Forge, with nothing to build.

Forge's jar comes out of the installer (whose SHA-1 was checked). Libraries come from Forge's and Mojang's servers
only, and are checked against the SHA-1 in the installer, in Minecraft's own version file, or next to the library on
the server. Two very old Scala libraries have none of those; they're downloaded over HTTPS from Forge's server without one.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import zipfile
from pathlib import Path
from typing import Callable

from .gamefiles import DownloadCancelled, FileJob, GameFiles, GameFilesError
from .log import log
from .modloader import LoaderError, library_key, maven_path

FORGE_MAVEN = "https://maven.minecraftforge.net/"
MOJANG_LIBRARIES = "https://libraries.minecraft.net/"
HOSTS = {"maven.minecraftforge.net", "libraries.minecraft.net"}
OLDEST = (1, 6)  # before 1.6, Forge had to be put inside Minecraft's jar, and fetched libraries from servers now gone
_SHA1 = re.compile(r"^[0-9a-f]{40}$")
Progress = Callable[[str], None]


def version_tuple(mc: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", mc)[:3])


def read_installer(path: Path) -> tuple[dict, dict | None]:
    """(install_profile.json, version.json or None) from an installer."""
    try:
        with zipfile.ZipFile(path) as zf:
            profile = json.loads(zf.read("install_profile.json"))
            inner = None
            if isinstance(profile.get("json"), str):
                inner = json.loads(zf.read(profile["json"].lstrip("/")))
    except (OSError, KeyError, ValueError, AttributeError, zipfile.BadZipFile) as exc:
        raise LoaderError(f"The Forge installer doesn't look right: {exc}") from exc
    return profile, inner


def is_old(profile: dict, inner: dict | None) -> bool:
    """Does Craftd install this one itself? Yes when it's from before Minecraft 1.13 and there's nothing to build."""
    if "versionInfo" in profile and "install" in profile:
        return True
    return bool(inner and inner.get("minecraftArguments") and not profile.get("processors"))


def _repo(url: str | None) -> str:
    """Where a library comes from: Mojang unless it says otherwise. Forge's old addresses moved to its Maven server."""
    if not url:
        return MOJANG_LIBRARIES
    host = re.sub(r"^https?://", "", url).split("/", 1)[0].lower()
    if host.endswith("minecraftforge.net"):
        return FORGE_MAVEN
    if host == "libraries.minecraft.net":
        return MOJANG_LIBRARIES
    raise LoaderError(f"Refusing a library that isn't from Forge or Mojang: {url}")


class OldForge:
    def __init__(self, games: GameFiles):
        self.games = games

    # ---- the version JSON ------------------------------------------------------------------------------------
    def version_json(self, mc: str, profile: dict, inner: dict | None, vanilla: dict) -> tuple[dict, list[dict]]:
        """(the version JSON to launch from, its libraries still to get). Libraries Minecraft already lists in the
        very same version are left to Minecraft, and server-only ones are left out."""
        info = dict(inner if inner is not None else profile.get("versionInfo") or {})
        made_for = profile.get("minecraft") or (profile.get("install") or {}).get("minecraft") or mc
        if made_for != mc:
            raise LoaderError(f"This Forge installer is for Minecraft {made_for}, not {mc}.")
        vid = info.get("id") or ""
        if not vid or any(c in vid for c in "/\\:") or ".." in vid or not info.get("mainClass"):
            raise LoaderError("The Forge installer doesn't say what it installs.")
        in_minecraft = {lib.get("name") for lib in vanilla.get("libraries", [])}
        libs = [lib for lib in info.get("libraries", [])
                if lib.get("name") and lib.get("clientreq") is not False and lib["name"] not in in_minecraft
                and not lib.get("natives")]
        if not info.get("inheritsFrom"):  # 1.6 copies Minecraft's whole list: only what Forge itself added counts
            libs = [lib for lib in libs if lib.get("url") or lib.get("serverreq")]
        info["inheritsFrom"] = mc
        info["libraries"] = []
        return info, libs

    # ---- Forge's own jar, out of the installer -----------------------------------------------------------------
    def _unpack(self, installer: Path, member: str, rel: str, sha1: str | None) -> tuple[Path, str, int]:
        dest = self.games.libraries_dir / rel
        try:
            with zipfile.ZipFile(installer) as zf:
                data = zf.read(member)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise LoaderError(f"Forge's own jar isn't in its installer: {exc}") from exc
        digest = hashlib.sha1(data).hexdigest()
        if sha1 and digest != sha1:
            raise LoaderError("Forge's own jar in the installer didn't match its checksum.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".craftd-tmp")
        tmp.write_bytes(data)
        tmp.replace(dest)
        return dest, digest, len(data)

    # ---- a library's checksum ------------------------------------------------------------------------------------
    def _sha1(self, lib: dict, url: str, vanilla_sums: dict[str, str]) -> str | None:
        for digest in lib.get("checksums") or []:  # the jar's own is first; the second is of a packed copy
            if isinstance(digest, str) and _SHA1.match(digest.lower()):
                return digest.lower()
        if lib["name"] in vanilla_sums:
            return vanilla_sums[lib["name"]]
        try:
            text = self.games._get_bytes(url + ".sha1", HOSTS, "Forge").decode("ascii", "replace").split()
        except GameFilesError as exc:
            if "answered 404" not in str(exc):
                raise
            text = []
        if text and _SHA1.match(text[0].lower()):
            return text[0].lower()
        log.warning("No checksum anywhere for %s: downloading it over HTTPS without one", lib["name"])
        return None

    # ---- all of it -----------------------------------------------------------------------------------------------
    def install(self, installer: Path, mc: str, build: str, vanilla: dict, progress: Progress,
                cancel: threading.Event | None = None, step: Callable[[int, int], None] | None = None) -> dict:
        """Put Forge and its libraries in place and write its version JSON. Returns that."""
        if version_tuple(mc) < OLDEST:
            raise LoaderError(f"Craftd can launch Forge for Minecraft 1.6 and newer. Forge for {mc} worked in a different "
                              "way, and the servers it needs are gone.")
        profile, inner = read_installer(installer)
        info, libs = self.version_json(mc, profile, inner, vanilla)
        own = (profile.get("install") or {}).get("path") or profile.get("path") or ""
        packed = (profile.get("install") or {}).get("filePath")
        sums = {lib["name"]: art["sha1"] for lib in vanilla.get("libraries", [])
                if (art := (lib.get("downloads") or {}).get("artifact")) and art.get("sha1") and lib.get("name")}
        done = []
        for n, lib in enumerate(libs, 1):
            if cancel and cancel.is_set():
                raise DownloadCancelled("Download cancelled.")
            name = lib["name"]
            art = (lib.get("downloads") or {}).get("artifact") or {}
            rel = maven_path(name)
            if name == own and packed:  # 1.12.2 build 2847 and before
                path, sha1, size = self._unpack(installer, packed, rel, None)
                url = ""
            elif art and not art.get("url"):  # 2851 and up: under maven/ in the installer
                path, sha1, size = self._unpack(installer, "maven/" + rel, rel, art.get("sha1"))
                url = ""
            else:
                url = _repo(art.get("url") or lib.get("url")) + rel
                sha1 = art.get("sha1") or self._sha1(lib, url, sums)
                path = self.games.libraries_dir / rel
                job = FileJob(path, url, sha1, int(art.get("size") or 0), "library")
                if not (self.games._have(job) or (sha1 and self.games._reuse(job))):
                    progress(f"Downloading Forge: {path.name}")
                    self.games._fetch(job, cancel, HOSTS, "Forge")
                size = path.stat().st_size
            done.append({"name": name, "downloads": {"artifact": {"path": rel, "url": url, "sha1": sha1 or "",
                                                                  "size": size}}})
            if step:
                step(100 + n * 850 // max(len(libs), 1), 1000)
        if own and library_key(own) not in {library_key(lib["name"]) for lib in done}:
            raise LoaderError("Forge's own jar is missing from its installer's list.")
        info["libraries"] = done
        path = self.games.versions_dir / info["id"] / f"{info['id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(info, indent=1), encoding="utf-8")
        return info
