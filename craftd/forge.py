"""NeoForge and Forge for launching, using their own official installers.

Unlike Fabric and Quilt, NeoForge and Forge can't just be downloaded: their installer has to *build* part of
the game first (it patches Minecraft's jar for the loader). So Craftd does what Prism and the official launcher
do, with the official tools:

1. Download the installer from the loader's own Maven repository (maven.neoforged.net, maven.minecraftforge.net)
   and check it against the repository's SHA-1.
2. Run it headless ("--installClient") with Mojang's Java, into Craftd's game folder, which has the same layout
   as the official launcher's .minecraft (versions/, libraries/). The installer downloads its libraries,
   checks them, runs its patching steps, and writes a version JSON for the loader.
3. Launch from that version JSON, merged on top of Minecraft's (same as Fabric and Quilt).

The installer runs once per loader build; after that, launches reuse what it made (and work offline).
NeoForge and Forge for Minecraft 1.13 and newer use this installer. Older Forge (1.12.2 and before) has nothing to
build and its installer needs its window, so Craftd puts those in place itself: see oldforge.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

from .gamefiles import FileJob, GameFiles, GameFilesError
from .modloader import LoaderError, maven_path
from .oldforge import OldForge, is_old, read_installer

FORGE_HOSTS = {"maven.neoforged.net", "maven.minecraftforge.net"}
NAMES = {"neoforge": "NeoForge", "forge": "Forge"}
INSTALL_FLAGS = ["--installClient", "--install-client"]  # Forge's spelling, and the other one some builds use
INSTALL_TIMEOUT = 20 * 60
Progress = Callable[[str], None]


def installer_urls(loader: str, mc: str, build: str) -> list[str]:
    """Where the installer can be, most likely first."""
    if loader == "neoforge":
        if mc == "1.20.1":  # NeoForge's first builds were still called "forge"
            return [f"https://maven.neoforged.net/releases/net/neoforged/forge/{mc}-{build}/forge-{mc}-{build}-installer.jar"]
        return [f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{build}/neoforge-{build}-installer.jar"]
    if loader == "forge":
        base = "https://maven.minecraftforge.net/net/minecraftforge/forge"
        slugs = [f"{mc}-{build}"]
        if mc.startswith("1."):  # some old builds have the Minecraft version twice, or as "mc172"
            slugs += [f"{mc}-{build}-{mc}", f"{mc}-{build}-mc{mc.replace('.', '')}"]
        return [f"{base}/{s}/forge-{s}-installer.jar" for s in slugs]
    raise LoaderError(f"Not NeoForge or Forge: {loader}")


class ForgeInstalls:
    def __init__(self, games: GameFiles):
        self.games = games

    @property
    def root(self) -> Path:
        return self.games.root / "loaders"

    def _dir(self, loader: str, mc: str) -> Path:
        return self.root / loader / mc

    def _marker(self, loader: str, mc: str, build: str) -> Path:
        return self._dir(loader, mc) / f"{build}.installed.json"

    # ---- is it already installed? -----------------------------------------------------------------------------
    def installed_profile(self, loader: str, mc: str, build: str) -> dict | None:
        """The loader's version JSON if the installer already ran and everything it made is still there."""
        try:
            version_id = json.loads(self._marker(loader, mc, build).read_text(encoding="utf-8"))["id"]
            path = self.games.versions_dir / version_id / f"{version_id}.json"
            profile = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            return None
        for lib in profile.get("libraries", []):
            if not self.library_path(lib).is_file():
                return None  # something was deleted: run the installer again
        return profile

    def library_path(self, lib: dict) -> Path:
        art = (lib.get("downloads") or {}).get("artifact") or {}
        rel = art.get("path") or maven_path(lib["name"])
        return self.games.libraries_dir / rel

    # ---- getting the installer ---------------------------------------------------------------------------
    def installer(self, loader: str, mc: str, build: str, progress: Progress,
                  cancel: threading.Event | None = None) -> Path:
        who = NAMES[loader]
        last: Exception | None = None
        for url in installer_urls(loader, mc, build):
            dest = self._dir(loader, mc) / url.rsplit("/", 1)[1]
            try:
                sha1 = self.games._get_bytes(url + ".sha1", FORGE_HOSTS, who).decode("ascii", "replace").split()[0]
            except (GameFilesError, IndexError) as exc:
                last = exc
                continue
            job = FileJob(dest, url, sha1.lower(), 0, "loader")
            if not self.games._have(job):
                progress(f"Downloading the {who} {build} installer…")
                self.games._fetch(job, cancel, FORGE_HOSTS, who)
            return dest
        raise LoaderError(f"Couldn't find the {who} {build} installer for Minecraft {mc}. Check the build in "
                          f"Edit Instance. ({last})")

    @staticmethod
    def version_id(installer: Path, who: str) -> str:
        """The version JSON's name, from the installer's install_profile.json."""
        try:
            with zipfile.ZipFile(installer) as zf:
                profile = json.loads(zf.read("install_profile.json"))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
            raise LoaderError(f"The {who} installer doesn't look right: {exc}") from exc
        vid = profile.get("version")
        if not vid or any(c in vid for c in "/\\") or ".." in vid:
            raise LoaderError(f"The {who} installer doesn't say what it installs.")
        return vid

    # ---- running it ----------------------------------------------------------------------------------------------
    def ensure(self, loader: str, mc: str, build: str, java: Path, progress: Progress = lambda _m: None,
               cancel: threading.Event | None = None, step: Callable[[int, int], None] | None = None) -> dict:
        """The loader's version JSON: from an earlier install, or by running the installer now."""
        who = NAMES[loader]
        profile = self.installed_profile(loader, mc, build)
        if profile:
            if step:
                step(1000, 1000)
            return profile
        installer = self.installer(loader, mc, build, progress, cancel)
        if step:
            step(100, 1000)
        if loader == "forge" and is_old(*read_installer(installer)):
            profile = OldForge(self.games).install(installer, mc, build, self.games.version_details(mc), progress,
                                                   cancel, step)
            self._installed(loader, mc, build, profile["id"])
            if step:
                step(1000, 1000)
            return profile
        version_id = self.version_id(installer, who)
        self._run(installer, java, who, build, mc, progress, cancel, step)
        path = self.games.versions_dir / version_id / f"{version_id}.json"
        try:
            profile = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LoaderError(f"The {who} installer finished but didn't make {version_id}. "
                              f"See {self._log_path(loader, mc, build)}") from exc
        missing = [lib["name"] for lib in profile.get("libraries", []) if not self.library_path(lib).is_file()]
        if missing:
            raise LoaderError(f"The {who} installer left out {len(missing)} file(s), e.g. {missing[0]}. "
                              f"See {self._log_path(loader, mc, build)}")
        self._installed(loader, mc, build, version_id)
        if step:
            step(1000, 1000)
        return profile

    def _installed(self, loader: str, mc: str, build: str, version_id: str) -> None:
        marker = self._marker(loader, mc, build)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"id": version_id, "installed": time.time()}), encoding="utf-8")

    def _log_path(self, loader: str, mc: str, build: str) -> Path:
        return self._dir(loader, mc) / f"{build}-install.log"

    def _run(self, installer: Path, java: Path, who: str, build: str, mc: str, progress: Progress,
             cancel: threading.Event | None, step: Callable[[int, int], None] | None) -> None:
        root = self.games.root
        root.mkdir(parents=True, exist_ok=True)
        profiles = root / "launcher_profiles.json"  # the installer refuses a folder without one
        if not profiles.is_file():
            profiles.write_text(json.dumps({"profiles": {}}), encoding="utf-8")
        loader = "neoforge" if who == "NeoForge" else "forge"
        log_path = self._log_path(loader, mc, build)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        kwargs = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}
        env = dict(os.environ)
        env.pop("JAVA_TOOL_OPTIONS", None)
        last_output = ""
        with open(log_path, "w", encoding="utf-8", errors="replace") as log, \
                tempfile.TemporaryDirectory(prefix="craftd-installer-") as work:
            for flag in INSTALL_FLAGS:
                progress(f"Installing {who} {build} (only the first time; this can take a minute)…")
                cmd = [str(java), "-jar", str(installer), flag, str(root)]
                log.write("$ " + " ".join(cmd) + "\n")
                try:
                    proc = subprocess.Popen(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            stdin=subprocess.DEVNULL, env=env, text=True, encoding="utf-8",
                                            errors="replace", **kwargs)
                except OSError as exc:
                    raise LoaderError(f"Couldn't start Java to install {who}: {exc}") from exc
                lines: list[str] = []
                started = time.monotonic()
                assert proc.stdout is not None
                for line in proc.stdout:
                    log.write(line)
                    lines.append(line.rstrip())
                    text = line.strip()
                    if text:
                        last_output = text
                        progress(f"Installing {who}: {text[:90]}")
                    if step:  # it doesn't say how far along it is: creep toward 90%
                        step(min(900, 100 + len(lines) * 4), 1000)
                    if cancel and cancel.is_set():
                        proc.kill()
                        raise LoaderError("Cancelled.")
                    if time.monotonic() - started > INSTALL_TIMEOUT:
                        proc.kill()
                        raise LoaderError(f"The {who} installer took too long. See {log_path}")
                code = proc.wait()
                from .launch import signed_exit_code
                if code == 0:
                    return
                output = "\n".join(lines).lower()
                if "not a recognized option" in output or "unrecognized option" in output:
                    continue  # this installer spells it the other way
                raise LoaderError(f"The {who} installer stopped (exit code {signed_exit_code(code)}): {last_output or 'no output'}. "
                                  f"See {log_path}")
        raise LoaderError(f"This {who} installer can't install without its window. See {log_path}")
