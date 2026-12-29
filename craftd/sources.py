"""Modrinth and CurseForge behind one client (1.7.0).

Craftd's code talks to `app.client` the way it always has. Requests about a CurseForge project or version (ids
starting with "cf:") go to CurseForge; everything else, and anything CurseForge can't do (hash lookups by SHA-1,
Modrinth's own extras), goes to Modrinth. search() takes source="curseforge" to search CurseForge.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from pathlib import Path

from .curseforge import CurseForgeClient, CurseForgeError, is_cf


class Sources:
    def __init__(self, modrinth, curseforge: CurseForgeClient | None = None):
        self.modrinth = modrinth
        self.curseforge = curseforge
        self._searches: dict[str, tuple[float, dict]] = {}  # recent results (1.8.1)
        self._lock = threading.Lock()  # searches run in the background, sometimes two at once

    def download(self, url, dest, expected_sha1=None, progress=None):
        """CurseForge's file servers want its key since July 2026: it's sent with those downloads only (pictures
        come from media.forgecdn.net, which is public and doesn't get it)."""
        from urllib.parse import urlsplit
        host = (urlsplit(url or "").hostname or "").lower()
        if self.curseforge is not None and host != "media.forgecdn.net" and (
                host == "forgecdn.net" or host.endswith(".forgecdn.net")):
            return self.modrinth.download(url, dest, expected_sha1, progress,
                                          headers={"x-api-key": self.curseforge.key},
                                          header_hosts=("forgecdn.net", "curseforge.com"))
        return self.modrinth.download(url, dest, expected_sha1, progress)

    def find_modpack_file_cf(self, names, sha1: str, game_version: str | None = None) -> dict:
        """A CurseForge modpack zip's version, by name and SHA-1 (see CurseForgeClient.find_modpack_file)."""
        return self._cf().find_modpack_file(names, sha1, game_version)

    def __getattr__(self, name):  # anything else is Modrinth's (and a test fake's extras)
        return getattr(self.modrinth, name)

    @property
    def has_curseforge(self) -> bool:
        return self.curseforge is not None

    def _cf(self) -> CurseForgeClient:
        if self.curseforge is None:
            raise CurseForgeError("This copy of Craftd has no CurseForge key, so it can't reach CurseForge.")
        return self.curseforge

    def configure_network(self, *args, **kwargs) -> None:
        for client in (self.modrinth, self.curseforge):
            if client is not None and hasattr(client, "configure_network"):
                client.configure_network(*args, **kwargs)

    # ---- routed by id -------------------------------------------------------------------------------------------
    def project(self, pid: str):
        return self._cf().project(pid) if is_cf(pid) else self.modrinth.project(pid)

    def projects(self, pids: list[str]) -> list[dict]:
        cf = [p for p in pids if is_cf(p)]
        mr = [p for p in pids if not is_cf(p)]
        out = self.modrinth.projects(mr) if mr else []
        if cf and self.curseforge is not None:
            out += self.curseforge.projects(cf)
        return out

    def project_versions(self, pid: str, loaders=None, game_versions=None) -> list[dict]:
        if is_cf(pid):
            return self._cf().project_versions(pid, loaders, game_versions)
        return self.modrinth.project_versions(pid, loaders, game_versions)

    def version(self, vid: str):
        return self._cf().version(vid) if is_cf(vid) else self.modrinth.version(vid)

    def changelog(self, version: dict) -> str:
        """A version's changelog as Markdown (CurseForge needs its own request for it)."""
        if version.get("source") == "curseforge":
            return self._cf().changelog(version)
        return version.get("changelog") or ""

    def categories_cf(self, project_type: str) -> list[str]:
        """CurseForge's own categories for resource packs, shaders or worlds."""
        return self._cf().category_names(project_type)

    REMEMBER_SECONDS, REMEMBER_MOST = 300, 60

    def search(self, *args, source: str = "modrinth", **kwargs) -> dict:
        """Going back to a search from the last few minutes (the other site and back, a filter on and off) shows the
        same results right away, without asking again. Searches that failed or found nothing aren't remembered."""
        key, now = json.dumps([source, args, kwargs], sort_keys=True, default=str), time.monotonic()
        with self._lock:
            then, found = self._searches.get(key, (0.0, None))
        if found is not None and now - then < self.REMEMBER_SECONDS:
            return copy.deepcopy(found)
        found = (self._cf() if source == "curseforge" else self.modrinth).search(*args, **kwargs)
        if found.get("hits"):
            with self._lock:
                self._searches.pop(key, None)
                self._searches[key] = (now, copy.deepcopy(found))
                while len(self._searches) > self.REMEMBER_MOST:
                    del self._searches[next(iter(self._searches))]  # the oldest
        return found

    def forget_searches(self) -> None:
        with self._lock:
            self._searches.clear()

    def identify_cf(self, paths: dict[str, Path], prints: dict[str, int] | None = None) -> dict[str, dict]:
        """{sha1: version} for files CurseForge knows ({} without a key). prints: fingerprints already known."""
        return self.curseforge.identify(paths, prints) if self.curseforge is not None else {}

    def latest_builds_cf(self, pids: list[str], loaders=None, game_versions=None, also=()) -> dict[str, list[dict]]:
        """Many CurseForge mods' newest builds in two requests (see CurseForgeClient.latest_builds)."""
        return self._cf().latest_builds(pids, loaders, game_versions, also)
