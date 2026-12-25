"""Desktop shortcuts for instances (1.6.4): double-click one to launch that instance.

The shortcut starts Craftd with `--launch <instance id>`. If Craftd is already open, that window launches it (see
gui/single.py) instead of a second Craftd opening.

- Windows: a .lnk (made with Windows' own WScript.Shell, through PowerShell) with the instance's icon
- Linux: a .desktop file
- macOS: a .command script
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import craftd


@dataclass
class Command:
    program: str
    args: list[str]
    workdir: str


def launch_command(inst_id: str) -> Command:
    """How to start Craftd straight into launching an instance: Craftd.exe, or Python running Craftd's source."""
    if getattr(sys, "frozen", False):  # Craftd.exe (PyInstaller)
        return Command(sys.executable, ["--launch", inst_id], str(Path(sys.executable).parent))
    python = Path(sys.executable)
    if sys.platform.startswith("win"):
        quiet = python.with_name("pythonw.exe")  # no black console window
        if quiet.is_file():
            python = quiet
    source = Path(craftd.__file__).resolve().parent.parent
    return Command(str(python), ["-m", "craftd", "--launch", inst_id], str(source))


def file_name(name: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return clean or "Minecraft"


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _win_args(args: list[str]) -> str:
    return subprocess.list2cmdline(args)


def create(inst, desktop: Path, icon: Path | None = None) -> Path:
    """Make the shortcut on the desktop (replacing one with the same name). Returns its path."""
    cmd = launch_command(inst.id)
    desktop.mkdir(parents=True, exist_ok=True)
    name = file_name(inst.name)
    if sys.platform.startswith("win"):
        path = desktop / f"{name}.lnk"
        script = "\n".join([
            "$shell = New-Object -ComObject WScript.Shell",
            f"$s = $shell.CreateShortcut({_ps_quote(str(path))})",
            f"$s.TargetPath = {_ps_quote(cmd.program)}",
            f"$s.Arguments = {_ps_quote(_win_args(cmd.args))}",
            f"$s.WorkingDirectory = {_ps_quote(cmd.workdir)}",
            f"$s.Description = {_ps_quote(f'Play {inst.name} with Craftd')}",
            *([f"$s.IconLocation = {_ps_quote(str(icon))}"] if icon else []),
            "$s.Save()",
        ])
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                 "-Command", script], capture_output=True, text=True, timeout=60,
                                creationflags=0x08000000)
        if result.returncode != 0 or not path.is_file():
            raise OSError((result.stderr or result.stdout or "PowerShell couldn't make the shortcut").strip())
        return path
    if sys.platform == "darwin":
        path = desktop / f"{name}.command"
        line = " ".join(shlex.quote(p) for p in [cmd.program, *cmd.args])
        path.write_text(f"#!/bin/sh\n# Play {inst.name} with Craftd\ncd {shlex.quote(cmd.workdir)} && "
                        f"exec {line} >/dev/null 2>&1 &\n", encoding="utf-8")
        path.chmod(0o755)
        return path
    path = desktop / f"{name}.desktop"

    def esc(arg: str) -> str:  # the .desktop Exec rules: quote anything with spaces or special characters
        if re.search(r'[\s"\'\\$`<>~|&;*?#()]', arg):
            return '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'
        return arg

    lines = ["[Desktop Entry]", "Type=Application", f"Name={inst.name}", f"Comment=Play {inst.name} with Craftd",
             "Exec=" + " ".join(esc(a) for a in [cmd.program, *cmd.args]), f"Path={cmd.workdir}",
             "Terminal=false", "Categories=Game;"]
    if icon:
        lines.append(f"Icon={icon}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def launch_arg(argv: list[str]) -> str | None:
    """The instance id after --launch, if Craftd was started by a shortcut."""
    for i, a in enumerate(argv):
        if a == "--launch" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--launch="):
            return a.split("=", 1)[1]
    return None


def default_desktop() -> Path:
    """Fallback when Qt can't say (tests use their own folder)."""
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Desktop"
