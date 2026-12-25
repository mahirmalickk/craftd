"""Export Mod List (1.6.4): an instance's mods as text to paste or save (Discord, a README, a spreadsheet).

Formats: plain text, Markdown (links to Modrinth), HTML, CSV. Turned-off mods are left out unless asked for.
"""

from __future__ import annotations

import csv
import html
import io
from dataclasses import dataclass

from .instances import Instance
from .mods import LocalMod

FORMATS = {"text": "Plain text", "markdown": "Markdown (Discord, GitHub)", "html": "HTML", "csv": "CSV (spreadsheet)"}
EXTENSIONS = {"text": "txt", "markdown": "md", "html": "html", "csv": "csv"}


@dataclass
class ListOptions:
    fmt: str = "markdown"
    versions: bool = True
    files: bool = False
    links: bool = True
    turned_off: bool = False  # include turned-off mods (marked)


def link(mod: LocalMod) -> str:
    return f"https://modrinth.com/mod/{mod.project_id}" if mod.project_id else ""


def _rows(mods: list[LocalMod], opts: ListOptions) -> list[LocalMod]:
    shown = [m for m in mods if m.enabled or opts.turned_off]
    return sorted(shown, key=lambda m: m.title.lower())


def heading(inst: Instance, count: int) -> str:
    return (f"{inst.name}: {count} mod{'' if count == 1 else 's'} for Minecraft {inst.game_version} "
            f"({inst.loader_text})")


def render(inst: Instance, mods: list[LocalMod], opts: ListOptions) -> str:
    rows = _rows(mods, opts)
    title = heading(inst, len(rows))

    def extra(m: LocalMod, wrap=lambda s: s) -> str:
        bits = []
        if opts.versions and m.version_number:
            bits.append(m.version_number)
        if opts.files:
            bits.append(wrap(m.filename))
        if not m.enabled:
            bits.append("turned off")
        return bits

    if opts.fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        header = ["Mod"] + (["Version"] if opts.versions else []) + (["File"] if opts.files else []) + \
            ["On"] + (["Modrinth"] if opts.links else [])
        w.writerow(header)
        for m in rows:
            w.writerow([m.title] + ([m.version_number or ""] if opts.versions else []) +
                       ([m.filename] if opts.files else []) + ["yes" if m.enabled else "no"] +
                       ([link(m)] if opts.links else []))
        return buf.getvalue()
    if opts.fmt == "html":
        items = []
        for m in rows:
            name = html.escape(m.title)
            if opts.links and link(m):
                name = f'<a href="{html.escape(link(m))}">{name}</a>'
            bits = extra(m, lambda s: f"<code>{html.escape(s)}</code>")
            items.append(f"  <li>{name}" + (f" ({', '.join(b if b.startswith('<code>') else html.escape(b) for b in bits)})"
                                          if bits else "") + "</li>")
        return f"<h2>{html.escape(title)}</h2>\n<ul>\n" + "\n".join(items) + "\n</ul>\n"
    if opts.fmt == "markdown":
        lines = [f"## {title}", ""]
        for m in rows:
            name = m.title.replace("[", "\\[").replace("]", "\\]")
            if opts.links and link(m):
                name = f"[{name}](<{link(m)}>)"  # <…> stops Discord from showing a preview for every link
            bits = extra(m, lambda s: f"`{s}`")
            lines.append(f"- {name}" + (f" ({', '.join(bits)})" if bits else ""))
        return "\n".join(lines) + "\n"
    lines = [title, ""]
    for m in rows:
        bits = extra(m)
        line = f"- {m.title}" + (f" ({', '.join(bits)})" if bits else "")
        if opts.links and link(m):
            line += f" {link(m)}"
        lines.append(line)
    return "\n".join(lines) + "\n"
