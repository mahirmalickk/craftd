"""A fake CurseForge API at the HTTP level: the real CurseForgeClient talks to it through a fake requests session,
so its requests and the JSON it reads are tested too. Shapes follow docs.curseforge.com/rest-api."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urlparse

from craftd.curseforge import CurseForgeClient, fingerprint_bytes
from fake_modrinth import make_jar

LOADER_GV = {"fabric": "Fabric", "forge": "Forge", "neoforge": "NeoForge", "quilt": "Quilt"}
LOADER_TYPE = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}


class FakeResponse:
    def __init__(self, status: int, payload=None, content: bytes | None = None):
        self.status_code = status
        self._payload = payload
        self.content = content if content is not None else (json.dumps(payload).encode() if payload is not None else b"")
        self.text = self.content.decode(errors="replace")
        self.headers = {"Content-Length": str(len(self.content))}

    def json(self):
        return self._payload if self._payload is not None else json.loads(self.content)


class FakeCurseForge:
    """The catalogue plus a fake session. blobs is shared with FakeModrinth so its download() serves CF files."""

    def __init__(self, blobs: dict[str, bytes], key: str = "test-key"):
        self.blobs = blobs
        self.key = key
        self.mods_db: dict[int, dict] = {}
        self.files_db: dict[int, dict] = {}
        self.changelogs: dict[int, str] = {}
        self.calls: list[tuple[str, str]] = []
        self.online = True
        self.refuse = False  # answer 403 like an unapproved key
        self._next_file = 4_000_000
        self._day = 0
        self.session = self
        self.headers, self.proxies = {}, {}
        self.categories = [{"id": 6814, "name": "Performance", "classId": 6}, {"id": 412, "name": "Technology", "classId": 6},
                           {"id": 5191, "name": "Utility & QoL", "classId": 6}, {"id": 421, "name": "API and Library",
                                                                                   "classId": 6}] + [
            {"id": 393, "name": "16x", "classId": 12}, {"id": 395, "name": "64x", "classId": 12},
            {"id": 5244, "name": "Font Packs", "classId": 12}, {"id": 394, "name": "32x", "classId": 12},
            {"id": 404, "name": "Animated", "classId": 12}, {"id": 6553, "name": "Realistic", "classId": 6552},
            {"id": 253, "name": "Parkour", "classId": 17}, {"id": 248, "name": "Adventure", "classId": 17}]
        self.classes = [{"id": i, "name": n, "slug": s, "isClass": True} for i, n, s in (
            (6, "Mods", "mc-mods"), (12, "Resource Packs", "texture-packs"), (17, "Worlds", "worlds"),
            (4471, "Modpacks", "modpacks"), (6552, "Shaders", "shaders"))]

    # ---- the catalogue ----------------------------------------------------------------------------------
    def add_mod(self, mod_id: int, name: str, slug: str, class_id: int = 6, distribute: bool = True,
                author: str = "Someone", downloads: int = 1000, category: tuple = (5191, "Utility & QoL")) -> dict:
        mod = {"id": mod_id, "gameId": 432, "name": name, "slug": slug, "summary": f"{name} for testing",
               "classId": class_id, "allowModDistribution": distribute, "downloadCount": downloads,
               "authors": [{"id": 1, "name": author, "url": ""}], "categories": [{"id": category[0], "name": category[1]}],
               "logo": {"thumbnailUrl": None, "url": None},  # no real icon downloads in tests
               "links": {"websiteUrl": f"https://www.curseforge.com/minecraft/mc-mods/{slug}"},
               "screenshots": [], "dateModified": "2026-12-01T00:00:00Z", "latestFilesIndexes": []}
        self.mods_db[mod_id] = mod
        return mod

    def add_file(self, mod_id: int, number: str, game_versions: list[str], loaders: list[str],
                 content: bytes | None = None, release: int = 1, deps: list[tuple[int, int]] | None = None,
                 file_name: str | None = None) -> dict:
        """content: a mod jar is made up unless it's given (packs and worlds are zips)."""
        mod = self.mods_db[mod_id]
        self._next_file += 1
        self._day += 1
        fid = self._next_file
        name = file_name or f"{mod['slug']}-{number}.jar"
        if content is None:
            content = make_jar(mod["slug"].replace("-", "_"), mod["name"], number, loaders[0] if loaders else "fabric")
        url = f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{name}"
        self.blobs[url] = content
        f = {"id": fid, "gameId": 432, "modId": mod_id, "isAvailable": True, "displayName": f"{mod['name']} {number}",
             "fileName": name, "releaseType": release, "fileStatus": 4,
             "hashes": [{"value": hashlib.sha1(content).hexdigest(), "algo": 1}],
             "fileDate": f"2026-11-{self._day:02d}T00:00:00Z", "fileLength": len(content),
             "downloadUrl": url if mod["allowModDistribution"] else None,
             "gameVersions": list(game_versions) + [LOADER_GV[l] for l in loaders] + ["Client"],
             "dependencies": [{"modId": m, "relationType": r} for m, r in deps or []],
             "isServerPack": False, "fileFingerprint": fingerprint_bytes(content)}
        self.files_db[fid] = f
        for gv in game_versions:
            for l in loaders or [None]:
                mod["latestFilesIndexes"].append({"gameVersion": gv, "fileId": fid, "filename": name,
                                                  "releaseType": release, "modLoader": LOADER_TYPE.get(l)})
        return f

    def client(self) -> CurseForgeClient:
        return CurseForgeClient(self.key, session=self)

    # ---- the fake session --------------------------------------------------------------------------------
    trust_env = True

    def request(self, method, url, params=None, json=None, timeout=None):  # noqa: A002 - requests' own names
        if not self.online:
            import requests
            raise requests.ConnectionError("offline")
        path = urlparse(url).path
        self.calls.append((method, path))
        if self.refuse:
            return FakeResponse(403, {"error": "forbidden"})
        params = params or {}
        body = json or {}
        if method == "GET" and path == "/v1/games/432":
            return FakeResponse(200, {"data": {"id": 432, "name": "Minecraft", "apiStatus": 2}})
        if method == "GET" and path == "/v1/categories" and params.get("classesOnly"):
            return FakeResponse(200, {"data": self.classes})
        if method == "GET" and path == "/v1/categories":
            return FakeResponse(200, {"data": [c for c in self.categories if c["classId"] == params.get("classId")]})
        if method == "GET" and path == "/v1/mods/search":
            return FakeResponse(200, self._search(params))
        if method == "POST" and path == "/v1/mods":
            return FakeResponse(200, {"data": [self.mods_db[i] for i in body["modIds"] if i in self.mods_db]})
        if method == "POST" and path == "/v1/mods/files":
            return FakeResponse(200, {"data": [self.files_db[i] for i in body["fileIds"] if i in self.files_db]})
        if method == "POST" and path == "/v1/fingerprints/432":
            by_print = {f["fileFingerprint"]: f for f in self.files_db.values()}
            matches = [{"id": by_print[p]["modId"], "file": by_print[p], "latestFiles": []}
                       for p in body["fingerprints"] if p in by_print]
            return FakeResponse(200, {"data": {"isCacheBuilt": True, "exactMatches": matches,
                                               "exactFingerprints": [m["file"]["fileFingerprint"] for m in matches],
                                               "unmatchedFingerprints": [p for p in body["fingerprints"]
                                                                         if p not in by_print]}})
        m = re.fullmatch(r"/v1/mods/(\d+)", path)
        if m and method == "GET":
            mod = self.mods_db.get(int(m.group(1)))
            return FakeResponse(200, {"data": mod}) if mod else FakeResponse(404)
        m = re.fullmatch(r"/v1/mods/(\d+)/description", path)
        if m:
            return FakeResponse(200, {"data": f"<p>All about <b>{self.mods_db[int(m.group(1))]['name']}</b>.</p>"})
        m = re.fullmatch(r"/v1/mods/(\d+)/files/(\d+)/changelog", path)
        if m:
            return FakeResponse(200, {"data": self.changelogs.get(int(m.group(2)), "<p>No changes listed.</p>")})
        m = re.fullmatch(r"/v1/mods/(\d+)/files", path)
        if m:
            return FakeResponse(200, self._files(int(m.group(1)), params))
        return FakeResponse(404)

    def _search(self, params) -> dict:
        found = [mod for mod in self.mods_db.values() if mod["classId"] == params.get("classId", 6)]
        q = (params.get("searchFilter") or "").lower()
        if q:
            found = [mod for mod in found if q in mod["name"].lower()]
        cat = params.get("categoryId")
        if cat:
            found = [mod for mod in found if any(c.get("id") == cat for c in mod["categories"])]
        gv = params.get("gameVersion")
        if gv:
            found = [mod for mod in found if any(i["gameVersion"] == gv for i in mod["latestFilesIndexes"])]
        lt = params.get("modLoaderType")
        if lt:
            found = [mod for mod in found if any(i["modLoader"] in (lt, None) for i in mod["latestFilesIndexes"])]
        found.sort(key=lambda mod: -mod["downloadCount"])
        start, size = params.get("index", 0), params.get("pageSize", 50)
        page = found[start:start + size]
        return {"data": page, "pagination": {"index": start, "pageSize": size, "resultCount": len(page),
                                             "totalCount": len(found)}}

    def _files(self, mod_id: int, params) -> dict:
        files = [f for f in self.files_db.values() if f["modId"] == mod_id]
        gv = params.get("gameVersion")
        if gv:
            files = [f for f in files if gv in f["gameVersions"]]
        lt = params.get("modLoaderType")
        if lt:
            name = {v: k for k, v in LOADER_TYPE.items()}[lt]
            files = [f for f in files if LOADER_GV[name] in f["gameVersions"]]
        files.sort(key=lambda f: f["fileDate"], reverse=True)
        start, size = params.get("index", 0), params.get("pageSize", 50)
        page = files[start:start + size]
        return {"data": page, "pagination": {"index": start, "pageSize": size, "resultCount": len(page),
                                             "totalCount": len(files)}}
