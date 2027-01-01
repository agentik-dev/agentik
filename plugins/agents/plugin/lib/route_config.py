"""Environment settings shared by the router and the read-only settings report."""
from __future__ import annotations

import pathlib
import re
import socket
from typing import NamedTuple


def migrated(new: pathlib.Path, old: pathlib.Path) -> pathlib.Path:
    """agentik-r1 6.3 (c17, c19): the new folder when it exists, else the old one when it
    exists, else the new. Writers use what this returns, so until the cold window moves a
    folder, old and new code share the old one."""
    if new.exists():
        return new
    return old if old.exists() else new


class Upstream:
    """The upstream's address, as read_upstream gives it: what is wrong with it (`fault`, "" for
    an accepted one), and the parts every connection, request and printed word is built from."""

    def __init__(self, fault: str = "", extra: bool = False):
        self.fault, self.extra = fault, extra      # extra: refused for a query or a fragment, so --serve does not start
        self.scheme = self.host = self.netloc = self.path = self.shown = ""
        self.port = 0


# What a host may be, for the upstream and the listen address: a name or an IPv4 address, or
# an IPv6 address in brackets (its inside is then read by ip6).
HOST = r"(?P<host>[A-Za-z0-9_.-]+|\[[0-9A-Fa-f:.]+\])"
# The one form of the upstream's address: these parts in this order, the whole text. Beside
# each stands what is wrong with a text whose first misfit is in that part.
UPSTREAM_FORM = (
    (r"(?P<scheme>[Hh][Tt][Tt][Pp][Ss]?)://", "opens with neither http:// nor https://"),
    (HOST,
     "names no host (a name of ASCII letters, digits, -, _ and ., an IPv4 address, or an IPv6 address in brackets)"),
    (r"(?::(?P<port>[0-9]*))?(?=/|\Z)", "has after its host neither a port from 1 to 65535 nor a path"),
    (r'(?P<path>/[!"$->@-~]*)?\Z', "has a path with a space or a character that is not printable ASCII"),
)
UPSTREAM_FIX = "give AGENTROUTE_UPSTREAM as scheme://host[:port][/path], a port from 1 to 65535"
LOGIN = ("holds a login before its host, and a login does not belong in the address: the router sends "
         "the session's own credential")


def ip6(text: str) -> bool:
    try:
        socket.inet_pton(socket.AF_INET6, text)
    except (OSError, ValueError):
        return False
    return True


def read_upstream(text: str) -> Upstream:
    """The one reader of the upstream's address. A text in UPSTREAM_FORM is accepted, and the
    parts given here are all the router dials, asks for and prints; every other text has a
    `fault` and no part, so nothing is dialled. A fault says what is wrong and never holds the
    text. An empty port is the scheme's own."""
    import agents_providers
    if re.match(r"[^/?#]*//[^/?#]*@", text):       # user information, refused and never shown (R37)
        return Upstream(LOGIN)
    if text != text.rstrip(" \t\r\n"):
        return Upstream("ends in a line break or a space, as a value read from a file may; give it without")
    if agents_providers.split(text.rstrip("/")) is not None and agents_providers.url_extra(text.rstrip("/")):
        return Upstream("carries a query or a fragment", extra=True)
    form, m = "", None
    for part, wrong in UPSTREAM_FORM:
        form += part
        m = re.match(form, text)
        if m is None:
            return Upstream(wrong)
    host, digits = m["host"], (m["port"] or "").lstrip("0")
    if host.startswith("[") and not ip6(host[1:-1]):
        return Upstream(UPSTREAM_FORM[1][1])
    if m["port"] and not (0 < len(digits) < 6 and int(digits) < 65536):
        return Upstream(UPSTREAM_FORM[2][1])
    up, at = Upstream(), host + (f":{m['port']}" if m["port"] else "")
    up.scheme, up.host = m["scheme"].lower(), host.strip("[]").lower()
    up.port = int(digits) if digits else (443 if up.scheme == "https" else 80)
    up.path = (m["path"] or "").rstrip("/")
    up.netloc, up.shown = at, f"{m['scheme']}://{at}{up.path}"
    return up


class Settings(NamedTuple):
    listen: str
    local_models: set[str]
    local_default_effort: str
    local_max_effort: str
    local_max_tokens: int
    local_concurrency: int
    local_strip_token_reminder: bool
    ping_after_s: float
    ping_every_s: float
    timeout_s: float
    state_dir: pathlib.Path
    log: pathlib.Path
    upstream: Upstream


def settings(environ, warn=None) -> Settings:
    """Read each variable once. The harness limits apply only under AGENTROUTE_BACKENDS."""
    def env(name, default):
        return environ.get("AGENTROUTE_" + name) or default

    def env_num(name, default, cast=int):
        raw = env(name, default)
        try:
            return cast(raw)
        except (TypeError, ValueError):
            if warn:
                warn(f"agentroute: AGENTROUTE_{name}={raw!r} is not a number; using {default}")
            return cast(default)

    home = pathlib.Path(environ.get("HOME") or pathlib.Path.home())
    base = pathlib.Path(environ.get("XDG_STATE_HOME") or home / ".local" / "state")
    state = pathlib.Path(env("STATE_DIR", str(migrated(base / "agentik-agents" / "route",
                                                       base / "agentroute"))))
    return Settings(
        listen=env("LISTEN", "127.0.0.1:8787"),
        local_models={m.strip() for m in env("LOCAL_MODELS", "").split(",") if m.strip()},
        local_default_effort=env("LOCAL_DEFAULT_EFFORT", ""),
        local_max_effort=env("LOCAL_MAX_EFFORT", ""),
        local_max_tokens=env_num("LOCAL_MAX_TOKENS", "0"),
        local_concurrency=max(1, env_num("LOCAL_CONCURRENCY", "1")),
        local_strip_token_reminder=env("LOCAL_STRIP_TOKEN_REMINDER", "1") not in ("0", "off", "false"),
        ping_after_s=env_num("PING_AFTER_S", "20", float),
        ping_every_s=env_num("PING_EVERY_S", "15", float),
        timeout_s=env_num("TIMEOUT_S", "1800", float),
        state_dir=state,
        log=pathlib.Path(env("LOG", str(state / "requests.jsonl"))),
        upstream=read_upstream(env("UPSTREAM", "https://api.anthropic.com")),
    )
