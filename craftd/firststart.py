"""The first start (1.8.0): what the setup finds in your other launchers, and moving to the newest Minecraft.

No windows here: gui/setup.py shows it. Nothing is changed until link() or carry_over() is called."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .external import EXTERNAL, external_folder
from .instances import LOADER_LABELS, Instance, loader_family
from .launch import SUPPORTED_LOADERS
from .launchers import available
from .log import log
from .mods import mod_files

LABELS = {"prism": "Prism", "multimc": "MultiMC", **EXTERNAL}
Progress = Callable[[str], None]


def is_first_start(app) -> bool:
    """Nothing saved yet: no settings, instances or accounts. (Someone updating has at least one of them.)"""
    return not (app.home / "settings.json").exists() and not len(app.accounts.accounts) and not app.manager.list()


# ---- your other launchers ------------------------------------------------------------------------------------
@dataclass
class FoundInstance:
    """An instance in another launcher that isn't in Craftd yet."""
    ident: str  # as in Settings.dismissed_imports
    name: str
    summary: str  # "26.2 · Fabric"
    mods: int
    link: Callable[[], Instance]


@dataclass
class FoundLauncher:
    key: str
    items: list[FoundInstance] = field(default_factory=list)

    @property
    def label(self) -> str:
        return LABELS[self.key]


def find_launchers(app) -> list[FoundLauncher]:
    """Every launcher on this computer with instances Craftd could bring in (ones it can't play left out)."""
    manager, out = app.manager, []
    for key, folder in available(app.settings).items():
        try:
            found = manager.discover_prism(folder, key)
        except OSError as exc:
            log.warning("Couldn't read %s's instances: %s", LABELS[key], exc)
            continue
        out.append(FoundLauncher(key, [FoundInstance(
            ident=str(path.resolve()), name=info["name"],
            summary=f"{info['game_version']} · {LOADER_LABELS[info['loader']]}",
            mods=len(mod_files(Path(info["game_dir"]) / "mods")),
            link=lambda p=path, k=key: manager.link_prism(p, k)) for path, info in found]))
    for key in EXTERNAL:
        folder = external_folder(app.settings, key)
        if not folder:
            continue
        try:
            found = [f for f in manager.discover_external(key, folder) if not f.problem]
        except (OSError, ValueError) as exc:
            log.warning("Couldn't read %s's instances: %s", LABELS[key], exc)
            continue
        out.append(FoundLauncher(key, [FoundInstance(
            ident=f"{key}:{f.source}:{f.key}", name=f.name, summary=f.summary,
            mods=len(mod_files(f.game_dir / "mods")),
            link=lambda f=f: manager.link_external(f)) for f in found]))
    return [f for f in out if f.items]


def link(items: list[FoundInstance]) -> tuple[list[Instance], list[str]]:
    """Bring them into Craftd, linked where they are. Returns (instances, what went wrong)."""
    linked, problems = [], []
    for item in items:
        try:
            linked.append(item.link())
        except (OSError, ValueError) as exc:
            log.warning("Couldn't link %s: %s", item.name, exc)
            problems.append(f"{item.name}: {exc}")
    return linked, problems


def dismiss(app, items: list[FoundInstance]) -> None:
    """Don't offer these again in the "Found N instances" note: you just said no to them."""
    s = app.settings
    s.dismissed_imports = sorted(set(s.dismissed_imports) | {i.ident for i in items})


# ---- the newest Minecraft, with your mods ----------------------------------------------------------------------
def releases(app) -> list[str]:
    """Minecraft's full releases, newest first."""
    found = [v["version"] for v in app.game_versions if v.get("version_type") == "release" and v.get("version")]
    return sorted(found, key=app.order.key, reverse=True)


def newer_releases(app, inst: Instance) -> list[str]:
    return [v for v in releases(app) if app.order.newer(v, inst.game_version)]


def carry_sources(app, linked: list[Instance] = ()) -> list[Instance]:
    """Modded instances worth moving to the newest Minecraft, the likeliest first: ones you just brought in, the
    ones you played last, then the newest with the most mods. Empty when you already have a modded instance on it for the same loader."""
    newest = next(iter(releases(app)), None)
    if not newest:
        return []
    everything = app.manager.list()
    there = {loader_family(i.loader) for i in everything if i.game_version == newest and i.loader != "vanilla"}
    fits = [i for i in everything if i.loader != "vanilla" and i.loader in SUPPORTED_LOADERS
            and loader_family(i.loader) not in there and app.order.newer(newest, i.game_version)
            and mod_files(i.mods_dir)]
    new = {i.id for i in linked}
    return sorted(fits, key=lambda i: (i.id in new, app.activity.last_played(i) or 0, app.order.key(i.game_version),
                                       len(mod_files(i.mods_dir))),
                  reverse=True)


def new_name(src: Instance, version: str) -> str:
    """"Survival 26.2" → "Survival 26.3"; "Survival" → "Survival (26.3)"."""
    pattern = rf"(?<![\d.]){re.escape(src.game_version)}(?![\d.]*\d)"
    name, n = re.subn(pattern, lambda _m: version, src.name)
    return name if n else f"{src.name} ({version})"


@dataclass
class CarryPlan:
    """What coming along to a new instance would look like."""
    source: Instance
    version: str
    mods: list = field(default_factory=list)  # sync.Candidate, sorted: ready first
    worlds: list = field(default_factory=list)  # worlds.World

    def count(self, *statuses) -> int:
        return sum(1 for c in self.mods if c.status in statuses)


@dataclass
class CarryResult:
    instance: Instance
    installed: int = 0
    waitlisted: int = 0
    worlds: int = 0
    problems: list[str] = field(default_factory=list)
    manual: list = field(default_factory=list)  # files to download by hand (their author only allows that)


def plan_carry(app, source: Instance, version: str, progress: Progress = lambda _m: None) -> CarryPlan:
    """Which of its mods have a build for that version. Nothing is made or downloaded."""
    from . import worlds
    nowhere = app.home / "tmp" / "not-made-yet"  # the new instance, before there is one
    draft = Instance(id="__new__", name=new_name(source, version), game_version=version, loader=source.loader,
                     root=nowhere, game_dir=nowhere)
    mods = app.carry.detect(draft, [source], progress)
    return CarryPlan(source, version, mods, worlds.scan(source, sizes=False))


def carry_over(app, plan: CarryPlan, with_worlds: bool, progress: Progress = lambda _m: None,
               made: Instance | None = None, on_made: Callable[[Instance], None] = lambda _i: None) -> CarryResult:
    """Make the new instance and bring the mods, packs and settings (and copies of its worlds). `made`: the instance
    from a try that stopped halfway, so trying again doesn't make a second one."""
    from . import extras, worlds
    from .sync import Status
    source = plan.source
    inst = made
    if inst is None:
        progress(f"Making {new_name(source, plan.version)}…")
        inst = app.new_instance(new_name(source, plan.version), plan.version, source.loader)
        on_made(inst)
    chosen = [c for c in plan.mods if c.status in (Status.AVAILABLE, Status.UNAVAILABLE)]
    report = app.carry.carry(inst, chosen, progress)
    result = CarryResult(inst, installed=len(report.installed), waitlisted=len(report.waitlisted),
                         problems=[*report.failed, *(f"needs {d}" for d in report.missing_deps)], manual=report.manual)
    found = extras.scan(source)
    if not found.empty:
        progress("Copying your packs and settings…")
        extras.apply(found, inst, extras.default_choice(found, inst, app.settings), progress)
    if with_worlds and plan.worlds:
        done = worlds.copy_worlds(plan.worlds, inst, app.order, progress)
        result.worlds = len(done.copied)
        result.problems += done.skipped
    return result
