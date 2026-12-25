"""The relay's configuration as `serve` reads it: the `serve` keys of the user's file and of the
repo's relay section (its local file above it), on a strict YAML subset (block mappings, plain
and quoted scalars, comments). Standard library only; Python 3.9."""

import os

USER = (".config/agentik/relay/config.yaml", ".config/agent-relay/config.yaml")
REPO = (".claude/agentik/config.yaml", ".claude/claude-code-session/config.yaml")
LOCAL = "config.local.yaml"
SECTIONS = ("relay", "agent-relay")
ON = ("on", "true", "yes")
OFF = ("off", "false", "no")

# key: (type, default, summary). The guards are the core's defaults (service.DEFAULTS).
KEYS = {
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


def _scalar(text, path, n):
    t = text.strip()
    if t[:1] in ("'", '"'):
        q = t[0]
        if len(t) < 2 or t[-1] != q:
            raise ConfigError("%s line %d: an unclosed quote" % (path, n))
        return t[1:-1]
    if t[:1] in ("&", "*", "!", "|", ">", "[", "{"):
        raise ConfigError("%s line %d: not in the subset this reader takes" % (path, n))
    return t


def parse(text, path="<text>"):
    """A mapping of mappings and texts; a list item is kept as the text it holds."""
    root = {}
    stack = [(-1, root)]
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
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
            continue                      # lists are the Go side's; serve reads none
        if ":" not in body:
            raise ConfigError("%s line %d: not a key" % (path, n))
        key, _, value = body.partition(":")
        key = key.strip()
        if not isinstance(parent, dict):
            raise ConfigError("%s line %d: a key under a scalar" % (path, n))
        if key in parent:
            raise ConfigError("%s line %d: key %s twice" % (path, n, key))
        if value.strip():
            parent[key] = _scalar(value, path, n)
        else:
            child = {}
            parent[key] = child
            stack.append((indent, child))
    return root


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return parse(f.read(), path)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError("%s: unreadable (%s)" % (path, e))


def _first(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[0]


def layers(checkout, home):
    """[(name, path)] lowest first: user, repo, local."""
    repo = _first([os.path.join(checkout, p) for p in REPO])
    return [("user", _first([os.path.join(home, p) for p in USER])), ("repo", repo),
            ("local", os.path.join(os.path.dirname(repo), LOCAL))]


def _serve_of(doc, sectioned):
    if doc is None:
        return None
    if sectioned:
        sec = doc.get(SECTIONS[0], doc.get(SECTIONS[1]))
        if not isinstance(sec, dict):
            return None
        doc = sec
    return doc.get("serve")


def _value(key, raw, where):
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
    if v < 0 or (typ == "count" and v < 1):
        raise ConfigError("%s: serve.%s %r: out of range" % (where, key, raw))
    return v


def load(checkout, home, ignored=None):
    """(values, sources): every key of KEYS, and for each set one the layer and file. A key of
    USER_ONLY in the repo or local layer is left out, and appended to `ignored` as (key, path)."""
    values = {k: v[1] for k, v in KEYS.items()}
    sources = {}
    for name, path in layers(checkout, home):
        serve = _serve_of(_read(path), name != "user")
        if serve is None:
            continue
        if not isinstance(serve, dict):
            serve = {"enabled": serve}
        for k, raw in serve.items():
            if k not in KEYS or isinstance(raw, dict):
                continue
            if k == "enabled" and name == "user":
                continue
            if k in USER_ONLY and name != "user":
                if ignored is not None:
                    ignored.append((k, path))
                continue
            values[k] = _value(k, raw, path)
            sources[k] = (name, path)
    return values, sources


def floors(values, sources):
    """ConfigError naming the first key under its floor and where it is set."""
    for k, floor in FLOORS.items():
        if values[k] < floor:
            where = sources.get(k, ("default", "the default"))[1]
            raise ConfigError("%s: serve.%s %g is under its minimum of %d seconds" % (where, k, values[k], floor))


def describe(checkout, home):
    values, sources = load(checkout, home)
    rows = []
    for k, (typ, default, summary) in KEYS.items():
        src = sources.get(k)
        rows.append({"key": "serve" if k == "enabled" else "serve." + k, "type": typ, "value": values[k],
                     "default": default, "summary": summary,
                     "source": {"layer": src[0], "path": src[1]} if src else {"layer": "default"}})
    return {"schema": "agentik.config/1", "ok": True, "tool": "agentik-relay-serve",
            "layers": [{"name": n, "path": p, "exists": os.path.exists(p)} for n, p in layers(checkout, home)],
            "settings": rows}
