"""The check before launch (1.9.0): find mods that would stop the game from starting, and offer a fix for each.

compat.py finds the problems from what each jar says about itself. This turns them into something to click:
turn on a mod that's there but off, add one that's missing, change one to a version that fits, or turn one off when
nothing else helps. A build is only used if its jar really is what's needed (its own metadata says so).

Nobody wants this twice for the same mods, so an instance isn't checked again when nothing changed since the game last
ran fine, or since "Launch Anyway".
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import compat
from .installer import NeedsManualDownload, manual_file
from .instances import Instance, compatible_loaders
from .log import log
from .modrinth import ModrinthError, primary_file
from .mods import LocalMod, mod_files

Progress = Callable[[str], None]
CHECKS_FILE = "launch-checks.json"
TRY_BUILDS = 6  # how many builds of a mod to try before giving up


@dataclass
class Fix:
    action: str  # "on", "add", "change" or "off"
    name: str  # the mod it's about
    file: str = ""  # its jar in the mods folder ("add": none yet)
    builds: list[dict] = field(default_factory=list)  # builds to try, best first
    mod_id: str = ""  # what the new jar has to be...
    rules: list = field(default_factory=list)  # ...and [(rule, True: must match / False: must not)] for its version
    newer: bool = True  # the build is newer than what's there now

    @property
    def key(self) -> tuple:
        return self.action, self.file or self.mod_id

    @property
    def label(self) -> str:
        """The button's text."""
        name = self.name if len(self.name) <= 22 else "It"
        if self.action == "change":
            return f"{'Update' if self.newer else 'Change'} {name}"
        return {"on": f"Turn On {name}", "add": f"Add {name}", "off": "Turn Off"}[self.action]


@dataclass
class Found:
    mod: str
    message: str
    error: bool  # it will stop the game; otherwise it only might cause trouble
    fix: Fix | None = None


# ---- does it need checking? --------------------------------------------------------------------------------------
def state_of(inst: Instance) -> str:
    """Changes whenever the mods that are on, Minecraft or the loader change."""
    h = hashlib.sha1(f"{inst.game_version}|{inst.loader}|{inst.loader_version}".encode())
    for p in sorted(mod_files(inst.mods_dir), key=lambda p: p.name):
        if not p.name.endswith(".disabled"):
            try:
                h.update(f"|{p.name}|{p.stat().st_size}".encode())
            except OSError:
                pass
    return h.hexdigest()


class LaunchChecks:
    """launch-checks.json: for each instance, the mods the game last ran fine with, and the ones you chose to launch
    anyway."""

    def __init__(self, home: Path):
        self.path = home / CHECKS_FILE
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        self.known: dict[str, dict] = {k: v for k, v in data.items() if isinstance(v, dict)} \
            if isinstance(data, dict) else {}

    # ---- problems you said don't matter (1.9.1)
    @staticmethod
    def _key(issue) -> str:
        return f"{issue.mod}: {issue.message}"  # not the file: it's the same problem after an update of the mod

    def split(self, inst: Instance, issues: list) -> tuple[list, list]:
        """(the problems to show, the ones to ignore)."""
        ignored = set(self.known.get(inst.id, {}).get("ignored") or [])
        return [i for i in issues if self._key(i) not in ignored], [i for i in issues if self._key(i) in ignored]

    def ignore(self, inst: Instance, issues: list) -> None:
        """Don't bring these up again for this instance (a new one still shows). An empty list: ignore nothing."""
        known = self.known.setdefault(inst.id, {})
        known["ignored"] = sorted({*known.get("ignored", []), *map(self._key, issues)}) if issues else []
        self._save()

    def ran_fine(self, inst: Instance) -> bool:
        """The game has run without crashing with exactly the mods that are on now."""
        return bool(inst.mods_dir.is_dir() and self.known.get(inst.id, {}).get("good") == state_of(inst))

    def needed(self, inst: Instance) -> bool:
        if inst.loader == "vanilla" or not inst.mods_dir.is_dir():
            return False
        known = self.known.get(inst.id, {})
        return state_of(inst) not in (known.get("good"), known.get("anyway"))

    def remember(self, inst: Instance, what: str, state: str | None = None) -> None:
        """what: "good" (the game ran fine) or "anyway" (you launched it knowing the problems)."""
        if inst.loader == "vanilla":
            return
        self.known.setdefault(inst.id, {})[what] = state or state_of(inst)
        self._save()

    def _save(self) -> None:
        try:
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.known), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("Couldn't save %s: %s", self.path.name, exc)


# ---- finding the problems, and what would fix them ----------------------------------------------------------------
def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


class _Fixer:
    """Works out one fix per problem. Problems about the same mod share a fix (three mods missing Fabric API)."""

    def __init__(self, app, inst: Instance, mods: list[LocalMod], turned_off: set[str]):
        self.app, self.inst, self.mods, self.turned_off = app, inst, mods, turned_off
        self.by_file = {m.filename: m for m in mods}
        self.fixes: dict[tuple, Fix] = {}
        self._builds: dict[str, list[dict]] = {}
        self._off: dict[str, LocalMod] | None = None
        self._versions: dict[str, dict] = {}

    def fix(self, issue: compat.Issue) -> Fix | None:
        try:
            found = {"missing": self._missing, "version": self._other, "breaks": self._other,
                     "minecraft": self._itself, "loader": self._itself,
                     "wrong loader": self._itself}.get(issue.kind, lambda _i: None)(issue)
        except ModrinthError as exc:  # offline: turning it off still works
            log.warning("Couldn't look for a fix for %s: %s", issue.mod, exc)
            found = None
        found = found or self._turn_off(issue)
        if found is None:
            return None
        return self.fixes.setdefault(found.key, found)

    def _turn_off(self, issue: compat.Issue) -> Fix | None:
        mod = self.by_file.get(issue.file)
        return Fix("off", mod.title, mod.filename) if mod else None

    def _missing(self, issue: compat.Issue) -> Fix | None:
        off = self._turned_off_mods().get(issue.needs)
        if off is not None:
            if off.base_name in self.turned_off:
                return None  # turned off a moment ago because it can't run: this one has to go too
            return Fix("on", off.title, off.filename)
        pid = self._project_for(issue)
        if not pid or any(m.project_id == pid and m.enabled for m in self.mods):
            return None
        existing = self.fixes.get(("add", issue.needs))
        if existing:
            existing.rules.append((issue.pred, True))
            return existing
        builds = self._builds_of(pid)
        if not builds:
            return None
        return Fix("add", self.app.installer.title(pid), "", builds, issue.needs, [(issue.pred, True)])

    def _other(self, issue: compat.Issue) -> Fix | None:
        """The other mod is the wrong version (or one this mod breaks with): change that one."""
        mod = self.by_file.get(issue.other_file)
        if mod is None or not mod.project_id:
            return None
        rule = (issue.pred, issue.kind == "version")
        existing = self.fixes.get(("change", mod.filename))
        if existing:
            existing.rules.append(rule)
            return existing
        return self._change(mod, issue.needs, [rule])

    def _itself(self, issue: compat.Issue) -> Fix | None:
        """The mod doesn't fit this Minecraft or loader: another build of it."""
        mod = self.by_file.get(issue.file)
        if mod is None or not mod.project_id or issue.nested:
            return None
        return self._change(mod, mod.mod_id or "", [])

    def _change(self, mod: LocalMod, mod_id: str, rules: list) -> Fix | None:
        builds = [v for v in self._builds_of(mod.project_id) if v["id"] != mod.version_id]
        if not builds:
            return None
        now = self._version_of(mod).get("date_published", "")
        return Fix("change", mod.title, mod.filename, builds, mod_id, rules,
                   newer=builds[0].get("date_published", "") > now)

    # ---- looking things up
    def _turned_off_mods(self) -> dict[str, LocalMod]:
        if self._off is None:
            self._off = {}
            for m in self.mods:
                if not m.enabled:
                    for meta in compat.read_mods(m.path, self.inst.loader, self.inst.game_version):
                        for mid in {meta.mod_id, *meta.provides}:
                            self._off.setdefault(mid, m)
        return self._off

    def _builds_of(self, pid: str) -> list[dict]:
        """Builds for this instance, best first (releases before betas, unless Settings says otherwise)."""
        if pid not in self._builds:
            found = self.app.client.project_versions(pid, compatible_loaders(self.inst.loader),
                                                     [self.inst.game_version])
            if self.app.installer.stable_first:
                found = sorted(found, key=lambda v: v.get("version_type", "release") != "release")
            self._builds[pid] = found
        return self._builds[pid]

    def _version_of(self, mod: LocalMod) -> dict:
        """What Modrinth or CurseForge says about the build that's installed."""
        if mod.sha1 not in self._versions:
            found: dict | None = None
            if mod.on_modrinth:
                found = self.app.client.versions_from_hashes([mod.sha1]).get(mod.sha1)
            elif mod.on_curseforge and mod.version_id:
                found = self.app.client.version(mod.version_id)
            self._versions[mod.sha1] = found or {}
        return self._versions[mod.sha1]

    def _project_for(self, issue: compat.Issue) -> str | None:
        """The project that has the missing mod: one this mod's own page lists as required, else one with that name."""
        wanted = _plain(issue.needs)
        mod = self.by_file.get(issue.file)
        here = {m.project_id for m in self.mods if m.project_id}
        listed = []
        if mod is not None and mod.project_id:
            listed = [d["project_id"] for d in self._version_of(mod).get("dependencies") or []
                      if d.get("dependency_type") == "required" and d.get("project_id")
                      and d["project_id"] not in here]
        projects = self.app.client.projects(listed) if listed else []
        for p in projects:
            self.app.cache.remember_project(p)
            if wanted in (_plain(p.get("slug")), _plain(p.get("title")), _plain(p.get("id"))):
                return p["id"]
        if len(projects) == 1:
            return projects[0]["id"]
        p = self.app.client.project(issue.needs)  # by its short name (the jar's own id is checked before it's used)
        if p and p.get("project_type", "mod") == "mod":
            self.app.cache.remember_project(p)
            return p["id"]
        return None


def look(app, inst: Instance, progress: Progress = lambda _m: None, turned_off: set[str] = frozenset()) -> list[Found]:
    """What would stop the game (first) and what might cause trouble. Empty when nothing would stop it: a warning
    alone isn't worth interrupting a launch for."""
    progress("Checking your mods…")
    mods = app.scanner.scan(inst)
    issues, _ignored = app.launch_checks.split(inst, app.installer.check_instance(inst, mods))
    if not any(i.severity == "error" for i in issues):
        return []
    progress("Looking for fixes…")
    fixer = _Fixer(app, inst, mods, set(turned_off))
    found = []
    for issue in issues:
        fix = fixer.fix(issue) if issue.severity == "error" else fixer._turn_off(issue)
        message = issue.message
        if issue.kind == "missing" and fix is not None and fix.action in ("add", "on"):
            message = f"Needs {fix.name}, which " + ("is turned off." if fix.action == "on" else "isn't installed.")
        found.append(Found(issue.mod, message, issue.severity == "error", fix))
    app.cache.save(if_changed=True)
    return found


# ---- fixing them --------------------------------------------------------------------------------------------------
class FixFailed(Exception):
    pass


def _is_right(inst: Instance, jar: Path, fix: Fix) -> bool:
    """The jar runs here, and it's the mod (and version) that's needed."""
    metas = compat.read_mods(jar, inst.loader, inst.game_version)
    if compat.fits_environment(jar, inst.game_version, inst.loader, inst.loader_version, inst.loader_label):
        return False
    if not fix.mod_id:
        return bool(metas)
    meta = next((m for m in metas if fix.mod_id == m.mod_id or fix.mod_id in m.provides), None)
    return meta is not None and all(rule is None or rule.matches(meta.version) == want for rule, want in fix.rules)


def apply(app, inst: Instance, fix: Fix, progress: Progress = lambda _m: None) -> None:
    """Do one fix. Raises FixFailed (in plain words), or NeedsManualDownload for a file only its website gives out."""
    mods = {m.base_name: m for m in app.scanner.scan(inst)}
    mod = mods.get(fix.file.removesuffix(".disabled"))
    if fix.action in ("on", "off"):
        if mod is None:
            raise FixFailed(f"{fix.name} isn't in the mods folder anymore.")
        progress(f"Turning {fix.action} {fix.name}…")
        app.installer.set_enabled(mod, fix.action == "on")
        return
    if fix.action == "change" and mod is None:
        raise FixFailed(f"{fix.name} isn't in the mods folder anymore.")
    build = _find_build(app, inst, fix, mod, progress)
    if fix.action == "add":  # with whatever it needs itself
        report = _add_needs(app, inst, build, progress)
        if report.manual:
            raise NeedsManualDownload(report.manual[0])


def _add_needs(app, inst: Instance, build: dict, progress: Progress):
    """What a mod that was just added requires itself."""
    from .installer import InstallReport
    report, queue = InstallReport(), []
    seen = {m.project_id for m in app.scanner.scan(inst) if m.project_id}
    app.installer._queue_dependencies(inst, build, app.installer.title(build["project_id"]), seen, queue, report,
                                      progress)
    return app.installer.install_versions(inst, queue, progress) if queue else report


def _find_build(app, inst: Instance, fix: Fix, mod: LocalMod | None, progress: Progress) -> dict:
    """Try builds until one is right, and put it in the mods folder (instead of the old one)."""
    scratch = app.home / "cache" / "fit-check"
    scratch.mkdir(parents=True, exist_ok=True)
    manual = None
    try:
        for build in fix.builds[:TRY_BUILDS]:
            f = primary_file(build)
            if not f.get("url"):  # its author only allows downloads from the website
                manual = manual or manual_file(build, f, fix.name, inst.mods_dir)
                continue
            progress(f"Trying {fix.name} {build.get('version_number', '')}…")
            sha1 = f.get("hashes", {}).get("sha1")
            tmp = scratch / Path(f["filename"]).name
            app.client.download(f["url"], tmp, sha1)
            if not _is_right(inst, tmp, fix):
                tmp.unlink(missing_ok=True)
                continue
            inst.mods_dir.mkdir(parents=True, exist_ok=True)
            dest = inst.mods_dir / tmp.name
            shutil.move(str(tmp), str(dest))
            if mod is not None and mod.path.name != dest.name:
                mod.path.unlink(missing_ok=True)
            if sha1:
                app.cache.remember_version(sha1, build)
            app.cache.save()
            return build
    except ModrinthError as exc:
        raise FixFailed(f"Couldn't download {fix.name}: {exc}") from exc
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if manual is not None:
        if mod is not None:
            manual.replaces = mod.path
        raise NeedsManualDownload(manual)
    raise FixFailed(f"There's no build of {fix.name} that fits yet.")
