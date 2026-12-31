"""The relay's configuration as `serve` reads it: the `serve` keys of the user's file and of the
repo's relay section (its local file above it), on a strict YAML subset (block mappings, plain
and quoted scalars, comments). Standard library only; Python 3.9."""

from __future__ import annotations

import json
import math
import os
from typing import Any, Iterator, TypedDict, cast

USER = (".config/agentik/relay/config.yaml", ".config/agent-relay/config.yaml")
REPO = (".claude/agentik/config.yaml", ".claude/claude-code-session/config.yaml")
LOCAL = "config.local.yaml"
SECTIONS = ("relay", "agent-relay")
ON = ("on", "true", "yes")
OFF = ("off", "false", "no")

# key: (type, default, summary). The guards are the core's defaults (service.DEFAULTS).
KEYS: dict[str, tuple[str, Any, str]] = {
    "enabled": ("switch", False, "Whether `serve` runs this checkout; the repo's layer alone sets it (`serve: on`)."),
    "look": ("seconds", 15, "The seconds between two looks at one source of work."),
    "again": ("seconds", 600, "The seconds after which a line still waiting is announced again."),
    "stuck": ("seconds", 3600, "The seconds with messages unanswered and no event before the child is restarted."),
    "stop_wait": ("seconds", 1800, "The seconds a stop request waits for the session to be idle."),
    "model": ("text", None, "The model where the service profile prints none; read from the user's layer alone."),
    "effort": ("text", None, "The effort where the service profile prints none; read from the user's layer alone."),
    "settle": ("seconds", 60, "The core's settle time before a restart."),
    "floor": ("seconds", 600, "The core's least time between two starts."),
    "cap": ("count", 40, "The core's most starts in 24 hours."),
    "hold_max": ("seconds", 0, "The core's longest hold of a restart."),
    "grace": ("seconds", 30, "The core's grace between closing the child's input and its signals."),
    "init_wait": ("seconds", 300, "The core's wait for a start's init."),
}
USER_ONLY = ("model", "effort")          # a checkout's file never names the child's model (review 1, N2)
FLOORS = {"look": 5, "again": 60}        # seconds; a start under either is refused (review 1, N6)


class ConfigError(ValueError):
    pass


class Settings(TypedDict):
    enabled: bool
    look: float
    again: float
    stuck: float
    stop_wait: float
    model: str | None
    effort: str | None
    settle: float
    floor: float
    cap: int
    hold_max: float
    grace: float
    init_wait: float


class MappingNode(dict):
    def __init__(self):
        super().__init__()
        self.lines: dict[str, int] = {}
        self.list_line: int | None = None


def _plain(raw: str) -> Iterator[int]:
    """Positions outside quoted scalars, as in the Go reader."""
    quote = ""
    i = 0
    while i < len(raw):
        ch = raw[i]
        if quote:
            if (quote == '"' and ch == "\\") or (quote == "'" and raw.startswith("''", i)):
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in ("'", '"') and raw[:i].rstrip()[-1:] in ("", ":", "-", "{", ","):
            quote = ch
        else:
            yield i
        i += 1


def _without_comment(raw: str) -> str:
    for i in _plain(raw):
        if raw[i] == "#" and (not i or raw[i - 1].isspace()):
            return raw[:i].rstrip()
    return raw.rstrip()


def _scalar(text: str, path: str, n: int) -> str:
    t = text.strip()
    if t[:1] in ("'", '"'):
        out: list[str] = []
        i = 1
        while i < len(t):
            ch = t[i]
            if t[0] == "'" and t.startswith("''", i):
                i += 1
            elif ch == t[0]:
                if i != len(t) - 1:
                    raise ConfigError("%s line %d: text after a quoted scalar" % (path, n))
                return "".join(out)
            elif t[0] == '"' and ch == "\\":
                i += 1
                escapes = {"\\": "\\", '"': '"', "/": "/", "n": "\n", "t": "\t"}
                if t[i:i+1] not in escapes:
                    raise ConfigError("%s line %d: unsupported escape" % (path, n))
                ch = escapes[t[i]]
            out.append(ch)
            i += 1
        raise ConfigError("%s line %d: an unclosed quote" % (path, n))
    if t[:1] in ("&", "*", "!", "|", ">", "[", "{"):
        raise ConfigError("%s line %d: not in the subset this reader takes" % (path, n))
    return t


def _flat_map(text: str, path: str, n: int) -> MappingNode:
    if not text.endswith("}"):
        raise ConfigError("%s line %d: unterminated mapping" % (path, n))
    body = text[1:-1].strip()
    node = MappingNode()
    if not body:
        return node
    start = 0
    for end in _plain(body + ","):
        if end < len(body) and body[end] in "{}[]":
            raise ConfigError("%s line %d: nested collection" % (path, n))
        if end < len(body) and body[end] != ",":
            continue
        key, _, value = body[start:end].partition(":")
        key = key.strip()
        if not key or not value.strip() or key in node:
            raise ConfigError("%s line %d: bad mapping entry" % (path, n))
        node[key] = _scalar(value, path, n)
        node.lines[key] = n
        start = end + 1
    if start != len(body) + 1:
        raise ConfigError("%s line %d: an unclosed quote" % (path, n))
    return node


def parse(text: str, path: str = "<text>") -> MappingNode:
    """Block mappings and single-line flat maps with scalar values."""
    root = MappingNode()
    stack = [(-1, root)]
    for n, raw in enumerate(text.splitlines(), 1):
        line = _without_comment(raw)
        if not line.strip():
            continue
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise ConfigError("%s line %d: a tab in the indent" % (path, n))
        indent = len(line) - len(line.lstrip())
        body = line.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise ConfigError("%s line %d: indent" % (path, n))
        parent = stack[-1][1]
        if body.startswith("- "):
            # Other sections can contain lists. A service block cannot.
            parent.list_line = n
            continue
        if ":" not in body:
            raise ConfigError("%s line %d: not a key" % (path, n))
        key, _, value = body.partition(":")
        key = key.strip()
        if not isinstance(parent, dict):
            raise ConfigError("%s line %d: a key under a scalar" % (path, n))
        if key in parent:
            raise ConfigError("%s line %d: key %s twice" % (path, n, key))
        parent.lines[key] = n
        value = value.strip()
        if value:
            parent[key] = _flat_map(value, path, n) if value.startswith("{") else _scalar(value, path, n)
        else:
            child = MappingNode()
            parent[key] = child
            stack.append((indent, child))
    return root


def _read(path: str) -> MappingNode | None:
    try:
        with open(path, encoding="utf-8") as f:
            return parse(f.read(), path)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError("%s: unreadable (%s)" % (path, e))


def _first(paths: list[str]) -> str:
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[0]


def layers(checkout: str, home: str) -> list[tuple[str, str]]:
    """[(name, path)] lowest first: user, repo, local."""
    repo = _first([os.path.join(checkout, p) for p in REPO])
    return [("user", _first([os.path.join(home, p) for p in USER])), ("repo", repo),
            ("local", os.path.join(os.path.dirname(repo), LOCAL))]


def _value(key: str, raw: str, where: str) -> Any:
    typ = KEYS[key][0]
    if typ == "switch":
        low = raw.lower()
        if low in ON:
            return True
        if low in OFF:
            return False
        raise ConfigError("%s: serve.%s %r: want on or off" % (where, key, raw))
    if typ == "text":
        return raw or None
    try:
        v = float(raw) if typ == "seconds" else int(raw)
    except ValueError:
        raise ConfigError("%s: serve.%s %r: want a number" % (where, key, raw)) from None
    if (typ == "seconds" and not math.isfinite(v)) or v < 0 or (typ == "count" and v < 1):
        raise ConfigError("%s: serve.%s %r: out of range" % (where, key, raw))
    return v


Sources = dict[str, tuple[str, str]]


def _key(name: str) -> str:
    return "serve" if name == "enabled" else "serve." + name


def _resolve(checkout: str, home: str, ignored: list[tuple[str, str]] | None = None):
    values = {k: v[1] for k, v in KEYS.items()}
    sources: Sources = {}
    history: dict[str, list[dict[str, Any]]] = {
        k: [] if val is None else [{"layer": "default", "value": val}] for k, val in values.items()
    }
    warnings = []
    sections = {}
    files = layers(checkout, home)
    for name, path in files:
        doc = _read(path)
        if doc is None:
            continue
        if name != "user":
            section = SECTIONS[0] if SECTIONS[0] in doc else SECTIONS[1]
            if section not in doc:
                continue
            sections[name] = section
            doc = doc[section]
            if not isinstance(doc, MappingNode):
                raise ConfigError("%s: want a mapping for %s" % (path, section))
        if "serve" not in doc:
            continue
        serve = doc["serve"]
        if isinstance(serve, str):
            block = MappingNode()
            block["enabled"] = serve
            block.lines["enabled"] = doc.lines["serve"]
            serve = block
        if serve.list_line is not None:
            raise ConfigError("%s line %d: serve requires a switch or mapping" % (path, serve.list_line))
        for k, raw in serve.items():
            line = serve.lines[k]
            if k not in KEYS or (k == "enabled" and name == "user") or (k in USER_ONLY and name != "user"):
                if k in USER_ONLY and ignored is not None:
                    ignored.append((k, path))
                warnings.append({"key": _key(k), "reason": "ignored" if k in KEYS else "unknown",
                                 "value": None, "path": path, "line": line})
                continue
            if not isinstance(raw, str):
                raise ConfigError("%s line %d: serve.%s must be a scalar" % (path, line, k))
            values[k] = _value(k, raw, "%s line %d" % (path, line))
            sources[k] = (name, path)
            history[k].append({"layer": name, "path": path, "line": line, "value": values[k]})
    return cast(Settings, values), sources, history, warnings, files, sections


def load(checkout: str, home: str, ignored: list[tuple[str, str]] | None = None) -> tuple[Settings, Sources]:
    values, sources, *_ = _resolve(checkout, home, ignored)
    return values, sources


def floors(values: Settings, sources: Sources) -> None:
    """ConfigError naming the first key under its floor and where it is set."""
    for k, value in (("look", values["look"]), ("again", values["again"])):
        floor = FLOORS[k]
        if value < floor:
            where = sources.get(k, ("default", "the default"))[1]
            raise ConfigError("%s: serve.%s %g is under its minimum of %d seconds" % (where, k, value, floor))


def describe(checkout: str, home: str, key: str | None = None) -> dict[str, Any]:
    values, sources, history, warnings, files, sections = _resolve(checkout, home)
    floors(values, sources)
    paths = dict(files)
    rows = []
    types = {"switch": "boolean", "seconds": "number", "count": "integer", "text": "string"}
    for k, (typ, default, summary) in KEYS.items():
        if key is not None and key != _key(k):
            continue
        layer, path = sources.get(k, ("default", None))
        line = history[k][-1].get("line") if history[k] else None
        target = layer if path else ("repo" if k == "enabled" else "user")
        value = values.get(k)
        text = json.dumps(value if value is not None else "", ensure_ascii=False)
        block = "serve:\n  %s: %s" % (k, text)
        if target != "user":
            block = sections.get(target, "relay") + ":\n  " + block.replace("\n", "\n  ")
        rows.append({"key": _key(k), "type": types[typ], "value": value, "default": default, "summary": summary,
                     "choices": [True, False] if typ == "switch" else None, "live": False, "values": history[k],
                     "change": {"kind": "edit", "path": paths[target], "block": block, "command": None,
                                "note": "Applies at the next start."},
                     "source": {"layer": layer, "path": path, "line": line}})
    return {"schema": "agentik.config/1", "ok": True, "tool": "relay-serve", "warnings": warnings,
            "layers": [{"name": "default", "path": None, "present": True, "travels": False}]
                      + [{"name": n, "path": p, "present": os.path.exists(p), "travels": n == "user"}
                         for n, p in files],
            "settings": rows}
