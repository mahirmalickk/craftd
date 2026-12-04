"""Fabric and Quilt for launching: their official "launcher profiles", and the libraries those list.

Fabric's meta server (meta.fabricmc.net) and Quilt's (meta.quiltmc.org) give, for a Minecraft version and a
loader version, a small version JSON in the official launcher's format: the loader's main class, a few extra
arguments, and its libraries (Mixin, ASM, Intermediary, the loader itself) with the Maven repository each
comes from. Prism and the official launcher's Fabric installer use the same thing.

Craftd downloads those libraries only from Fabric's and Quilt's own Maven repositories, checks each against
its SHA-1 (from the profile, or the repository's .sha1 file when the profile doesn't list one), keeps them
with Minecraft's other libraries, and saves the profile so launching works offline afterwards.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Callable

from .gamefiles import DownloadCancelled, FileJob, GameFiles, GameFilesError

LOADER_HOSTS = {"meta.fabricmc.net", "maven.fabricmc.net", "meta.quiltmc.org", "maven.quiltmc.org"}
PROFILE_URLS = {
    "fabric": "https://meta.fabricmc.net/v2/versions/loader/{mc}/{loader}/profile/json",
    "quilt": "https://meta.quiltmc.org/v3/versions/loader/{mc}/{loader}/profile/json",
}
VERSIONS_URLS = {  # loader builds that work with a Minecraft version, newest first
    "fabric": "https://meta.fabricmc.net/v2/versions/loader/{mc}",
    "quilt": "https://meta.quiltmc.org/v3/versions/loader/{mc}",
}
NAMES = {"fabric": "Fabric", "quilt": "Quilt"}
_SAFE = re.compile(r"^[A-Za-z0-9._+\-]+$")
Progress = Callable[[str], None]


class LoaderError(GameFilesError):
    expected = True


def maven_path(name: str) -> str:
    """"group:artifact:version[:classifier][@ext]" → "group/path/artifact/version/artifact-version[-classifier].ext"."""
    coords, _, ext = name.partition("@")
    parts = coords.split(":")
    if len(parts) < 3 or not all(parts):
        raise LoaderError(f"Not a library name: {name}")
    group, artifact, version = parts[:3]
    classifier = parts[3] if len(parts) > 3 else ""
    if any(".." in p or "/" in p or "\\" in p for p in parts):
        raise LoaderError(f"Refusing a strange library name: {name}")
    file = f"{artifact}-{version}" + (f"-{classifier}" if classifier else "") + f".{ext or 'jar'}"
    return "/".join(group.split(".") + [artifact, version, file])


def library_key(name: str) -> str:
    """"group:artifact" (plus classifier), to spot the same library in two versions."""
    parts = name.partition("@")[0].split(":")
    return ":".join(parts[:2] + parts[3:4])


class ModLoaders:
    """Fabric/Quilt profiles and libraries, stored next to Minecraft's own files."""

    def __init__(self, games: GameFiles):
        self.games = games

    @property
    def root(self) -> Path:
        return self.games.root / "loaders"

    def _check(self, loader: str, mc: str, version: str) -> None:
        if loader not in PROFILE_URLS:
            raise LoaderError(f"Craftd can't launch {loader} yet.")
        if not (_SAFE.match(mc) and _SAFE.match(version)):
            raise LoaderError(f"Odd version name: {mc} / {version}")

    # ---- which loader build ----------------------------------------------------------------------------
    def newest_stable(self, loader: str, mc: str) -> str:
        """For instances that don't say which build they use: the newest stable one (newest at all for Quilt,
        whose builds are all marked beta right now)."""
        self._check(loader, mc, "0")
        url = VERSIONS_URLS[loader].format(mc=mc)
        entries = self.games._get_json(url, LOADER_HOSTS, NAMES[loader])
        builds = [e.get("loader") or {} for e in entries if isinstance(e, dict)]
        if not builds:
            raise LoaderError(f"{NAMES[loader]} doesn't support Minecraft {mc} yet.")
        stable = [b for b in builds if b.get("stable")]
        return (stable or builds)[0]["version"]

    # ---- the profile -------------------------------------------------------------------------------------------
    def profile_path(self, loader: str, mc: str, version: str) -> Path:
        return self.root / loader / mc / f"{version}.json"

    def profile(self, loader: str, mc: str, version: str) -> dict:
        """The launcher profile; fetched once, then read from disk (works offline)."""
        self._check(loader, mc, version)
        path = self.profile_path(loader, mc, version)
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                pass
        url = PROFILE_URLS[loader].format(mc=mc, loader=version)
        try:
            data = self.games._get_json(url, LOADER_HOSTS, NAMES[loader])
        except GameFilesError as exc:
            if "404" in str(exc) or "400" in str(exc):
                raise LoaderError(f"{NAMES[loader]} Loader {version} doesn't exist for Minecraft {mc}. "
                                  "Pick another build in Edit Instance.") from exc
            raise
        if not data.get("mainClass") or not isinstance(data.get("libraries"), list):
            raise LoaderError(f"{NAMES[loader]}'s profile for {version} doesn't look right.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return data

    # ---- its libraries ---------------------------------------------------------------------------------------
    def jobs(self, profile: dict) -> list[FileJob]:
        out = []
        for lib in profile.get("libraries", []):
            name, repo = lib.get("name", ""), lib.get("url") or "https://maven.fabricmc.net/"
            rel = maven_path(name)
            url = repo.rstrip("/") + "/" + rel
            out.append(FileJob(self.games.libraries_dir / rel, url, lib.get("sha1"), int(lib.get("size") or 0),
                               "library"))
        return out

    def ensure(self, loader: str, mc: str, version: str, progress: Progress = lambda _m: None,
               cancel: threading.Event | None = None, step: Callable[[int, int], None] | None = None) -> dict:
        """Get the profile and every library it lists. Returns the profile."""
        who = NAMES.get(loader, loader)
        progress(f"Checking {who} Loader {version}…")
        profile = self.profile(loader, mc, version)
        jobs = self.jobs(profile)
        for n, job in enumerate(jobs, 1):
            if cancel and cancel.is_set():
                raise DownloadCancelled("Download cancelled.")
            if not job.sha1:
                job.sha1 = self._sha1_for(job, who)
            if not (self.games._have(job) or self.games._reuse(job)):
                progress(f"Downloading {who}: {job.path.name}")
                self.games._fetch(job, cancel, LOADER_HOSTS, who)
            if step:
                step(n * 1000 // max(len(jobs), 1), 1000)
        if step:
            step(1000, 1000)
        return profile

    def _sha1_for(self, job: FileJob, who: str) -> str:
        """The repository's own checksum file (Maven puts one next to every jar). Saved for offline use."""
        sidecar = job.path.with_name(job.path.name + ".sha1")
        if sidecar.is_file():
            text = sidecar.read_text(encoding="utf-8", errors="replace").strip()
        else:
            text = self.games._get_bytes(job.url + ".sha1", LOADER_HOSTS, who).decode("ascii", "replace").strip()
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(text, encoding="utf-8")
        digest = text.split()[0].lower() if text else ""
        if not re.fullmatch(r"[0-9a-f]{40}", digest):
            raise LoaderError(f"{who} sent a checksum for {job.path.name} that doesn't look right.")
        return digest


def merge(vanilla: dict, profile: dict) -> dict:
    """Minecraft's version JSON with the loader on top: the loader's main class, its arguments after
    Minecraft's, and its libraries first. A library both list is used once, in the loader's version
    (Fabric refuses to start with two copies of ASM, for example)."""
    merged = dict(vanilla)
    loader_libs = []
    for lib in profile.get("libraries", []):
        if ((lib.get("downloads") or {}).get("artifact") or {}).get("path"):
            loader_libs.append(lib)  # NeoForge/Forge version JSONs already say where each file is
            continue
        rel = maven_path(lib["name"])
        loader_libs.append({"name": lib["name"], "downloads": {"artifact": {
            "path": rel, "url": (lib.get("url") or "").rstrip("/") + "/" + rel, "sha1": lib.get("sha1"),
            "size": lib.get("size", 0)}}})
    keys = {library_key(lib["name"]) for lib in loader_libs}
    kept = [lib for lib in vanilla.get("libraries", []) if library_key(lib.get("name", "")) not in keys]
    merged["libraries"] = loader_libs + kept
    merged["mainClass"] = profile["mainClass"]
    extra = profile.get("arguments") or {}
    if vanilla.get("arguments"):
        args = {k: list(v) for k, v in vanilla["arguments"].items()}
        args["game"] = args.get("game", []) + list(extra.get("game", []))
        args["jvm"] = args.get("jvm", []) + list(extra.get("jvm", []))
        merged["arguments"] = args
    else:  # older versions: one string of game arguments
        game = " ".join(a for a in extra.get("game", []) if isinstance(a, str))
        merged["minecraftArguments"] = (vanilla.get("minecraftArguments", "") + " " + game).strip()
        merged["craftdExtraJvm"] = [a for a in extra.get("jvm", []) if isinstance(a, str)]
    if profile.get("minecraftArguments"):  # some older profiles replace the whole string
        merged["minecraftArguments"] = profile["minecraftArguments"]
    merged["craftdLoader"] = profile.get("id", "")
    return merged
