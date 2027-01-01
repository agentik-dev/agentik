"""`update` (row ak4a-update): every installed tool and its command brought current in one call.

The hold comes first, before any other read or write (R3). The tools it asks of are found from
each tool's describe, never named here (row ak10c5-table-gone R5): every runner, a tool whose
status reads hold one named `run`, and every tool whose status reads hold one named `unattended`,
in name order. A runner's `run`, `gate` or `plan` in the
process list, read by the program's name and never by a path's or a value's text, or an
`unattended` read that answers other than `null` inside SESSION_WALL, holds the update, as does a
process list that cannot be read; then nothing runs and nothing is written. Next the ancestry
(hq ADR 146; row s2-cutover-ancestry-refusal R6): each repository on this machine that the update
would install from is judged at its HEAD, and a refusal runs nothing, exit 1, or 2 where something
it reads cannot be read, under --dry-run too. An install goes on unjudged only where its own record
names a GitHub or packaged release: one line says so, and its package is held to its own file hashes
and to no lower version (R27; hq ADR 163). A recorded local source that is no repository here, or an
install whose record is absent, damaged or names no origin, is a refusal, exit 1 (R28); the folder
the command runs in decides nothing. A source checkout is judged again at the HEAD
its pull brought, before any install from it: a refusal there ends the run, the checkout pulled
and nothing installed from it, with the same exits (R14), and so does a repository that is not as it
was judged when an install from it is about to run (R30). Then the plan of five
steps (R4): each marketplace once, `agentik` first; `claude plugin update T@M` for each tool the
finder gives a standing source of the user's (`own` or `plugin`), the suite last; setup's step 4
rows; setup's step 5 rows for the suite's own command and the door, where the suite stands, else
one note row and nothing written for it (R6); the doctor. Steps 1 and 2 always run, through
apply.execute; then the finder is read again and steps 3 and 4 are built from that read by
plan.build (R5). A failed command stops the run, exit 1, with no rollback. The doctor's read runs
once after step 4 and its rows close the screen; the exit is the update's (R7). It writes no gate
list's settings file itself: a plugin update moves installed_plugins.json alone (R9, hq measured).
"""
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import urllib.parse

import agentik_install

from agentik_harness.yaml_lite import config_home, find_git_top, load_yaml_file

from . import apply, checkouts, doctor, plan, prog, term, tools

SCHEMA = "agentik.update/1"
SESSION_WALL = 10
PS_WALL = 10
SUITE = "harness"
LEGACY_SUITE = "suite"
SUITE_TOOLS = ("agentik-harness", "agentik-suite")
OBSERVER_HTTPS_INSTALL = "uv tool install --force git+https://github.com/agentik-dev/agentik-observer.git"
HOLDS = ("run", "gate", "plan")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")  # where `ps -E` starts a process's environment
# setup's failure and ran-nothing lines, as update's own, so update's screen names the verb that
# ran (review 1 lead a); setup's own lines stay as they are
FAILS = {"err.setup.step": "err.update.step", "err.setup.step.silent": "err.update.step.silent",
         "err.setup.wall": "err.update.wall", "err.setup.wall.silent": "err.update.wall.silent",
         "err.setup.start": "err.update.start", "err.setup.todo": "err.update.todo",
         "err.setup.interrupted.idle": "err.update.interrupted.idle"}
# a stopped run's cause alone (row sc18-exit-words R1, R3): the child's last line goes whole under
# it, the command to run again is the `next:` line, and --json keeps the code the message held
SAID = {"err.update.step", "err.update.wall", "err.update.start"}
AGAIN = SAID | {"err.update.step.silent", "err.update.wall.silent", "err.update.interrupted"}
CODED = {"err.update.step", "err.update.step.silent", "err.update.todo"}
# setup's step 1, 3, 4 and 5 rows that name setup, in update's own words where update shows them
# (row up4-update-close R4, review 1 L1); the step's `mid` stays setup's, so the plan's logic reads
# it as before
SAYS = {"setup." + k: "update.say." + k for k in (
    "cmd.missing", "python.low", "plugin.missing", "plugin.broken",
    "launcher.missing", "launcher.behind", "launcher.unread", "launcher.earlier", "launcher.noversion",
    "launcher.newer", "launcher.other", "launcher.page", "launcher.theirs", "suite.newer",
    "suite.behind", "suite.unread", "suite.missing", "door.blocked", "door.link", "door.unversioned",
    "host.sync")}
PART = re.compile(r"[a-z0-9][a-z0-9-]*\Z")  # a plugin id's name and its marketplace (review 1 F2)

# what a record names as a release (R27): a repository on GitHub, or a package's name
REPO = r"[a-z0-9][a-z0-9-]*/(?!\.{1,2}\Z)[a-z0-9._-]+"
SHORT = re.compile(REPO + r"\Z", re.I)
GITHUB = re.compile(r"(?:(?:https|ssh)://(?:[^/@\s]+@)?github\.com/|(?:[^/@:\s]+@)?github\.com:)(%s?)(?:\.git)?/?\Z"
                    % REPO, re.I)
PACKAGE = re.compile(r"(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*\Z", re.I)
VENDOR = os.path.join("lib", "_vendor")
HASHES = "MANIFEST.sha256"
SKIPPED = {"__pycache__", ".git"}  # the folders below a plugin's that no fingerprint reads, and its files:
UNREAD = re.compile(r"\.git\Z|\.DS_Store\Z|.*\.pyc\Z", re.S)
HASH_ROW = re.compile(r"([0-9a-f]{64})  (\S.*)\Z")


def readers(answers, read):
    """[(the tool, the argv)] of every tool, in name order, whose counted describe answer names a
    status read `read` (row ak10c5-table-gone R5, review 1 F1)."""
    found = []
    for name, answer in sorted(answers.items()):
        for r in (answer or {}).get("reads") or ():
            if isinstance(r, dict) and r.get("kind") == "status" and r.get("name") == read \
                    and isinstance(r.get("argv"), list):
                found.append((name, [str(w) for w in r["argv"]]))
                break
    return found


def runner_pid(text, runner):
    """The pid of the first line whose program is the runner's (its name, its old `agent-` name or
    `agentik-` name) and whose words hold `run`, `gate` or `plan`, or `agentik <runner>` with one of
    them; the words stop at the first environment value, and a path's text is never a word (R3).
    The program is each prefix of the words in turn, joined by one space, so a runner under a path
    with a space holds (review 1 F3); where that reads an editor's two file words as a runner and
    its verb (`vim /x/<runner> run`), the update is held, the safe side. None when no line holds."""
    programs = (runner, "agent-" + runner, "agentik-" + runner)
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        words = []
        for word in parts[1:]:
            if ASSIGN.match(word):
                break
            words.append(word)
        for k in range(1, len(words) + 1):
            program, rest = os.path.basename(" ".join(words[:k])), words[k:]
            if program in programs and any(w in HOLDS for w in rest):
                return parts[0]
            if program == "agentik" and rest[:1] == [runner] and len(rest) > 1 and rest[1] in HOLDS:
                return parts[0]
    return None


def _unattended(path, argv, env):
    """True when the tool at `path` answers `argv` with JSON other than null inside SESSION_WALL,
    whatever its exit (review 1 lead c); absent, slow, or text that is no JSON is False."""
    try:
        p = subprocess.Popen([path] + argv, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(env),
                             start_new_session=True)
    except (OSError, ValueError):
        return False
    try:
        out, _ = p.communicate(timeout=SESSION_WALL)
    except subprocess.TimeoutExpired:
        apply._kill(p.pid)
        p.kill()
        p.communicate()
        return False
    try:
        return json.loads(out.decode("utf-8")) is not None
    except (ValueError, UnicodeDecodeError):
        return False


def listing(env):
    """The process list through the `ps` the env's PATH finds: (text, None) or (None, why), the
    why agentik_install.processes gives (row lx1-ps-linux R1); the doctor reads it the same way."""
    ps = shutil.which("ps", path=env.get("PATH", ""))  # none on PATH: a list that cannot be read
    return agentik_install.processes(ps, timeout=PS_WALL) if ps else (None, "ps is not on PATH")


def asked(cmd):
    """({name: counted describe answer}, [name whose file runs and gave none], {name: finder
    row}) of every tool the suite knows, the cache first (row ak10c5-table-gone R5)."""
    rows = tools.rows(cmd.env, cmd.lib, cmd.cwd)
    answers, _, silent = tools.answered(cmd.env, rows)
    return answers, silent, rows


def holding(cmd, told=None):
    """(the held text or None, whether it is a list that cannot be read) (R3). It starts the
    process list and, where the finder says a file runs for a tool whose describe names the
    `unattended` read, that file; every tool that names `run`, then every one that names
    `unattended`, in name order, is found from the describes (`told`, else asked here), and the
    first live one holds (review 1 F1). A list that cannot be read says why (row lx1-ps-linux R3)."""
    env = cmd.env
    text, why = listing(env)
    if text is None:
        return cmd.t.text("update.held.ps", why=why), True
    answers, _, rows = asked(cmd) if told is None else told
    for runner, _argv in readers(answers, "run"):
        pid = runner_pid(text, runner)
        if pid:
            return cmd.t.text("update.held.run", tool=runner, pid=pid), False
    for name, argv in readers(answers, "unattended"):
        path = ((rows.get(name) or {}).get("runs") or {}).get("path")
        if path and _unattended(path, argv, env):
            return cmd.t.text("update.held.unattended"), False
    return None, False


def hold(cmd):
    """The held text, or None (R3): holding's first."""
    return holding(cmd)[0]


def _standing(row):
    """True where the finder gives a standing source of the user's own: `own`, or `plugin` (R2)."""
    return row["kind"] in ("own", "plugin") and bool(row["plugin"]) and row["scope"] == "user"


def _market(pid):
    return pid.rpartition("@")[2]


class Unread(Exception):
    """Something the ancestry check needs that is here and cannot be read."""


def _object(path, absent=False):
    """The JSON object at `path`; with `absent`, {} where nothing stands there."""
    if absent and not os.path.lexists(path):
        return {}
    found = plan._read_json(path)
    if not isinstance(found, dict):
        raise Unread("%s is no JSON object that can be read" % path)
    return found


def plugin_id(pid):
    """True where the id is `name@market`, each part lowercase letters, digits and dashes that
    begins with a letter or a digit, so no word read from the file is ever a command's option
    (review 1 F2)."""
    name, at, market = pid.partition("@") if isinstance(pid, str) else ("", "", "")
    return bool(at and PART.match(name) and PART.match(market))


# R35: the closed table of a record's kinds, each with the keys it may carry beside `source`, every
# value a string, as the host writes them (read from its files by their keys alone). A kind outside
# it, a key outside its kind's or a value of another type is no release and no local source: R28's.
KINDS = {"github": {"repo", "ref", "sha"}, "git": {"url", "ref", "sha"}, "url": {"url", "ref", "sha", "path"},
         "git-subdir": {"url", "path", "ref", "sha"}, "npm": {"package", "version", "registry"},
         "directory": {"path"}, "file": {"path"}}
LOCAL = ("directory", "file")


def inside(path):
    """True where `path` is relative and stays inside the folder it is read from (R36)."""
    return bool(path) and not os.path.isabs(path) and ".." not in path.replace("\\", "/").split("/")


def origin(source):
    """(the local path, the release) a `source` object names, each None where it names none (R27).
    A url on any host but GitHub is neither: it cannot be told from a checkout served there. A
    record outside KINDS, or a release that also names a path that is not its own repository's,
    is neither (R35, R36)."""
    if not isinstance(source, dict):
        return None, None
    kind = source.get("source")
    keys = KINDS.get(kind) if isinstance(kind, str) else None
    if keys is None or set(source) - keys - {"source"} or not all(isinstance(v, str) for v in source.values()):
        return None, None
    url, path = source.get("url"), source.get("path")
    if kind in LOCAL:
        return (path if path and os.path.isabs(path) else None), None
    if path is not None and not inside(path):
        return None, None
    if kind == "npm":
        name = source.get("package")
        return None, "npm " + name if name and PACKAGE.match(name) else None
    if kind == "github":
        repo = source.get("repo")
        return None, "GitHub " + repo if repo and SHORT.match(repo) else None
    if not url:
        return None, None
    if kind == "git-subdir" and SHORT.match(url):
        return None, "GitHub " + url
    if url.lower().startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlsplit(url).path) or None, None
    if os.path.isabs(url):
        return url, None
    found = GITHUB.match(url)
    return None, "GitHub " + found.group(1) if found else None


def standing(src, root):
    """An entry's `source` as the host reads it: a path that begins with `./` (or `../`) is one from
    the marketplace's folder, and any other is a name below `root`, its `metadata.pluginRoot`, where
    the file gives one. None for a path under a root that is refused (False): nothing says where it
    leads."""
    if not isinstance(src, str) or not src or root is None:
        return src
    if root is False:
        return None
    return src if src.split("/")[0] in (".", "..") else os.path.join(root, src)


def named(at, src):
    """origin's pair for an entry of the marketplace at `at`, its `source` as `Update.listed` gives
    it. A path is a release where it stays inside that folder once links are resolved, else the
    local folder it leads to (R37)."""
    if not isinstance(src, str) or not src:
        return origin(src)
    top, path = os.path.realpath(at), os.path.realpath(os.path.join(at, src))
    return (None, src) if (path + os.sep).startswith(top.rstrip(os.sep) + os.sep) else (path, None)


def sources(listed):
    """A catalogue's {plugin: source} as one text, to be compared whole (R42); None where unread."""
    if listed is None:
        return None
    return json.dumps(sorted(([str(k), v] for k, v in listed.items()), key=lambda x: x[0]), sort_keys=True)


def unlisted(root):
    """None where the package's vendored files are the ones its manifest lists, each by its hash;
    else what is not. The manifest covers no other file of the package."""
    vendor = os.path.join(root, VENDOR)
    data, rows, here = agentik_install.read_regular(os.path.join(vendor, HASHES)), {}, {}
    for line in (data or b"").decode("utf-8", "replace").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        row = HASH_ROW.match(line)
        if not row or os.path.isabs(row.group(2)) or ".." in row.group(2).split("/"):
            return "%s holds a line that lists no file" % HASHES
        rows[row.group(2)] = row.group(1)
    if not rows:
        return "%s lists no file, or cannot be read" % HASHES
    for at, dirs, files in os.walk(vendor):
        links = [d for d in dirs if os.path.islink(os.path.join(at, d))]
        dirs[:] = [d for d in dirs if d not in agentik_install.SKIP_DIRS]
        for name in files + links:
            if name not in agentik_install.SKIP_FILES and not name.endswith(".pyc"):
                path = os.path.join(at, name)
                here[os.path.relpath(path, vendor)] = path
    here.pop(HASHES, None)
    for rel in sorted(set(rows) | set(here)):
        data = None if rel not in here or os.path.islink(here[rel]) else agentik_install.read_regular(here[rel])
        if rel not in rows or data is None or hashlib.sha256(data).hexdigest() != rows[rel]:
            return "%s is not as %s lists it" % (os.path.join(VENDOR, rel), HASHES)
    return None


# R35: the keys of uv's requirement row, by where it is from; each value a string
RECEIPT_KEYS = {None: {"specifier", "index"}, "git": {"subdirectory", "rev", "tag", "branch"},
                "url": {"subdirectory"}, "directory": set(), "editable": set(), "path": set()}


class Inline(dict):
    """An inline table, whole where it ends: no later line adds to it."""


class Rows(list):
    """An array that `[[headers]]` make, the one kind that a later line goes on with."""


class Toml:
    """A strict reader of the TOML that uv writes, since the interpreter this runs under has none
    (R57): tables, arrays of tables, dotted and quoted keys, arrays, inline tables, comments, and
    strings on one line. What else it meets (a multi-line string, a key given twice, a date with a
    space) is a ValueError, so a text is read whole or not at all. A bare value (a number, a
    boolean, a date) is kept as the 1-tuple of its text, so it is never a string."""
    BLANK = re.compile(r"[ \t]*(?:#[^\n]*)?")
    LINES = re.compile(r"(?:[ \t\n]|#[^\n]*)*")
    KEY = re.compile(r"[A-Za-z0-9_-]+")
    BASIC = re.compile(r'"(?:[^"\\\x00-\x08\x0a-\x1f\x7f]|\\(?:[btnfr"\\]|u(?![dD][89a-fA-F])[0-9A-Fa-f]{4}))*"')
    LITERAL = re.compile(r"'[^'\x00-\x08\x0a-\x1f\x7f]*'")
    BARE = re.compile(r"true|false|[+-]?(?:inf|nan)|[+-]?[0-9][0-9A-Za-z_.:+-]*")

    def __init__(self, text):
        self.text, self.at = text.replace("\r\n", "\n"), 0

    def take(self, pattern):
        """What `pattern` matches here, passed over; None where it does not match."""
        found = pattern.match(self.text, self.at)
        if found:
            self.at = found.end()
        return found and found.group(0)

    def sign(self, word):
        """True where `word` stands here, blanks before it aside; it is passed over."""
        self.take(re.compile(r"[ \t]*"))
        if self.text.startswith(word, self.at):
            self.at += len(word)
            return True
        return False

    def need(self, word):
        if not self.sign(word):
            raise ValueError("no %s at character %d" % (word, self.at))

    def string(self):
        found = self.take(self.BASIC)
        if found:
            return json.loads(found, strict=False)
        found = self.take(self.LITERAL)
        return found and found[1:-1]

    def key(self):
        """The parts of a key, dotted or not."""
        parts = []
        while not parts or self.sign("."):
            self.take(re.compile(r"[ \t]*"))
            part = self.string()
            part = self.take(self.KEY) if part is None else part
            if part is None:
                raise ValueError("no key at character %d" % self.at)
            parts.append(part)
        return parts

    def value(self):
        self.take(re.compile(r"[ \t]*"))
        found = self.string()
        if found is not None:
            return found
        if self.sign("["):
            items = []
            while True:
                self.take(self.LINES)
                if self.sign("]"):
                    return items
                items.append(self.value())
                self.take(self.LINES)
                if not self.sign(","):
                    self.need("]")
                    return items
        if self.sign("{"):
            table = Inline()
            while not self.sign("}"):
                if table:
                    self.need(",")
                self.pair(table)
            return table
        found = self.take(self.BARE)
        if not found:
            raise ValueError("no value at character %d" % self.at)
        return (found,)

    @staticmethod
    def below(table, part):
        """The table `part` of `table`, made where it is not there; of an array of
        tables, its last."""
        table = table.setdefault(part, {})
        table = table[-1] if isinstance(table, Rows) else table
        if not isinstance(table, dict) or isinstance(table, Inline):
            raise ValueError("%s is no table" % part)
        return table

    def pair(self, table):
        parts = self.key()
        self.need("=")
        for part in parts[:-1]:
            table = self.below(table, part)
        if parts[-1] in table:
            raise ValueError("%s is given twice" % parts[-1])
        table[parts[-1]] = self.value()

    def read(self):
        """The document's top table."""
        top, seen = {}, set()
        table = top
        while True:
            self.take(self.LINES)
            if self.at == len(self.text):
                return top
            if self.sign("[["):
                parts = self.key()
                self.need("]]")
                table = top
                for part in parts[:-1]:
                    table = self.below(table, part)
                rows = table.setdefault(parts[-1], Rows())
                if not isinstance(rows, Rows):
                    raise ValueError("%s is no array of tables" % parts[-1])
                table = {}
                rows.append(table)
                seen = {x for x in seen if x[:len(parts)] != tuple(parts)}
            elif self.sign("["):
                parts = self.key()
                self.need("]")
                if tuple(parts) in seen:
                    raise ValueError("%s is given twice" % parts[-1])
                seen.add(tuple(parts))
                table = top
                for part in parts:
                    table = self.below(table, part)
            else:
                self.pair(table)
            self.take(self.BLANK)
            if self.at < len(self.text) and self.text[self.at] != "\n":
                raise ValueError("more than one value on a line at character %d" % self.at)


def receipt_row(text):
    """{key: value} of the one row of uv's receipt that requires the observer, or None where the
    text is not read whole, the row is not the only one of the name (R52), or it holds a key
    outside its kind's or a value of another type (R35)."""
    try:
        rows = Toml(text).read()["tool"]["requirements"]
        if isinstance(rows, Rows) or not all(isinstance(r["name"], str) for r in rows):
            return None                  # uv writes the rows as inline tables, never under a header
        found, = [r for r in rows if r["name"] == "agentik-observer"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    kinds = [k for k in RECEIPT_KEYS if k and k in found]
    allowed = {"name", "extras", "marker"} | RECEIPT_KEYS[kinds[0] if kinds else None] | set(kinds)
    extras = found.get("extras", [])
    if len(kinds) > 1 or set(found) - allowed or not isinstance(extras, list) or not all(
            isinstance(v, str) for v in extras + [v for k, v in found.items() if k != "extras"]):
        return None
    return found


class Update:
    bound, tied, catalogues, kept, copies = {}, {}, {}, {}, {}  # see __init__; an update that judged nothing has none

    def __init__(self, cmd, nouns):
        self.cmd, self.t, self.env, self.o = cmd, cmd.t, cmd.env, cmd.opts
        self.hosts = plan.resolve_hosts(self.o.get("host"), self.env)
        self.has_claude = "claude" in self.hosts
        self.own_short = cmd.tool[len("agentik-"):] if cmd.tool.startswith("agentik-") else cmd.tool
        self.suite_name = self.own_short
        self.sources = {}
        self.nouns = list(dict.fromkeys(nouns))
        self.home = self.env.get("HOME") or ""
        self.config = self.env.get("CLAUDE_CONFIG_DIR") or os.path.join(self.home, ".claude")
        self.bindir = os.path.join(self.home, ".local", "bin")
        retry = self.again()
        self.slots = dict(cmd.slots(), setup=retry, update=retry)  # setup's lines name this verb
        self.names, self.tools, self.skips, self.shown, self.absent, self.gone = [], [], {}, [], [], []
        self.suite, self.order = None, []  # a held run's JSON reads no scope (review 1 F1)
        self.current = None  # the row whose command runs now (up4 R5)
        self.told = set()  # the guard's lines said, so a second verdict repeats none
        self.unfit = None  # the failure of a checkout pulled and not installed (R14)
        # a judged repo's identity -> (its top, its HEAD at the verdict, {a folder installed from:
        # its changes then}), and -> those folders, of each that a plugin is installed from (R30)
        self.bound, self.tied, self.catalogues, self.kept, self.copies = {}, {}, {}, {}, {}
        self.astray = []  # the findings of R28
        self.released, self.free, self.bare = [], {}, []  # R27: what is a release; its plugins; no hashes

    # ---- the scope (R2) ---------------------------------------------------------------------

    def again(self, *flags):
        """Retry only the requested hosts and tools. Approval is never implicit."""
        return self.cmd.say("update", *apply.host_args(self.cmd), *self.nouns, *flags)

    def scope(self):
        self.sources = {} if self.env.get("AGENTIK_SKIP_SOURCE_PULL") else checkouts.load_recorded_sources(self.env)
        known = tools.known(self.env, self.cmd.lib)
        allowed = set(known) | {SUITE, LEGACY_SUITE, self.own_short}
        has_uv = bool(shutil.which("uv", path=self.env.get("PATH", "")))
        obs_installed = checkouts.observer_installed(self.env)
        if "agentik-observer" in self.sources or has_uv or obs_installed:
            allowed |= {"agentik-observer", "observer"}
        if "agentik-harness" in self.sources:
            allowed |= {"agentik-harness", "harness"}
        for name in self.nouns:
            if name not in allowed:  # a name, and no tool's (up4 R4)
                raise self.cmd.Refusal("bad_name", "err.update.unknown",
                                       self.cmd.say("update", *apply.host_args(self.cmd), "--dry-run"), name=name)
        if not self.has_claude:
            self.names = list(self.nouns)
            self.tools, self.skips, self.absent, self.order = [], {}, [], []
            self.suite = None
            self.shown = list(self.hosts)
            return
        if self.nouns:
            names = list(self.nouns)
        else:
            names = [n for n in known if n not in (self.suite_name, LEGACY_SUITE)]
            if LEGACY_SUITE in known and self.own_short != LEGACY_SUITE:
                names.append(LEGACY_SUITE)
            names.append(self.suite_name)
        self.names = [n for n in names if n != self.suite_name] + (
            [self.suite_name] if self.suite_name in names else []
        )
        rows = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=self.names)
        self.tools, self.skips, self.shown, self.absent = [], {}, [], []
        self.suite = None
        for name in self.names:
            if name in ("agentik-observer", "observer"):
                has_obs_source = "agentik-observer" in self.sources
                has_obs_uv = has_uv and (obs_installed or name in self.nouns)
                if name not in known or (rows[name]["kind"] == "absent" and (has_obs_source or has_obs_uv)):
                    if has_obs_source or has_obs_uv:
                        self.shown.append(name)
                    elif name in self.nouns:
                        self.absent.append(name)
                    continue
            if name == "agentik-harness" and name not in known:
                if self.suite_name not in self.shown:
                    self.shown.append(self.suite_name)
                continue
            row = rows[name]
            if name == LEGACY_SUITE and self.own_short != LEGACY_SUITE:
                if _standing(row):
                    self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.legacy",
                                                  id=row["plugin"])
                    self.shown.append(name)
                elif row["kind"] == "absent":
                    if name in self.nouns:
                        self.absent.append(name)
                else:
                    step = plan._plugin_row(2, name, row, self.home)[0]
                    step["command"] = None
                    self.skips[name] = step
                    self.shown.append(name)
                continue
            if _standing(row) and not plugin_id(row["plugin"]):
                self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.id",
                                              id=term.clean(row["plugin"]))
                self.shown.append(name)
            elif _standing(row):
                entry = {"name": name, "plugin": row["plugin"], "from": row["version"]}
                if name == self.suite_name:
                    self.suite = entry
                else:
                    self.tools.append(entry)
                self.shown.append(name)
            elif name == self.suite_name:
                self.shown.append(name)
            elif row["kind"] == "absent":
                if name in self.nouns:
                    self.absent.append(name)
            elif row["kind"] == "folder":
                self.skips[name] = plan._step(2, "skip", "todo", name, "update.skip.folder", name=name)
                self.shown.append(name)
            else:
                step = plan._plugin_row(2, name, row, self.home)[0]
                step["command"] = None
                self.skips[name] = step
                self.shown.append(name)
        self.order = self.tools + ([self.suite] if self.suite else [])

    # ---- the plan (R4) ------------------------------------------------------------------------

    def detail(self, steps):
        for s in steps:
            s["detail"] = self.t.text(SAYS.get(s["mid"], s["mid"]), **dict(self.slots, **s["values"]))
        return steps

    def head(self):
        """Steps 1 and 2, and the step 1 rows of setup's plan where one is blocked."""
        markets = list(dict.fromkeys(_market(e["plugin"]) for e in self.order))
        markets.sort(key=lambda m: m != plan.MARKETPLACE)  # agentik first, the rest as met
        steps = [plan._step(1, "marketplace", "todo", m, "update.market",
                            "claude plugin marketplace update %s" % shlex.quote(m)) for m in markets]
        updates = {e["name"]: plan._step(2, "plugin", "todo", e["plugin"], "update.plugin",
                                         "claude plugin update %s" % shlex.quote(e["plugin"]),
                                         version=e["from"] or "?") for e in self.order}
        for name in self.names:
            if name in updates:
                steps.append(updates[name])
            elif name in self.skips:
                steps.append(self.skips[name])
        return steps

    def selected_sources(self, table=None):
        table = self.sources if table is None else table
        if not table:
            return []
        if not self.nouns:
            return [(n, table[n]) for n in checkouts.TRACKED_TOOLS if n in table]
        picked = []
        if any(n in ("agentik-observer", "observer") for n in self.nouns) and "agentik-observer" in table:
            picked.append(("agentik-observer", table["agentik-observer"]))
        if (any(n in (self.suite_name, "agentik-harness", LEGACY_SUITE) for n in self.nouns)
                and "agentik-harness" in table):
            picked.append(("agentik-harness", table["agentik-harness"]))
        return picked

    def _observer_https_fallback(self):
        """True when observer has no local checkout and should update via anonymous HTTPS uv."""
        if "agentik-observer" in self.sources:
            return False
        if not shutil.which("uv", path=self.env.get("PATH", "")):
            return False
        if not self.nouns:
            return checkouts.observer_installed(self.env)
        return any(n in ("agentik-observer", "observer") for n in self.nouns)

    def source_steps(self):
        steps, planned = [], set()  # a repo two tools share is pulled once (mr2-harness N3)
        for name, repo_path in self.selected_sources():
            clean, _ = checkouts.git_clean_and_upstream(repo_path, self.env)
            if not clean:
                continue
            key = checkouts.repo_key(repo_path)
            if key is None or key not in planned:
                planned.add(key)
                steps.append(plan._step(4, "source", "todo", plan.shown(repo_path, self.home),
                                        "update.source.pull",
                                        "git -C %s pull --ff-only" % shlex.quote(repo_path), name=name))
            if name == "agentik-observer":
                if shutil.which("uv", path=self.env.get("PATH", "")) and checkouts.observer_installed(self.env):
                    steps.append(plan._step(4, "source", "todo", "agentik-observer",
                                            "update.source.reinstall",
                                            "uv tool install --force %s" % shlex.quote(repo_path), name=name))
            elif name == "agentik-harness":
                installer = os.path.join(repo_path, "plugin", "bin", "agentik-harness")
                if os.path.isfile(installer) and os.access(installer, os.X_OK):
                    steps.append(plan._step(4, "source", "todo", "agentik-harness",
                                            "update.source.reinstall",
                                            "%s install-cli" % shlex.quote(installer), name=name))
        if self._observer_https_fallback():
            steps.append(plan._step(4, "source", "todo", "agentik-observer",
                                    "update.source.reinstall",
                                    OBSERVER_HTTPS_INSTALL, name="agentik-observer"))
        return steps

    def tail(self, only=None, include_sources=True):
        """Steps 3 to 5, from the finder as it reads now: setup's step 4 rows for each tool, its
        step 5 rows for the suite's own command and the door, and the doctor (R4, R5, R6). A tool
        the finder now reads absent is gone and gets no row here (review 1 F4); a step 3 row of
        setup's that is not ok is shown with its command and left for the person to run (F5). With
        `only`, the rows of those tools alone, and no suite, door or doctor row (up4 R3)."""
        cmd = self.cmd
        read = tools.rows(self.env, cmd.lib, cmd.cwd, names=[e["name"] for e in self.order]) if self.order else {}
        self.gone = [e for e in self.order if read[e["name"]]["kind"] == "absent"]
        names = [e["name"] for e in self.tools if e not in self.gone and (only is None or e["name"] in only)]
        built = plan.build(names, self.env, cmd.lib, cmd.tool, cmd.version, cwd=cmd.cwd, hosts=self.hosts)
        self.prereqs = [s for s in built if s["n"] == 1]
        steps = [dict(s, n=3, left=True) for s in built if s["n"] == 3 and s["state"] != "ok"]
        steps += [dict(s, n=3) for s in built if s["n"] == 4]
        if only is not None:
            return steps if not any(s["state"] == "blocked" for s in self.prereqs) else []
        if self.has_claude and cmd.tool in SUITE_TOOLS and self.suite and self.suite not in self.gone:
            row = read[self.suite_name]
            root, ver = row["root"], row["version"]
            if isinstance(root, str) and isinstance(ver, str) and ver:
                own = plan.build([], self.env, os.path.join(root, "lib"), cmd.tool, ver,
                                 cwd=cmd.cwd, hosts=self.hosts)
                steps += [dict(s, n=4) for s in own if s["n"] == 5]
        else:
            steps += [dict(s, n=4) for s in built if s["n"] == 5]
        if include_sources:
            steps += self.source_steps()
        doc_args = ("doctor", "--host", self.o["host"]) if self.o.get("host") else ("doctor",)
        steps.append(plan._step(5, "doctor", "todo", "doctor", "update.doctor", cmd.say(*doc_args)))
        if any(s["state"] == "blocked" for s in self.prereqs):
            for s in steps:
                s["command"] = None if s["id"] != "doctor" else s["command"]
        return steps

    def runnable(self, steps):
        return [s for s in steps if s["n"] in (1, 2, 3, 4) and s["state"] == "todo" and s["command"]
                and s["line"] == "run" and not s.get("left")]

    def title(self):
        if self.shown:
            self.t.line("update.plan.dry" if self.o["dry_run"] else "update.plan", names=", ".join(self.shown))
        elif self.absent:  # a name typed that is listed and not installed (review 1 lead b)
            self.t.line("update.plan.absent" if len(self.absent) == 1 else "update.plan.absent.many",
                        names=", ".join(self.absent))
        else:
            self.t.line("update.plan.none")

    # ---- the close (R6, R7, R8) -----------------------------------------------------------------

    def named(self):
        """The path the suite's launcher names on its `CHECKOUT=` line (row up2 R1), or None."""
        found = agentik_install.read_launcher(os.path.join(self.bindir, self.cmd.tool))
        return (found or {}).get("checkout") or None

    def checkout(self):
        """The checkout the suite's launcher names, where `setup` still stands there."""
        path = self.named()
        return path if agentik_install._plain_checkout(path) else None

    def pull_line(self, path):
        """The one line that moves a suite placed from `path`: a pull, then its setup (R2)."""
        q = prog.shown(path, self.home, full=self.o["json"])
        return "git -C %s pull --ff-only && %s/setup" % (q, q)

    def suite_close(self):
        """The close's last lines for a legacy suite placed from a checkout."""
        if (not self.has_claude or self.cmd.tool != "agentik-suite" or self.suite is not None
                or self.suite_name not in self.names or self.suite_name in self.skips or self.t.quiet):
            return
        path = self.checkout()
        if path:
            why, command = "update.suite.why", self.pull_line(path)
        else:
            why, command = "update.suite.why.none", "claude plugin install suite@agentik"
        self.t.flush()
        self.t.line(why, err=True, **self.slots)
        self.t.hint("hint.update.suite", command=command)

    def hints(self):
        """A tool named and not installed, or gone: the reason, then `next:` and setup's line alone
        (up4 R4)."""
        missing = self.absent + [e["name"] for e in self.gone]
        if missing and not self.t.quiet:
            self.t.flush()
            self.t.line("update.setup.why" if len(missing) == 1 else "update.setup.why.many", err=True,
                        names=", ".join(missing))
            self.t.hint("hint.update.setup", command=self.cmd.say("setup", *missing))

    def launcher(self, name):
        found = agentik_install.read_launcher(os.path.join(self.bindir, "agentik-" + name))
        return (found or {}).get("version")

    def tool_json(self, after):
        return [{"name": e["name"], "plugin": e["plugin"], "from": e["from"],
                 "to": after.get(e["name"]) if after is not None else None,
                 "launcher": self.launcher(e["name"])} for e in self.order]

    def skipped_json(self, steps):
        found = [{"name": name, "why": s["detail"]} for name, s in self.skips.items()]
        found += [{"name": SUITE, "why": s["detail"]} for s in steps
                  if s["mid"] in ("update.suite.checkout", "update.suite.checkout.gone", "update.suite.checkout.none")]
        return found

    def json(self, ok, steps, after=None, ran=(), wrote=(), checked=None, error=None, held=None):
        obj = {"schema": SCHEMA, "ok": ok, "held": held, "dry_run": bool(self.o["dry_run"]),
               "hosts": list(self.hosts),
               "tools": self.tool_json(after), "skipped": self.skipped_json(steps),
               "ran": list(ran), "wrote": list(wrote), "doctor": checked}
        if self.o["dry_run"]:
            obj["steps"] = [apply.step_json(s) for s in steps]
            obj["store"] = self.store_line(steps)
        if error:
            obj["error"] = error
        self.t.json(obj)

    def journal(self, ran, wrote, code):
        path = apply.journal_path(self.env, self.home)
        entry = {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "verb": "update", "version": self.cmd.version, "plugins": self.names,
                 "ran": [{k: r[k] for k in ("n", "command", "exit")} for r in ran],
                 "wrote": wrote + [path], "exit": code}
        if self.kept:
            entry["versions"] = dict(self.kept)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            term.append(path, json.dumps(entry) + "\n")
        except OSError as e:
            self.t.refusal_card(
                label="journal",
                state="warn",
                why=self.t.text("err.update.journal", path=plan.shown(path, self.home),
                                why=e.strerror or str(e)),
                err=True,
            )
            return wrote
        return wrote + [path]

    # ---- where each install came from (R27, R28) ---------------------------------------------

    def refuse(self, reason, subject, detail):
        line = "ancestry: refused: %s: %s %s" % (reason, subject, detail)
        if line not in self.astray:
            self.astray.append(line)

    def here(self, path, exact=False, checkout=False):
        """(the git top of the local `path` a record names, None), or (None, why there is none).
        `exact`: what is cloned is the path itself, so it is a top or its `.git`, as a bare
        repository is not. `checkout`: a tool's, as checkouts knows one."""
        try:
            if not stat.S_ISDIR(os.stat(path).st_mode):
                return None, "is no folder"
            os.listdir(path)
        except FileNotFoundError:
            return None, "is not there"
        except (OSError, ValueError) as e:
            return None, "cannot be read (%s)" % (getattr(e, "strerror", None) or e)
        top = find_git_top(os.path.realpath(path))
        if top is None or (checkout and not checkouts._is_git_checkout(path)):
            return None, "is no repository"
        if exact and not any(checkouts._same_folder(path, x) for x in (top, os.path.join(top, ".git"))):
            return None, "is no repository with files checked out"
        said = self._git(top, "rev-parse", "--show-toplevel")
        if not said or not checkouts._same_folder(said.rstrip("\n"), top):
            return None, "is no repository that git can read"
        return top, None

    def recorded(self):
        """{tool: (its checkout's path, or None where the record gives none; the record)}, as
        checkouts.load_recorded_sources reads them, with what it passes over kept (R28)."""
        found, home = {}, self.home  # AGENTIK_SKIP_SOURCE_PULL skips the pull alone, never this (R40)
        path = checkouts.state_sources_path(self.env)
        try:
            for name, raw in _object(path, absent=True).items():
                if name in checkouts.TRACKED_TOOLS:
                    found[name] = (checkouts._expand_path(raw, home), path)
        except Unread as e:
            self.refuse("no-record", str(e), "so nothing says where a source checkout is")
        path = os.path.join(config_home(self.env), "agentik", "config.yaml")
        if not os.path.lexists(path):
            return found
        try:
            if not os.path.isfile(path):
                raise ValueError("not a regular file")
            block = load_yaml_file(path).get("sources")
            if not isinstance(block, (dict, type(None))):
                raise ValueError("its `sources` is no table")
        except Exception as e:  # a record that cannot be read is no pass, whatever the reader raised
            self.refuse("no-record", path, "cannot be read (%s)" % e)
            return found
        for key, raw in (block or {}).items():
            name = key if str(key).startswith("agentik-") else "agentik-%s" % key
            if name in checkouts.TRACKED_TOOLS and not plugin_id(raw):  # a plugin's id is the finder's line
                found[name] = (checkouts._expand_path(raw, home), path)
        return found

    def receipt(self):
        """What uv's own record says of the observer it placed: a release, or a refusal."""
        data = self.env.get("XDG_DATA_HOME") or os.path.join(self.home, ".local", "share")
        path = os.path.join(self.env.get("UV_TOOL_DIR") or os.path.join(data, "uv", "tools"),
                            "agentik-observer", "uv-receipt.toml")
        said = receipt_row((agentik_install.read_regular(path) or b"").decode("utf-8", "replace"))
        row = said is not None
        if said is None:  # R35: a row read only in part is no release
            said = {}
        local = said.get("directory") or said.get("editable") or said.get("path")
        release = row and not any(k and k in said for k in RECEIPT_KEYS)  # an empty one names none
        if said.get("git") or said.get("url"):
            url = (said.get("git") or said["url"]).split("?")[0].split("#")[0]
            at, release = origin({"source": "git", "url": url}) if said.get("git") else (None, None)
            local = local or at
        if local:
            self.refuse("local-source", local, "is where uv has agentik-observer from, and no source "
                        "checkout is recorded for it; %s names it" % path)
        elif not release:
            self.refuse("no-record", "agentik-observer:", "%s is absent, unreadable or names no GitHub or "
                        "packaged release" % path)
        else:
            self.released.append("agentik-observer")

    def repositories(self):
        """[(the git top of each repository here that the update would install from, its identity)],
        each once. The tops: of a marketplace registered as a folder, the folder's and each
        `file://` url's of its marketplace file, and each selected source checkout's. `astray` has
        a finding for each that its record puts here and that is none, and for each install with
        no record of its origin; `released` and `free` hold what its record calls a release."""
        tops = {}

        def add(path, record, exact=False, checkout=False, folders=(), market=False):
            top, why = self.here(path, exact, checkout)
            if why:
                if record:
                    self.refuse("local-source", path, "%s; %s names it" % (why, record))
                return
            key = checkouts.repo_key(top) or top
            tops.setdefault(key, top)
            if market:
                self.tied.setdefault(key, []).extend(folders)
            return key

        if self.has_claude:
            self.marketplaces(add)
        table = self.recorded()
        for name, (path, record) in self.selected_sources(table):
            if path is None:
                self.refuse("no-record", name + ":", "%s names no folder for it" % record)
            else:
                add(path, record, checkout=True)
        if self.suite is None or self.suite in self.gone:  # R40: step 4 places the suite's command from here
            _, folder = self.own()
            cache = os.path.realpath(os.path.join(self.config, "plugins", "cache"))
            if folder and not folder.startswith(cache + os.sep) and find_git_top(folder):
                add(folder, getattr(self.cmd, "lib", None))
        if self._observer_https_fallback() and "agentik-observer" not in table:
            if checkouts.observer_installed(self.env):
                self.receipt()
            else:
                self.released.append("agentik-observer")  # a first install, from the url it runs
        return [(top, key) for key, top in tops.items()]

    def marketplaces(self, add):
        """repositories' marketplaces: agentik's and each that a plugin of the scope is from,
        whatever project the command runs in."""
        record = os.path.join(self.config, "plugins", "known_marketplaces.json")
        rows = tools.rows(self.env, self.cmd.lib, "", names=self.names)
        ids = {r["plugin"]: r for n, r in rows.items() if _standing(r) and plugin_id(r["plugin"])
               and (n != LEGACY_SUITE or self.own_short == LEGACY_SUITE)}
        try:
            known, why = _object(record, absent=True), "%s has no row for it" % record
        except Unread as e:
            known, why = None, str(e)
        for name in dict.fromkeys([plan.MARKETPLACE] + [_market(i) for i in ids]):
            mine = [i for i in ids if _market(i) == name]
            entry = (known or {}).get(name)
            if entry is None:
                if known is None or mine:
                    self.refuse("no-record", "the marketplace %s:" % name, why)
                continue
            entry = entry if isinstance(entry, dict) else {}
            source, at = entry.get("source"), entry.get("installLocation")
            if not isinstance(at, str) or not os.path.isabs(at):  # R38: never joined to the working folder
                self.refuse("no-record", "the marketplace %s:" % name,
                            "%s gives no absolute installLocation for it" % record)
                continue
            local, release = origin(source)
            kind = source.get("source") if isinstance(source, dict) else None
            if kind == "directory" and set(source) == {"source"}:
                local = at
            if not local and not release:
                self.refuse("no-record", "the marketplace %s:" % name,
                            "%s names no GitHub or packaged release and no local folder for it" % record)
                continue
            folder = at if release or kind not in ("directory", "file") else local
            if kind == "file":
                folder = os.path.dirname(local)
                if os.path.basename(folder) == ".claude-plugin":
                    folder = os.path.dirname(folder)
            page = local if kind == "file" else os.path.join(folder, ".claude-plugin", "marketplace.json")
            listed = self.listed(page)
            if release or kind not in ("directory", "file"):
                if local:
                    key = add(local, record, exact=True, market=True)
                    self.catalogues[page] = sources(listed)
                    if key and kind == "git":  # R50: step 1 brings this copy to its repository's HEAD
                        self.copies[page] = (at, key, {i.partition("@")[0]: i for i in mine},
                                             list((listed or {}).values()))
                else:
                    self.released.append("the marketplace %s" % name)
                for src in (listed or {}).values():
                    path = origin(src)[0]
                    if path:
                        add(path, page, exact=True, market=True)
                if not local:
                    self.entries(at, page, listed, {i: ids[i] for i in mine}, add)
                continue
            if listed is None:
                why = None if os.path.lexists(page) else self.here(folder)[1]  # a damaged file is its own
                self.refuse("local-source", folder if why else page,
                            "%s; %s names it" % (why or "cannot be read", record))
                continue
            self.catalogues[page] = sources(listed)
            paths = [p for p in (origin(src)[0] for src in listed.values()) if p]
            for path in paths:
                add(path, page, exact=True, market=True)
            for src in listed.values():  # hq ADR 163: a path that leaves the folder is a source of its own
                path = named(folder, src)[0] if isinstance(src, str) else None
                if path:
                    add(path, page, market=True)
            whole = any(not isinstance(src, dict) for src in listed.values())  # served from the folder itself
            below = None
            if whole:  # R57: the host resolves a plugin's name below it, so what stands there is taken
                below = self.plugin_root(_object(page))
                if below is False:
                    self.refuse("no-record", page, "gives a metadata.pluginRoot that is no path inside its folder")
            # R49: what an install takes, no more; each path as written, so a link on it is seen
            taken = [page] + [os.path.join(folder, src) for src in [below] + list(listed.values())
                              if isinstance(src, str) and src]
            add(folder, record if whole or not paths else None, market=True, folders=taken if whole else ())
            for i in mine:
                src = listed.get(i.partition("@")[0], False)
                path, release = origin(src)
                if src is False or (isinstance(src, dict) and not path and not release):
                    self.refuse("no-record", i + ":", "%s names no source for it that is a release or is here" % page)
                elif release:
                    self.released.append(i)
                    self.free[i] = ids[i]

    def entries(self, at, page, listed, mine, add):
        """R37: each plugin of a release's scope held to its own catalogue entry. A relative path
        that stays inside the marketplace's copy once links are resolved, or an entry that names a
        release, is one; a folder outside the copy is a local source, judged or refused; any other
        entry is no record of where the plugin comes from."""
        for i, row in mine.items():
            src = (listed or {}).get(i.partition("@")[0], False)
            path, release = named(at, src)
            if release:
                self.free[i] = row  # the marketplace's own line names it
            elif path:
                if isinstance(src, str):  # an object's local path is `marketplaces`' to judge
                    add(path, page, market=True)
            else:
                self.refuse("no-record", i + ":", "%s names no source for it that is a release or is here" % page)

    @staticmethod
    def plugin_root(doc):
        """The folder below a marketplace's own that its file, `doc`, names as `metadata.pluginRoot`,
        None where it names none, and False where that is no relative path inside the marketplace."""
        meta = doc.get("metadata")
        root = meta.get("pluginRoot") if isinstance(meta, dict) else None
        return root if root is None or (isinstance(root, str) and inside(root)) else False

    @staticmethod
    def listed(page, text=None):
        """{plugin: its `source`, as `standing` reads it} of a marketplace file (or of `text`, one's
        bytes), or None where it cannot be read."""
        try:
            doc = _object(page) if text is None else json.loads(text)
            plugins, root = doc.get("plugins"), Update.plugin_root(doc)
        except (Unread, ValueError, AttributeError):
            return None
        if not isinstance(plugins, list):
            return None
        # two entries of one name are both kept, the second under its place
        found = {}
        for k, p in enumerate(plugins):
            if isinstance(p, dict):
                name = p.get("name")
                found[name if isinstance(name, str) and name not in found else k] = standing(p.get("source"), root)
        return found

    def unchecked(self):
        """The one line of R27: what is a release, and what of its package there is no record to
        check by; None where nothing is."""
        if not self.released:
            return None
        hashed = [i for i, r in self.free.items() if isinstance(r["root"], str)
                  and os.path.lexists(os.path.join(r["root"], VENDOR, HASHES))]
        self.bare = [i for i in self.free if i not in hashed]
        observer = [n for n in self.released if n == "agentik-observer"]
        loose = [i for i, r in self.free.items() if agentik_install.order(r["version"]) is None]
        rest = [self.t.text(mid, names=", ".join(n.partition("@")[0] for n in names))
                for mid, names in (("update.ancestry.nohash", self.bare + observer),
                                   ("update.ancestry.noversion", loose + observer)) if names]
        return self.t.text("update.ancestry.unchecked", names=", ".join(dict.fromkeys(self.released)),
                           rest="; ".join([""] + rest))

    def package(self, i, root, version):
        """The finding on the package of plugin `i` at `root`, or None: a lower version than the
        installed one, or vendored files that are not its manifest's (R27)."""
        have, at = self.highest(i), "ancestry: refused: %s: " + i + ": "
        if version and have:
            if agentik_install.order(version) is None:
                self.kept[i] = have
                return at % "version-down" + "%s cannot be compared with %s, the highest this machine " \
                    "has a record of" % (version, have)
            if agentik_install.newer(have, version):
                self.kept[i] = have  # the journal's row is the record where no other survives (R39)
                return at % "version-down" + "%s is lower than %s, the highest this machine has a " \
                    "record of" % (version, have)
        if os.path.lexists(os.path.join(root, VENDOR, HASHES)):
            why = unlisted(root)
            return at % "package-hash" + why if why else None
        return None

    def highest(self, i):
        """The highest version this machine's records name for plugin `i`, or None: the installed
        copy as this run first read it, its launcher's `VERSION=`, and each version an earlier
        run's journal row kept on a refusal (R39)."""
        found = [self.free[i]["version"], self.launcher(i.partition("@")[0])]
        try:
            with open(apply.journal_path(self.env, self.home), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    kept = row.get("versions") if isinstance(row, dict) else None
                    found.append(kept.get(i) if isinstance(kept, dict) else None)
        except OSError:
            pass
        best = None
        for version in found:
            if isinstance(version, str) and agentik_install.order(version) is not None:
                if best is None or agentik_install.newer(version, best):
                    best = version
        return best

    def offered(self, i):
        """package's finding on a release as the marketplace's own copy holds it, before the install;
        None where the copy holds no package. A catalogue that now names a local source, or none that
        can be told, is one too."""
        if i not in self.free:
            return None
        known = plan._read_json(os.path.join(self.config, "plugins", "known_marketplaces.json"))
        entry = known.get(_market(i)) if isinstance(known, dict) else None
        at = entry.get("installLocation") if isinstance(entry, dict) else None
        if not isinstance(at, str) or not os.path.isabs(at):
            return None
        page = os.path.join(at, ".claude-plugin", "marketplace.json")
        src = (self.listed(page) or {}).get(i.partition("@")[0], False)
        path, release = named(at, src)
        if path:
            return "ancestry: refused: local-source: %s is what the updated %s names for %s" % (path, page, i)
        if not release and src is not False:
            return "ancestry: refused: no-record: %s: the updated %s names no source for it that is a " \
                "release or is here" % (i, page)
        root = os.path.join(at, src) if isinstance(src, str) else None
        if root is None or not os.path.isdir(root):
            return None
        page = plan._read_json(os.path.join(root, ".claude-plugin", agentik_install.MANIFEST))
        version = page.get("version") if isinstance(page, dict) else None
        return self.package(i, root, version if isinstance(version, str) else None)

    def arrived(self, i):
        """package's finding on a release as it was just installed."""
        if i not in self.free:
            return None
        name = i.partition("@")[0]
        row = tools.rows(self.env, self.cmd.lib, "", names=[name])[name]
        if not isinstance(row["root"], str):
            return None
        if i not in self.bare and not os.path.lexists(os.path.join(row["root"], VENDOR, HASHES)):
            self.say_named([self.t.text("update.ancestry.nohash", names=name)])
        return self.package(i, row["root"], row["version"] if isinstance(row["version"], str) else None)

    # ---- the install is bound to the commit judged (R30) ----------------------------------------

    def _git(self, at, *args):
        """git's output at `at`, writing nothing there; None where it gives none."""
        git = shutil.which("git", path=self.env.get("PATH", ""))
        try:
            p = subprocess.run([git, "-c", "core.fsmonitor=false", "-C", at, *args],
                               env=dict(checkouts._git_env(self.env), GIT_OPTIONAL_LOCKS="0"),
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=10) if git else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return p.stdout.decode("utf-8", "surrogateescape") if p and p.returncode == 0 else None

    def _content(self, folder):
        """{path: (mode, git's blob id)} of each file an install takes from `folder` (or of `folder`,
        where it is one file), read from its bytes and mode on disk (`__pycache__`, `*.pyc` and
        `.DS_Store` aside, as agentik_install leaves them). Marks in the index, ignored and
        untracked files count as any other (R41). A file whose bytes cannot be read (a FIFO, a
        socket, a device, one that cannot be opened) has its kind and mode and no blob (R49).
        Every link is resolved, `folder` itself and a folder above it among them: where it leads is
        kept, and what stands there is read as `folder` is, each place once (R57)."""
        found, seen = {None: os.path.realpath(folder)}, set()
        todo = [found[None]]
        while todo:
            place = todo.pop()
            if any(place == x or place.startswith(x.rstrip(os.sep) + os.sep) and not any(
                    part in SKIPPED or UNREAD.match(part) for part in place[len(x):].split(os.sep)) for x in seen):
                continue                 # read already, in its own name or in a folder's above it
            here = self._files(place)
            if here is None:
                return None
            seen.add(place)
            found.update(here)
            todo += [leads for _, _, leads in here.values() if leads is not None]
        return found

    def _files(self, folder):
        """_content's rows of the resolved place `folder` alone, by path, each with where it leads
        when it is a link; one row of no mode where nothing stands there."""
        def closed(e):  # a folder that cannot be listed is held as a file that cannot be read is
            found[e.filename] = ("%06o" % os.lstat(e.filename).st_mode, None, None)

        found = {}
        try:
            if not os.path.lexists(folder):
                return {folder: (None, None, None)}
            one = not os.path.isdir(folder)
            for at, dirs, files in [("", [], [folder])] if one else os.walk(folder, onerror=closed):
                links = [d for d in dirs if os.path.islink(os.path.join(at, d))]
                dirs[:] = sorted(d for d in dirs if d not in SKIPPED and d not in links)
                for name in files + links:
                    if not one and UNREAD.match(name):
                        continue         # left out by its name in a folder; what a link names is taken
                    path, leads = os.path.join(at, name), None
                    st = os.lstat(path)
                    if stat.S_ISLNK(st.st_mode):
                        mode, data = "120000", os.fsencode(os.readlink(path))
                        leads = os.path.realpath(path)
                    else:
                        mode, data = "100755" if st.st_mode & 0o111 else "100644", None
                        try:
                            if stat.S_ISREG(st.st_mode):
                                with open(path, "rb") as fh:
                                    data = fh.read()
                        except OSError:
                            pass
                    if data is None:
                        mode, blob = "%06o" % st.st_mode, None
                    else:
                        blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
                    found[path] = (mode, blob, leads)
        except (OSError, ValueError):
            return None
        return found

    def own(self):
        """(the identity of the repository this command runs from, its plugin's folder there)."""
        lib = getattr(self.cmd, "lib", None)
        return (checkouts.repo_key(lib), os.path.dirname(os.path.realpath(lib))) if lib else (None, None)

    def bind(self, key, top, folders=()):
        """Keep what the verdict that follows is on: a change after this is seen by `shifted`."""
        self.bound = dict(self.bound)
        self.bound[key] = (top, self._head(top), {f: self._content(f) for f in folders})

    def shifted(self, key, folder=None):
        """None where the judged repository stands at the commit judged and `folder`, which is
        installed from it, has the changes it had then (none, after a pull); else the finding."""
        if key not in self.bound:
            return None
        top, head, then = self.bound[key]
        now = self._head(top)
        if now != head:  # R51: a repository with no commit, then and now, has no HEAD that moved
            return "ancestry: refused: moved: %s: its HEAD is %s, and %s was judged" % (
                top, (now or "unreadable")[:12], (head or "nothing")[:12])
        if folder is not None:  # as at the verdict; a folder with no fingerprint is never passed (R53)
            now, was = self._content(folder), then.get(folder)
            if now is None or was is None or now != was:
                return "ancestry: refused: not-as-judged: %s: %s was changed after the verdict" % (top, folder)
        return None

    def adrift(self, brought=True):
        """The first finding on a repository that a marketplace here is served from, or None; also
        where a local marketplace's catalogue now names other sources than those judged (R42). A
        release's catalogue is read again by `offered`. `brought`: step 1 has run, so the paths in
        the copy of a marketplace on a local repository are what an install takes."""
        for page, then in self.catalogues.items():
            now = self.listed(page)
            moved, copy = sources(now) != then, page in self.copies and now is not None
            if moved or (copy and brought):
                line = self.brought(page, now, moved) if copy else True
                if line:
                    return line if line is not True else \
                        "ancestry: refused: not-as-judged: %s: it names other sources than those judged" % page
        for key, folders in self.tied.items():
            for folder in folders or [None]:
                line = self.shifted(key, folder)
                if line:
                    return line
        return None

    def brought(self, page, now, moved=True):
        """R50: None where step 1 itself brought a `git` marketplace's copy to the catalogue of the
        commit judged, each source that the verdict did not judge held to R37 here: a path inside
        the copy or a release goes on, a local folder is judged where a repository is there. Else
        True where the catalogue is not that commit's, or the finding (the guard's: its lines). Where
        the catalogue has not `moved`, the paths of the scope's plugins alone are held to it, as they
        stand in the copy now: the verdict read no link of a copy that step 1 may change."""
        at, key, mine, then = self.copies[page]
        top, head, _ = self.bound.get(key) or (None, None, None)
        said = self._git(top, "show", head + ":.claude-plugin/marketplace.json") if head and moved else None
        if moved and (said is None or sources(self.listed(page, said)) != sources(now)):
            return True
        for name, src in now.items():
            if src in then and (name not in mine or isinstance(src, dict)):
                continue
            path, release = named(at, src)
            if not path:
                if release or name not in mine:
                    continue
                return "ancestry: refused: no-record: %s: %s names no source for it that is a release or " \
                    "is here" % (mine[name], page)
            new, why = self.here(path, exact=not isinstance(src, str))
            if why:
                return "ancestry: refused: local-source: %s %s; %s names it" % (path, why, page)
            k = checkouts.repo_key(new) or new
            if k not in self.bound:
                self.bind(k, new)
                try:
                    got = self.judge(new)
                    code, lines = got.code, list(got.lines)
                except Exception as e:  # fail closed: a check that did not run is no pass
                    code, lines = 2, ["ancestry: error: %s: %s" % (type(e).__name__, e)]
                if code:
                    return lines
                self.say_named(lines)
            self.tied.setdefault(k, [])
        self.catalogues[page] = sources(now)
        self.copies[page] = (at, key, mine, list(now.values()))
        return None

    def stop(self, mid, line, **values):
        """The failure that ends the run on `line` (or on the guard's lines)."""
        return mid, values, 1, {"findings": line if isinstance(line, list) else [line],
                                "again": self.again("--dry-run")}

    # ---- the ancestry (row s2-cutover-ancestry-refusal R6) ------------------------------------

    def judge(self, top):
        """The guard's answer on the repository at `top`, read at HEAD."""
        from agentik_core import ancestry as core
        return core.guard(top, os.path.join(self.config, "plugins", "installed_plugins.json"),
                          bindir=self.bindir, env=self.env)

    def remedy(self, top, lines):
        """The line to run next: the fetch where a final tag is missing, else the plan again."""
        if any(": final-tag-missing: " in x for x in lines):
            return "git -C %s fetch origin --tags" % shlex.quote(top)
        return self.again("--dry-run")

    def say_named(self, lines):
        for line in lines:
            if line not in self.told and not (self.o["json"] or self.o["quiet"]):
                self.t.line("update.ancestry.named", err=True, style="hint", line=line)
            self.told.add(line)

    def judge_pulled(self, path, folders=()):
        """Judge a checkout at the HEAD its pull brought (R14). True where what it holds may be
        installed; else `unfit` is the failure that ends the run, with the findings."""
        top = find_git_top(os.path.realpath(path)) or path
        self.bind(checkouts.repo_key(path) or path, top, folders)  # what each install takes, as judged
        try:
            got = self.judge(top)
            code, lines = got.code, list(got.lines)
        except Exception as e:  # fail closed: a check that did not run is no pass
            code, lines = 2, ["ancestry: error: %s: %s" % (type(e).__name__, e)]
        if not code:
            self.say_named(lines)
            return True
        self.unfit = ("err.update.ancestry.pulled" if code == 1 else "err.update.ancestry.pulled.unread",
                      {"top": top}, code, {"findings": lines, "again": self.remedy(top, lines)})
        return False

    def ancestry(self):
        """0 where the update may go on, its notes said; else the exit, the refusal said. Each
        repository is judged at HEAD, what a clone of its `file://` url with no ref checks out."""
        quiet = self.o["json"] or self.o["quiet"]
        code, bad, found, named, again = 0, [], [], [], None
        dry = self.again("--dry-run")
        own, folder = self.own()
        try:
            for top, key in self.repositories():
                self.bind(key, top, dict.fromkeys(self.tied.get(key, []) + ([folder] if key == own else [])))
                got = self.judge(top)
                if got.code:
                    code = max(code, got.code)
                    bad.append(top)
                    found += got.lines
                    if again in (None, dry):
                        again = self.remedy(top, got.lines)
                else:
                    named += got.lines
            if not code and self.has_claude:  # the guard reads it only where there is an import
                from agentik_core import ancestry as core
                path = os.path.join(self.config, "plugins", "installed_plugins.json")
                try:
                    os.path.lexists(path) and core.read_installed(path)
                except core.InputError as e:
                    self.refuse("no-record", str(e), "so nothing says what is installed")
        except Exception as e:  # fail closed: a check that did not run is no pass
            code, bad = 2, []
            found.append("ancestry: error: %s" % (e if isinstance(e, Unread) else
                                                  "%s: %s" % (type(e).__name__, e)))
        if not code and not self.astray:
            self.say_named(named)
            line = self.unchecked()
            if line and not quiet:
                self.t.line("update.ancestry.named", err=True, style="hint", line=line)
            return 0
        if self.astray:  # R28: exit 1, whatever else was found
            code, found, again = 1, self.astray + found, dry
            why = self.t.text("err.update.ancestry.origin")
        else:
            why = self.t.text("err.update.ancestry", top=", ".join(bad)) if code == 1 else \
                self.t.text("err.update.ancestry.unread")
        again = again or dry
        if self.o["json"]:
            self.json(False, [], error={"code": "ancestry", "message": why, "remedy": again,
                                        "findings": found})
        else:
            self.t.refusal_card(label="update", state="refused", why=why,
                                rows=[("note", line) for line in found], fix=again,
                                next_command=True, err=True)
        return code

    # ---- the verb ---------------------------------------------------------------------------

    def held(self, what, steps=None, unread=False):
        _ = steps
        if self.o["json"]:
            self.json(False, [], held=what)
        else:
            again = self.again("--dry-run") if self.o["dry_run"] else self.again()
            self.t.refusal_card(
                label="update",
                state="refused",
                why=self.t.text("err.update.held", what=what),
                fix=again,
                next_command=True,
                err=True,
            )
        return 2

    def store_line(self, steps):
        """What an install of the session or the harness would meet at the store, a takeover or a
        hold; None for neither, and where the run comes to no such install: no other reads the store.
        With only an update of one planned, what it brings is not known: the line is a condition."""
        programs = [os.path.basename(a) for s in self.runnable(steps) if s["command"].endswith(" install-cli")
                    for a in shlex.split(s["command"])]
        try:
            from agentik_core import activation
            if set(programs) & set(activation.CLIENTS):
                return activation.preview(self.env)
            if any(s["state"] == "blocked" for s in self.prereqs):  # the run stops before its updates
                return None
            names = [e["name"] for e in self.order if "agentik-" + e["name"] in activation.CLIENTS]
            line = activation.preview(self.env) if names else None
            return line and ("if the update of %s brings a newer version, its install meets this: %s"
                             % (" or ".join(names), line))
        except Exception as e:  # the plan's other lines stand
            return "the store could not be read (%s: %s)" % (type(e).__name__, e)

    def main(self):
        for name in self.nouns:
            if not tools.NAME.match(name):
                raise self.cmd.Refusal("bad_name", "err.setup.name",
                                       self.cmd.say("update", *apply.host_args(self.cmd), "--dry-run"), name=name)
        told = asked(self.cmd)
        what, unread = holding(self.cmd, told)
        if what:
            return self.held(what, unread=unread)
        # R5: no answer holds nothing; the line names only a tool public.json lists (build 2 fork 2),
        # on stderr under --json as on the text screen, and off under -q (review 1 L2)
        listed = tools.public(self.cmd.lib)["tools"]
        silent = [n for n in told[1] if n in listed]
        if silent and not self.o["quiet"]:
            self.t.line("update.unasked", err=True, style="hint", names=", ".join(silent))
        self.scope()
        steps = self.detail(self.head() + self.tail())
        blocked = [s for s in self.prereqs if s["state"] == "blocked"]
        if blocked:
            steps = self.detail(blocked) + steps
        else:
            code = self.ancestry()
            if code:
                return code
        t, o = self.t, self.o
        if o["dry_run"]:
            if o["json"]:
                self.json(True, steps)
                return 0
            self.title()
            apply.show(self.cmd, steps)
            store = self.store_line(steps)
            if store:
                self.t.line("update.ancestry.named", line=store)
            self.hints()
            self.suite_close()
            return 0
        if blocked:
            missing = ", ".join(s["subject"] for s in blocked)
            if o["json"]:
                raise self.cmd.Usage("blocked", "err.update.blocked", self.again("--dry-run"),
                                     missing=missing, **self.slots)
            self.title()
            apply.show(self.cmd, steps)
            old = apply.old_python(blocked)
            if old:  # installed and too old: no install, no dry run that refuses again (review 1 F2)
                t.flush()
                t.line("hint.setup.blocked.old", err=True, version=old["version"], floor=old["floor"])
            elif not t.quiet:  # the reason, then update alone with the names given (up4 review 1 F1)
                t.flush()
                claude = any(s["subject"] == "claude" for s in blocked)
                t.line("update.blocked.why.claude" if claude else "update.blocked.why", err=True, missing=missing,
                       get=t.text("setup.cmd.get"))  # the address, as setup's row has it, held once
                t.hint("hint.update.blocked", command=self.again())
            return 2
        if not o["json"]:
            self.title()
            apply.show(self.cmd, steps)
        todo = self.runnable(steps)
        if todo and not o["yes"]:
            if not apply._terminal(self.cmd) or o["json"]:
                raise self.cmd.Usage("needs_yes", "err.update.yes", self.again("--yes"), **self.slots)
            self.ask(len(todo))
        return self.run(steps)

    def ask(self, count):
        t = self.t
        t.line("setup.ask.one" if count == 1 else "setup.ask", err=True, count=count)
        t.flush()
        try:
            answer = sys.stdin.readline()
        except (OSError, ValueError):
            answer = ""
        except KeyboardInterrupt:
            answer = None
            t.blank(err=True)
        if (answer or "").strip().lower() not in ("y", "yes"):
            raise self.cmd.Usage("declined", "err.update.declined", self.again(), **self.slots)

    def execute(self, row, ran, wrote):
        """One command, as setup runs one; its result (with `LiveRegion` progress)."""
        live = None
        region = None
        if not self.t.quiet and not self.o["json"]:
            if apply.drawn(self.cmd):
                live = apply.Live(self.cmd, row)
            else:
                region = term.LiveRegion(stream=self.t.err, mode=self.t.err.mode)
                region.update("update", state="active", detail=row["command"])
        before = apply.look(self.home, self.config, env=self.env)
        self.current = row  # what an interrupt stopped (up4 R5)
        try:
            result = apply.execute(row["command"], self.env, live=live)
        finally:
            self.current = None
            if region is not None:
                region.close()
        after = apply.look(self.home, self.config, env=self.env)
        wrote.extend(p for p in sorted(after) if after[p] != before.get(p) and p not in wrote)
        ran.append({"n": row["n"], "command": row["command"], "exit": result["exit"]})
        return result

    def run(self, steps):
        saved = {}
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                saved[sig] = signal.signal(sig, apply._interrupt)
        except ValueError:  # not the main thread
            pass
        try:
            return self._run(steps)
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)

    def barred(self, row, look):
        """The failure that keeps a step 1 or 2 row from running, or its plugin's command from being
        placed: a marketplace's repository that moved (R30), or a release that `look` finds (R27)."""
        line = self.adrift(brought=row["n"] != 1)
        if line:
            return self.stop("err.update.ancestry.moved", line, top=row["subject"])
        line = look(row["subject"]) if row["n"] == 2 else None
        return self.stop("err.update.ancestry.package", line, name=row["subject"]) if line else None

    def _run_source_cmd(self, name, command, ran, wrote):
        """Execute a source refresh/reinstall command, warning cleanly on failure."""
        res = self.execute({"n": 4, "command": command}, ran, wrote)
        if res["why"] or res["exit"] != 0:
            if not self.t.quiet:
                self.t.line("update.source.warn", err=True, style="hint",
                            name=name, why=res["last"] or res["why"] or ("exit %s" % res["exit"]))
            return False
        return True

    def _head(self, repo_path):
        """The commit at HEAD of a checkout, or None where git gives none."""
        return (self._git(repo_path, "rev-parse", "--verify", "--quiet", "HEAD") or "").strip() or None

    def _pull_source(self, repo_path, ran):
        """Pull one checkout, fast-forward only, and log the command in `ran`; `(rc, why, moved)`.
        `moved`: whether what is at HEAD may be new, which a pull that failed can leave too (R22):
        it was cut, or ended non-zero, after its merge. A HEAD that cannot be read may be."""
        old = self._head(repo_path)
        pull_cmd = "git -C %s pull --ff-only" % shlex.quote(repo_path)
        region = None
        if not self.t.quiet and not self.o["json"]:
            region = term.LiveRegion(
                stream=self.t.err, mode=self.t.err.mode, cursor=True, install_signals=True
            )
            region.update("source", state="active", detail=pull_cmd)
        try:
            rc, why = checkouts.pull_ff_only(repo_path, self.env, timeout=30)
        finally:
            if region is not None:
                region.clear() if apply.drawn(self.cmd) else region.close()
        ran.append({"n": 4, "command": pull_cmd, "exit": rc})
        return rc, why, rc == 0 or old is None or self._head(repo_path) != old

    def _refresh_sources(self, ran, wrote):
        """Pull clean source-backed checkouts with upstreams and reinstall observer/harness, each
        repository judged once between its pull and the first install from it (R14), the suite's
        own later install included where this command runs from it. A pull that failed and moved
        HEAD is judged the same (R22), and nothing here is installed from it. Where a verdict
        refuses, `unfit` says why, and nothing more is pulled or installed."""
        did_any, fit = False, set()
        own = checkouts.repo_key(getattr(self.cmd, "lib", None))
        pulled = {}  # a repo's identity -> its pull's (rc, why, moved): two tools of one repo, one pull (N3)
        for name, repo_path in self.selected_sources():
            clean, _ = checkouts.git_clean_and_upstream(repo_path, self.env)
            if not clean:
                continue
            key = checkouts.repo_key(repo_path)
            if key is not None and key in pulled:
                rc, why, moved = pulled[key]
            else:
                rc, why, moved = self._pull_source(repo_path, ran)
                if key is not None:
                    pulled[key] = (rc, why, moved)
            if rc != 0:
                if not self.t.quiet:
                    self.t.line("update.source.warn", err=True, style="hint",
                                name=name, why=why or ("exit %d" % rc))
                if not moved:
                    continue
            did_any, install = did_any or rc == 0, None
            if name == "agentik-observer":
                if shutil.which("uv", path=self.env.get("PATH", "")) and checkouts.observer_installed(self.env):
                    install = "uv tool install --force %s" % shlex.quote(repo_path)
            elif name == "agentik-harness":
                installer = os.path.join(repo_path, "plugin", "bin", "agentik-harness")
                if os.path.isfile(installer) and os.access(installer, os.X_OK):
                    install = "%s install-cli" % shlex.quote(installer)
            if (install or (key is not None and key == own)) and (key is None or key not in fit):
                folders = [p if n == "agentik-observer" else os.path.join(p, "plugin")
                           for n, p in self.selected_sources() if checkouts.repo_key(p) == key]
                if key is not None and key == own:
                    folders.append(self.own()[1])
                if not self.judge_pulled(repo_path, dict.fromkeys(folders)):
                    return did_any
                fit.add(key)
            elif not install:  # it moved, and nothing that follows is installed from it
                self.bound.pop(key, None)
            if install and rc == 0:
                moved = self.shifted(key or repo_path, repo_path if name == "agentik-observer"
                                     else os.path.join(repo_path, "plugin"))
                if moved:
                    self.unfit = self.stop("err.update.ancestry.moved", moved, top=repo_path)
                    return did_any
                self._run_source_cmd(name, install, ran, wrote)
        if self._observer_https_fallback():
            if self._run_source_cmd("agentik-observer", OBSERVER_HTTPS_INSTALL, ran, wrote):
                did_any = True
        return did_any

    def _run(self, steps):
        t, ran, wrote, failure, placed = self.t, [], [], None, False
        moved, before = [], []  # the plugins step 2 moved; the commands placed before a stop (up4 R3)
        cause, broke = None, None  # the step 2 failure that began the placing; a placement that failed
        try:
            for row in [s for s in steps if s["n"] in (1, 2) and s["command"]]:  # always run (R5)
                old = self.root(row) if row["n"] == 2 else None
                failure = self.barred(row, self.offered)
                if failure:
                    break
                result = self.execute(row, ran, wrote)
                if result["why"] or result["exit"] != 0:
                    failure = apply._failure(row["command"], result)
                    break
                failure = self.barred(row, self.arrived) if row["n"] == 2 else None
                if failure:  # what came is not what was judged: its command is not placed
                    break
                new = self.root(row) if row["n"] == 2 else None
                if new and new != old:
                    moved.append(row["subject"].rpartition("@")[0])
                if new and new != old and new not in wrote:
                    wrote.append(new)
            if failure and moved:  # `before` is filled as it goes, so an interrupt keeps it (review 1 F2)
                cause = failure
                broke = self.place(moved, ran, wrote, before)
            if failure is None and self._refresh_sources(ran, wrote):
                placed = True
            if failure is None and self.unfit:  # the plugins step 2 moved still get their commands
                failure = self.unfit
                broke = self.place(moved, ran, wrote, before) if moved else None
            done = set()
            while failure is None:  # steps 3 and 4 from the finder read again, after each command
                rows = self.runnable(self.detail(self.tail(include_sources=False)))
                if not rows:
                    break
                if rows[0]["command"] in done:
                    failure = ("err.setup.todo", {"command": rows[0]["command"], "n": rows[0]["n"]})
                    break
                key, folder = self.own()
                if rows[0]["n"] == 4 and key is not None and (self.suite is None or self.suite in self.gone):
                    line = self.shifted(key, folder)  # the suite's own command, from this checkout (R30)
                    if line:
                        failure = self.stop("err.update.ancestry.moved", line, top=folder)
                        break
                done.add(rows[0]["command"])
                placed = True
                result = self.execute(rows[0], ran, wrote)
                if result["why"] or result["exit"] != 0:
                    failure = apply._failure(rows[0]["command"], result)
        except KeyboardInterrupt:
            apply._ignore()
            if self.current:  # the command it stopped, in the journal and on screen (up4 R5)
                ran.append({"n": self.current["n"], "command": self.current["command"], "exit": None})
                failure = ("err.update.interrupted", {"command": self.current["command"]}, apply.INTERRUPTED)
            else:
                failure = ("err.setup.interrupted.idle", {}, apply.INTERRUPTED)
            self.current = None
        apply._ignore()
        code = (failure[2] if len(failure) > 2 else 1) if failure else 0
        left = [] if failure else [s for s in self.detail(self.tail(include_sources=False)) if s.get("left")]  # F4, F5
        if left or (self.gone and not failure):
            code = 1
        if ran:
            wrote = self.journal(ran, wrote, code)
        rows = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=[e["name"] for e in self.order])
        after = {name: row["version"] for name, row in rows.items()}
        commands = [r["command"] for r in ran]
        if failure:
            mid = FAILS.get(failure[0], failure[0])
            said = failure[1].get("last") if mid in SAID else None  # the child's own line (sc18 R1)
            message = t.text(mid, **dict(self.slots, **failure[1]))
            judged = failure[3] if len(failure) > 3 else None  # R14: the findings, and what to run next
            if self.o["json"]:
                if said:  # its line stays in the message, as setup's JSON keeps it
                    message = t.text("err.setup.last", message=message, last=said)
                error = {"code": "step_failed", "message": message, "remedy": self.again()}
                if judged:
                    error = {"code": "ancestry", "message": message, "remedy": judged["again"],
                             "findings": judged["findings"]}
                if mid in CODED:  # the code the message held, as setup's `ran` rows name it (R8)
                    error["exit"] = failure[1].get("exit", 0)
                self.json(False, steps, after, commands, wrote, error=error)
            else:
                self.restart(moved)
                t.flush()
                again = self.again("--dry-run") if mid == "err.update.todo" else \
                    self.again() if mid in AGAIN else judged["again"] if judged else None
                below = self.placing(before, cause if cause is not failure else None, broke)
                rows = [("said", said)] if said else []
                rows += [("note", line) for line in judged["findings"]] if judged else []
                t.refusal_card(
                    label="update",
                    state="failed",
                    why=t.text(mid, **dict(self.slots, **failure[1])),
                    rows=rows,
                    fix="" if below else (again or ""),
                    next_command=bool(not below and again),
                    err=True,
                )
                for line, values in below:
                    t.line(line, err=True, **values)
                if below and again:  # `next:` stays last
                    t.hint("hint.update.again", command=again)
            return code
        short = None
        if left:
            short = ("err.update.left" if left[0]["command"] else "err.update.left.none",
                     dict(self.slots, subject=left[0]["subject"], command=left[0]["command"] or ""))
        gone = [e["name"] for e in self.gone]
        groups, failed, warned, total, entries = doctor.read(self.cmd, hosts=self.hosts)
        if self.o["json"]:
            error = None
            if short:
                error = {"code": "step_todo", "message": t.text(short[0], **short[1]),
                         "remedy": left[0]["command"] or self.again()}
            elif gone:
                error = {"code": "not_installed", "message": self.gone_text(self.gone[0]),
                         "remedy": self.cmd.say("setup", *gone)}
            self.json(code == 0, steps, after, commands, wrote, checked={"failed": failed, "warned": warned},
                      error=error)
            return code
        moved = [e for e in self.order if e not in self.gone and after.get(e["name"]) != e["from"]]
        if not moved and not placed and not gone and not left and not self.absent:  # F5; up4 R4
            t.line("update.nothing")
        elif moved or placed or gone or left or self.order:  # a tool named and not installed: no
            # `everything is current`; the rows of those that are, and the reason below (up4 R4)
            pages = self.pages() if moved else {}
            t.table([("fail", [self.gone_text(e)], None) if e in self.gone else
                     self.page_row(e, after, pages[e["name"]]) if e in moved and e["name"] in pages else
                     ("ok", [t.text("update.tool.moved", name=e["name"], old=e["from"], new=after.get(e["name"]))
                             if e in moved else  # the suite's row speaks of the plugin (R3)
                             t.text("update.suite.same" if e["name"] == self.suite_name else "update.tool.same",
                                    name=e["name"], version=e["from"])], None)
                     for e in self.order])
        self.restart(moved)
        if left:
            apply.show(self.cmd, left)
        self.hints()
        doctor.screen(self.cmd, groups, failed, warned, total, entries)
        self.suite_close()
        if short:
            t.flush()
            t.refusal_card(
                label="update",
                state="failed",
                why=t.text(short[0], **short[1]),
                err=True,
            )
        return code

    def place(self, names, ran, wrote, placed):
        """After a step 2 failure, the install-cli of each tool step 2 moved, as step 3 runs it; the
        first that fails stops the placing. Each command placed goes into `placed` as it lands, with
        its version, so an interrupt keeps the list (up4 R3, review 1 F2); the placement that
        failed, as (command, result), else None (review 1 L5)."""
        done = set()
        while True:
            rows = [s for s in self.runnable(self.detail(self.tail(only=names))) if s["command"] not in done]
            if not rows:
                return None
            done.add(rows[0]["command"])
            result = self.execute(rows[0], ran, wrote)
            if result["why"] or result["exit"] != 0:
                return rows[0]["command"], result
            exe = os.path.basename(rows[0]["subject"])
            found = agentik_install.read_launcher(os.path.join(self.bindir, exe))
            placed.append("%s %s" % (exe, (found or {}).get("version") or "?"))

    @staticmethod
    def placing(before, cause, broke):
        """The lines under a FAIL where step 2's failure began the placing: the commands placed, the
        step 2 failure where the FAIL is another's, and a placement that failed (review 1 F2, L5)."""
        lines = []
        if before:
            lines.append(("update.placed", {"commands": ", ".join(before)}))
        if cause:
            lines.append(("update.place.cause", {"command": cause[1]["command"]}))
        if broke:
            command, result = broke
            lines.append(("update.place.failed" if result["last"] else "update.place.failed.silent",
                          {"command": command, "last": result["last"] or ""}))
        return lines

    def restart(self, moved):
        """Where a plugin moved, the one line that open sessions keep the old ones (up4 R1)."""
        if moved and not self.t.quiet:
            self.t.line("update.restart")

    def pages(self):
        """{tool: (its page, the file the finder says runs for it, or None)} for each tool in scope
        that installs its own command (public.json, row ak10c5 R4), read from step 3's rows as the
        finder reads now (up4 R2)."""
        found = {}
        for s in self.tail():
            name = s["values"].get("name")
            page = name and tools.page(self.cmd.lib, name)
            if page and s["mid"] in ("setup.launcher.theirs", "setup.launcher.page"):
                found[name] = (page, s["values"].get("path"))
        return found

    def page_row(self, e, after, found):
        """A moved tool that installs its own command: a note, never ok, with its page (up4 R2)."""
        page, path = found
        values = dict(name=e["name"], old=e["from"], new=after.get(e["name"]))
        text = self.t.text("update.tool.page", path=path, **values) if path else \
            self.t.text("update.tool.page.none", **values)
        return ("note", [text], self.t.text("setup.page", command=page))

    def gone_text(self, e):
        return self.t.text("update.tool.gone", name=e["name"], version=e["from"] or "?")

    def root(self, row):
        name = row["subject"].rpartition("@")[0]
        found = tools.rows(self.env, self.cmd.lib, self.cmd.cwd, names=[name])[name]["root"]
        return found if isinstance(found, str) else None


def do_update(cmd, nouns):
    return Update(cmd, nouns).main()
