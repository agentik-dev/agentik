"""Row s2-cutover-replay (hq ADR 146's test): the old repositories' shapes, taken through the real
cutover (`make -C packages/commons local-marketplace`) and the real upgrade (`agentik update
--yes`), with the installed plugins' versions and the active edit gates asked before and after.

Before the cutover the installed session plugin is the last standalone one: `import.lock` names
its commit, and it is read from git objects. After it, the plugin is the one of the tree under
test: HEAD, with tracked changes and new Commons script and Session library modules laid over it.
An edit gate is active
where the installed copy's own PreToolUse hook, run from its `installPath`, denies an `Edit` of the
path (Q2). Every path the old copy denies the new one denies too; GAINED holds each path that the
new copy alone denies, with its reason (Q4).

Two places hold a shape (Q3): the import's root, where the two commands judge it and refuse, and a
governed repository beside a sound import, where the upgrade goes through.

`claude` is a stub that decides nothing: it installs what the written marketplace file names, by
git, with the version that plugin's own plugin.json gives. `ps` is a stub too, since the real list
would let another program on this machine hold the update. Every repository, home, state root and
marketplace folder is a temporary one, and no network is used. A shallow clone holds no old commit:
there alone the module is skipped (Q6).

    /usr/bin/python3 -m unittest tests/test_s2_cutover_replay.py
"""

import atexit
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-01-01T00:00:00+0000"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
MARKET = "agentik"
KEY = "session@" + MARKET
LIST = ".claude/edit-gates"
# an import's folders on the disk: commons, whose recipe runs, and each folder of a gate list or of
# a plugin's manifest; the rest is read as git objects, and a file missed stops the command
PARTS = ("packages/commons", "decisions")
HOLDS = re.compile(r"(.*/)?(\.claude/edit-gates|\.claude-plugin/[a-z]+\.json)")
WALL = 60
# hook calls in flight, half the cores at most: each is one short process, and none rests on another
AT_ONCE = max(1, min(8, (os.cpu_count() or 1) // 2))
# what the upgrade's closing report asks of `claude`, which changes nothing
READS = ("--help", "plugin list --json")
LEDGER_1 = "# Decisions\n\n## 1. A made-up first decision\n\nIt holds.\n"
LEDGER_2 = "---\nformat: 2\n---\n# Decisions\n\n## In force\n"
FLOW = "{schema: agentik.repo/1, role: managed, edit_gates: .claude/edit-gates}\n"
# as the old repositories' lists, it does not name itself: the gate's own rule holds the list
GATES = ("# the gated files of a made-up repository\n"
         "CLAUDE.md\nAGENTS.md\nDECISIONS.md\ndecisions/log.jsonl\nRUNBOOK.md\npolicy/*.md\n")
# the globs of the root's own list that may match no tracked file, so that no path is asked for
# them. One that starts to match is asked like any other, and may stay here
UNMATCHED = {"*/.claude/edit-gates", "decisions/archive/*", "plugins/consult/decisions/archive/*",
             "plugins/decisions/decisions/archive/*", "plugins/spec/decisions/archive/*",
             "plugins/session/features/*.feature"}
# Q4: {(the shape, the path under its repository): why the new copy alone denies it}
GAINED = {("format-1", ".claude/worktrees/older/RUNBOOK.md"):
          "eg5 R6: a list is the union of the one on disk and the one refs/heads/main holds, so a "
          "worktree whose own list lacks a line of main's no longer lets that file by"}

CLAUDE_STUB = r'''#!/usr/bin/python3
import io, json, os, shutil, subprocess, sys, tarfile, urllib.parse
plugins = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "plugins")
args = sys.argv[1:]
with open(os.path.join(os.environ["HOME"], "claude_calls.log"), "a", encoding="utf-8") as fh:
    fh.write(" ".join(args) + "\n")

def read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)

def git(top, *argv):
    return subprocess.run(["/usr/bin/git", "-C", top] + list(argv), check=True,
                          stdout=subprocess.PIPE).stdout

if args[:3] == ["plugin", "marketplace", "update"]:
    sys.exit(0)                       # a folder's marketplace file is read where it stands
if args[:2] not in (["plugin", "install"], ["plugin", "update"]) or len(args) != 3:
    sys.exit("the stub has no such verb: %s" % " ".join(args))
name, _, market = args[2].partition("@")
place = read(os.path.join(plugins, "known_marketplaces.json"))[market]["installLocation"]
listed = read(os.path.join(place, ".claude-plugin", "marketplace.json"))["plugins"]
source = [p["source"] for p in listed if p["name"] == name][0]
if set(source) != {"source", "url", "path"}:      # a "ref" or a "sha" would name another commit
    sys.exit("the stub reads a source's url and path alone: %s" % json.dumps(source))
url = urllib.parse.urlsplit(source["url"])
assert url.scheme == "file", source
top = urllib.parse.unquote(url.path)
head = git(top, "rev-parse", "HEAD").decode().strip()
tree = "%s:%s" % (head, source["path"])
version = json.loads(git(top, "show", tree + "/.claude-plugin/plugin.json"))["version"]
root = os.path.join(plugins, "cache", market, name, version)
shutil.rmtree(root, ignore_errors=True)
os.makedirs(root)
with tarfile.open(fileobj=io.BytesIO(git(top, "archive", "--format=tar", tree))) as tar:
    tar.extractall(root)
path = os.path.join(plugins, "installed_plugins.json")
doc = read(path) if os.path.exists(path) else {"version": 2, "plugins": {}}
doc["plugins"][args[2]] = [{"scope": "user", "version": version, "installPath": root,
                            "gitCommitSha": head}]
with open(path, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, indent=2)
'''
# no program but launchd, and the update's own probe, by which it knows the list shows environments
PS_STUB = ("#!/bin/sh\necho \"1 /sbin/launchd\"\n"
           "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n")

WORK = OLD = HARNESS = SUITE = TERM = None


def git_env():
    """No git variable of the caller's, no configuration but the repository's own."""
    return {"PATH": SYSTEM_PATH, "HOME": str(WORK), "LANG": "en_US.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test" + "@example.invalid",
            "GIT_COMMITTER_EMAIL": "test" + "@example.invalid",
            "GIT_AUTHOR_DATE": DATE, "GIT_COMMITTER_DATE": DATE}


def git(top, *args, data=None, check=True):
    p = subprocess.run(["git", "-C", str(top)] + list(args), env=git_env(), input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode:
        raise AssertionError("git %s: %s" % (" ".join(args), p.stderr.decode()))
    return p.stdout if check else p


def line(top, *args):
    return git(top, *args).decode().strip()


def lock(top):
    """{component: the last commit of its old repository}, as the import's own file names them."""
    rows = [r.split("\t") for r in (Path(top) / "import.lock").read_text("utf-8").splitlines()
            if r and not r.startswith("#")]
    return {r[0]: r[2] for r in rows}


def old_commits(top):
    """`lock(top)`, every commit of it here. In a shallow clone with one missing the caller is
    skipped, said so; with the history here, one that cannot be read is a failure (Q6)."""
    commits = lock(top)
    gone = ["%s %s" % x for x in sorted(commits.items())
            if git(top, "cat-file", "-e", x[1] + "^{commit}", check=False).returncode]
    if gone and line(top, "rev-parse", "--is-shallow-repository") == "true":
        raise unittest.SkipTest("a shallow clone holds no old commit, so no old plugin can be "
                                "installed here: %s" % ", ".join(gone))
    if gone:
        raise AssertionError("import.lock names a commit that cannot be read, and this is no "
                             "shallow clone: %s" % ", ".join(gone))
    return commits


def object_folders():
    """The object folders of the repository under test: its own and each its alternates name,
    however deep. The edit gate reads a repository's own alternates and not theirs, and gates
    every file where main's list is then not found, so a scratch repository names them all."""
    found = [os.path.realpath(os.path.join(str(ROOT), line(ROOT, "rev-parse", "--git-path",
                                                           "objects")))]
    for folder in found:
        path = Path(folder, "info", "alternates")
        for x in path.read_text("utf-8").splitlines() if path.is_file() else ():
            at = os.path.realpath(os.path.join(folder, x))
            if x and not x.startswith("#") and at not in found:
                found.append(at)
    return found


def scratch(name, commit, parts):
    """A repository in the scratch folder whose branch main is `commit` of the repository under
    test, checked out: its objects are read through an alternates line, and none is written.
    `parts`: the folders put on the disk beside the top's files."""
    top = WORK / name
    git(WORK, "init", "-q", "-b", "main", str(top))
    for key, value in (("maintenance.auto", "false"), ("gc.auto", "0")):  # no background repack
        git(top, "config", key, value)
    (top / ".git" / "objects" / "info" / "alternates").write_text(
        "".join(x + "\n" for x in object_folders()), encoding="utf-8")
    git(top, "sparse-checkout", "set", "--cone", *parts)
    git(top, "reset", "-q", "--hard", commit)
    return top


def sound_import(name, parts=None):
    """The tree under test as an import: main at its commit, a final tag a component."""
    if parts is None:
        tracked = git(ROOT, "ls-files", "-z").decode().split("\0")
        parts = sorted(set(PARTS) | {os.path.dirname(p) for p in tracked if HOLDS.fullmatch(p)})
    top = scratch(name, line(ROOT, "rev-parse", "HEAD"), parts)
    laid = git(ROOT, "diff", "--binary", "--full-index", "--no-ext-diff", "--no-textconv", "HEAD")
    if laid:
        git(top, "apply", "--cached", "--whitespace=nowarn", data=laid)
    # Include newly extracted runtime modules before they are staged. Only
    # the scratch repository receives objects and index entries.
    modules = git(ROOT, "ls-files", "-z", "--others", "--exclude-standard", "--",
                  "packages/commons/scripts/*.py", "plugins/session/plugin/lib/*.py")
    for name in modules.decode().split("\0"):
        if name:
            path = ROOT / name
            if path.is_symlink() or not path.is_file():
                raise AssertionError("expected a regular module: " + name)
            blob = git(top, "hash-object", "-w", "--stdin", data=path.read_bytes()).decode().strip()
            mode = "100755" if os.access(path, os.X_OK) else "100644"
            git(top, "update-index", "--add", "--cacheinfo", mode, blob, name)
    if laid or modules:
        git(top, "commit", "-q", "-m", "the uncommitted changes of the tree under test")
        git(top, "reset", "-q", "--hard")
    for component, commit in OLD.items():
        git(top, "tag", component + "-final", commit)
    return top


def commit_files(top, files, message, links=None):
    for rel, text in files.items():
        (top / rel).parent.mkdir(parents=True, exist_ok=True)
        (top / rel).write_text(text, encoding="utf-8")
    for rel, target in (links or {}).items():
        (top / rel).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, str(top / rel))
    git(top, "add", "-f", "--", *(list(files) + list(links or {})))
    git(top, "commit", "-q", "-m", message)
    return line(top, "rev-parse", "HEAD")


def snapshot(folder):
    """Every path below `folder`, `.git` included, with its kind, mode and bytes."""
    out = {}
    for p in [Path(folder)] + sorted(Path(folder).rglob("*")):
        mode = os.lstat(str(p)).st_mode
        out[str(p)] = (mode, os.readlink(str(p)) if p.is_symlink() else
                       p.read_bytes() if p.is_file() else None)
    return out


def patterns(top):
    return [x.strip() for x in (Path(top) / LIST).read_text("utf-8").splitlines()
            if x.strip() and not x.startswith("#")]


def matched(top):
    """{each glob line of `top`'s list: the first tracked file it matches, or None}."""
    out, tracked = {}, git(top, "ls-files", "-z").decode().split("\0")
    for pat in patterns(top):
        if any(c in pat for c in "*?["):
            depth = None if "**" in pat else pat.count("/")
            out[pat] = next((p for p in tracked if fnmatch.fnmatchcase(p, pat)
                             and depth in (None, p.count("/"))), None)
    return out


def listed(top):
    """The paths under `top` that its list names: each line with no glob, and for a line with one
    the first tracked file it matches. A glob that matches none names no path: UNMATCHED."""
    globs = matched(top)
    return [p for p in dict.fromkeys(globs.get(x, x) for x in patterns(top)) if p]


def plugin_version(top, tree):
    return json.loads(git(top, "show", tree + "/.claude-plugin/plugin.json"))["version"]


def clear():
    """Remove the scratch folder. Again where it stands: a program that an interrupt cut off may
    still have written into it."""
    for _ in range(40):
        if WORK is None or not WORK.exists():
            return
        shutil.rmtree(str(WORK), ignore_errors=True)
        time.sleep(0.05 if WORK.exists() else 0)


def terminated(_number, _frame):
    """SIGTERM ends the run as SIGINT does: unittest lets a KeyboardInterrupt alone through a test,
    the program under way is killed, and `clear` runs at the exit."""
    raise KeyboardInterrupt("SIGTERM")


def setUpModule():
    global WORK, OLD, HARNESS, SUITE, TERM
    atexit.register(clear)      # an interrupt runs no tearDownModule
    TERM = signal.signal(signal.SIGTERM, terminated)
    WORK = Path(tempfile.mkdtemp(prefix="cutover-replay-")).resolve()
    try:
        OLD = old_commits(ROOT)
        # the tree's own `agentik`, in a folder that is no git checkout, as an installed copy is
        HARNESS = WORK / "harness"
        shutil.copytree(str(ROOT / "plugins" / "harness" / "plugin"), str(HARNESS),
                        ignore=shutil.ignore_patterns("__pycache__"))
        SUITE = sound_import("suite")
    except BaseException:       # a skip or a failure here, and tearDownModule never runs
        tearDownModule()
        raise


def tearDownModule():
    clear()
    signal.signal(signal.SIGTERM, TERM)
    atexit.unregister(clear)


class Machine:
    """One scratch home, with the stubs, and the old session plugin installed from a checkout of
    its old repository by the marketplace file that stood before the cutover."""

    def __init__(self, name, later=None):
        """`later`: files the old repository commits after the import, as {rel: text}."""
        self.base = WORK / name
        self.home = self.base / "home"
        self.config = self.home / ".claude"
        self.market = self.home / ".local" / "share" / "agentik" / "marketplace"
        self.file = self.market / ".claude-plugin" / "marketplace.json"
        self.installed = self.config / "plugins" / "installed_plugins.json"
        self.known = self.config / "plugins" / "known_marketplaces.json"
        for d in ("stubs", "tmp", "code", "xdg/cache", "xdg/state", "xdg/config", "xdg/data"):
            (self.base / d).mkdir(parents=True)
        for d in (self.file.parent, self.known.parent):
            d.mkdir(parents=True)
        for stub, body in (("claude", CLAUDE_STUB), ("ps", PS_STUB)):
            (self.base / "stubs" / stub).write_text(body, encoding="utf-8")
            (self.base / "stubs" / stub).chmod(0o755)
        self.old = scratch(name + "/code/old-session", OLD["session"], ["plugin"])
        if later:
            commit_files(self.old, later, "after the import")
        self.write_json(self.file, {"name": MARKET, "owner": {"name": "made-up"}, "plugins": [
            {"name": "session", "description": "Made up.", "source": {
                "source": "git-subdir", "url": self.old.as_uri(), "path": "plugin"}}]})
        self.write_json(self.known, {MARKET: {
            "source": {"source": "directory", "path": str(self.market)},
            "installLocation": str(self.market)}})
        # the owner's own list, the gate's third layer
        (self.config / "edit-gates").write_text("~/.claude/CLAUDE.md\n", encoding="utf-8")
        self.run(["claude", "plugin", "install", KEY], self.home, check=True)

    @staticmethod
    def write_json(path, doc):
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    def run(self, argv, cwd, data=None, check=False, **extra):
        env = {"PATH": "%s:%s" % (self.base / "stubs", SYSTEM_PATH), "HOME": str(self.home),
               "CLAUDE_CONFIG_DIR": str(self.config), "TMPDIR": str(self.base / "tmp"),
               "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        env.update({"XDG_%s_HOME" % k.upper(): str(self.base / "xdg" / k)
                    for k in ("cache", "state", "config", "data")})
        env.update(extra)
        return subprocess.run(argv, cwd=str(cwd), env=env, input=data, check=check, timeout=WALL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def cutover(self, top):
        return self.run(["make", "-C", "packages/commons", "local-marketplace"], top)

    def update(self, cwd):
        return self.run([str(HARNESS / "bin" / "agentik"), "update", "--yes"], cwd)

    def entries(self):
        return json.loads(self.installed.read_text("utf-8"))["plugins"]

    def versions(self):
        return {k: [(e["version"], e["gitCommitSha"]) for e in v]
                for k, v in self.entries().items()}

    def calls(self):
        return (self.home / "claude_calls.log").read_text("utf-8").splitlines()

    def copy(self):
        """The installed session plugin's folder."""
        return Path(self.entries()[KEY][0]["installPath"])

    def denies(self, path, cwd):
        """What the installed copy's own PreToolUse hook answers for an `Edit` of `path`: True
        where the edit gate denies it, False where the call is let by. Any other answer, a hook
        that failed and another guard's denial among them, is an error and no answer."""
        copy = self.copy()
        groups = json.loads((copy / "hooks" / "hooks.json").read_text("utf-8"))["hooks"]
        commands = [h["command"] for g in groups["PreToolUse"] if g["matcher"] in ("", "*")
                    for h in g["hooks"]]
        assert len(commands) == 1, commands
        # a session a path, so that no call in flight meets another's state
        sid = "replay-" + hashlib.sha256(str(path).encode()).hexdigest()[:12]
        call = {"session_id": sid, "hook_event_name": "PreToolUse", "tool_name": "Edit",
                "tool_use_id": "t1", "cwd": str(cwd), "permission_mode": "default",
                "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}}
        p = self.run(["/bin/sh", "-c", commands[0]], cwd, data=json.dumps(call),
                     CLAUDE_PLUGIN_ROOT=str(copy))
        if p.returncode == 0 and p.stdout.strip():
            said = json.loads(p.stdout)
            if said == {}:
                return False
            out = said.get("hookSpecificOutput", {})
            if (out.get("permissionDecision") == "deny" and out.get("permissionDecisionReason", "")
                    .startswith("agentik-session: `%s` is gated: " % path)):
                return True
        raise AssertionError("the hook of %s gave no answer on %s: exit %d\n%s%s"
                             % (copy, path, p.returncode, p.stdout, p.stderr))


class Shape:
    """A repository under test: the paths asked of, and each list's bytes."""

    def __init__(self, machine, name, top):
        self.m, self.name, self.top = machine, name, top
        side = top / ".claude" / "worktrees" / "side"
        git(top, "worktree", "add", "-q", "--no-checkout", "-b", "side", str(side))
        git(side, "checkout", "-q", "HEAD", "--", LIST, "CLAUDE.md", "README.md")
        # a link outside the repository to its CLAUDE.md, whatever CLAUDE.md itself is
        link = machine.base / ("%s-rules.md" % name)
        os.symlink(str(top / "CLAUDE.md"), str(link))
        names = listed(top)
        # the list files, this one, the worktree's and the owner's, are gated with no line naming
        # them; the worktree's copy has the same lines, so its own file and a glob's are asked too
        asked = [top / x for x in names] + [link, machine.config / "CLAUDE.md"]
        asked += [top / LIST, side / LIST, machine.config / "edit-gates", side / "CLAUDE.md"]
        asked += [side / x for x in names if x not in patterns(top)][:1]
        self.gated = list(dict.fromkeys(asked))
        self.above = []                 # the folder lists above the repository
        self.free = [top / "README.md", side / "README.md"]
        self.table = {}
        for (shape, rel), why in GAINED.items():
            if shape == name:
                self.table[top / rel] = why

    def answers(self):
        paths = self.gated + self.free + list(self.table)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            return dict(zip(paths, pool.map(lambda p: self.m.denies(p, self.top), paths)))

    def lists(self):
        found = [self.m.config / "edit-gates", self.top / LIST] + self.above
        found += sorted((self.top / ".claude" / "worktrees").glob("*/" + LIST))
        return {p: p.read_bytes() for p in found}


class Base(unittest.TestCase):
    maxDiff = None

    def assertOldGates(self, shape, before):
        """The old copy's answers: it denies each path its lists name, and no other."""
        self.assertEqual([p for p in shape.gated if not before[p]], [], "let by before")
        self.assertEqual([p for p in before if before[p] and p not in shape.gated], [],
                         "denied before, with no list of the old copy naming it")

    def assertNoGateLost(self, shape, before, after):
        """Q4: each path the old copy denied is denied, and what is denied besides is GAINED's."""
        self.assertOldGates(shape, before)
        self.assertEqual([p for p in before if before[p] and not after[p]], [],
                         "a gate the upgrade lost")
        self.assertEqual({p for p in after if after[p] and not before[p]}, set(shape.table),
                         "what the new copy alone denies is not GAINED's rows")

    @staticmethod
    def upgrade(m, top, cwd):
        """The cutover, then the upgrade where the first went through: the versions before, the
        first's result, the marketplace file it left, the second's result, the versions after, and
        the calls of `claude` the two made."""
        before, made, cut = m.versions(), len(m.calls()), m.cutover(top)
        written = json.loads(m.file.read_text("utf-8"))["plugins"]
        up = None if cut.returncode else m.update(cwd)
        return before, cut, written, up, m.versions(), m.calls()[made:]

    def assertUpgraded(self, m, top, ran):
        """Each command went through: the version and the commit of the installed session plugin
        went from the old repository's to the import's, every one of them read from git, by a call
        of `claude` for the marketplace and then one for the plugin."""
        before, cut, written, up, after, calls = ran
        tree = "plugins/session/plugin"
        head = line(top, "rev-parse", "HEAD")
        old = plugin_version(m.old, OLD["session"] + ":plugin")
        new = plugin_version(top, "%s:%s" % (head, tree))
        self.assertNotEqual(old, new)
        self.assertEqual(before, {KEY: [(old, OLD["session"])]})
        self.assertEqual(cut.returncode, 0, cut.stdout + cut.stderr)
        source = [e["source"] for e in written if e["name"] == "session"][0]
        self.assertEqual((source["url"], source["path"]), (top.as_uri(), tree))
        self.assertEqual(up.returncode, 0, up.stdout + up.stderr)
        self.assertEqual(after, {KEY: [(new, head)]}, up.stdout + up.stderr)
        self.assertEqual([c for c in calls if c not in READS],
                         ["plugin marketplace update " + MARKET, "plugin update " + KEY])


class Accepted(Base):
    """Q1: the flow at the root of the tree under test, sound as it is."""

    def test_the_import_s_own_root(self):
        m = Machine("accepted")
        shape = Shape(m, "root", SUITE)
        lists, before = shape.lists(), shape.answers()
        self.assertUpgraded(m, shape.top, self.upgrade(m, shape.top, shape.top))
        self.assertNoGateLost(shape, before, shape.answers())
        self.assertEqual(shape.lists(), lists)

    def test_the_globs_that_name_no_file(self):
        """Q14: a glob that matches no tracked file is in UNMATCHED. One of UNMATCHED's that starts
        to match, as at a component's first archived decision, is no failure."""
        new = sorted(x for x, path in matched(SUITE).items() if path is None and x not in UNMATCHED)
        self.assertFalse(new, "%s: no tracked file matches %s; correct the glob there, or add it "
                         "to UNMATCHED in this file" % (LIST, ", ".join(new)))


class Refused(Base):
    """Q3, at the import's root: each command refuses, and nothing it could change is changed."""

    def refused(self, m, top, finding):
        # The root's own lines alone: Accepted asks every line, a component's included.
        own = [x for x in patterns(top) if x.split("/")[0] not in ("plugins", "packages", "docs")]
        commit_files(top, {LIST: "\n".join(own) + "\n"}, "the root's own lines")
        shape = Shape(m, "root", top)
        gates, lists = shape.answers(), shape.lists()
        self.assertOldGates(shape, gates)

        def standing():
            return (m.versions(), m.installed.read_bytes(), m.file.read_bytes(), m.calls(),
                    shape.lists())

        before = standing()
        p = m.cutover(top)
        with self.subTest(command="the cutover"):
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)  # make's own, for a line's 1
            self.assertRegex(p.stderr, r"local-marketplace\] Error 1\b")
            self.assertIn("ancestry: refused: " + finding, p.stderr)
            self.assertEqual(standing(), before)
        # the file as the recipe wrote it before it had a guard: it names this import
        m.run(["/usr/bin/python3", "packages/commons/scripts/local-marketplace",
               ".claude-plugin/marketplace.json", str(top), str(m.home / "no-overlay.json"),
               str(m.file)], top, check=True)
        self.assertIn(top.as_uri(), m.file.read_text("utf-8"))
        before = standing()
        p = m.update(top)
        with self.subTest(command="the upgrade"):
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertIn("ancestry: refused: " + finding, p.stderr)
            self.assertEqual(standing(), before)
        self.assertEqual(shape.answers(), gates)
        self.assertEqual(shape.lists(), lists)

    def test_a_lagging_import(self):
        # the old repository went on after the import, and what it made then is installed
        manifest = "plugin/.claude-plugin/plugin.json"
        doc = json.loads(git(ROOT, "show", "%s:%s" % (OLD["session"], manifest)))
        doc["version"] += ".1"
        m = Machine("lagging", later={manifest: json.dumps(doc, indent=2) + "\n"})
        (version, commit), = m.versions()[KEY]
        self.assertEqual(version, doc["version"])
        self.assertNotEqual(commit, OLD["session"])
        self.refused(m, sound_import("lagging/code/suite"), "not-ancestor: " + KEY)

    def test_a_format_1_root_ledger(self):
        m, top = Machine("ledger"), sound_import("ledger/code/suite")
        # its decisions/ folder stays, so the format alone is what the two commands refuse
        commit_files(top, {"DECISIONS.md": LEDGER_1}, "a format-1 ledger")
        self.refused(m, top, "root-ledger: DECISIONS.md")


class NoImport(Base):
    """R45 (row s2-cutover-ancestry-refusal), at the import's root: a repository that holds no
    import.lock at HEAD is no import, and the cutover alone refuses it."""

    def test_a_top_with_no_import_lock_at_head(self):
        m, top = Machine("no-lock"), sound_import("no-lock/code/suite")
        text = (top / "import.lock").read_bytes()
        git(top, "rm", "-q", "--", "import.lock")
        git(top, "commit", "-q", "-m", "no import.lock")
        (top / "import.lock").write_bytes(text)         # the disk's copy is no part of HEAD
        shape = Shape(m, "root", top)

        def standing():
            return (m.versions(), m.installed.read_bytes(), m.file.read_bytes(), m.calls(),
                    shape.lists())

        before = standing()
        p = m.cutover(top)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)      # make's own, for a line's 1
        self.assertRegex(p.stderr, r"local-marketplace\] Error 1\b")
        self.assertIn("ancestry: refused: no-import-lock: %s: " % top, p.stderr)
        self.assertEqual(standing(), before)


class Governed(Base):
    """Q3, in a governed repository on a machine whose import is sound. A plugin is the machine's,
    so one upgrade takes every repository on it: the shapes stand together, and the upgrade runs
    from inside the flow-form one, the one whose file a command run there could read. Each test
    holds the upgrade, then its own shape's gates and bytes."""

    @classmethod
    def setUpClass(cls):
        cls.m = Machine("governed")
        place, earlier = ".claude/agentik/config.yaml", ".agentik/config.yaml"
        old = cls.repository("format-1", {"DECISIONS.md": LEDGER_1, "decisions/log.jsonl": None})
        older = old / ".claude" / "worktrees" / "older"
        git(old, "worktree", "add", "-q", "-b", "older", str(older))
        commit_files(older, {LIST: GATES.replace("RUNBOOK.md\n", "")}, "a list with a line less")
        flow = cls.repository("flow-form", {place: FLOW})
        child, holder = cls.repository("child"), cls.repository("holder")
        cls.rows = cls.m.config / "agentik" / "answers.yaml"
        cls.rows.parent.mkdir()
        cls.rows.write_text("made-up:\n  checkout: %s\n  for:\n    - %s\n" % (holder, child),
                            "utf-8")
        cls.shapes = {p.name: Shape(cls.m, p.name, p) for p in (
            old, flow, cls.repository("flow-form-earlier", {earlier: FLOW}),
            cls.repository("linked", {"part/notes.md": "# notes\n"}, links={
                "CLAUDE.md": "AGENTS.md", "part/CLAUDE.md": "../AGENTS.md"}), child, holder)}
        linked = cls.shapes["linked"]
        cls.by_target = linked.top / "part" / "CLAUDE.md"
        assert cls.by_target not in linked.gated       # no line names it: its target is gated
        linked.gated.append(cls.by_target)
        # the gate's second layer: a list in a folder above the repositories, which names a file
        # beside them and one of the child's
        above = cls.m.home / "code"
        (above / LIST).parent.mkdir()
        (above / LIST).write_text("notes.md\nchild/policy.txt\n", "utf-8")
        cls.shapes["child"].above.append(above / LIST)
        cls.shapes["child"].gated += [above / x for x in (LIST, "notes.md", "child/policy.txt")]
        cls.before = cls.standing()
        cls.ran = cls.upgrade(cls.m, SUITE, flow)
        cls.after = cls.standing()

    @classmethod
    def repository(cls, name, files=None, links=None):
        top = cls.m.home / "code" / name
        top.parent.mkdir(exist_ok=True)
        git(WORK, "init", "-q", "-b", "main", str(top))
        for key, value in (("maintenance.auto", "false"), ("gc.auto", "0")):  # no background repack
            git(top, "config", key, value)
        tree = {LIST: GATES, "AGENTS.md": "# rules\n", "README.md": "# made up\n",
                "RUNBOOK.md": "# steps\n", "policy/house.md": "# policy\n",
                "DECISIONS.md": LEDGER_2, "decisions/log.jsonl": "{}\n"}
        if not links:
            tree["CLAUDE.md"] = "# rules\n"
        tree.update(files or {})
        commit_files(top, {k: v for k, v in tree.items() if v is not None}, "made up", links)
        return top

    @classmethod
    def standing(cls):
        """The answers file, and {a shape: (its lists, the hook's answers, the repository)}."""
        return cls.rows.read_bytes(), {n: (s.lists(), s.answers(), snapshot(s.top))
                                       for n, s in cls.shapes.items()}

    def assertHeld(self, *names):
        self.assertUpgraded(self.m, SUITE, self.ran)
        for name in names:
            with self.subTest(shape=name):
                lists, gates, tree = self.before[1][name]
                lists_now, gates_now, tree_now = self.after[1][name]
                self.assertNoGateLost(self.shapes[name], gates, gates_now)
                self.assertEqual(lists_now, lists)
                self.assertEqual(tree_now, tree)

    def test_a_format_1_ledger(self):
        self.assertHeld("format-1")

    def test_a_flow_form_configuration_file(self):
        """Q5, what is true today: the new copy's strict reader refuses the file by name, line and
        form where it stands at its place, and does not read it at the place before that; the
        gates stand all the same."""
        self.assertHeld("flow-form", "flow-form-earlier")
        reader = str(self.m.copy() / "lib" / "_vendor" / "agentik_core" / "repo_config.py")

        def read(top):
            return self.m.run(["/usr/bin/python3", "-I", reader, str(top)], self.m.home)

        top = self.shapes["flow-form"].top
        p = read(top)
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertIn("%s:1: a flow value" % (top / ".claude" / "agentik" / "config.yaml"),
                      p.stderr)
        p = read(self.shapes["flow-form-earlier"].top)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        doc = json.loads(p.stdout)
        self.assertEqual((doc["path"], doc["role"]), (None, None))

    def test_a_linked_instruction_file(self):
        self.assertHeld("linked")
        top = self.shapes["linked"].top
        self.assertEqual(os.readlink(str(top / "CLAUDE.md")), "AGENTS.md")
        for path in (top / "CLAUDE.md", top / "AGENTS.md", self.by_target):
            self.assertIs(self.after[1]["linked"][1][path], True, path)

    def test_an_answers_file_with_routing_rows(self):
        self.assertHeld("child", "holder")
        self.assertEqual(self.after[0], self.before[0])


class History(unittest.TestCase):
    """Q6: what this file does where the old commits are not here."""

    def clone(self, name, *args):
        top = WORK / name
        source = sound_import(name + "-source", [])
        git(WORK, "clone", "-q", "--sparse", "--no-tags", *args, source.as_uri(), str(top))
        return top

    def run_there(self, top):
        here = top / "tests" / Path(__file__).name
        here.parent.mkdir(exist_ok=True)
        shutil.copyfile(__file__, str(here))
        env = dict(git_env(), TMPDIR=str(WORK), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-m", "unittest", "-v", "tests/" + here.name],
                              cwd=str(top), env=env, timeout=WALL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def test_a_shallow_clone_skips_and_says_so(self):
        top = self.clone("shallow", "--depth", "1")
        self.assertEqual(line(top, "rev-parse", "--is-shallow-repository"), "true")
        p = self.run_there(top)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertRegex(p.stdout, r"(?m)^OK \(skipped=1\)$")
        self.assertIn("a shallow clone holds no old commit", p.stdout)
        self.assertIn(OLD["session"], p.stdout)

    def test_an_unreadable_commit_with_the_history_here_fails(self):
        top = sound_import("unreadable", [])
        path, gone = top / "import.lock", "ab" * 20
        path.write_text(path.read_text("utf-8").replace(OLD["session"], gone), "utf-8")
        p = self.run_there(top)
        # 1 or 5 by the interpreter's version, since no test ran
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertRegex(p.stdout, r"(?m)^Ran 0 tests in ")
        self.assertIn("a commit that cannot be read, and this is no shallow clone: session " + gone,
                      p.stdout)
        self.assertNotIn("skipped", p.stdout)


if __name__ == "__main__":
    unittest.main()
