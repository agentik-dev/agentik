"""land: one landing as one job (packet FW4c; hq design/08 §5 row 5; hq's scripts/land at 9f394ce).

  agentik session gate land <repo> <branch> <sha> <merge-file>      queues this as one gate job
  agentik session gate land --in-job <repo> <branch> <sha> <merge-file>   the job itself
  agentik session gate land --dry-run <repo> <branch> <sha> <merge-file>  the reads alone, here

A bare <repo> is that checkout in ~/code, else the one a folder below; one with a slash is a
path; the cwd never decides. <sha> is a prefix of the commit, never a ref's name. Runs, in
order: the merge message's scan (below), `make check` in the branch's worktree, the tree's scan
there, then the range's scan of `refs/heads/main..<sha>` there,
`git merge --no-ff --commit -F <merge-file> <sha>` in the repo's main checkout,
`git worktree remove`, `git branch -D`. The scans' roads (packet lh1-land-hygiene) are the
worktree's own: the tree's scan is `make hygiene` where its Makefile holds a line that opens
`hygiene:`, else `scripts/hygiene` when present; a range's scan (the branch's, the merge
message's) is `make hygiene-range RANGE=<span>` where a line opens `hygiene-range:`, else
`scripts/hygiene --require-private --commits <span>` when its --help names `--commits`. The
makefile make reads (the first of GNUmakefile, makefile, Makefile there) is read, no recipe run,
to tell; make runs without the caller's MAKEFLAGS, MFLAGS, GNUMAKEFLAGS, MAKEFILES or MAKELEVEL.
Before each make road the same call with `-q` asks whether a recipe would run (it still runs a
recipe line led by `+` or holding `$(MAKE)`): exit 1 goes on; exit 0, "Nothing to be done" or
"is up to date", is red at the scan's step, exit 1, a note saying the target would run no recipe;
any other exit, and the scan's own, is the red line's code, so a line that is no rule after all,
or a makefile that does not parse, is red, never a skipped scan. The note names what ran. Stdout is one line, the verdict, and it comes last:

  land <repo>: ok <sha>, main readied            exit 0
  land <repo>: red <step> exit <code>            exit <code>

Ready (packet land4) runs where the worktree's makefile (make's, as above) has a `stamp` rule; without
one every line and exit is the pin's, a branch behind main red sha. After the worktree's read it
reads `git merge-tree --write-tree` of the head and main, nothing written: main an ancestor of
the head is no merge; a merge with no conflict, or whose every conflict hunk is a derived line, is
made in the worktree; anything else is `red behind exit 1`, nothing written, a note naming each
path. The derived lines (R3): plugin/.claude-plugin/plugin.json's one `"version"` line, a line
opening `Status: version ` in README.md or design/readme/source.md, and any line of
design/readme/rendered.sha256, each taking main's side, the stamp rewriting them (where the
version line conflicts and the branch's version is above main's, `make stamp` is given
`STAMP_VERSION=<the branch's>`, so the landing keeps it: row n610); and the rows of
NICE_TO_HAVE.md's and history/NICE-overflow.md's tables, merged by id (R4): main's rows stand, a
row only the branch added is kept, a row one side removed and the other left is removed, a row
both changed is red behind, a repeated id on any side of a hunk is red behind, and a row the
branch added under an id main has since used takes a number above every id on either side. A
renumbered id is rewritten only in `.md` files the branch added (the head has them, main does
not, and they are in the merged tree), as a whole word; a mention anywhere else, code and tests
included, is listed in the note and left. The renumbering writes only regular files (100644 or
100755) of the merged tree, from its text, never through a link. Then `make stamp
STAMP_BASE=<main as read>`: a non-zero exit is `red stamp exit <code>`, and a line written beyond
the derived kinds (NICE rows moved whole to the overflow aside) `red stamp exit 1`, the paths
named, as is a head that moves during `make stamp` (the branch reset to the head read before, the
note naming the commits' subjects); any red or cut between `make stamp` and its commit restores
the stamp's paths, the index too, and removes a file it added. Then
`scripts/plugin-version-check` where the tree holds it and `plugin/.claude-plugin/plugin.json`
(the script alone is the note `version: skipped`): `red version exit <code>`, before the check.
The job's commits are `<branch>: merge main` and `<branch>: plugin <version>`, each closing with
`Gate-Land: <the sha given, whole>`; a stamp that wrote nothing makes none. A head past the sha
given is taken (R8) only when every commit between is the job's by that trailer, on the
first-parent line, a merge's second parent on main, and the job's steps run again from the sha
given in a temp worktree (removed after) give each one's tree; else red sha, the pin's note. Every
later step takes the readied head. Once the head differs from the sha given, the ok line reads
`ok <sha>, main readied, as <head, whole>, plugin <version>` and a red line ends `, as <head>`,
after every other ending, the head read from the worktree, a cut just after a commit of the
job's included. The check's stop line is read from the log's size just before `make
check`, so a stamp's output never makes an unrun. `--dry-run` queues nothing and writes nothing,
in a job or not: the reads up to merge-tree's, then `ready: ...` lines on stdout and `land <repo>:
dry run, nothing queued`, exit 0; a read that reds prints its land line and exits its code. A
head past the sha given whose trailer chain reads true first prints `ready: <branch> is past
<sha7> by its trailers; the rerun is not run dry`; a chain that reads false is red sha.

A cut that leaves staged paths alone adds to that line: `, staged paths left on main`. A red
check adds `, unrun lock|load|wall` (packet gl1, R5, as review 1 amended it) only when all three
hold: the last line of its output that opens `bounded: ` is `bounded: stop: lock`, `... load` or
`... wall`; every non-empty line after it is make's own, opening `make: *** ` or
`make[<n>]: *** `; and make's first `*** [...] Error <n>` line after it carries the code
`scripts/bounded` exits with for that stop, 2 for lock and load, 124 for the wall (no such line,
no unrun). Then `scripts/bounded` refused the check or cut it at its wall, so it did not run to
its end. Anything else is a plain red: a stop line in a failing test's captured output, a stop
line with any other line after it, `bounded: nested stop: <why>` (an inner bound's). The code on the
line is the step's, make's own. The check writes to this run's stderr as at the pin, and the
lines are read from the job's own log (`main`'s `log`, the file that stderr is, by device and
inode), from where the check began, its last 64 KiB, a first line the 64 KiB cut not read; with
no such log the line is the pin's. A
tree scanned with no range road (no `hygiene-range:` line, and a `scripts/hygiene` that predates
`--commits`, its --help failing or not naming the flag, or none) is scanned alone: a note says
so, and the ok line ends `, range not scanned`. The steps'
own output and these notes go to stderr. In the job both streams reach the job's log, so the
verdict is the job's last line before the gate's own; `gate land` prints that line on its stdout
and exits the job's code (`gate wait --strict`'s). A job's cwd is its repo.

The steps: usage, repo (not the top of a main checkout), merge-file (not readable; line 1 not
`Merge <branch>: ` then a non-space character, or a line 2 that is not blank), main (not checked
out; a merge, cherry-pick, revert or rebase under way there; any staged path, a `git add -N` too; a
dirty path the merge touches; a file the merge would write that main does not track, ignored or
not, or a directory there holding one), worktree (the branch has none of its own, or it is locked,
or another worktree git lists, the main checkout included, sits under it, a parent of its directory
being this worktree by device and inode, clean or dirty, which `worktree remove` would take, or
dirty so a check there would not prove the sha, or its .venv is neither a link nor absent), sha
(not the branch's head, or already on main, or behind main: the merge would make a tree other than
<sha>'s, so the check would not run on what main would hold; merge main into the branch and land
its new head), merge-file again (when the worktree has a range road, the merge commit is
made as a dangling object, `git commit-tree <tree> -p <main as read> -p <sha> -F <merge-file>`, its
stderr to the log, and the range's scan of `<sha>..<it>` scans its message
in the worktree, a non-zero exit red merge-file with the scan's code; no ref is written), check,
hygiene, merge (a conflict, read before the check, and read again after it; or git merge's own
red), remove, branch (its sha is not on main, or it has moved), cut. After the check, before the
merge, the nested worktrees, main's lead and the merge file's text and scan are read again with
main and the worktree, since the check takes minutes; then main is read once more, and one that
moved since the commit every merged-tree read was given is red sha, so nothing that takes time runs
between the last read of main and the merge. Usage reports 2; a refusal of this script's own
reports 1; a step that ran reports that step's code; any other error reports 1 at the step reached,
its reason on stderr.

A red before the merge leaves main unchanged. A `merge` red almost always does too: `git
merge-tree` reads a conflict before the merge begins, one only git merge finds is aborted, never
resolved, and git's exit is confirmed by HEAD, its second parent and no MERGE_HEAD. The exception
is a `git merge` killed after its commit, in post-merge: its code is the line's, the merge stands,
and the note says so. Only this run's merge is ever aborted; when the abort itself fails, the note
says so and the half merge reads `red main` on a retry. A `remove` or `branch` red comes after the
merge, so main has moved and the merge stands, with a non-zero exit all the same: the note says so.

A cut is the gate's wall: gate.py sends SIGTERM to the job's group, SIGKILL 5 s later, and reports
124 whatever the job exits. On that SIGTERM this run's merge is aborted, `red cut exit 124` is the
line and 124 the exit; a cut after the merge's commit leaves it standing, and the note says so.
The abort takes back only the merge: with HEAD moved, or the index holding anything beyond the
merge's result, such as a sitting's `git add` during a hook, nothing is reset, the line says so,
and a retry reads a loud `red main`. So does a hard kill past the grace, by its half state.

Main's dirt is scoped (§5): a sitting's charter edits live in the same checkout, so an unstaged or
untracked path lands beside the merge unless the merge touches it. The paths touched are the
difference from main to the tree `git merge-tree --write-tree` makes (git 2.38), which reads
merge's config and touches neither index nor worktree: a rename counts both its paths, a
directory-rename target counts. Anything staged is red before the check, since git merge refuses
it whatever it touches. Main and the worktree are read again after the check, since the check takes
minutes. An untracked
`.venv` symlink at the worktree's top is no dirt either: it stays for the check, and only the link
goes, after those reads pass, before `worktree remove`, which would refuse it. Publishing is not
here: that stays with the orchestrator.

Settle (row s2-live-wiring-settle-landing). Before main's first read, `refs` is red where
`<git-common-dir>/refs`, `refs/heads` or `refs/heads/main` is a symbolic link (R6; read again
before each settle and before the merge). After the merge file's scan and before `check`, the
step `settle` runs agentik_core's settle on `<main as read>..<sha>`, main given by its commit
id, as its own isolated script (this package imports the standard library alone): exit 1 is
`red settle exit 1`, each `settle: refused:` line in the note; any other exit, or an accept
naming no tree, is `red settle exit 2` (fail closed); main is unchanged and no check runs (R3).
Where main moved during the check, settle runs again on the main read after it. After the
merge, main's tree must be the tree settle screened (`settle: tree <id>`), else `red
settle-tree exit 1`, the note naming both trees, and this run's merge is taken back by `git
reset --merge` only where HEAD is still that merge and nothing is staged beyond it (R4). Every
git call of the landing's, and every script it starts, runs in `sanitized_git_env`'s
environment, as settle's reads do: GIT_NO_REPLACE_OBJECTS=1 and GIT_GRAFT_FILE naming an empty
file, so no `refs/replace` entry and no `info/grafts` line stands in for the commit merged or its
parents (review 1, B2 and note 1), and no GIT_REPLACE_REF_BASE, GIT_OBJECT_DIRECTORY or
GIT_ALTERNATE_OBJECT_DIRECTORIES (the owner's ruling on update 19, Part 1.2). Nothing writes
this process's environment: each child's is built from it.

Placed (row s2aa-gate-checkout). Once main is read, the seam's `place` says where the sha is
judged: in the branch's worktree, as above, or in a checkout made from the sha with main pinned at
the commit just read. There the merge message's two scans, the check and both scans of the tree
and the range run in that one checkout, each scan and each process it starts in the seam's
`scan_env`; a kept check saves the check alone. The merge commit the message's scan reads is still
made in the repo. A checkout that cannot be made is `red checkout`, main unchanged. So is one that
a step changed, exit 1 with what differs: after each of the five that run the commit's own code it
is read again (`unchanged`), so what is judged stays what was made, and the range is named by the
pinned commit's id, never by the ref. It is removed after the message's second scan, or at the red
or the cut that comes before.
"""

import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from . import process
from .launch import find_checkout

USAGE = "usage: agentik session gate land <repo> <branch> <sha> <merge-file>"
DEVNULL = subprocess.DEVNULL
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
MAIN = "refs/heads/main"   # the landing branch's ref (F4)
MAIN_NAME = "main"         # and its short name (F4)
CUT = 124    # gate.py's code for its wall: SIGTERM to the job's group, SIGKILL at 5 s
STATUS = ("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
NO_FSMONITOR = ("-c", "core.fsmonitor=false")   # a dirt read trusts no hook (brief 3, R2)
# The last pair: git takes a bare repository only where it is named, so a folder with one's shape
# that a commit brought is no repository, and its config is not read (`own_git_dir`).
GIT_SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "-c", "safe.bareRepository=explicit")
STOPS = {b"bounded: stop: " + why.encode(): why for why in ("lock", "load", "wall")}  # gl1 R5
CODES = {"lock": 2, "load": 2, "wall": 124}   # scripts/bounded's exit for each stop (gl1 R5)
BOUNDED = b"bounded: "
TAIL = 64 * 1024    # the most of the job's log a red check's stop line is looked for in
TRAILER = "Gate-Land: "
MANIFEST = "plugin/.claude-plugin/plugin.json"
VERSION_CHECK = "scripts/plugin-version-check"
STATUS_FILES = ("README.md", "design/readme/source.md")
STATUS_LINE = "Status: version "
SIDECAR = "design/readme/rendered.sha256"
NICE_FILES = ("NICE_TO_HAVE.md", "history/NICE-overflow.md")
DERIVED = (MANIFEST,) + STATUS_FILES + (SIDECAR,) + NICE_FILES   # land4 R3's files
REGULAR = ("100644", "100755")    # the modes the job writes (review 1, F1 to F3)
# s2-live-wiring-settle-landing R4: every git call of the landing reads objects as they are, as
# settle reads them: no `refs/replace` entry stands in for the commit merged.
NO_REPLACE = "GIT_NO_REPLACE_OBJECTS"
GRAFTS = "GIT_GRAFT_FILE"   # review 1, B2: settle's reads take no grafts, so none of ours do
REPLACE_BASE = "GIT_REPLACE_REF_BASE"
# s2-gate-graft-advice R1: git prints its graft advice wherever a graft file opens, /dev/null
# among them; from 2.46 on GIT_ADVICE=0 quiets it. No object git reads changes, so not PINNED.
ADVICE = "GIT_ADVICE"
# Update 19, Part 1.2 (a): the names that point git at other objects or other replace refs.
SCRUBBED = (REPLACE_BASE, "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES")
TREE_LINE = "settle: tree "      # settle's line naming the tree it screened (R1)
REFUSED_LINE = "settle: refused: "
_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
LAST_NUMBER = re.compile(r"^(.*?)(0|[1-9][0-9]*)$")     # scripts/stamp's (n621)
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
                    r"(?:-(%s(?:\.%s)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?" % (_ID, _ID))


@dataclass
class LandState:
    dispatching: bool = False
    reached: str = "usage"
    stands: str = ""
    left: str = ""
    unscanned: str = ""
    readied: str = ""
    plugin: str = ""
    kept: str = ""


_current: ContextVar = ContextVar("landing", default=None)


def _state() -> LandState:
    # Standalone helpers also work outside a CLI invocation.
    state = _current.get()
    if state is None:
        state = LandState()
        _current.set(state)
    return state


@contextmanager
def job_state(state):
    """A separate verdict for each entry, including nested calls from a check."""
    token = _current.set(state)
    try:
        yield state
    finally:
        _current.reset(token)


@contextmanager
def operation(factory):
    """Share the CLI verdict with its one call. Direct and nested calls start fresh."""
    state = _current.get()
    if type(state) is factory and state.dispatching:
        state.dispatching = False
        yield state
    else:
        with job_state(factory()) as state:
            yield state


@contextmanager
def cli_environment():
    """Restore the caller's environment, streams and signal handler on every exit."""
    with ExitStack() as stack:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stack.callback(stream.reconfigure, errors=stream.errors)
                stream.reconfigure(errors="backslashreplace")
        previous = signal.signal(signal.SIGTERM, on_cut)
        stack.callback(signal.signal, signal.SIGTERM, previous)
        for name in DROPPED:
            value = os.environ.pop(name, None)
            if value is not None:
                stack.callback(os.environ.__setitem__, name, value)
        yield


class Red(Exception):
    def __init__(self, step, code=1, note="", unrun=""):
        super().__init__(step)
        self.step, self.code, self.note, self.unrun = step, code, note, unrun


def on_cut(signum, frame):
    """One cut. What follows is its cleanup, and the cleanup's own children inherit the ignore."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Red("cut", CUT)


def note(text):
    print("land-step: " + text, file=sys.stderr, flush=True)


def at(step):
    _state().reached = step


def git_config_env(name):
    """Whether `name` is one of git's inherited config variables (hq ADR 154, ss1 R5)."""
    return name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS") \
        or (name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
            and name.rsplit("_", 1)[-1].isascii() and name.rsplit("_", 1)[-1].isdigit())


def sanitized_git_env(env, keep=None):
    """The one git rule of every gate job's children (the owner's ruling on update 19, Part
    1.2 (a)): `env` less git's inherited config variables (`git_config_env`) and `SCRUBBED`'s
    names, then `keep`'s pairs (the push barrier's, as its caller reads them: session's
    `land.barrier_pairs`), with GIT_NO_REPLACE_OBJECTS=1 and GIT_GRAFT_FILE /dev/null, and
    GIT_ADVICE=0, since git prints its graft advice wherever a graft file opens, /dev/null
    among them (s2-gate-graft-advice R1). A new mapping; `env` is never written."""
    out = {k: v for k, v in env.items() if not git_config_env(k) and k not in SCRUBBED}
    out.update(keep or {})
    out[NO_REPLACE] = "1"
    out[GRAFTS] = os.devnull
    out[ADVICE] = "0"
    return out


def git_env(env=None):
    """The environment of a git call of the landing's, or a script it starts:
    `sanitized_git_env` of `env` (os.environ where None), its git config pairs kept, since a
    gate job's environment holds the push barrier's alone (`gate.grant_env`), and a caller's
    `env` was built by the same rule (session's `land.check_env`)."""
    base = os.environ if env is None else env
    return sanitized_git_env(base, {k: v for k, v in base.items() if git_config_env(k)})


def _repository_shape(folder):
    """Whether git may take `folder` itself for a repository, by the names it looks for."""
    def there(name):
        return os.path.lexists(os.path.join(folder, name))
    return there("HEAD") and (there("commondir") or there("objects") and there("refs"))


class CheckoutCommon(str):
    """An owned non-bare checkout's separate metadata, selected before its job was queued.

    Keep the identity with this path through the job's Git reads. A plain path never
    has this meaning, including one supplied on a job's command line.
    """

    def __new__(cls, path, key):
        common = super().__new__(cls, path)
        common.key = key
        return common

    def matches(self):
        try:
            st = os.lstat(self)
            return self == os.path.realpath(self) and _owned_repository(self) \
                and not os.path.lexists(os.path.join(self, "commondir")) \
                and self.key == "%s:%s" % (st.st_dev, st.st_ino)
        except OSError:
            return False


def own_git_dir(folder):
    """`--git-dir` with `folder`, as a tuple for git's command line, where `folder` is itself a
    repository that this user owns, as a bare one or a git folder kept apart from its checkout;
    else (). Git takes no such folder unnamed under `safe.bareRepository=explicit`. () too for one
    with a repository in a folder above it, since a commit there may have brought it, and git
    then refuses it; but where the one above is a `.git` file beside `folder` that leads to it,
    it is that checkout's own. A named repository has no owner check of git's, so the owner is
    read here. Separate metadata verified through its checkout is named by identity alone."""
    if isinstance(folder, CheckoutCommon):
        if not folder.matches():
            raise OSError("the selected checkout's common directory changed: " + folder)
        return ("--git-dir=" + folder,)
    real = os.path.realpath(folder)
    if not _owned_repository(real) or _enclosed(folder, real):
        return ()
    return ("--git-dir=" + real,)


def _owned_repository(real):
    try:
        return _repository_shape(real) and not os.path.lexists(os.path.join(real, ".git")) \
            and os.lstat(real).st_uid == os.getuid()
    except OSError:
        return False


def _enclosed(folder, real):
    for at_ in {os.path.abspath(folder), real}:
        beside = os.path.dirname(at_)
        while at_ != os.path.dirname(at_):
            at_ = os.path.dirname(at_)
            dot = os.path.join(at_, ".git")
            if _repository_shape(at_) \
                    or os.path.lexists(dot) and not (at_ == beside and _leads_to(dot, real)):
                return True
    return False


def enclosed_bare_error(folder, error):
    """Explain this refusal only when naming an owned source failed the ancestor check."""
    real = os.path.realpath(folder)
    if "cannot use bare repository" in error and "safe.bareRepository" in error \
            and _owned_repository(real) and _enclosed(folder, real):
        return "an enclosing repository prevents using this bare source: " + error
    return error


def _leads_to(dot, real):
    """Whether the `.git` file `dot` names the folder whose real path is `real`."""
    if os.path.islink(dot) or not os.path.isfile(dot):
        return False
    try:
        with open(dot, "rb") as fh:
            key, _, named = os.fsdecode(fh.read(8192)).partition("gitdir:")
    except OSError:
        return False
    named = named.strip()
    return not key and bool(named) and "\0" not in named \
        and os.path.realpath(os.path.join(os.path.dirname(dot), named)) == real


def read(cwd, *args, env=None):
    """A git read: (exit, stdout), its stderr kept out of the way. A `cwd` that is itself a
    repository is named (`own_git_dir`)."""
    p = subprocess.run(("git",) + GIT_SAFE + own_git_dir(cwd) + args, cwd=cwd, stdin=DEVNULL,
                       stdout=subprocess.PIPE, stderr=DEVNULL, universal_newlines=True,
                       env=git_env(env))
    return p.returncode, p.stdout.strip()


def read_z(cwd, *args):
    """A NUL-separated git read, unquoted and unstripped: (exit, fields)."""
    p = subprocess.run(("git",) + GIT_SAFE + args, cwd=cwd, stdin=DEVNULL, stdout=subprocess.PIPE,
                       stderr=DEVNULL, env=git_env())
    return p.returncode, [os.fsdecode(f) for f in p.stdout.split(b"\0") if f]


def run(cwd, *argv, env=None):
    """A step: its output on stderr, its exit a plain number (a signal reads 128 + n)."""
    if argv[:1] == ("git",):
        argv = ("git",) + GIT_SAFE + argv[1:]
    env = git_env(env)    # a script started reads objects as git's own calls do (note 1)
    sys.stderr.flush()
    try:
        child = subprocess.Popen(argv, cwd=cwd, stdin=DEVNULL, stdout=sys.stderr, stderr=sys.stderr,
                                 env=env)
    except FileNotFoundError:
        return 127
    except PermissionError:
        return 126
    try:
        code = child.wait()
    except Red:
        settle(child)
        raise
    return process.exit_status(code)


def log_size(log):
    """The job's log's size when `log` is the file this run's stderr is, by device and
    inode; else None, and no stop line is read."""
    if not log:
        return None
    try:
        sys.stderr.flush()
        mine, there = os.fstat(sys.stderr.fileno()), os.stat(log)
    except (OSError, ValueError):
        return None
    if (mine.st_dev, mine.st_ino) != (there.st_dev, there.st_ino):
        return None
    return there.st_size


def tail_lines(log, begin):
    """The log's lines from `begin`, its last TAIL bytes at most, as bytes, or None. A first
    line the TAIL cut is not read: when the TAIL starts past `begin`, the byte before it is
    read too, and the first line is dropped only when that byte is not a newline (review 1,
    F3: a line that opens the TAIL is whole)."""
    try:
        with open(log, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            at = max(begin, size - TAIL)
            edge = at > begin
            fh.seek(at - edge)
            data = fh.read(size - at + edge)
    except (OSError, ValueError, TypeError):
        return None
    if edge:
        cut = data[:1] != b"\n"
        data = data[1:]
    lines = data.split(b"\n")
    return lines[1:] if edge and cut else lines


def make_says(line):
    """What make's own error line says after its `make: *** ` or `make[<n>]: *** `; else None."""
    if line.startswith(b"make: *** "):
        return line[len(b"make: *** "):]
    head, sep, rest = line.partition(b"]: *** ")
    return rest if sep and head.startswith(b"make[") and head[5:].isdigit() else None


def make_error(said):
    """The <n> of make's `[<target>] Error <n>`, or None."""
    head, sep, n = said.rpartition(b"] Error ")
    return int(n) if sep and said.startswith(b"[") and n.isdigit() else None


def refused(log, begin):
    """`lock`, `load` or `wall` when scripts/bounded stopped the check, else "" (gl1 R5): the
    last line from `begin` that opens `bounded: ` is that stop's line, every non-empty line
    after it is make's own, and make's first `Error <n>` after it is the stop's code."""
    lines = tail_lines(log, begin) or []
    at = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].startswith(BOUNDED)), None)
    why = STOPS.get(lines[at], "") if at is not None else ""
    said = [make_says(x) for x in lines[at + 1:] if x] if why else [None]
    if None in said:
        return ""
    codes = [n for n in map(make_error, said) if n is not None]
    return why if codes and codes[0] == CODES[why] else ""


def settle(child):
    """A cut reached the group, so the child has its signal: give it a second to clean up its
    locks, and only then push. The grace is 5 s and the abort has to fit in it, so the wait after
    the kill is bounded at 2 s too (F14): a child still there is noted and left."""
    for push in (child.terminate, child.kill):
        try:
            child.wait(1)
            return
        except subprocess.TimeoutExpired:
            push()
    try:
        child.wait(2)
    except subprocess.TimeoutExpired:
        note("cut: pid %d still runs 2 s after its kill; not waited for" % child.pid)


def worktrees(repo):
    """`git worktree list`'s blocks as dicts, the main checkout first; Red when repo is not it."""
    if not os.path.isdir(repo):
        raise Red("repo", note="no such directory: " + repo)
    # -z: each line ends in a NUL and a block in an empty one, so a newline in a path is a path's.
    p = subprocess.run(("git",) + GIT_SAFE + own_git_dir(repo)
                       + ("worktree", "list", "--porcelain", "-z"), cwd=repo,
                       stdin=DEVNULL, stdout=subprocess.PIPE, stderr=DEVNULL, env=git_env())
    if p.returncode != 0:
        raise Red("repo", note="not a git repo: " + repo)
    blocks, fields = [], {}
    for line in [os.fsdecode(f) for f in p.stdout.split(b"\0")] + [""]:
        if line:
            key, _, value = line.partition(" ")
            fields[key] = value
        elif fields:
            blocks.append(fields)
            fields = {}
    top = blocks[0].get("worktree", "") if blocks else ""
    if not top or "bare" in blocks[0] or os.path.realpath(top) != os.path.realpath(repo):
        raise Red("repo", note="the main checkout is %s, not %s" % (top or "unknown", repo))
    return blocks


def intent_to_add(repo):
    """`git add -N`'s paths: status writes them ` A`, or ` R` and ` C` once it pairs them, and
    diff --cached never sees them."""
    code, fields = read_z(repo, *STATUS, "-z")
    paths, rest = [], iter(fields)
    for entry in rest:
        if entry[:2] in (" A", " R", " C"):
            paths.append(entry[3:])
        if "R" in entry[:2] or "C" in entry[:2]:
            next(rest, "")
    return code, paths


def staged(repo):
    """Each path git merge would refuse as staged: (exit, paths)."""
    code, paths = read_z(repo, "diff", "--cached", "--name-only", "-z", "--ignore-submodules=none")
    ita_code, ita = intent_to_add(repo)
    return code or ita_code, paths + ita


def require_main(repo):
    """Main checked out with nothing under way on it, or Red with nothing changed."""
    for name in IN_PROGRESS:
        code, path = read(repo, "rev-parse", "--git-path", name)
        if code != 0 or os.path.lexists(os.path.join(repo, path)):
            raise Red("main", note="%s on the main checkout: someone's work is under way" % name)
    code, head = read(repo, "symbolic-ref", "-q", "--short", "HEAD")
    if code != 0 or head != MAIN_NAME:
        raise Red("main", note="the main checkout is on %s, not main" % (head or "a detached HEAD"))
    # git merge refuses any staged path, so it would only say so after the whole check.
    code, paths = staged(repo)
    if code != 0 or paths:
        raise Red("main", note="staged on main:\n" + "\n".join(paths))


def dirty_paths(repo):
    """Each dirty or untracked path of the main checkout, a rename's or copy's two paths both."""
    code, fields = read_z(repo, *STATUS, "-z")
    if code != 0:
        raise Red("main", note="cannot read the main checkout's status")
    paths, rest = [], iter(fields)
    for entry in rest:
        paths.append(entry[3:])
        if "R" in entry[:2] or "C" in entry[:2]:
            paths.append(next(rest, ""))
    return [path for path in paths if path]


def overlaps(a, b):
    """The same path, or one a directory holding the other."""
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def merge_result(repo, ours, full):
    """What the merge would make, by the same machinery and config as `git merge`: (exit, tree,
    conflicted paths); 0 is clean, 1 a conflict, anything else a failure. It writes objects only,
    never the index or the worktree, and needs git 2.38."""
    code, fields = read_z(repo, "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z",
                          ours, full)
    return code, (fields[0] if fields else ""), fields[1:]


def require_no_overlap(repo, full, branch):
    """(main, the merged tree), main read first: a merge that would not conflict, that makes
    <sha>'s own tree, whose paths
    hold no dirty path and no untracked file on the main checkout, or Red with nothing changed.
    The paths are the difference from main to the merge's own tree, so a directory-rename target
    counts; --no-renames lists a rename as its delete and its add, so both its paths do."""
    code, ours = read(repo, "rev-parse", "--verify", "-q", MAIN + "^{commit}")
    if code != 0:
        raise Red("main", note="cannot read " + MAIN)
    # Every read below is of that commit, never the ref's name: one main, whatever the ref does.
    code, tree, conflicted = merge_result(repo, ours, full)
    if code == 1:
        raise Red("merge", 1, "the merge would conflict, nothing begun:\n" + "\n".join(conflicted))
    if code != 0 or not tree:
        raise Red("merge", code or 1, "git merge-tree exit %d: it reads no merge (git 2.38 or later "
                  "is needed; unrelated histories refuse here as in git merge)" % code)
    # The check runs on <sha>'s tree: a merge making any other tree lands what no check ran on.
    own_code, own = read(repo, "rev-parse", "--verify", "-q", full + "^{tree}")
    if own_code != 0 or tree != own:
        _, log = read(repo, "log", "--oneline", "%s..%s" % (full, ours))
        raise Red("sha", note="main holds what %s does not, so the check would not run on the tree "
                  "main would hold:\n%s\nmerge main into %s, land its new head"
                  % (full, log, branch))
    code, touched = read_z(repo, "diff", "--name-only", "-z", "--no-renames", ours, tree)
    if code != 0:
        raise Red("main", note="cannot read the paths the merge touches")
    hit = sorted({d for d in dirty_paths(repo) if any(overlaps(d, t) for t in touched)})
    if hit:
        raise Red("main", note="dirty on main and touched by the merge:\n" + "\n".join(hit))
    # Status never lists an ignored file, and the merge would overwrite it.
    code, written = read_z(repo, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=d",
                           ours, tree)
    tree_code, tracked = read_z(repo, "ls-tree", "-r", "-z", "--name-only", ours)
    if code != 0 or tree_code != 0:
        raise Red("main", note="cannot read the paths the merge writes")
    tracked = set(tracked)
    hit = sorted(path for path in written if stands_untracked(repo, path, tracked))
    if hit:
        raise Red("main", note="on main, untracked, and written by the merge:\n" + "\n".join(hit))
    return ours, tree


def require_refs(repo):
    """R6 (G-B3): no symbolic link at `<git-common-dir>/refs`, `refs/heads` or
    `refs/heads/main`, where a link would let a ref write land outside the repository; a packed
    main with no loose file is no link. lstat only."""
    code, common = read(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0 or not common:
        raise Red("refs", note="cannot read the common git directory of " + repo)
    for rel in ("refs", "refs/heads", MAIN):
        if os.path.islink(os.path.join(common, rel)):
            raise Red("refs", note="%s in %s is a symbolic link" % (rel, common))


def settle_script():
    """settle.py's path: beside this package in a vendored bundle (`agentik_core` next to
    `agentik_runner`), else in the source tree (`commons/lib/agentik_core`); None where neither
    holds it."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in (os.path.join(here, "agentik_core", "settle.py"),
                 os.path.join(os.path.dirname(here), "commons", "lib", "agentik_core",
                              "settle.py")):
        if os.path.isfile(path):
            return path
    return None


def screen_verdict(repo, tip, base):
    """settle on `<base>..<tip>` in `repo`, `base` a commit id: (exit, the tree its tree line
    names or "", its stdout's lines). This package imports the standard library alone, so
    settle runs as its own script, isolated (-I), its stderr to this run's."""
    script = settle_script()
    if not script:
        return 2, "", ["settle: error: no settle.py beside the runner"]
    sys.stderr.flush()
    p = subprocess.run((sys.executable or "/usr/bin/python3", "-I", script, repo, tip,
                        "--base", base), cwd=repo, stdin=DEVNULL, stdout=subprocess.PIPE,
                       stderr=sys.stderr, env=git_env())
    lines = p.stdout.decode("utf-8", "backslashreplace").splitlines()
    tree = next((ln[len(TREE_LINE):].strip() for ln in lines if ln.startswith(TREE_LINE)), "")
    return p.returncode, tree, lines


def is_oid(text):
    return isinstance(text, str) and len(text) in (40, 64) and not text.strip("0123456789abcdef")


def require_settle(repo, tip, base):
    """R3: settle's accept of `<base>..<tip>` and the tree it screened. Exit 1 is red `settle`,
    exit 1, its `settle: refused:` lines the note; anything else that is no accept naming a
    tree is red `settle`, exit 2 (fail closed)."""
    require_refs(repo)
    code, tree, lines = screen_verdict(repo, tip, base)
    if code == 0 and is_oid(tree):
        for line in lines:
            note(line)
        return tree
    refused = [ln for ln in lines if ln.startswith(REFUSED_LINE)]
    if code == 1 and refused:
        raise Red("settle", 1, "\n".join(refused))
    shown = "\n".join(lines) or "no output"
    if code == 0:
        raise Red("settle", 2, "settle exited 0 and named no tree:\n" + shown)
    raise Red("settle", 2, "settle exit %d, so nothing is screened (fail closed):\n%s"
              % (code, shown))


def take_back(repo, before, merged):
    """R4: this run's merge `merged` taken back to `before` as `abort_merge` takes a merge
    back, and only where HEAD is still that commit with nothing staged beyond it: `git reset
    --merge`, which keeps a sitting's unstaged edit the merge did not touch. What the note
    says."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if read(repo, "rev-parse", "-q", "--verify", "HEAD")[1] != merged:
        return "HEAD is no longer this run's merge %s, so it is not taken back" % merged
    code, paths = staged(repo)
    if code != 0 or paths or merge_head(repo):
        if paths:
            leave(paths)
        return "the index holds more than the merge %s, so it is not taken back" % merged
    code = run(repo, "git", "reset", "-q", "--merge", before)
    if code != 0 or read(repo, "rev-parse", "-q", "--verify", "HEAD")[1] != before:
        return "git reset --merge %s exit %d: the merge %s stands, by hand from here" \
            % (before, code, merged)
    _state().stands = ""
    return "this run's merge %s is taken back: main at %s again" % (merged, before)


def require_settled_tree(repo, before, merged, screened):
    """R4: main's new tree, HEAD^{tree} in the main checkout, is the tree settle screened;
    else this run's merge is taken back and the landing is red `settle-tree`."""
    code, now = read(repo, "rev-parse", "--verify", "-q", "HEAD^{tree}")
    if code == 0 and now == screened:
        return
    why = "main's new tree %s is not %s, the tree settle screened" % (now or "(unread)", screened)
    raise Red("settle-tree", 1, why + "; " + take_back(repo, before, merged))


def require_main_unmoved(repo, ours, full, branch):
    """Main is still the commit the last merged-tree read began from: anything that took time
    since, the message's scan above all, cannot have slipped a commit under the merge."""
    _, now = read(repo, "rev-parse", "--verify", "-q", MAIN + "^{commit}")
    if now != ours:
        _, log = read(repo, "log", "--oneline", "%s..%s" % (ours, MAIN))
        raise Red("sha", note="main moved from %s to %s during the last reads, so the merge would "
                  "hold what no check ran on:\n%s\nmerge main into %s, land its new head"
                  % (ours, now or "nothing", log, branch))


def stands_untracked(repo, path, tracked):
    """`path`, or a file or link where it needs a directory, is on disk and not tracked at main;
    a directory stands only if it holds a path not tracked at main, since git replaces the rest."""
    parts = path.split("/")
    for n in range(1, len(parts) + 1):
        here = "/".join(parts[:n])
        whole = os.path.join(repo, here)
        if not os.path.lexists(whole):
            return False
        if os.path.islink(whole) or not os.path.isdir(whole):
            return here not in tracked
        if n == len(parts):
            return holds_untracked(repo, whole, tracked)
    return False


def holds_untracked(repo, directory, tracked):
    """A file or link somewhere under `directory` that is not tracked at main; an empty directory
    holds none."""
    for where, dirs, files in os.walk(directory):
        links = [d for d in dirs if os.path.islink(os.path.join(where, d))]
        for name in files + links:
            if os.path.relpath(os.path.join(where, name), repo) not in tracked:
                return True
    return False


def require_worktree(blocks, branch):
    """The branch's own linked worktree, unlocked and clean, so a check there proves the sha and
    `worktree remove` will take it: a path, or Red."""
    ref = "refs/heads/" + branch
    for block in blocks[1:]:
        if block.get("branch") == ref and os.path.isdir(block["worktree"]):
            tree = block["worktree"]
            if "locked" in block:
                raise Red("worktree", note="%s is locked" % tree)
            inside = nested(blocks, block, tree)
            if inside:
                raise Red("worktree", note="%s holds other worktrees, which `worktree remove` "
                          "would take with it:\n%s" % (tree, "\n".join(inside)))
            venv = os.path.join(tree, ".venv")
            if os.path.lexists(venv) and not os.path.islink(venv):
                raise Red("worktree", note="%s is neither a link nor absent" % venv)
            dirt = worktree_dirt(tree)
            if dirt:
                raise Red("worktree", note="%s is not clean:\n%s" % (tree, "\n".join(dirt)))
            return tree
    raise Red("worktree", note="no linked worktree has %s checked out" % branch)


def under(path, tree):
    """A parent of `path` is the directory `tree`, by device and inode: a case variant or a link
    in either spelling is the same directory, and a sibling such as `<tree>-2` is not."""
    parent, here = os.path.dirname(os.path.realpath(path)), None
    while parent != here:
        try:
            if os.path.samefile(parent, tree):
                return True
        except OSError:
            pass
        parent, here = os.path.dirname(parent), parent
    return False


def nested(blocks, own, tree):
    """Each other worktree git lists, the main checkout included, whose directory is under `tree`,
    its status lines below it or `clean`: `worktree remove` would take it, and a main checkout's
    files with it. A sibling never counts; a clone git does not list is not read."""
    found = []
    for block in blocks:
        path = block.get("worktree", "")
        if block is own or not path or not os.path.isdir(path) or not under(path, tree):
            continue
        p = subprocess.run(("git",) + GIT_SAFE + STATUS, cwd=path, stdin=DEVNULL,
                           stdout=subprocess.PIPE, stderr=DEVNULL, universal_newlines=True,
                           errors="replace", env=git_env())
        lines = p.stdout.splitlines()
        if p.returncode != 0:
            found.append("%s: its status cannot be read" % path)
        else:
            held = "\n".join(["holds"] + ["  " + line for line in lines])
            found.append("%s: %s" % (path, held if lines else "clean"))
    return found


def require_merge_text(message, branch):
    """Line 1 is `Merge <branch>: ` then a non-space character; line 2, when there is one, is
    blank. Read again after the check, since the file can change while it runs."""
    try:
        with open(message, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as err:
        raise Red("merge-file", note="cannot read %s: %s" % (message, err))
    if not text.strip():
        raise Red("merge-file", note="%s is blank" % message)
    lines = text.split("\n")
    head = "Merge %s: " % branch
    if not lines[0].startswith(head) or not lines[0][len(head):][:1].strip():
        raise Red("merge-file", note="line 1 of %s is not `%s` and its text: %s"
                  % (message, head, lines[0]))
    if len(lines) > 1 and lines[1].strip():
        raise Red("merge-file", note="line 2 of %s is not blank: %s" % (message, lines[1]))


def scan_message(repo, tree, full, ours, merged, message, env=None):
    """The merge's message through the worktree's range scan (lh1 R2), when it has one: the
    merge commit made as a dangling object, scanned as the range <sha>..<that commit>. It writes
    one object and no ref, and touches neither main's index nor its files. `env` is the scans' in a
    checkout (`place`), None in place, here and in each function below that takes it."""
    scan = range_scan(tree, env)
    if scan is None:
        return
    # Its stderr goes to the log: an unset identity or a NUL in the file reads its own reason.
    sys.stderr.flush()
    p = subprocess.run(("git",) + GIT_SAFE + ("commit-tree", merged, "-p", ours, "-p", full, "-F",
                       message), cwd=repo, stdin=DEVNULL, stdout=subprocess.PIPE, stderr=sys.stderr,
                       universal_newlines=True, env=git_env())
    code, commit = p.returncode, p.stdout.strip()
    if code != 0 or not commit:
        raise Red("merge-file", note="git commit-tree exit %d: no merge commit to scan; its "
                  "reason is above" % code)
    span = "%s..%s" % (full, commit)
    shown, argv, env = scan(span)
    note("merge-file: %s in %s" % (shown, tree))
    code = run_scan(tree, "merge-file", argv, env)
    if code != 0:
        raise Red("merge-file", code, "%s exit %d on the merge message; see its stderr above "
                  "(%s)" % (argv[0] == "make" and "make hygiene-range" or "scripts/hygiene",
                            code, message))


def require_sha(repo, branch, sha):
    """The named sha is the branch's head and not yet on main: its full form, or Red."""
    code, full = read(repo, "rev-parse", "--verify", "-q", sha + "^{commit}")
    if code != 0 or not full.startswith(sha.lower()):
        raise Red("sha", note="no such commit: " + sha)
    _, head = read(repo, "rev-parse", "--verify", "-q", "refs/heads/" + branch)
    if head != full:
        raise Red("sha", note="%s's head is %s, not %s" % (branch, head, full))
    code, _ = read(repo, "merge-base", "--is-ancestor", full, MAIN)
    if code == 0:
        raise Red("sha", note="%s is already on main" % full)
    return full


def merge_head(repo):
    return read(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD")[1]


def only_the_merge_staged(repo, before, full):
    """The index holds the merge's result from `before` and nothing beyond it, its conflicts
    aside: so a reset would take back this run's merge and no one else's `git add`."""
    code, tree, conflicted = merge_result(repo, before, full)
    if code not in (0, 1) or not tree:
        return False
    code, differs = read_z(repo, "diff", "--cached", "--name-only", "-z", "--no-renames",
                           "--ignore-submodules=none", tree)
    ita_code, ita = intent_to_add(repo)
    return code == 0 and ita_code == 0 and not ita and set(differs) <= set(conflicted)


def abort_merge(repo, full, before, cut):
    """Abort the merge this run began, and nothing else. Git refuses some merges before it starts
    one, and a MERGE_HEAD that is not <sha> is someone's. A merge cut in pre-merge-commit has
    staged its paths with no MERGE_HEAD yet: `merge --abort` refuses that, and `reset --merge` is
    what it runs. Either one drops a sitting's `git add` made since the last read, with its edit:
    so with HEAD moved or anything but the merge staged, it is left, the land line says so, and a
    retry reads `red main`. A merge whose commit stands, killed or cut in post-merge, still has
    its MERGE_HEAD: `merge --quit` clears that and touches nothing else."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    head = merge_head(repo)
    paths = staged(repo)[1]
    if read(repo, "rev-parse", "HEAD")[1] != before:
        undo = ("merge", "--quit") if head == full else None
        if paths:
            leave(paths)
    elif head == full or (cut and not head and paths):
        undo = ("merge", "--abort") if head == full else ("reset", "--merge")
        if paths and not only_the_merge_staged(repo, before, full):
            undo = leave(paths)
    else:
        undo = None
    if undo:
        code = run(repo, "git", *undo)
        if code != 0:
            note("git %s exit %d: a half merge stays on main, by hand from here" % (" ".join(undo), code))


def leave(paths):
    """No reset: these paths may be someone's. The land line carries it."""
    _state().left = "staged paths left on main"
    note("%s, not undone, by hand from here:\n%s" % (_state().left, "\n".join(paths)))


def merge(repo, full, message):
    """The merge, confirmed: its exit alone proves nothing. A merge that fails is aborted."""
    _, before = read(repo, "rev-parse", "HEAD")
    try:
        code = run(repo, "git", "merge", "--no-ff", "--commit", "-F", message, full)
        if code != 0:
            raise Red("merge", code)
        _, head = read(repo, "rev-parse", "HEAD")
        _, second = read(repo, "rev-parse", "-q", "--verify", "HEAD^2")
        if head == before or second != full or merge_head(repo):
            raise Red("merge", note="git merge exited 0, and HEAD is no merge commit of " + full)
        return before, head
    except Exception as err:
        abort_merge(repo, full, before, isinstance(err, Red) and err.step == "cut")
        raise
    finally:
        _, head = read(repo, "rev-parse", "HEAD")
        if head != before:
            _state().stands = "merged %s as %s; the merge stands" % (full, head)


def worktree_dirt(tree, env=None):
    """The worktree's status lines, less an untracked `.venv` symlink at its top, read with
    no fsmonitor, so that a hook that reports no change hides no edit (brief 3, R2)."""
    code, status = read(tree, *STATUS, env=env)
    if code != 0:
        raise Red("worktree", note="cannot read the status of " + tree)
    return [line for line in status.splitlines() if line != "?? .venv"]


def drop_venv_link(tree):
    """An untracked `.venv` symlink makes `worktree remove` refuse: the link goes, its target
    stays. A tracked one, or a real directory, is left for the refusal to name."""
    link = os.path.join(tree, ".venv")
    if os.path.islink(link) and read(tree, *STATUS, "--", ".venv")[1] == "?? .venv":
        os.unlink(link)
        note("removed the .venv link in " + tree)


def takes_commits(tree, script, env=None):
    """The copy scans a commit range: its --help exits 0 and names --commits. An older copy's
    --commits would exit 2, as a git failure does, so that exit cannot tell them apart."""
    try:
        p = subprocess.run((script, "--help"), cwd=tree, stdin=DEVNULL, stdout=subprocess.PIPE,
                           stderr=DEVNULL, universal_newlines=True, errors="replace",
                           env=git_env(env))
    except OSError:
        return False
    return p.returncode == 0 and "--commits" in p.stdout


# The scans' roads (packet lh1-land-hygiene): the repo's own Makefile targets where it has them,
# else the bare scripts/hygiene as before.

MAKE_VARS = ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES", "MAKELEVEL")


MAKEFILES_READ = ("GNUmakefile", "makefile", "Makefile")   # make's own order (lh1 fix C2)


def has_target(tree, name, files=MAKEFILES_READ, rules_only=False):
    """R1: the makefile make reads in the tree, the first of `files` there, holds a line that
    opens `<name>:`; read, no recipe run. With `rules_only`, which `stamps` alone passes, a
    variable assignment (`:=`, `::=`, `:::=`, F10) is no target; every other caller (the
    scans' roads, a consumer's publish) reads such a line as a target, as before M6."""
    for base in files:
        path = os.path.join(tree, base)
        if os.path.exists(path):
            break
    else:
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return any(line.startswith(name + ":")
                       and not (rules_only
                                and line[len(name) + 1:].startswith(("=", ":=", "::=")))
                       for line in fh)
    except OSError:
        return False


def make_env():
    """The caller's environment without make's inherited variables, so the target's make reads
    the tree's Makefile alone, as the check's own make does in a job."""
    return {k: v for k, v in os.environ.items() if k not in MAKE_VARS}


def tree_scan(tree, env=None):
    """R1: the tree's scan, (shown, argv, env): `make hygiene` where the Makefile has the
    target, else the bare scripts/hygiene where it is there; None when neither is."""
    if has_target(tree, "hygiene"):
        return "make hygiene", ("make", "hygiene"), make_env() if env is None else env
    script = os.path.join(tree, "scripts", "hygiene")
    if os.path.lexists(script):
        return "scripts/hygiene", (script,), env
    return None


def range_scan(tree, env=None):
    """R2: a range's road, a function of the span giving (shown, argv, env): `make
    hygiene-range RANGE=<span>` where the Makefile has the target, else the bare script with
    --require-private --commits when its --help names the flag (--require-private: an
    unreadable private list would otherwise read clean); None when neither is. The --help is
    read here, once, where the pin read it."""
    if has_target(tree, "hygiene-range"):
        return lambda span: ("make hygiene-range RANGE=" + span,
                             ("make", "hygiene-range", "RANGE=" + span),
                             make_env() if env is None else env)
    script = os.path.join(tree, "scripts", "hygiene")
    if os.path.lexists(script) and takes_commits(tree, script, env):
        return lambda span: ("scripts/hygiene --require-private --commits " + span,
                             (script, "--require-private", "--commits", span), env)
    return None


def run_scan(tree, step, argv, env):
    """A scan's run, its exit. A make road is run only when `make -q` with the same call says a
    recipe would run (lh1 fix C1): its exit 1; its exit 0 ("Nothing to be done", "is up to
    date": no rule after all, or a target that is no `.PHONY` beside a file of its name) is red
    <step>, never a skipped scan; any other exit is red with make's code."""
    if argv[0] == "make":
        call = " ".join(argv[1:])
        code = run(tree, "make", "-q", *argv[1:], env=env)
        if code == 0:
            raise Red(step, 1, "make -q %s exit 0 in %s: the target would run no recipe (no rule "
                      "after all, or up to date), so no scan would run; a scan target is named "
                      "in .PHONY and has a recipe" % (call, tree))
        if code != 1:
            raise Red(step, code, "make -q %s exit %d in %s: make cannot run the target"
                      % (call, code, tree))
    return run(tree, *argv, env=env)


def unscanned(tree, span):
    """The note for a tree scanned with no road for its range."""
    if os.path.lexists(os.path.join(tree, "scripts", "hygiene")):
        return "hygiene: scripts/hygiene has no --commits; %s not scanned" % span
    return "hygiene: no hygiene-range target and no scripts/hygiene; %s not scanned" % span


# The ready step (packet land4): main merged into a reviewed branch where every conflict is a
# line a landing derives, then the stamp, each as one commit closing with the trailer.

def stamps(tree):
    """R1: the makefile make reads in the worktree has a `stamp` rule (F10: by has_target's
    order, no longer `Makefile` alone; a variable assignment is no rule)."""
    return has_target(tree, "stamp", rules_only=True)


def git_bytes(cwd, *args):
    """A git read as bytes: (exit, stdout)."""
    p = subprocess.run(("git",) + GIT_SAFE + args, cwd=cwd, stdin=DEVNULL, stdout=subprocess.PIPE,
                       stderr=DEVNULL, env=git_env())
    return p.returncode, p.stdout


def text_of(data):
    return data.decode("utf-8", "surrogateescape")


def lines_of(text):
    """The lines, each with its newline; a last line with none kept as it is."""
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def blob_at(cwd, rev, path):
    """The path's text at rev, or "" where it has none."""
    code, data = git_bytes(cwd, "cat-file", "blob", "%s:%s" % (rev, path))
    return text_of(data) if code == 0 else ""


def is_version(line):
    return line.lstrip().startswith('"version"')


def is_status(line):
    return line.startswith(STATUS_LINE)


def row_id(line):
    """`n<k>` of a NICE table row, else None."""
    if not line.startswith("|"):
        return None
    cell = line.split("|")[1].strip()
    return cell if cell[:1] == "n" and cell[1:].isdigit() else None


def rows(lines):
    """A NICE table's rows by id, in order."""
    out = {}
    for line in lines:
        rid = row_id(line)
        if rid:
            out.setdefault(rid, line)
    return out


def number(rid):
    return int(rid[1:])


def swap_ids(text, renum):
    """Each whole-word `n<k>` that renum names, rewritten in one pass."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i] == "n" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            j = i + 1
            while j < n and text[j] in "0123456789":
                j += 1
            if j > i + 1 and (j == n or not (text[j].isalnum() or text[j] == "_")) \
                    and text[i:j] in renum:
                out.append(renum[text[i:j]])
                i = j
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def merge_file(cwd, ours, base, theirs):
    """The three stages through `git merge-file --diff3`, as segments: ("clean", lines) or
    ("conflict", branch's, base's, main's); None when git cannot merge them."""
    marks = ("<" * 40, "|" * 40, "=" * 40, ">" * 40)
    code, data = git_bytes(cwd, "merge-file", "-p", "--diff3", "--marker-size", "40",
                           "--object-id", "-L", "branch", "-L", "base", "-L", MAIN_NAME,
                           ours, base, theirs)
    if code < 0 or code > 127:
        return None

    def mark(line, i):
        return line.startswith(marks[i]) and line[40:41] in ("", " ", "\n")

    segs, part, cur = [], None, []
    for line in lines_of(text_of(data)):
        if part is None and mark(line, 0):
            segs.append(("clean", cur))
            part, cur = [[], [], []], 0
        elif part is not None and cur == 0 and mark(line, 1):
            cur = 1
        elif part is not None and cur in (0, 1) and line.rstrip("\n") == marks[2]:
            cur = 2
        elif part is not None and cur == 2 and mark(line, 3):
            segs.append(("conflict",) + tuple(part))
            part, cur = None, []
        elif part is None:
            cur.append(line)
        else:
            part[cur].append(line)
    if part is not None:
        return None
    segs.append(("clean", cur))
    return segs


class Behind(Exception):
    """A conflict no landing derives: why."""


def new_id(line, rid, renum):
    at_id = line.index(rid)
    return line[:at_id] + renum[rid] + line[at_id + len(rid):]


def merge_rows(o, b, t, renum):
    """R4 on one conflict hunk of NICE rows: the branch's, base's and main's lines. Main's rows
    stand, a change of the branch's to a row main left taken; a row only the branch added kept,
    renumbered where main has since used its id."""
    branch, base, main = rows(o), rows(b), rows(t)
    out = []
    for rid, line in main.items():
        if rid in base and line == base[rid]:
            if rid in branch:
                out.append(branch[rid])
            continue
        if rid in base and (rid not in branch or branch[rid] not in (base[rid], line)):
            raise Behind("%s changed on both sides" % rid)
        out.append(line)
    for rid, line in base.items():
        if rid not in main and rid in branch and branch[rid] != line:
            raise Behind("%s removed on main and changed on the branch" % rid)
    for rid, line in branch.items():
        if rid in base or main.get(rid) == line:
            continue
        out.append(new_id(line, rid, renum) if rid in renum else line)
    return out


def renumbered(lines, renum, branch_rows):
    """A branch's row under an id main has since used, in a hunk git merged clean."""
    return [new_id(line, row_id(line), renum)
            if row_id(line) in renum and branch_rows.get(row_id(line)) == line else line
            for line in lines]


def resolve(path, segs, sides, renum, branch_rows):
    """A conflicted derived file's text and its hunk count, or Behind (R3, R4)."""
    out, hunks = [], 0
    for seg in segs:
        if seg[0] == "clean":
            out.extend(renumbered(seg[1], renum, branch_rows) if path in NICE_FILES else seg[1])
            continue
        o, b, t = seg[1:]
        hunks += 1
        every = o + b + t
        if path == SIDECAR:
            out.extend(t)
        elif path == MANIFEST and all(len(x) == 1 and is_version(x[0]) for x in (o, b, t)) \
                and all(sum(map(is_version, s)) == 1 for s in sides):
            out.extend(t)
        elif path in STATUS_FILES and o and t and all(map(is_status, every)):
            out.extend(t)
        elif path in NICE_FILES and every and all(map(row_id, every)):
            for name, side in (("branch's", o), ("base's", b), ("main's", t)):
                ids = [row_id(x) for x in side]
                twice = sorted({i for i in ids if ids.count(i) > 1}, key=number)
                if twice:
                    raise Behind("%s repeats on the %s side of a hunk" % (", ".join(twice), name))
            out.extend(merge_rows(o, b, t, renum))
        else:
            raise Behind("a hunk not of a derived kind: %s" % "".join(every).strip()[:200])
    return "".join(out), hunks


def renumbering(cwd, head, ours, base):
    """R4's new numbers: each id the branch added that main has since used for another row,
    above the highest id on either side, the overflow file included. (renum, branch's rows)."""
    def side(rev):
        found = {}
        paths: dict[str, list[str]] = {}
        for path in NICE_FILES:
            for line in lines_of(blob_at(cwd, rev, path)):
                rid = row_id(line)
                if rid:
                    found.setdefault(rid, line)
                    paths.setdefault(rid, []).append(path)
        return found, paths

    original, _ = side(base)
    branch, paths = side(head)
    main, _ = side(ours)
    added = {rid: line for rid, line in branch.items() if rid not in original}
    clash = sorted((rid for rid in added if rid in main and main[rid] != added[rid]), key=number)
    twice = ["%s: %s repeats on the branch, and main has since used it" % (
        ", ".join(sorted(set(paths[rid]))), rid) for rid in clash if len(paths[rid]) > 1]
    if twice:
        raise Red("behind", note="main's changes conflict with the branch's beyond the lines a "
                  "landing derives, nothing written:\n" + "\n".join(twice))
    top = max(map(number, original.keys() | branch.keys() | main.keys()), default=0)
    return {rid: "n%d" % (top + k + 1) for k, rid in enumerate(clash)}, added


def entries(cwd, rev):
    """{path: mode} of every blob and link in rev's tree."""
    out = {}
    for entry in read_z(cwd, "ls-tree", "-r", "-z", rev)[1]:
        info, _, path = entry.partition("\t")
        out[path] = info.split(" ")[0]
    return out


def regular_at(tree, path):
    """The path is a regular file in the worktree, reached through no link below it."""
    cur = tree
    for part in path.split("/"):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return False
    return os.path.isfile(cur)


def plan_merge(cwd, head, ours):
    """R2's reads, nothing written: None when main's head is the branch's ancestor; else the
    merge's plan (the files to write, the hunks, the conflicted paths, notes); else Red behind."""
    if read(cwd, "merge-base", "--is-ancestor", ours, head)[0] == 0:
        return None
    code, fields = read_z(cwd, "merge-tree", "--write-tree", "--no-messages", "-z", head, ours)
    if code not in (0, 1) or not fields:
        raise Red("behind", code or 1, "git merge-tree exit %d: it reads no merge" % code)
    tree, stages = fields[0], {}
    for entry in fields[1:]:
        info, _, path = entry.partition("\t")
        mode, oid, stage = (info.split() + ["", "", ""])[:3]
        stages.setdefault(path, {})[stage] = (mode, oid)
    _, base = read(cwd, "merge-base", head, ours)
    renum, branch_rows = renumbering(cwd, head, ours, base) if base else ({}, {})
    files, hunks, bad = {}, 0, []
    for path in sorted(stages):
        got = stages[path]
        modes = {m for m, _ in got.values()}
        if path not in DERIVED or set(got) != {"1", "2", "3"} or len(modes) != 1 \
                or modes - set(REGULAR):
            bad.append("%s: %s" % (path, "a conflict outside the derived lines"
                                   if path not in DERIVED else "not a conflict of lines"))
            continue
        segs = merge_file(cwd, got["2"][1], got["1"][1], got["3"][1])
        sides = [lines_of(text_of(git_bytes(cwd, "cat-file", "blob", got[s][1])[1]))
                 for s in ("1", "2", "3")]
        try:
            if segs is None:
                raise Behind("git merge-file reads no merge")
            files[path], n = resolve(path, segs, sides, renum, branch_rows)
            hunks += n
        except Behind as why:
            bad.append("%s: %s" % (path, why))
    if bad:
        raise Red("behind", note="main's changes conflict with the branch's beyond the lines a "
                  "landing derives, nothing written:\n" + "\n".join(bad))
    notes = []
    if renum:
        notes.append("NICE rows renumbered: " + ", ".join(
            "%s -> %s" % kv for kv in sorted(renum.items(), key=lambda kv: number(kv[0]))))
        merged = entries(cwd, tree)
        for path in NICE_FILES:
            if path not in files and merged.get(path) in REGULAR:
                text = blob_at(cwd, tree, path)
                new = "".join(renumbered(lines_of(text), renum, branch_rows))
                if new != text:
                    files[path] = new
        # R4 as review 1 narrowed it: rewritten only in the .md files the branch added, from the
        # merged tree's text; a mention in any other path the branch added or changed is noted.
        theirs = set(read_z(cwd, "ls-tree", "-r", "-z", "--name-only", ours)[1])
        mine = set(read_z(cwd, "ls-tree", "-r", "-z", "--name-only", head)[1])
        changed = set(read_z(cwd, "diff", "--name-only", "-z", "--no-renames", base, head)[1])
        for path in sorted((mine - theirs) | (changed & mine)):
            if path in NICE_FILES or path in files:
                continue
            if path.endswith(".md") and path not in theirs and merged.get(path) in REGULAR:
                code, data = git_bytes(cwd, "cat-file", "blob", "%s:%s" % (tree, path))
                if code == 0 and b"\0" not in data:
                    text = text_of(data)
                    new = swap_ids(text, renum)
                    if new != text:
                        files[path] = new
                    continue
            code, data = git_bytes(cwd, "cat-file", "blob", "%s:%s" % (head, path))
            if code != 0 or b"\0" in data:
                continue
            text = text_of(data)
            for rid in sorted(renum, key=number):
                if swap_ids(text, {rid: "\0"}) != text:
                    notes.append("%s named in %s, left as it is (that row is now %s)"
                                 % (rid, path, renum[rid]))
    return {"files": files, "hunks": hunks, "paths": sorted(stages), "notes": notes}


def commit_job(tree, subject, given):
    """R6: one commit closing with the trailer; Red at the step reached when git refuses."""
    code = run(tree, "git", "commit", "-q", "-m", subject, "-m", TRAILER + given)
    if code != 0:
        raise Red(_state().reached, code, "git commit exit %d in %s" % (code, tree))
    return read(tree, "rev-parse", "HEAD")[1]


def do_merge(tree, branch, given, ours, plan):
    """R2 to R4 written: `git merge --no-commit` of main's commit, the planned files, by name."""
    code = run(tree, "git", "merge", "--no-ff", "--no-commit", "--no-edit", ours)
    try:
        if code not in (0, 1):
            raise Red("behind", code, "git merge exit %d in %s" % (code, tree))
        for path, text in sorted(plan["files"].items()):
            if not regular_at(tree, path):
                raise Red("behind", note="%s is no regular file in %s; nothing written"
                          % (path, tree))
            with open(os.path.join(tree, path), "w", encoding="utf-8",
                      errors="surrogateescape", newline="") as fh:
                fh.write(text)
        if plan["files"]:
            code = run(tree, "git", "add", "--", *sorted(plan["files"]))
            if code != 0:
                raise Red("behind", code, "git add exit %d in %s" % (code, tree))
        left = read_z(tree, "diff", "--name-only", "-z", "--diff-filter=U")[1]
        if left:
            raise Red("behind", note="unresolved after the merge:\n" + "\n".join(left))
        return commit_job(tree, "%s: merge main" % branch, given)
    except BaseException:
        if read(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
            run(tree, "git", "merge", "--abort")
        raise


def changed_paths(tree):
    """The worktree's changes as (status, path), the `.venv` link aside."""
    fields = iter(read_z(tree, *STATUS, "--no-renames", "-z")[1])
    out = []
    for entry in fields:
        if "R" in entry[:2] or "C" in entry[:2]:
            next(fields, "")
        if entry != "?? .venv":
            out.append((entry[:2], entry[3:]))
    return out


def restore(tree, changed):
    """R5: the stamp's paths back as HEAD has them, the index too; a file it added, staged or
    not, is removed (review 1, F4 and F7)."""
    staged = [p for s, p in changed if s != "??"]
    if staged:
        run(tree, "git", "reset", "-q", "--", *staged)
    paths = [p for _, p in changed]
    kept = set(read_z(tree, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", *paths)[1]) \
        if paths else set()
    if kept:
        run(tree, "git", "checkout", "-q", "HEAD", "--", *sorted(kept))
    for p in paths:
        if p not in kept and os.path.lexists(os.path.join(tree, p)):
            try:
                os.remove(os.path.join(tree, p))
            except OSError:
                pass


def stamp_diff_off(tree, changed):
    """R5: the paths whose stamped lines are not of R3's kinds, NICE rows moved whole aside."""
    bad, gone, came = [], [], []
    for status, path in changed:
        if status == "??" or path not in DERIVED:
            bad.append(path)
            continue
        data = git_bytes(tree, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD", "--", path)[1]
        minus, plus, body = [], [], False
        for line in lines_of(text_of(data)):
            if line.startswith("@@"):
                body = True
            elif body and line[:1] == "-":
                minus.append(line[1:])
            elif body and line[:1] == "+":
                plus.append(line[1:])
        every = minus + plus
        if path == MANIFEST:
            fine = all(map(is_version, every))
        elif path in STATUS_FILES:
            fine = all(map(is_status, every))
        elif path == SIDECAR:
            fine = True
        elif path == NICE_FILES[0]:
            fine = not plus and all(map(row_id, minus))
            gone += minus
        else:
            fine = not minus and all(map(row_id, plus))
            came += plus
        if not fine:
            bad.append(path)
    if sorted(gone) != sorted(came):
        bad.extend(p for p in NICE_FILES if p not in bad)
    return bad


def version_of(lines):
    """The version a `"version"` line among `lines` holds, or ""."""
    for line in lines:
        if is_version(line):
            return line.split(":", 1)[1].strip().rstrip(",").strip().strip('"')
    return ""


def version_in(tree):
    """plugin.json's version as its `"version"` line holds it, or ""."""
    try:
        with open(os.path.join(tree, MANIFEST), encoding="utf-8", errors="replace") as fh:
            return version_of(fh)
    except OSError:
        return ""


def precedence(version):
    """A sort key by semver precedence (scripts/stamp's), or None for a value not semver-shaped."""
    m = SEMVER.fullmatch(version) if isinstance(version, str) else None
    if m is None:
        return None
    core = tuple(int(n) for n in m.group(1, 2, 3))
    if m.group(4) is None:
        return core, 1, ()
    return core, 0, tuple((0, int(i), "") if i.isdigit() else (1, 0, i)
                          for i in m.group(4).split("."))


def next_version(version):
    """scripts/stamp's next version: the last number plus one (2.0.0-alpha.98 gives
    2.0.0-alpha.99), or "" for a version that ends in no number."""
    m = LAST_NUMBER.match(version)
    return m.group(1) + str(int(m.group(2)) + 1) if m else ""


def branch_floor(cwd, head, ours, plan):
    """Row n610: the branch's version where the merge's plan took main's side of plugin.json's
    version line and the branch's is above main's (semver precedence), the version the stamp is
    then given. Row n621: where the branch's version is not above main's, equal or below, the
    next above main's, so two mains never share a version (the stamp keeps a version where no
    plugin path changed, and a branch below main's is at main's once main is merged into it:
    review 1 of M5f, F1). Else "", the stamp's own next above main's."""
    mine, theirs = (version_of(lines_of(blob_at(cwd, rev, MANIFEST))) for rev in (head, ours))
    a, b = precedence(mine), precedence(theirs)
    if a is None or b is None:
        return ""
    if a <= b:
        new = next_version(theirs)
        return new if precedence(new) is not None and precedence(new) > b else ""
    if not plan or MANIFEST not in plan["files"]:
        return ""
    return mine


def do_stamp(tree, branch, given, base, floor=""):
    """R5: `make stamp` against main's commit as read; its lines as one commit, or none. With
    `floor` (rows n610 and n621, branch_floor's) the stamp is given that version as
    STAMP_VERSION; the note says the branch's version is kept where `floor` is the branch's own
    (row n610, above main's), and says the version given where the landing gives a new one."""
    at("stamp")
    if floor and floor == version_of(lines_of(blob_at(tree, given, MANIFEST))):
        said = ", the branch's version %s kept" % floor
    else:
        said = ", STAMP_VERSION %s given" % floor if floor else ""
    note("stamp: make stamp in " + tree + said)
    before = read(tree, "rev-parse", "-q", "--verify", "HEAD")[1]
    try:
        code = run(tree, "make", "stamp", "STAMP_BASE=" + base,
                   *(["STAMP_VERSION=" + floor] if floor else []))
        after = read(tree, "rev-parse", "-q", "--verify", "HEAD")[1]
        if after != before:
            # R5, R6: the stamp's lines are the job's to commit (review 1, F6).
            said = read(tree, "log", "--format=%s", "%s..%s" % (before, after))[1]
            run(tree, "git", "reset", "-q", before)
            raise Red("stamp", 1, "make stamp moved the head to %s, its commits: %s; the branch "
                      "reset to %s, the stamp's paths restored"
                      % (after or "none", "; ".join(said.splitlines()) or "none", before))
        changed = changed_paths(tree)
        if code != 0:
            raise Red("stamp", code, "make stamp exit %d; its paths restored" % code)
        bad = stamp_diff_off(tree, changed)
        if bad:
            raise Red("stamp", 1, "make stamp wrote beyond the lines a landing derives; its paths "
                      "restored:\n" + "\n".join(bad))
        if not changed:
            return False
        code = run(tree, "git", "add", "--", *sorted(p for _, p in changed))
        if code != 0:
            raise Red("stamp", code, "git add exit %d in %s" % (code, tree))
        commit_job(tree, "%s: plugin %s" % (branch, version_in(tree) or "?"), given)
        return True
    except BaseException:
        # Any red or cut between `make stamp` and its commit: the next call meets a clean
        # worktree, the index too (review 1, F4 and F7).
        restore(tree, changed_paths(tree))
        raise


def taken_head(repo, tree, branch, sha, dry=False):
    """R8: (the sha given, whole; the branch's head) where the head is that sha, or a head the
    job readied from it; else the pin's red sha."""
    code, full = read(repo, "rev-parse", "--verify", "-q", sha + "^{commit}")
    _, head = read(repo, "rev-parse", "--verify", "-q", "refs/heads/" + branch)
    if code != 0 or not full.startswith(sha.lower()) or head == full \
            or not readied_from(repo, tree, branch, full, head, dry):
        full = require_sha(repo, branch, sha)
    return full, head


def readied_from(repo, tree, branch, full, head, dry):
    """Every commit from the sha given to the head is the job's: on the first-parent line, each
    closing with the trailer naming it, a merge's second parent on main; and the job's merge
    and stamp, run again from the sha given in a temp worktree, give each one's tree."""
    steps = job_steps(repo, full, head, full)
    if steps is None:
        return False
    if dry:
        # R11 as review 1 ruled (F8): the rerun writes a temp worktree, so a dry run says the
        # head is taken by its trailers alone.
        print("ready: %s is past %s by its trailers; the rerun is not run dry"
              % (branch, full[:7]), flush=True)
        return True
    return rerun(repo, tree, branch, full, steps)


def job_steps(repo, start, head, given, say=True):
    """The commits from `start` to the head, each the job's: on the first-parent line, closing
    with the trailer naming the sha given, a merge's second parent on main; a list of (commit,
    the merged parent or None), or None. `readied_from`'s test, and nw5 R4's, no rerun."""
    if read(repo, "merge-base", "--is-ancestor", start, head)[0] != 0:
        return None
    steps, prev = [], start
    for commit in read(repo, "rev-list", "--first-parent", "--reverse",
                       "%s..%s" % (start, head))[1].split():
        parents = read(repo, "rev-list", "--parents", "-n", "1", commit)[1].split()[1:]
        body = read(repo, "log", "-1", "--format=%B", commit)[1].strip().split("\n")
        if not parents or parents[0] != prev or len(parents) > 2 or body[-1] != TRAILER + given:
            if say:
                note("%s is not the job's commit from %s" % (commit, start))
            return None
        if len(parents) == 2 and read(repo, "merge-base", "--is-ancestor", parents[1],
                                      MAIN)[0] != 0:
            if say:
                note("%s merges %s, which is not on main" % (commit, parents[1]))
            return None
        steps.append((commit, parents[1] if len(parents) == 2 else None))
        prev = commit
    return steps


def rerun(repo, tree, branch, full, steps):
    """The job's steps from the sha given in a temp worktree, removed after: True when each
    gives its commit's tree."""
    reached = _state().reached
    place = tempfile.mkdtemp(prefix="land-ready-")
    owned = os.lstat(place)
    try:
        if read(repo, "worktree", "add", "-q", "--detach", place, full)[0] != 0:
            note("cannot add a temp worktree at " + place)
            return False
        venv = os.path.join(tree, ".venv")
        if os.path.islink(venv):
            os.symlink(os.path.realpath(venv), os.path.join(place, ".venv"))
        floor = None
        for commit, second in steps:
            cur = read(place, "rev-parse", "HEAD")[1]
            if second:
                plan = plan_merge(place, cur, second)
                if plan is None:
                    return False
                floor = branch_floor(place, cur, second, plan)
                do_merge(place, branch, full, second, plan)
            else:
                base = read(place, "merge-base", cur, MAIN)[1]
                if floor is None:       # no merge before the stamp: ready's floor had no plan
                    floor = branch_floor(place, cur, base, None)
                do_stamp(place, branch, full, base, floor)
            if read(place, "rev-parse", "HEAD^{tree}")[1] != \
                    read(repo, "rev-parse", commit + "^{tree}")[1]:
                note("run again from %s, the job's step does not give %s's tree" % (full, commit))
                return False
        return True
    except Red as red:
        if red.step == "cut":
            raise
        note("run again from %s, the job's step reads red %s: %s" % (full, red.step, red.note))
        return False
    finally:
        try:
            remove_scratch(repo, place, owned, [".venv"], note)
        finally:
            _state().reached = reached


def safe_link_parent(base, name):
    if not isinstance(name, str) or not name or os.path.isabs(name) or "\\" in name \
            or "\0" in name:
        return False
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    cur = base
    for part in parts[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur) or not os.path.isdir(cur):
            return False
    return True


def remove_scratch(repo, path, owned, linked, report):
    """Finish cleanup after a cut, then give the cut back to the caller.
    Never apply recursive cleanup to a replacement directory."""
    def ours():
        try:
            current = os.lstat(path)
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(current.st_mode) or not os.path.samestat(current, owned):
            raise OSError("scratch folder replaced: " + path)
        return True

    def links():
        if ours():
            for name in linked:
                if not safe_link_parent(path, name):
                    continue
                link = os.path.join(path, name)
                if os.path.islink(link):
                    os.unlink(link)

    cut = None
    for action in (links,
                   lambda: ours() and read(repo, "worktree", "remove", "--force", path),
                   lambda: ours() and shutil.rmtree(path),
                   lambda: read(repo, "worktree", "prune")):
        try:
            action()
        except Red as red:
            cut = cut or red
        except OSError as err:
            report("scratch: %s" % err)
    if cut:
        raise cut


def ready(repo, tree, branch, full, head, dry=False):
    """R2 to R7 in the branch's worktree; the head the rest takes (R9)."""
    at("behind")
    code, ours = read(repo, "rev-parse", "--verify", "-q", MAIN + "^{commit}")
    if code != 0:
        raise Red("main", note="cannot read " + MAIN)
    plan = plan_merge(tree, head, ours)
    for text in (plan or {}).get("notes", []):
        note(text)
    if dry:
        if plan is None:
            print("ready: %s holds main" % branch, flush=True)
        elif not plan["hunks"]:
            print("ready: would merge main %s into %s, no conflict" % (ours[:7], branch),
                  flush=True)
        else:
            print("ready: would merge main %s into %s, %d derived hunks: %s"
                  % (ours[:7], branch, plan["hunks"], ", ".join(plan["paths"])), flush=True)
        print("ready: would run make stamp and commit its lines", flush=True)
        script, plugin = (os.path.lexists(os.path.join(tree, p)) for p in (VERSION_CHECK, MANIFEST))
        print("version: " + ("would run " + VERSION_CHECK if script and plugin else "would skip, no "
                             + MANIFEST if script else "no " + VERSION_CHECK), flush=True)
        return head
    if head != full:
        _state().readied = head
    try:
        if plan is not None:
            note("ready: merge main %s into %s in %s" % (ours, branch, tree))
            _state().readied = do_merge(tree, branch, full, ours, plan)
        if do_stamp(tree, branch, full, ours, branch_floor(tree, head, ours, plan)):
            _state().readied = read(tree, "rev-parse", "HEAD")[1]
    except BaseException:
        # R10: a red after the job wrote names the head read from the worktree, a cut just
        # after a commit of the job's included (review 1, F5).
        now = read(tree, "rev-parse", "-q", "--verify", "HEAD")[1]
        _state().readied = now if now and now != full else _state().readied
        raise
    at("version")
    script = os.path.join(tree, "scripts", "plugin-version-check")
    if os.path.lexists(script) and not os.path.lexists(os.path.join(tree, MANIFEST)):
        note("version: skipped, no %s in %s" % (MANIFEST, tree))     # V1: no manifest, no check
    elif os.path.lexists(script):
        note("version: scripts/plugin-version-check in " + tree)
        code = run(tree, script)
        if code != 0:
            raise Red("version", code)
    if _state().readied:
        _state().plugin = version_in(tree)
    return read(tree, "rev-parse", "HEAD")[1]


def is_checkout(path):
    """A directory holding a .git entry, a directory or a file (a linked worktree's)."""
    return os.path.isdir(path) and os.path.exists(os.path.join(path, ".git"))


def resolve_repo(arg):
    """A bare name is the checkout of that name in ~/code, else the one such checkout a folder
    below (a repo may sit in a folder under ~/code, even one of its own name); a directory that
    is no checkout never matches. A name with a slash is a path; the cwd never decides. None
    found, or more than one (one checkout reached by two paths counts once), is a Red at
    "repo", as is an empty name, "." or ".."."""
    if os.sep in arg:
        return os.path.realpath(arg)
    if arg in ("", ".", ".."):
        raise Red("repo", 1, "%r is no repo name" % arg)
    code = os.path.expanduser("~/code")
    direct, _, found = find_checkout([code], [arg], lambda base, name: os.path.realpath(
        os.path.join(base, name)) if is_checkout(os.path.join(base, name)) else None)
    if direct is not None:
        return direct
    below = os.path.join(code, "*", arg)
    if len(found) == 1:
        return found[0]
    raise Red("repo", 1, "more than one checkout at %s: %s" % (below, ", ".join(found)) if found
              else "no checkout (a directory holding .git) at %s or at %s"
              % (os.path.join(code, arg), below))


DROPPED = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE") + MAKE_VARS   # the eight main drops
FRESH = "CLAUDE_SESSION_LAND_FRESH"     # `gate land --fresh`, in the queued entry's env (R6)


class PlainChecks:
    """The check seam's plain object (r1-m4-check-seam): no links, no kept record, and
    `make check` in the tree with this process's environment less the eight names `main` drops
    and the fresh mark, `PWD` the tree's real path. A consumer with its own check proof passes
    its own object with these six methods; `run` is given `placed`, and `scan_env` is called, only
    where its `place` gave a checkout."""

    def links(self, tree=None):
        return []

    def kept(self, root, repo, tree, branch, given, head, ours, main=True):
        return None, "no kept record"

    def run(self, tree, root=None, gid=None, log=None, placed=None):
        if placed is not None:
            tree, env = placed.tree, placed.environment(os.environ, config_pairs())
        else:
            env = {k: v for k, v in os.environ.items() if k not in DROPPED and k != FRESH}
            env["PWD"] = os.path.realpath(tree)
        note("check: make check in " + tree)
        begin = log_size(log)
        code = run(tree, "make", "check", env=env)
        return code, begin

    def dry(self, root, repo, tree, branch, given, head, fresh, stamp):
        if fresh:
            return "check: would run its own (--fresh)"
        return "check: would run its own (no kept record)"

    def place(self, repo, sha, main, root=None, gid=None, log=None):
        """Where the check and the scans of `sha` run (row s2aa-gate-checkout): None is "in
        place", in the worktree the caller has; else a `checkout.Checkout` of `sha`, which the
        caller runs them in and removes. `repo` is a folder of the repository, `main` the
        commit of main the caller read and pinned, `root`, `gid` and `log` those of `run`. It
        raises `checkout.CheckoutError` where no checkout could be made."""
        return None

    def scan_env(self, placed):
        """The environment of every process a scan in the checkout `placed` starts."""
        return placed.environment(os.environ, config_pairs(), scan=True)


def config_pairs():
    """This process's git config pairs, which `git_env` keeps: in a gate's job, the push
    barrier's alone."""
    return {k: v for k, v in os.environ.items() if git_config_env(k)}


def place(checks, repo, sha, main, root, gid, log):
    """`checks.place`, a checkout that cannot be made as `red checkout` with its code and why."""
    from .checkout import CheckoutError     # here: that module imports this one
    try:
        return checks.place(repo, sha, main, root, gid, log)
    except CheckoutError as err:
        raise Red("checkout", err.code, err.note)


def unchanged(made):
    """After a step that ran the commit's own code in the checkout `made`: red where the checkout
    is no longer what was made (`Checkout.changed`). In place, None, nothing is read: there the
    branch's worktree and head are, before the merge."""
    found = made.changed() if made is not None else []
    if found:
        raise Red("checkout", 1, "a step of %s changed the checkout it ran in, so what it and the "
                  "next ones judge is not %s:\n%s" % (_state().reached, made.sha, "\n".join(found)))


def unplace(made):
    """Remove the checkout `place` gave, if any. A cut that falls meanwhile waits for the end of
    the removal, and is raised then; what the gate's grace does not leave time for, its runner
    removes. A removal that fails is one line and changes no result."""
    if made is None:
        return
    held = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGTERM,))
    try:
        made.remove()
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)


def check(checks, tree, root, gid, log, made):
    """The seam's check, of `tree` in place or in the checkout `made`; red, or nothing."""
    code, begin = checks.run(tree, root, gid, log) if made is None \
        else checks.run(tree, root, gid, log, made)
    if code != 0:
        raise Red("check", code, unrun=refused(log, begin) if begin is not None else "")


def land(repo, branch, sha, message, log=None, dry=False, root=None, gid=None, fresh=False,
         checks=None):
    with operation(LandState):
        return _land(repo, branch, sha, message, log, dry, root, gid, fresh, checks)


def hygiene_scans(tree, span, env, made, report):
    """Run tree then range, checking the placed checkout after each scan."""
    def scan(command):
        shown, argv, its_env = command
        report("hygiene: %s in %s" % (shown, tree))
        code = run_scan(tree, "hygiene", argv, its_env)
        if code:
            raise Red("hygiene", code)

    whole = tree_scan(tree, env)
    if whole is not None:
        scan(whole)
        unchanged(made)
    road = range_scan(tree, env)
    if road is not None:
        scan(road(span))
    unchanged(made)
    if road is None and whole is not None:
        report(unscanned(tree, span))
        return "range not scanned"
    return ""


def _land(repo, branch, sha, message, log, dry, root, gid, fresh, checks):
    """The steps; True when a dry run stopped after its reads (land4 R11)."""
    if checks is None:
        checks = PlainChecks()
    at("repo")
    blocks = worktrees(repo)
    at("merge-file")
    if not (os.path.isfile(message) and os.access(message, os.R_OK)):
        raise Red("merge-file", note="cannot read " + message)
    require_merge_text(message, branch)
    at("refs")
    require_refs(repo)
    at("main")
    require_main(repo)
    at("worktree")
    tree = require_worktree(blocks, branch)
    at("sha")
    given = None
    if stamps(tree):
        given, head = taken_head(repo, tree, branch, sha, dry)
        head = ready(repo, tree, branch, given, head, dry)
        if dry:
            print(checks.dry(root, repo, tree, branch, given, head, fresh, True), flush=True)
            return True
        sha = head
    elif dry:
        print("ready: no stamp target; a branch behind main is red sha", flush=True)
        try:
            head = require_sha(repo, branch, sha)       # brief 2, R7: the sha the landing reads
        except Red:
            print("check: would run its own (sha)", flush=True)
            return True
        print(checks.dry(root, repo, tree, branch, head, head, fresh, False), flush=True)
        return True
    at("sha")
    full = require_sha(repo, branch, sha)
    given = given or full
    at("main")
    ours, merged = require_no_overlap(repo, full, branch)
    at("checkout")
    made = None
    try:
        made = place(checks, repo, full, ours, root, gid, log)
        where, env = (tree, None) if made is None else (made.tree, checks.scan_env(made))
        at("merge-file")
        scan_message(repo, where, full, ours, merged, message, env)
        unchanged(made)
        at("settle")
        note("settle: %s..%s in %s" % (ours, full, repo))
        screened, settled_on = require_settle(repo, full, ours), ours

        at("check")
        kept, why = (None, "--fresh") if fresh else (None, "") if root is None \
            else checks.kept(root, repo, tree, branch, given, full, ours)
        if kept:
            _state().kept = kept
            note("check: kept %s, make check exit 0 on this tree in %s with main at %s"
                 % (kept, tree, ours))
        else:
            if why:
                note("check: runs its own (%s)" % why)
            check(checks, tree, root, gid, log, made)
            unchanged(made)
        at("hygiene")
        span = "%s..%s" % (MAIN if made is None else made.main, full)
        _state().unscanned = hygiene_scans(where, span, env, made, note)

        at("sha")
        require_sha(repo, branch, sha)
        at("main")
        require_main(repo)
        ours, merged = require_no_overlap(repo, full, branch)
        at("worktree")
        tree = require_worktree(worktrees(repo), branch)
        where = tree if made is None else made.tree
        at("merge-file")
        require_merge_text(message, branch)
        scan_message(repo, where, full, ours, merged, message, env)
        unchanged(made)
    finally:
        unplace(made)       # before main's last read, so no time passes between it and the merge
    if ours != settled_on:
        at("settle")
        note("settle: main moved during the check; %s..%s in %s" % (ours, full, repo))
        screened = require_settle(repo, full, ours)
    at("refs")
    require_refs(repo)
    at("sha")
    require_main_unmoved(repo, ours, full, branch)
    at("merge")
    note("merge: %s into main in %s" % (full, repo))
    before, landed = merge(repo, full, message)
    note(_state().stands)
    at("settle-tree")
    require_settled_tree(repo, before, landed, screened)
    cleanup_branch(repo, tree, branch, full)


def cleanup_branch(repo, tree, branch, full, step=at):
    """Remove only a merged branch still at the commit we checked."""
    step("remove")
    drop_venv_link(tree)
    code = run(repo, "git", "worktree", "remove", tree)
    if code != 0:
        raise Red("remove", code, tree + " stays")
    step("branch")
    # `branch -d` tests the branch's upstream, so these two reads are its test here.
    if read(repo, "merge-base", "--is-ancestor", full, MAIN)[0] != 0:
        raise Red("branch", note="%s is not on main; %s stays" % (full, branch))
    if read(repo, "rev-parse", "--verify", "-q", "refs/heads/" + branch)[1] != full:
        raise Red("branch", note="%s has moved past %s; it stays" % (branch, full))
    code = run(repo, "git", "branch", "-D", branch)
    if code != 0:
        raise Red("branch", code, branch + " stays")


def main(argv, log=None, dry=False, root=None, gid=None, fresh=None, checks=None):
    with job_state(LandState()) as state, cli_environment():
        return _main(state, argv, log, dry, root, gid, fresh, checks)


def _main(state, argv, log, dry, root, gid, fresh, checks):
    name = "?"
    try:
        if len(argv) != 4:
            raise Red("usage", 2, USAGE)
        at("repo")
        name = os.path.basename(os.path.normpath(argv[0]))
        repo = resolve_repo(argv[0])
        name = os.path.basename(repo)
        if fresh is None:
            fresh = os.environ.get(FRESH) == "1"
        state.dispatching = True
        if land(repo, argv[1], argv[2], os.path.abspath(argv[3]), log, dry, root, gid, fresh,
                checks=checks):
            print("land %s: dry run, nothing queued" % name, flush=True)
            return 0
    except Exception as err:
        red = err if isinstance(err, Red) else Red(state.reached, 1, "%s: %s" % (type(err).__name__, err))
        for text in (red.note, state.stands):
            if text:
                note(text)
        print("land %s: red %s exit %d%s%s%s" % (name, red.step, red.code,
                                                 red.unrun and ", unrun " + red.unrun,
                                                 state.left and ", " + state.left,
                                                 state.readied and ", as " + state.readied)
              + (state.kept and ", check " + state.kept), flush=True)
        return red.code
    print("land %s: ok %s, main readied%s%s%s" % (
        name, argv[2], state.unscanned and ", " + state.unscanned,
        state.readied and ", as %s%s" % (state.readied, state.plugin and ", plugin " + state.plugin),
        state.kept and ", check " + state.kept), flush=True)
    return 0
