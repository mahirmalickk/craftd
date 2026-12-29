"""CurseForge (1.7.0): a small client for the CurseForge API, used the way Craftd promised CurseForge it would be:

- read-only: finding mods by fingerprint, searching, updates and other versions, installing
- downloads only from the API's own download links, never hosted or mirrored by Craftd
- mods whose authors turned off third-party downloads (allowModDistribution false, no downloadUrl) are never
  downloaded: Craftd opens the file's CurseForge page and the user downloads it there
- the mod's name, author and a link to its CurseForge page are always shown

Results are turned into the same shapes Craftd uses for Modrinth (projects, versions, files), with ids that start
with "cf:" (projects "cf:238222", versions "cf:f4712345"), so the installer, the Mods tab and the browsers work the
same for both. sources.Sources sends each request to the right site.

The API key is Craftd's own (approved for Craftd, never committed to the public repo). It comes from, in order:
the CRAFTD_CURSEFORGE_KEY environment variable, craftd/_baked.py (written into Craftd.exe by build_exe.bat), or a
curseforge.key file next to the craftd folder (git ignores it). No key: CurseForge features are just hidden.
"""

from __future__ import annotations

import html
import os
import re
import time
from pathlib import Path
from typing import Iterable

import requests

from . import __version__
from .modrinth import ModrinthError, apply_proxy

API_BASE = "https://api.curseforge.com"
GAME_MINECRAFT = 432
CLASS_MODS, CLASS_MODPACKS, CLASS_RESOURCEPACKS, CLASS_SHADERS, CLASS_WORLDS = 6, 4471, 12, 6552, 17
PROJECT_TYPES = {CLASS_MODS: "mod", CLASS_MODPACKS: "modpack", CLASS_RESOURCEPACKS: "resourcepack",
                 CLASS_SHADERS: "shader", CLASS_WORLDS: "world"}
CLASS_FOR_TYPE = {v: k for k, v in PROJECT_TYPES.items()}
FOLDER_FOR_CLASS = {CLASS_MODS: "mods", CLASS_RESOURCEPACKS: "resourcepacks", CLASS_SHADERS: "shaderpacks"}
CLASS_SLUGS = {"resourcepack": "texture-packs", "shader": "shaders", "world": "worlds"}  # their names in the API
LOADER_TYPES = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}  # CurseForge's ModLoaderType
LOADER_NAMES = {"Forge": "forge", "Fabric": "fabric", "Quilt": "quilt", "NeoForge": "neoforge"}
RELEASE_TYPES = {1: "release", 2: "beta", 3: "alpha"}
DEPENDENCY_TYPES = {3: "required", 2: "optional", 5: "incompatible", 1: "embedded", 6: "embedded", 4: "optional"}
SORT_FIELDS = {"relevance": 2, "downloads": 6, "follows": 2, "newest": 11, "updated": 3, "name": 4}
# Craftd's category chips (Modrinth's slugs) -> CurseForge's names for the same idea
CATEGORY_NAMES = {"optimization": ["Performance"], "utility": ["Utility & QoL", "Utility"],
                  "decoration": ["Cosmetic", "Decoration"], "adventure": ["Adventure and RPG", "Adventure"],
                  "technology": ["Technology"], "magic": ["Magic"], "storage": ["Storage"],
                  "worldgen": ["World Gen", "Worldgen"], "library": ["API and Library", "Library"]}
PAGE_MAX = 50
BATCH = 50
_GAME_VERSION = re.compile(r"^(\d+\.\d+(\.\d+)?|\d{2}w\d{2}[a-z]|\d+\.\d+(\.\d+)?-(pre|rc)\d+)$")


class CurseForgeError(ModrinthError):
    """Any failure talking to CurseForge. A ModrinthError too, so code that handles "the site is down" for
    Modrinth handles CurseForge the same way."""


# ---- the key ---------------------------------------------------------------------------------------------------
KEY_FILES = [Path(__file__).resolve().parent.parent / "curseforge.key", Path(__file__).resolve().parent / "curseforge.key"]


def load_key() -> str:
    """The CurseForge API key: $CRAFTD_CURSEFORGE_KEY, else the one baked into Craftd.exe, else curseforge.key in the
    project folder ("" when there's none: Craftd then works with Modrinth only)."""
    key = os.environ.get("CRAFTD_CURSEFORGE_KEY", "").strip()
    if key:
        return key
    try:
        from ._baked import CURSEFORGE_KEY  # type: ignore[import-not-found]
        if CURSEFORGE_KEY.strip():
            return CURSEFORGE_KEY.strip()
    except ImportError:
        pass
    for path in KEY_FILES:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text.splitlines()[0].strip()
    return ""


# ---- fingerprints ----------------------------------------------------------------------------------------------
_WHITESPACE = bytes([9, 10, 13, 32])


try:  # the same hash in compiled code (MIT, pip install murmurhash2): about 60x faster than the Python below
    from murmurhash2 import murmurhash2 as _fast_murmur2
except ImportError:  # pragma: no cover - the plain Python version still works, just slower
    _fast_murmur2 = None


def fingerprint_bytes(data: bytes) -> int:
    """CurseForge's file fingerprint: 32-bit MurmurHash2 (seed 1) of the file with tabs, newlines, carriage
    returns and spaces taken out."""
    data = data.translate(None, _WHITESPACE)
    if _fast_murmur2 is not None:
        return _fast_murmur2(data, 1)
    return _murmur2_python(data)


def _murmur2_python(data: bytes) -> int:
    m, mask = 0x5BD1E995, 0xFFFFFFFF
    length = len(data)
    h = (1 ^ length) & mask
    whole = length - (length & 3)
    view = memoryview(data)[:whole].cast("I") if whole and memoryview(b"\x01\x00\x00\x00").cast("I")[0] == 1 \
        else [int.from_bytes(data[i:i + 4], "little") for i in range(0, whole, 4)]
    for k in view:
        k = (k * m) & mask
        k ^= k >> 24
        k = (k * m) & mask
        h = ((h * m) & mask) ^ k
    tail = data[whole:]
    rest = length & 3
    if rest == 3:
        h ^= tail[2] << 16
    if rest >= 2:
        h ^= tail[1] << 8
    if rest >= 1:
        h ^= tail[0]
        h = (h * m) & mask
    h ^= h >> 13
    h = (h * m) & mask
    h ^= h >> 15
    return h


def fingerprint(path: Path) -> int:
    return fingerprint_bytes(Path(path).read_bytes())


# ---- turning CurseForge objects into Craftd's (Modrinth-shaped) ones -------------------------------------------
def is_cf(identifier) -> bool:
    return isinstance(identifier, str) and identifier.startswith("cf:")


def project_id(mod_id) -> str:
    return f"cf:{mod_id}"


def version_id(file_id) -> str:
    return f"cf:f{file_id}"


def mod_number(pid: str) -> int:
    return int(str(pid)[3:])


def file_number(vid: str) -> int:
    return int(str(vid)[4:])


def page_url(mod: dict) -> str:
    url = (mod.get("links") or {}).get("websiteUrl") or ""
    if url:
        return url
    kind = {CLASS_MODPACKS: "modpacks", CLASS_RESOURCEPACKS: "texture-packs", CLASS_SHADERS: "shaders",
            CLASS_WORLDS: "worlds"}.get(mod.get("classId"), "mc-mods")
    return f"https://www.curseforge.com/minecraft/{kind}/{mod.get('slug', '')}"


def to_project(mod: dict) -> dict:
    """A CurseForge mod as a Modrinth-style project (search hit and project page in one)."""
    logo = mod.get("logo") or {}
    authors = mod.get("authors") or []
    indexes = mod.get("latestFilesIndexes") or []
    game_versions = sorted({i.get("gameVersion") for i in indexes if i.get("gameVersion")}, reverse=True)
    loaders = sorted({n for i in indexes
                      if (n := {1: "forge", 4: "fabric", 5: "quilt", 6: "neoforge"}.get(i.get("modLoader")))})
    pid = project_id(mod["id"])
    return {
        "id": pid, "project_id": pid, "slug": mod.get("slug") or str(mod["id"]), "title": mod.get("name") or "",
        "description": mod.get("summary") or "", "icon_url": logo.get("thumbnailUrl") or logo.get("url"),
        "downloads": int(mod.get("downloadCount") or 0), "follows": None, "author": authors[0]["name"] if authors else "",
        "authors": [a.get("name", "") for a in authors],
        "categories": [c.get("name", "") for c in mod.get("categories") or []],
        "display_categories": [c.get("name", "") for c in mod.get("categories") or []][:3],
        "date_modified": mod.get("dateModified") or mod.get("dateReleased") or "",
        "date_created": mod.get("dateCreated") or "",
        "project_type": PROJECT_TYPES.get(mod.get("classId"), "mod"), "versions": game_versions, "loaders": loaders,
        "gallery": [{"url": s.get("url"), "title": s.get("title") or ""} for s in mod.get("screenshots") or []],
        "source": "curseforge", "page_url": page_url(mod),
        "allow_distribution": mod.get("allowModDistribution") is not False,
        "class_id": mod.get("classId"), "cf_id": mod["id"],
    }


def to_version(f: dict, mod: dict | None = None) -> dict:
    """A CurseForge file as a Modrinth-style version (one file in it)."""
    sha1 = next((h.get("value") for h in f.get("hashes") or [] if h.get("algo") == 1), None)
    names = f.get("gameVersions") or []
    allowed = (mod or {}).get("allowModDistribution") is not False
    url = f.get("downloadUrl") if allowed else None
    pid = project_id(f["modId"])
    return {
        "id": version_id(f["id"]), "project_id": pid, "name": f.get("displayName") or f.get("fileName"),
        "version_number": _version_number(f), "version_type": RELEASE_TYPES.get(f.get("releaseType"), "release"),
        "date_published": f.get("fileDate") or "",
        "game_versions": [v for v in names if _GAME_VERSION.match(v)],
        "loaders": sorted({LOADER_NAMES[v] for v in names if v in LOADER_NAMES}),
        "files": [{"url": url, "filename": f.get("fileName"), "primary": True, "size": f.get("fileLength"),
                   "hashes": {"sha1": sha1} if sha1 else {}}],
        "dependencies": [{"project_id": project_id(d["modId"]), "version_id": None,
                          "dependency_type": DEPENDENCY_TYPES.get(d.get("relationType"), "optional")}
                         for d in f.get("dependencies") or [] if d.get("modId")],
        "source": "curseforge", "blocked": url is None, "cf_mod_id": f["modId"], "cf_file_id": f["id"],
        "fingerprint": f.get("fileFingerprint"), "server_pack": bool(f.get("isServerPack")),
        "page_url": (page_url(mod) + f"/files/{f['id']}") if mod else "",
    }


def _version_number(f: dict) -> str:
    """CurseForge files have a display name, not a version number: take the version out of the file name when it
    has one ("sodium-fabric-0.5.13+mc1.21.jar" → "0.5.13+mc1.21"), else the display name."""
    name = (f.get("fileName") or "").rsplit(".", 1)[0]
    m = re.search(r"[-_ ]v?(\d[\w.+\-]*)$", name)
    return m.group(1) if m else (f.get("displayName") or name)


def html_to_markdown(text: str) -> str:
    """CurseForge changelogs and descriptions are HTML: good-enough Markdown for showing them."""
    if not text:
        return ""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", text)
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li[^>]*>", "\n- ", t)
    t = re.sub(r"(?i)</(p|div|ul|ol|h\d|li)>", "\n", t)
    t = re.sub(r"(?i)<h(\d)[^>]*>", lambda m: "\n" + "#" * min(int(m.group(1)) + 1, 4) + " ", t)
    t = re.sub(r"(?i)<(b|strong)>(.*?)</\1>", r"**\2**", t)
    t = re.sub(r"(?i)<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", r"[\2](\1)", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _chunks(items: list, size: int) -> Iterable[list]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


class CurseForgeClient:
    def __init__(self, key: str, session: requests.Session | None = None, base_url: str = API_BASE,
                 timeout: float = 20):
        self.key = key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"x-api-key": key, "Accept": "application/json",
                                     "User-Agent": f"mahirmalickk/craftd/{__version__} (github.com/mahirmalickk)"})
        self._mods: dict[int, dict] = {}  # raw mods seen, for allowModDistribution and page links
        self._categories: dict[int, dict[str, int]] = {}  # classId -> {lower-case name: category id}
        self._names: dict[int, list[str]] = {}  # classId -> its categories as CurseForge writes them
        self._classes: dict[str, int] | None = None  # slug -> class id, as CurseForge says

    def configure_network(self, proxy: str = "system", host: str = "", port: int = 8080, timeout: float = 20) -> None:
        self.timeout = timeout
        apply_proxy(self.session, proxy, host, port)

    def _request(self, method: str, path: str, *, params=None, body=None, attempts: int = 3):
        url = f"{self.base_url}{path}"
        for attempt in range(attempts):
            try:
                resp = self.session.request(method, url, params=params, json=body, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt == attempts - 1:
                    raise CurseForgeError(f"Could not reach CurseForge: {exc}") from exc
                time.sleep(1 + attempt)
                continue
            if resp.status_code == 429:
                time.sleep(min(2 * (attempt + 1), 10))
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code == 403:
                raise CurseForgeError("CurseForge refused Craftd's API key (403).")
            if resp.status_code >= 400:
                raise CurseForgeError(f"CurseForge returned {resp.status_code} for {path}: {resp.text[:200]}")
            if not resp.content:
                return None
            return resp.json()
        raise CurseForgeError(f"Gave up on {path} after {attempts} attempts")

    def ping(self) -> str:
        game = (self._request("GET", f"/v1/games/{GAME_MINECRAFT}") or {}).get("data") or {}
        return f"Connected to CurseForge ({game.get('name', 'Minecraft')})."

    # ---- raw ------------------------------------------------------------------------------------------------
    def mods(self, mod_ids: list[int]) -> list[dict]:
        out = []
        wanted = sorted({int(i) for i in mod_ids})
        for batch in _chunks(wanted, BATCH):
            data = (self._request("POST", "/v1/mods", body={"modIds": batch, "filterPcOnly": True}) or {}).get("data")
            out.extend(data or [])
        for m in out:
            self._mods[m["id"]] = m
        return out

    def mod(self, mod_id: int) -> dict | None:
        data = (self._request("GET", f"/v1/mods/{int(mod_id)}") or {}).get("data")
        if data:
            self._mods[data["id"]] = data
        return data

    def _mod(self, mod_id: int) -> dict | None:
        return self._mods.get(int(mod_id)) or self.mod(mod_id)

    def files(self, file_ids: list[int]) -> list[dict]:
        out = []
        for batch in _chunks(sorted({int(i) for i in file_ids}), BATCH):
            out.extend((self._request("POST", "/v1/mods/files", body={"fileIds": batch}) or {}).get("data") or [])
        return out

    def mod_files(self, mod_id: int, game_version: str | None = None, loader: str | None = None,
                  pages: int = 6) -> list[dict]:
        out: list[dict] = []
        params = {"pageSize": PAGE_MAX}
        if game_version:
            params["gameVersion"] = game_version
        if loader in LOADER_TYPES:
            params["modLoaderType"] = LOADER_TYPES[loader]
        for page in range(pages):
            params["index"] = page * PAGE_MAX
            data = self._request("GET", f"/v1/mods/{int(mod_id)}/files", params=params) or {}
            batch = data.get("data") or []
            out.extend(batch)
            total = (data.get("pagination") or {}).get("totalCount", 0)
            if len(batch) < PAGE_MAX or len(out) >= total:
                break
        return out

    def fingerprint_matches(self, prints: list[int]) -> dict[int, dict]:
        """{fingerprint: file} for the files CurseForge knows."""
        found: dict[int, dict] = {}
        for batch in _chunks(sorted(set(prints)), 500):
            data = (self._request("POST", f"/v1/fingerprints/{GAME_MINECRAFT}", body={"fingerprints": batch})
                    or {}).get("data") or {}
            for match in data.get("exactMatches") or []:
                f = match.get("file") or {}
                if f.get("fileFingerprint") is not None:
                    found[f["fileFingerprint"]] = f
        return found

    def description(self, mod_id: int) -> str:
        return (self._request("GET", f"/v1/mods/{int(mod_id)}/description") or {}).get("data") or ""

    def changelog(self, version: dict) -> str:
        data = self._request("GET", f"/v1/mods/{version['cf_mod_id']}/files/{version['cf_file_id']}/changelog")
        return html_to_markdown((data or {}).get("data") or "")

    # ---- Craftd's shapes ------------------------------------------------------------------------------------
    def search(self, query: str, loaders: list[str], game_version: str | None, limit: int = 30, offset: int = 0,
               index: str | None = None, category: str | None = None, project_type: str = "mod") -> dict:
        params = {"gameId": GAME_MINECRAFT, "classId": self.class_id(project_type),
                  "pageSize": min(limit, PAGE_MAX), "index": offset, "sortOrder": "desc",
                  "sortField": SORT_FIELDS.get(index or ("relevance" if query else "downloads"), 2)}
        if query:
            params["searchFilter"] = query
        if game_version:
            params["gameVersion"] = game_version
        if loaders and len(loaders) == 1 and loaders[0] in LOADER_TYPES:
            params["modLoaderType"] = LOADER_TYPES[loaders[0]]
        cat = self.category_id(category, params["classId"]) if category else None
        if cat:
            params["categoryId"] = cat
        if offset + params["pageSize"] > 10000:
            return {"hits": [], "total_hits": 10000}
        data = self._request("GET", "/v1/mods/search", params=params) or {}
        mods = data.get("data") or []
        for m in mods:
            self._mods[m["id"]] = m
        hits = [to_project(m) for m in mods]
        if loaders and len(loaders) > 1:  # several loaders (e.g. Quilt runs Fabric mods): keep any that fit
            hits = [h for h in hits if not h["loaders"] or set(h["loaders"]) & set(loaders)]
        total = min((data.get("pagination") or {}).get("totalCount", len(hits)), 10000)
        return {"hits": hits, "total_hits": total}

    def class_id(self, project_type: str) -> int:
        """CurseForge's number for a kind of project. Mods and modpacks are in its documentation; the others are asked
        for once, with the usual numbers when it doesn't answer."""
        usual = CLASS_FOR_TYPE.get(project_type, CLASS_MODS)
        slug = CLASS_SLUGS.get(project_type)
        if not slug:
            return usual
        if self._classes is None:
            try:
                rows = self._request("GET", "/v1/categories", params={"gameId": GAME_MINECRAFT, "classesOnly": "true"})
            except CurseForgeError:
                return usual
            self._classes = {c["slug"]: c["id"] for c in (rows or {}).get("data") or [] if c.get("slug") and c.get("id")}
        found = self._classes.get(slug, usual)
        PROJECT_TYPES.setdefault(found, project_type)
        return found

    def _load_categories(self, class_id: int) -> bool:
        if class_id not in self._categories:
            try:
                rows = self._request("GET", "/v1/categories", params={"gameId": GAME_MINECRAFT, "classId": class_id})
            except CurseForgeError:
                return False
            rows = [c for c in (rows or {}).get("data") or [] if c.get("name") and not c.get("isClass")]
            self._categories[class_id] = {c["name"].lower(): c["id"] for c in rows}
            self._names[class_id] = [c["name"] for c in rows]
        return True

    def category_names(self, project_type: str) -> list[str]:
        """The categories CurseForge has for resource packs, shaders or worlds: sizes first (16x, 32x…), then A to Z."""
        class_id = self.class_id(project_type)
        if not self._load_categories(class_id):
            return []

        def order(name: str):
            size = re.match(r"(\d+)x", name)
            return (0, int(size.group(1)), "") if size else (1, 0, name.lower())
        return sorted(dict.fromkeys(self._names[class_id]), key=order)

    def category_id(self, slug: str, class_id: int = CLASS_MODS) -> int | None:
        """CurseForge's id for one of Craftd's category chips, or for a category by its own name (None: search all)."""
        if not self._load_categories(class_id):
            return None
        names = self._categories[class_id]
        return next((names[n.lower()] for n in CATEGORY_NAMES.get(slug, [slug]) if n.lower() in names), None)

    def project(self, pid: str) -> dict | None:
        mod = self.mod(mod_number(pid))
        if not mod:
            return None
        p = to_project(mod)
        try:
            p["body_html"] = self.description(mod["id"])
        except CurseForgeError:
            p["body_html"] = ""
        p["body"] = html_to_markdown(p["body_html"])
        return p

    def projects(self, pids: list[str]) -> list[dict]:
        return [to_project(m) for m in self.mods([mod_number(p) for p in pids])]

    def find_modpack_file(self, names: Iterable[str], sha1: str, game_version: str | None = None) -> dict:
        """The version a modpack zip is, found by its name and checked by its SHA-1 ({}: not one of CurseForge's).
        For zips the fingerprint lookup doesn't know (1.7.1). Raises CurseForgeError when CurseForge can't be asked."""
        seen: set[str] = set()
        for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
            for hit in self.search(name, [], game_version, limit=5, project_type="modpack")["hits"]:
                if hit["project_id"] in seen:
                    continue
                seen.add(hit["project_id"])
                for v in self.project_versions(hit["project_id"], None, [game_version] if game_version else None):
                    if v["files"][0]["hashes"].get("sha1") == sha1:
                        return v
        return {}

    def project_versions(self, pid: str, loaders: list[str] | None = None,
                         game_versions: list[str] | None = None) -> list[dict]:
        mod_id = mod_number(pid)
        mod = self._mod(mod_id)
        gv = game_versions[0] if game_versions and len(game_versions) == 1 else None
        loader = loaders[0] if loaders and len(loaders) == 1 else None
        raw = self.mod_files(mod_id, gv, loader)
        versions = [to_version(f, mod) for f in raw if f.get("isAvailable", True) and not f.get("isServerPack")]
        if game_versions:
            versions = [v for v in versions if set(v["game_versions"]) & set(game_versions)]
        if loaders:  # files that name no loader (modpacks, resource packs) fit any
            versions = [v for v in versions if not v["loaders"] or set(v["loaders"]) & set(loaders)]
        return sorted(versions, key=lambda v: v.get("date_published", ""), reverse=True)

    def version(self, vid: str) -> dict | None:
        found = self.files([file_number(vid)])
        if not found:
            return None
        f = found[0]
        return to_version(f, self._mod(f["modId"]))

    def versions(self, vids: list[str]) -> list[dict]:
        raw = self.files([file_number(v) for v in vids])
        mods = {m["id"]: m for m in self.mods([f["modId"] for f in raw])} if raw else {}
        return [to_version(f, mods.get(f["modId"])) for f in raw]

    def latest_builds(self, pids: list[str], loaders: list[str] | None = None,
                      game_versions: list[str] | None = None, also: Iterable[str] = ()) -> dict[str, list[dict]]:
        """{project id: its newest builds for these loaders and game versions, newest first}, for many mods in
        two requests (their latest-file lists, then those files) instead of one request per mod. `also`: version
        ids to fetch in the same request (the builds installed now), returned under the key "installed"."""
        mods = self.mods([mod_number(p) for p in pids]) if pids else []
        wanted_types = {LOADER_TYPES[x] for x in loaders or [] if x in LOADER_TYPES}
        file_ids: set[int] = {file_number(v) for v in also if is_cf(v)}
        for mod in mods:
            for idx in mod.get("latestFilesIndexes") or []:
                if game_versions and idx.get("gameVersion") not in game_versions:
                    continue
                if wanted_types and idx.get("modLoader") not in (None, 0, *wanted_types):
                    continue
                if idx.get("fileId"):
                    file_ids.add(int(idx["fileId"]))
        by_mod = {m["id"]: m for m in mods}
        out: dict[str, list[dict]] = {p: [] for p in pids}
        out["installed"] = []
        also_ids = {file_number(v) for v in also if is_cf(v)}
        for f in self.files(sorted(file_ids)) if file_ids else []:
            v = to_version(f, by_mod.get(f["modId"]) or self._mods.get(f["modId"]))
            if f["id"] in also_ids:
                out["installed"].append(v)
            if f.get("isServerPack") or not f.get("isAvailable", True) or v["project_id"] not in out \
                    or v["project_id"] == "installed":
                continue
            if game_versions and not set(v["game_versions"]) & set(game_versions):
                continue
            if loaders and v["loaders"] and not set(v["loaders"]) & set(loaders):
                continue
            out[v["project_id"]].append(v)
        for builds in out.values():
            builds.sort(key=lambda v: v.get("date_published", ""), reverse=True)
        return out

    def identify(self, paths: dict[str, Path], prints_known: dict[str, int] | None = None) -> dict[str, dict]:
        """{sha1: version} for jars CurseForge knows, found by fingerprint. paths: {sha1: file};
        prints_known: {sha1: fingerprint} already worked out (the scanner remembers them)."""
        prints: dict[int, str] = {}
        for sha1, path in paths.items():
            try:
                fp = (prints_known or {}).get(sha1)
                prints[fp if fp is not None else fingerprint(path)] = sha1
            except OSError:
                continue
        if not prints:
            return {}
        matches = self.fingerprint_matches(list(prints))
        mods = {m["id"]: m for m in self.mods([f["modId"] for f in matches.values()])} if matches else {}
        return {prints[fp]: to_version(f, mods.get(f["modId"])) for fp, f in matches.items() if fp in prints}
