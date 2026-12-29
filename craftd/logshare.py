"""Sharing a log as a link (1.9.0), with mclo.gs: a free site for Minecraft logs.

Nothing is uploaded until you click Upload in the window that shows exactly what will be. Before that, Craftd hides what
others shouldn't see: the user name in paths, IP addresses, and anything that signs you in. The site hides some of the
same things itself, but by then they'd have left your computer.

The site gives a link, and a token that can delete the log again. Craftd keeps the token only while the window is open.
"""

from __future__ import annotations

import getpass
import ipaddress
import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urlsplit

import requests

from .modrinth import USER_AGENT, apply_proxy

API = "https://api.mclo.gs/1/log"
MAX_LINES, MAX_BYTES = 25_000, 10 * 1024 * 1024  # what the site takes
FIRST_LINES = 5_000  # a longer log keeps its start (versions, mods) and its end (what went wrong)
HIDDEN = "*****"


class ShareError(Exception):
    expected = True


# ---- hiding what's private -------------------------------------------------------------------------------------------
# C:\Users\name\..., /Users/name/..., /home/name/..., also with doubled or forward slashes
_HOME = re.compile(r"((?:[\\/]|\b[A-Za-z]:)[\\/]*(?:Users|home|Documents and Settings)[\\/]+)"
                   r"([^\\/:*?\"<>|\r\n]+(?=[\\/])|[^\\/\s:*?\"<>|,;)\]]+)", re.I)
_ENVIRONMENT = re.compile(r"\b(USERNAME|USER|LOGNAME|COMPUTERNAME|HOSTNAME|USERDOMAIN(?:_ROAMINGPROFILE)?|user\.name)"
                          r"(\s*[=:]\s*)([^\r\n,;]+)")
_IPV4 = re.compile(r"(?<![\w.+-])(\d{1,3}(?:\.\d{1,3}){3})(?![\w-]|\.\w|\+)")
_IPV6 = re.compile(r"(?<![\w:.])((?:[0-9A-Fa-f]{0,4}:){2,7}(?:[0-9A-Fa-f]{1,4}|(?=[\]\s,;)/%]|$)))(?![\w:])", re.M)
_SECRETS = [re.compile(p, re.I | re.M) for p in (
    r"(--(?:accessToken|session|xuid|clientId|password|username_token)[=\s]+)([^\s,\]]+)",
    r"(--(?:accessToken|session|xuid|clientId)\s*,\s*)([^\s,\]]+)",  # the way Java prints a list
    r"(Session ID is )(\S+)",
    r"(\btoken:)([A-Za-z0-9_.\-]{8,}(?::[0-9a-f-]{32,36})?)",
    r"(\bBearer\s+)([A-Za-z0-9_.\-=+/]{8,})",
    r"(\"?(?:access|refresh|id|auth|session|client)_?(?:token|secret)\"?\s*[=:]\s*\"?)([^\s\",}&]{6,})",
    r"(x-api-key\"?\s*[=:]\s*\"?)([^\s\",}]+)",
)]
_JWT = re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*")


def _hide_ip(match: re.Match) -> str:
    try:
        ip = ipaddress.ip_address(match.group(1))
    except ValueError:
        return match.group(0)  # not an address after all: a version, or a time like 12:04:31
    if ip.is_loopback or ip.is_unspecified:
        return match.group(0)  # "this computer": the same for everyone
    return "**.**.**.**" if ip.version == 4 else "****:****"


def hide(text: str, secrets: Iterable[str] = (), user: str | None = None) -> str:
    """The text without your user name (in paths), IP addresses and sign-in details. secrets: exact things to take out
    wherever they are (your accounts' tokens)."""
    for secret in sorted({s for s in secrets if s and len(s) >= 8}, key=len, reverse=True):
        text = text.replace(secret, HIDDEN)
    text = _JWT.sub(HIDDEN, text)
    for pattern in _SECRETS:
        text = pattern.sub(lambda m: m.group(1) + HIDDEN, text)
    text = _HOME.sub(lambda m: m.group(1) + HIDDEN, text)
    text = _ENVIRONMENT.sub(lambda m: m.group(1) + m.group(2) + HIDDEN, text)
    if user is None:
        try:
            user = getpass.getuser()
        except (OSError, KeyError, ImportError):
            user = ""
    if user and len(user) > 1:  # in a path somewhere else, like D:\Games\name\
        text = re.sub(rf"(?<=[\\/]){re.escape(user)}(?=[\\/\"'\s]|$)", HIDDEN, text, flags=re.I | re.M)
    text = _IPV4.sub(_hide_ip, text)
    return _IPV6.sub(_hide_ip, text)


# ---- making it fit ---------------------------------------------------------------------------------------------------
def fit(text: str, max_lines: int = MAX_LINES, max_bytes: int = MAX_BYTES, first: int = FIRST_LINES) -> str:
    """The log if the site takes it whole; else its start and its end, with a note where lines were left out."""
    lines = text.splitlines()
    if len(lines) > max_lines:
        last = max_lines - first - 1
        left_out = len(lines) - first - last
        lines = lines[:first] + [f"[Craftd] {left_out:,} lines left out here: the log was too long to share."] + lines[-last:]
        text = "\n".join(lines)
    data = text.encode("utf-8", "replace")
    if len(data) > max_bytes:
        note = b"\n[Craftd] Part of the log was left out here: it was too big to share.\n"
        room = max_bytes - len(note)
        data = data[:room // 4] + note + data[-(room - room // 4):]
        text = data.decode("utf-8", "ignore")
    return text


# ---- the site --------------------------------------------------------------------------------------------------------
@dataclass
class SharedLog:
    id: str
    url: str
    token: str = ""


class LogShare:
    def __init__(self, session: requests.Session | None = None, timeout: float = 30):
        self.session = session or requests.Session()
        self.timeout = timeout

    def configure_network(self, proxy: str = "system", host: str = "", port: int = 8080, timeout: float = 20) -> None:
        self.timeout = max(timeout, 30)  # a big log takes a moment to send
        apply_proxy(self.session, proxy, host, port)

    def _ask(self, method: str, url: str, **kw) -> dict:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **kw.pop("headers", {})}
        try:
            resp = self.session.request(method, url, headers=headers, timeout=self.timeout, allow_redirects=False, **kw)
        except requests.RequestException as exc:
            raise ShareError("Couldn't reach mclo.gs. Check your internet connection, or try again later.") from exc
        try:
            data = resp.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        if resp.status_code == 429:
            raise ShareError("mclo.gs is getting too many logs from you right now. Try again in a minute.")
        if resp.status_code >= 300 or data.get("success") is False:
            raise ShareError(f"mclo.gs didn't take it: {data.get('error') or f'it answered {resp.status_code}'}")
        return data

    def upload(self, text: str) -> SharedLog:
        """text: already hidden and cut to fit (what the window showed)."""
        if not text.strip():
            raise ShareError("This log is empty.")
        data = self._ask("POST", API, json={"content": text, "source": "Craftd"})
        url, log_id = str(data.get("url") or ""), str(data.get("id") or "")
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != "mclo.gs" or not re.fullmatch(r"[A-Za-z0-9_-]+", log_id):
            raise ShareError("mclo.gs sent an answer Craftd doesn't understand.")
        return SharedLog(log_id, url, str(data.get("token") or ""))

    def delete(self, shared: SharedLog) -> None:
        self._ask("DELETE", f"{API}/{shared.id}", headers={"Authorization": f"Bearer {shared.token}"})
