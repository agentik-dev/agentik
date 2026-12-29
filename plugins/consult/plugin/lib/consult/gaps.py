"""`check`'s own rules, for the gaps no checker of the suite covers (packet c2-gaps R1 to R5).

Every row these rules give names the checker `consult`. No rule here repeats a figure or a test
another tool holds: a kind another tool reads keeps that tool's verdict, and a row here stands
beside it and never overrides it. The rules read the files of the kinds a host loads into a
session (LOADED) and write nothing.

R3 reads each inline code span of those files as a reference where it has a path's shape or a
suite command's: a path is resolved by `os.path.exists` alone, never opened; a suite command's
verb is looked up in its tool's own `describe --json`, run once a tool a `check` run through
check's bounded runner (`Context`).
"""

import json
import os
import re
import shutil

CHECKER = "consult"
# the kinds a host loads into a session's context, which these rules read and count (R4, R5)
LOADED = ("claude-md", "agents-md", "rule", "skill", "agent", "command")
AGENTS_MD = "AGENTS.md"
# this tool's own ceiling for an AGENTS.md at any depth (R2): a host loads the file every turn,
# as it does a CLAUDE.md, and 3,000 B is about 750 tokens by the estimate below
AGENTS_CEILING = 3000
# An estimate, never a count: about four bytes a token for English text; no tokenizer is run.
BYTES_PER_TOKEN = 4

# R3's shapes. A fence line is one whose text, after any leading `>` markers, spaces and list
# markers (`-`, `*`, `+`, or digits then `.` or `)`, each followed by a space), opens with three
# or more backticks or tildes (B5, fix 2's B1): it opens a block whose spans are skipped, closed
# by the same marker. A span is one backtick each side, on one line.
FENCE = re.compile(r"^(?:[ >]|[-*+] |\d+[.)] )*(`{3,}|~{3,})")
SPAN = re.compile(r"(?<!`)`([^`]+)`(?!`)")
SUFFIXES = (".md", ".py", ".json", ".yaml", ".yml", ".toml", ".sh", ".txt")
NOT_PATH = re.compile(r"[\s<>*?${|]")
# a `:N` line suffix and a `#...` anchor (N10), dropped before a path is looked for
LINE_SUFFIX = re.compile(r"(?::\d+|#[^/#]*)+$")
# the quotes a span may stand in, dropped first (N3): straight and curly
QUOTES = "\"'\u201c\u201d\u2018\u2019"
# the kinds in which a bare file name (no `/`) or a path whose first segment is `.claude` is
# read as a path (N3, and the ruling after row 8): a skill, an agent or a command names the
# user's project there, which this repo cannot answer for
BARE = ("claude-md", "agents-md", "rule")
# the file that marks a plugin's root, a base a reference resolves against (B3)
PLUGIN = os.path.join(".claude-plugin", "plugin.json")
# `agentik <tool> <verb>` or `agentik-<tool> <verb>`, at the span's start; the verb is the whole
# next word, a letter first
COMMAND = re.compile(r"^agentik([- ])([A-Za-z]+(?:-[A-Za-z]+)*)\s+([A-Za-z][A-Za-z0-9-]*)(?=\s|$)")
SUITE = "agentik"
# n11: no suite command on PATH, as `verbs_rows` reads it
ABSENT = object()
DESCRIBE = "agentik.describe/1"
# seconds a tool's `describe --json` may take before it gives no verdict
DESCRIBE_WALL = 10


def tokens(size):
    """ceil(size / BYTES_PER_TOKEN), the estimate of a file's tokens (R4)."""
    return -(-size // BYTES_PER_TOKEN)


def figure(n):
    return "{:,}".format(n)


def row(repo, f, status, detail, line=None, name=None):
    shown = f.shown if f is not None else "."
    return {"name": name or "%s %s" % (CHECKER, shown), "status": status, "detail": detail,
            "remedy": None, "repo": repo.top, "kind": f.kind if f is not None else None,
            "checker": CHECKER, "file": shown, "line": line, "command": None}


def loaded(repo):
    return [f for f in repo.files if f.kind in LOADED]


def read(f):
    """The bytes of `f`, or None where it cannot be read."""
    try:
        with open(f.path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def ceiling(repo, f, size):
    """R2: an AGENTS.md over this tool's ceiling is one fail row; at or under it, none."""
    if f.rel.split("/")[-1] != AGENTS_MD or size <= AGENTS_CEILING:
        return []
    return [row(repo, f, "fail", "AGENTS.md is %s B, over %s B by %s B"
                % (figure(size), figure(AGENTS_CEILING), figure(size - AGENTS_CEILING)))]


class Context(object):
    """What R3 keeps across the repos of one `check` run: the environment `check` was given,
    the tops under review, check's runner, and each tool's describe, run once."""

    def __init__(self, env, under=(), run=None, inside=None, child_env=None, timeout=None):
        self.env, self.under = env, list(under)
        self.run, self.inside, self.child_env = run, inside, child_env
        # the exception the runner raises at its wall
        self.timeout = timeout or Exception
        self.described = {}

    def home(self):
        """The HOME of the environment `check` was given, where it is an absolute path."""
        home = self.env.get("HOME") or ""
        return home if os.path.isabs(home) else None

    def which(self, command):
        exe = shutil.which(command, path=self.env.get("PATH"))
        return os.path.abspath(exe) if exe else None

    def verbs(self, command, repo):
        """(the verbs `command`'s describe lists, None) or (None, why it gave no verdict)."""
        # n12: the inside test is each referring repo's own, its top and records folder; the
        # cache holds only the describe that ran
        exe = self.which(command)
        held = exe and self.inside(exe, [repo.top, repo.records] + self.under)
        if held:
            return None, "the %s found on PATH, %s, is inside the repo under review %s, so it " \
                "is not run" % (command, exe, held)
        if command not in self.described:
            self.described[command] = self._describe(command, repo, exe)
        return self.described[command]

    def _describe(self, command, repo, exe):
        if not exe:
            return None, "%s is not on PATH" % command
        try:
            code, out, _ = self.run([exe, "describe", "--json"], repo.top,
                                    self.child_env(self.env), DESCRIBE_WALL)
        except OSError as exc:
            return None, "%s describe --json could not start: %s" % (command, exc.strerror or exc)
        except self.timeout:
            return None, "%s describe --json gave no verdict inside its wall of %d s" % (
                command, DESCRIBE_WALL)
        try:
            data = json.loads(out)
        except (ValueError, RecursionError):
            data = None
        if code != 0 or not isinstance(data, dict) or data.get("schema") != DESCRIBE or \
                data.get("ok") is not True or not isinstance(data.get("verbs"), list):
            return None, "%s describe --json gave no verdict (exit %d)" % (command, code)
        names = set()
        for v in data["verbs"]:
            name = v.get("name") if isinstance(v, dict) else v
            if isinstance(name, str):
                names.add(name)
        return names, None


def lines(text):
    """(line number, line) of `text`, split on `\\n` alone and a trailing `\\r` dropped, so a
    number is the line an editor shows (B4)."""
    for n, line in enumerate(text.split("\n"), 1):
        yield n, line[:-1] if line.endswith("\r") else line


def spans(text):
    """(line number, span) for each inline code span of `text` outside a fenced block."""
    fence = None
    for n, line in lines(text):
        opened = FENCE.match(line)
        if fence is None:
            if opened:
                fence = opened.group(1)
                continue
        else:
            marker = opened.group(1) if opened else ""
            if marker[:1] == fence[0] and len(marker) >= len(fence) and \
                    not line[opened.end():].strip():
                fence = None
            continue
        for m in SPAN.finditer(line):
            yield n, m.group(1)


def unquote(token):
    """`token` with the quotes it stands in dropped (N3)."""
    if len(token) >= 2 and token[0] in QUOTES and token[-1] in QUOTES:
        return token[1:-1].strip()
    return token


def path_of(token, kind=None, bases=()):
    """`token` as a path to look for, or None where it has no path's shape (R3 item 1, N3) in a
    file of `kind`; `bases` are R3's, where a one-`/` span's first segment is looked for."""
    if NOT_PATH.search(token) or "://" in token or token.startswith("-"):
        return None
    # `@path` is an instruction file's import of `path`
    bare = LINE_SUFFIX.sub("", token[1:] if token.startswith("@") else token)
    suffixed = bare.endswith(SUFFIXES)
    if "/" not in bare:
        return bare if suffixed and kind in BARE else None
    # in a skill, an agent or a command, a path under `.claude/` is the user's project's, a
    # leading `./` dropped first (fix 2's N3)
    inner = bare
    while inner.startswith("./"):
        inner = inner[2:]
    if kind not in BARE and inner.split("/")[0] == ".claude":
        return None
    # one `/`, no suffix, no trailing `/`: a branch, a media type, an owner's repo, `and/or`,
    # a slash command (`/help`, `/plugin:skill`), unless its first segment is a folder under
    # one of the bases (fix 2's N2: `scripts/gone` beside a `scripts/` folder)
    if bare.count("/") == 1 and not suffixed and not bare.endswith("/"):
        first = bare.split("/")[0]
        if first in ("", ".", "..") or first.startswith("~") or \
                not any(os.path.isdir(os.path.join(base, first)) for base in bases):
            return None
    # a first segment with a dot and no suffix of its own is a host (`example.com/a.md`)
    first = bare.split("/")[0]
    if first not in (".", "..") and "." in first.lstrip(".") and not first.endswith(SUFFIXES):
        return None
    return bare.rstrip("/") or None


def plugin_root(f):
    """The plugin root that holds `f`: the nearest folder above it, up to its base, with a
    `.claude-plugin/plugin.json`, looked for with `os.path.exists` alone; None where none."""
    base = os.path.realpath(f.base)
    folder = os.path.dirname(os.path.realpath(f.path))
    if os.path.commonpath((base, folder)) != base:
        return None
    while True:
        if os.path.exists(os.path.join(folder, PLUGIN)):
            return folder
        if folder == base:
            return None
        folder = os.path.dirname(folder)


def resolves(path, bases, home):
    """Whether `path` exists, read with `os.path.exists` alone against `bases`; None where it
    cannot be judged (a `~` path with no home, or `~user`)."""
    if path.startswith("~"):
        if not path.startswith("~/") or not home:
            return None
        return os.path.exists(os.path.join(home, path[2:]))
    if os.path.isabs(path):
        return os.path.exists(path)
    return any(os.path.exists(os.path.join(base, path)) for base in bases)


def stale(repo, f, data, ctx, commands):
    """R3 over one file: a warn row for each path that does not resolve; each suite command
    goes to `commands`, by the command that answers its verbs, for `verbs_rows`."""
    rows = []
    text = data.decode("utf-8", errors="replace")
    bases = []
    # the bases, exactly (B3): the file's folder, the top, the records folder where the
    # records are out, the plugin root that holds the file; `~/` reads the given home
    for base in (os.path.dirname(f.path), repo.top, repo.records, plugin_root(f)):
        if base and base not in bases:
            bases.append(base)
    for n, token in spans(text):
        token = unquote(token.strip())
        m = COMMAND.match(token)
        if m:
            form, word, verb = m.groups()
            commands.setdefault(SUITE + "-" + word, []).append(
                (f, n, m.group(0), form == " ", word, verb))
            continue
        path = path_of(token, f.kind, bases)
        if path and resolves(path, bases, ctx.home()) is False:
            rows.append(warn(repo, f, n, token))
    return rows


def warn(repo, f, n, token):
    detail = "%s:%d: reference `%s` does not resolve" % (f.shown, n, token)
    return row(repo, f, "warn", detail, line=detail)


def verbs_rows(repo, ctx, commands):
    """R3 item 2: a warn row for each verb its tool's describe does not list, and one note row
    for a tool that is absent or gives no verdict, naming every reference to it."""
    rows = []
    suite = None
    for command, refs in commands.items():
        if any(spaced for _, _, _, spaced, _, _ in refs) and not ctx.which(command):
            # `agentik <word>`: a verb of the suite command itself is no tool; where the suite
            # gives no list of its verbs, a word no installed agentik-<word> matches is skipped;
            # with no suite command on PATH either, the form is the hyphen form's (n11)
            if suite is None:
                suite = ABSENT if not ctx.which(SUITE) else ctx.verbs(SUITE, repo)[0]
                suite = suite if suite is not None else False
            word = refs[0][4]
            if suite is not ABSENT:
                refs = [r for r in refs if not r[3] or (suite is not False and word not in suite)]
            if not refs:
                continue
        known, why = ctx.verbs(command, repo)
        if known is None:
            first = refs[0]
            rows.append(row(repo, first[0], "note", "%s, so %d reference(s) to its verbs are "
                            "not checked: %s" % (why, len(refs), ", ".join(
                                "%s:%d" % (r[0].shown, r[1]) for r in refs)),
                            name="%s %s" % (CHECKER, command)))
            continue
        rows += [warn(repo, f, n, token) for f, n, token, _, _, verb in refs if verb not in known]
    return rows


def check_repo(repo, ctx):
    """The rows of these rules for one repository, `ctx` the run's Context; each file of a
    LOADED kind gains its counts (`bytes`, `tokens`) and `consult` among its checkers."""
    rows, commands = [], {}
    # a file is counted and read once by its real path (N9): a name that links to a file
    # already counted adds nothing to the totals, and R2 judges the file once, by the first
    # of its names that is an AGENTS.md; the name that is no link is the one counted
    names = {}
    for f in loaded(repo):
        names.setdefault(os.path.realpath(f.path), []).append(f)
    for same in names.values():
        same.sort(key=lambda g: os.path.islink(g.path))
    for f in loaded(repo):
        same = names[os.path.realpath(f.path)]
        if CHECKER not in f.read:
            f.read.append(CHECKER)
        if f is not same[0]:
            continue
        data = read(f)
        if data is None:
            rows.append(row(repo, f, "unknown", "%s cannot be read, so it is not counted"
                            % f.shown))
            continue
        f.bytes, f.tokens = len(data), tokens(len(data))
        judged = [g for g in same if g.rel.split("/")[-1] == AGENTS_MD]
        rows += ceiling(repo, judged[0], f.bytes) if judged else []
        rows += stale(repo, f, data, ctx, commands)
    return rows + verbs_rows(repo, ctx, commands)


def totals(files):
    """The counting line's words for the LOADED kinds (R4): `N B, ~T tokens in <kinds>`, or
    None where no file of those kinds was counted."""
    counted = [f for f in files if f.kind in LOADED and f.bytes is not None]
    if not counted:
        return None
    size = sum(f.bytes for f in counted)
    kinds = [k for k in LOADED if any(f.kind == k for f in counted)]
    return "%s B, ~%s tokens in %s" % (figure(size), figure(sum(f.tokens for f in counted)),
                                        ", ".join(kinds))
