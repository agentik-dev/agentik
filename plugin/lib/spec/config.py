"""The tool's configuration: one key, `accept`, which the suite reads as `spec.accept`.

Two layers above what ships, lowest first (agentik-commons GUIDE section 3): the user's file
`~/.config/agentik/spec/config.yaml`, whose top level is the tool's (`accept: VALUE`), and the
section `spec:` of the repo's `.claude/agentik/config.yaml` (`spec:` then `  accept: VALUE`),
the repo being the records holder's checkout, whose `requirements/` the intake writes. The home
is `HOME`, so a test's temp home is the user's. `agentik-commons`' `scripts/sync` places no
reader of the layers, so this is the smallest one for them, read by its grammar: blank lines,
comments, and plain lines `key: value` or `key:` (a key of word characters, spaces, `.`, `-` and
`/`; a value plain or quoted, a comment after it cut), top-level mappings with keys nested under
them, and plain list items in another tool's section. Every other line makes the file
`unreadable`: a tab in an indent, a document marker `---` or `...`, a line that is no
`key: value`, a key that opens with a quote, holds a backslash or is `<<`, a value that opens
with `{`, `[`, `&`, `*`, `!`, `|` or `>`, a line under `spec:` at another indent than its first
key or a list item there or at the top level, the key `spec` or `accept` where the reader does
not take it as the section or the key, and bytes that are not UTF-8: one `unreadable` warning
with the line. A key the tool does not read under `spec:` is an `unknown` warning.

The reading is closed: a layer whose file is there and `unreadable` holds the value at `notice`,
its source that layer, whatever the other layers say (`limit`), so the service limit never falls
through to a lower layer past a file it could not read.

`accept` takes `notice` (what ships) and `intake`. `convert` is refused as a value not in this
version, any other value as not one of the two: every layer's value is checked, so a value
mistyped in a lower layer is never silent. The refusal is `BadValue`, one line that names the
file and the line.
"""

import os
import re

SCHEMA = "agentik.config/1"
KEY = "accept"
SHOWN = "spec.accept"
SECTION = "spec"
DEFAULT = "notice"
CHOICES = ("notice", "intake")
LATER = ("convert",)
SERVICE = "CLAUDE_SESSION_SERVICE"
SUMMARY = "Whether a service session takes a ready revision in, or leaves it as a notice."
PLAIN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# the plain forms of the grammar the reader takes; any other line closes the reading
NAME = re.compile(r"^\w[\w .\-/]*\Z")
OPENERS = "{[&*!|>"
MARKER = re.compile(r"^(?:---|\.\.\.)(?:\s|\Z)")
PAIR = re.compile(r":(?:\s|\Z)")


class BadValue(Exception):
    """A value of `accept` the tool does not take: one line, `message`."""

    def __init__(self, message):
        Exception.__init__(self, message)
        self.message, self.code = message, "bad_value"


def user_path(env):
    home = env.get("HOME") or os.path.expanduser("~")
    return os.path.join(home, ".config", "agentik", "spec", "config.yaml")


def repo_path(top):
    return os.path.join(top, ".claude", "agentik", "config.yaml")


def _scalar(text):
    """The value of `key: text`, a comment cut; a ValueError for a quote left open."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        end = text.find(text[0], 1)
        rest = text[end + 1:].strip() if end > 0 else None
        if rest is None or (rest and not rest.startswith("#")):
            raise ValueError("a quote not closed")
        return text[1:end]
    if text.startswith("#"):
        return ""
    return text.split(" #", 1)[0].rstrip()


def _pair(body):
    """(name, value) of a plain `key: value` or `key:`; a ValueError for any other form."""
    name, colon, rest = body.partition(":")
    name = name.strip()
    if not colon or (rest and not rest[:1].isspace()) or not NAME.match(name):
        raise ValueError("no plain key")
    if rest.strip()[:1] and rest.strip()[0] in OPENERS:
        raise ValueError("no plain value")
    return name, _scalar(rest)


def _item(body):
    """A list item's text after its `- `: a plain pair, a plain scalar, or nothing."""
    if PAIR.search(body):
        return _pair(body)[0]
    if body[:1] and body[0] in OPENERS:
        raise ValueError("no plain value")
    _scalar(body)
    return None


def _warning(key, reason, path, line, value=None):
    return {"key": key, "reason": reason, "value": value, "path": path, "line": line}


def read_file(path, section):
    """(present, {key: (value, line)}, warnings) of one file: its top level where `section` is
    None, else the keys of the mapping `section:`. A file that is absent is not present."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except (FileNotFoundError, NotADirectoryError):
        return False, {}, []
    except OSError:
        return True, {}, [_warning(None, "unreadable", path, None)]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return True, {}, [_warning(None, "unreadable", path, None)]
    found, warnings = {}, []
    inside, child = section is None, None
    for n, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = raw[:len(raw) - len(raw.lstrip())]
        item = stripped == "-" or stripped.startswith("- ")
        closed = "\t" in lead or MARKER.match(raw) or (item and (not lead or (section is not None and inside)))
        try:
            if closed:
                raise ValueError("no plain line")
            if item:
                name, value = _item(stripped[1:].strip()), None
            else:
                name, value = _pair(stripped)
        except ValueError:
            return True, {}, [_warning(None, "unreadable", path, n)]
        taken = not item
        if not lead:
            child = None
            if section is not None:
                inside = name == section and value == ""
                taken = inside
        elif section is None or not inside:
            taken = False
        else:
            child = len(lead) if child is None else child
            if len(lead) != child:
                return True, {}, [_warning(None, "unreadable", path, n)]
        header = section is not None and not lead and inside
        if not header and not (taken and name == KEY) and name in (SECTION, KEY):
            return True, {}, [_warning(None, "unreadable", path, n)]
        if header or not taken:
            continue
        if name == KEY:
            found[KEY] = (value, n)
        else:
            warnings.append(_warning(name, "unknown", path, n))
    return True, found, warnings


def check(value, path, line):
    """`value` where the tool takes it, else BadValue."""
    if value in CHOICES:
        return value
    where = "%s:%d" % (path, line)
    if value in LATER:
        raise BadValue("%s: %s holds `%s`, which is not in this version; it takes notice or "
                       "intake" % (where, SHOWN, value))
    shown = "`%s`" % value if value and PLAIN.match(value) else "a value"
    raise BadValue("%s: %s holds %s, which is not one of notice, intake" % (where, SHOWN, shown))


def layers(top, env):
    """[(name, path, present, found, warnings)], lowest first: user, then repo (its path None
    where there is no checkout)."""
    rows = []
    for name, path, section in (("user", user_path(env), None),
                                ("repo", repo_path(top) if top else None, SECTION)):
        present, found, warnings = read_file(path, section) if path else (False, {}, [])
        rows.append((name, path, present, found, warnings))
    return rows


def shut(rows):
    """(layer, path, line) of the first layer whose file is there and `unreadable`, else None."""
    for name, where, present, _, warnings in rows:
        for warning in warnings:
            if present and warning["reason"] == "unreadable":
                return name, where, warning["line"]
    return None


def resolved(top, env):
    """(value, layer, path, line, rows): the value in force and where it stands, every layer's
    value checked; `notice` from the layer that is `unreadable` where one is (`shut`)."""
    value, layer, path, line = DEFAULT, "default", None, None
    rows = layers(top, env)
    closed = shut(rows)
    if closed:
        return (DEFAULT,) + closed + (rows,)
    for name, where, _, found, _ in rows:
        if KEY in found:
            value, line = check(found[KEY][0], where, found[KEY][1]), found[KEY][1]
            layer, path = name, where
    return value, layer, path, line, rows


def accept(top, env):
    return resolved(top, env)[0]


def limit(top, env):
    """(value, closed): the value in force, and (layer, path, line) of the file that holds it at
    `notice` because it could not be read, else None. BadValue where a value is refused."""
    value, _, _, _, rows = resolved(top, env)
    return value, shut(rows)


def answer(top, env, key=None):
    """The `agentik.config/1` object (GUIDE section 11.4); BadValue where a value is refused."""
    value, layer, path, line, rows = resolved(top, env)
    user = rows[0][1]
    edit = path if layer == "repo" else user
    block = ("%s:\n  %s: %s" % (SECTION, KEY, value) if layer == "repo"
             else "%s: %s" % (KEY, value))
    setting = {
        "key": KEY, "value": value, "default": DEFAULT, "type": "string",
        "choices": list(CHOICES), "summary": SUMMARY,
        "source": {"layer": layer, "path": path, "line": line},
        "change": {"kind": "edit", "command": None, "path": edit, "block": block, "note": None},
        "live": True,
        "values": [{"layer": "default", "value": DEFAULT}] + [
            {"layer": name, "value": found[KEY][0], "path": where, "line": found[KEY][1]}
            for name, where, _, found, _ in rows if KEY in found]}
    return {"schema": SCHEMA, "ok": True, "tool": "spec",
            "layers": [{"name": "default", "path": None, "present": True, "travels": False}] + [
                {"name": name, "path": where, "present": present, "travels": name == "user"}
                for name, where, present, _, _ in rows],
            "settings": [setting] if key is None or key == KEY else [],
            "warnings": [w for row in rows for w in row[4]]}


def failure(exc):
    return {"schema": SCHEMA, "ok": False, "tool": "spec",
            "error": {"code": exc.code, "message": exc.message, "remedy": None}}
