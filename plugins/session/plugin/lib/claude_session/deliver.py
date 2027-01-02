"""deliver: `--install` on `gate publish` and `gate land`, what was pushed installed
(packet land5b-install; a repository of components, row in1-install-one-repo).

  agentik session gate publish <repo>... [--install] [--dry-run]
  agentik session gate land <repo> <branch> <sha> <merge-file> [--push] [--install] [--dry-run]

It runs in the caller's own process after a repo's ok publish line (or, for `gate land
--install` with no `--push`, after an ok land line), never in a gate job; publish's caller
refusal has already held. Stdout is one line a repo, after its publish (or land) line:

  install <repo>: ok <N>@<M> <old> to <new>[, make install]     exit 0
  install <repo>: ok <N>@<M> <new>, already installed[, make install]   exit 0
  install <repo>: ok, make install                              exit 0
  install <repo>: ok, nothing to install here                   exit 0, --dry-run (R35)
  install <repo>: would run <command>; <command>...             exit 0, --dry-run
  install <repo>: held install: <what is live>                  exit 1, nothing run
  install <repo>: red unpushed exit 1                           nothing run
  install <repo>: red tree exit 1                               nothing run
  install <repo>: red ancestry exit <1 or 2>                    nothing run
  install <repo>: red install exit <code>                       the step's own code

Pushed (R2): main's head S is `refs/remotes/<remote>/main` or its ancestor, read as publish
reads it, no fetch; a dry publish's `would push` line reads as pushed. Only S is installed
(review 1, F1): main is checked out at S, every tracked file is S (publish's tree read) and no
untracked file stands that git does not ignore, entries under `.claude/` aside (a checkout's
worktrees live there); else `red tree`, the first path in a note. An ignored file is the
machine's own, as it is for `make check`. The hold (R3), read after that, nothing of the repo
installed while: a line of the process list names a relay `run`, `gate` or `plan`
(`relay_pid`), or the list cannot be read; this tool's unattended state names a running row
(`unattended.status`), or the newest run's ledger exists and cannot be read (review 1, F7);
the gate's queue holds an entry, running or queued, on the repo's key (the checkout or a
worktree of it). Held, a note gives the command to
repeat; there is no poll and no relay verb is run. A version is printed only where it is one
plain token of letters, digits, `.`, `+` and `-`, at most 64 long, else `?` (F4), so no file's
text makes a second line.

Ancestry (hq ADR 146; row s2-cutover-ancestry-refusal R5), read once after the hold and before
the first step, under `--dry-run` too: where S holds an `import.lock`, each component's final tag
must be in its own import, each installed plugin's commit an ancestor of S, and the root ledger
and the marketplace's folders must resolve (`agentik_core.ancestry.guard`). Else `red ancestry`,
exit 1, or 2 where something it reads cannot be read, each finding in a note; no `claude` starts
and no gate job is queued. What records no commit is named in a note and refuses nothing. A
repository with no `import.lock` is not judged; a folder that is no repository's top is refused,
exit 1 (hq ADR 163).

What is installed (R4), each command a note before it runs: (1) the plugin `<repo>/plugin/
.claude-plugin/plugin.json` names, N, where Claude Code's installed-plugins file has an id
`N@M` with an entry of the user's own scope (`user`, `managed` or none; of several ids, the
first by name): `claude plugin marketplace update M`, then `claude plugin update N@M`, in the
user's home; N or M other than lowercase letters, digits and dashes opening with a letter or a
digit is `red install exit 1`, nothing run, so no word from a file is a command's option. Where
the entry's version is plugin.json's before anything ran, `already installed`: the plugin's two
commands are skipped and nothing else (review 1, F3). (2) a Makefile at S (the first of
`GNUmakefile`, `makefile` and `Makefile` that S holds, read from git, as make takes the first)
with a rule line whose targets hold the word `install`: `make install` queued as a gate job on
the repo's key and waited for, its strict code the step's; it runs on every call that is not
held and not dry, so a red one is run again by the next. No `make` runs outside that job (F2):
a target that only an included file gives is not seen. hq measured twice on a
Mac that `claude plugin update` and `marketplace update` leave Claude Code's user settings file
alone (R8), so no edit-gates list is read.

A repository of components (row in1-install-one-repo): where S holds no root `plugin/` and a
root `.claude-plugin/marketplace.json` names plugins whose `source` is a folder inside the
repository, or `components.tsv` names folders whose Makefile at S has an `install` rule, each
such component is installed in turn, `relay` first, then `session` (R36), then the table's
order, then the marketplace's, `commons` last (R1, R4, R10), save that a component another's
plugin.json at S names in `dependencies` (a version pin: an object's key, a list's string or the
`name` of a list's object, R39) installs just before the first that names it, and a pin cycle is
red with nothing installed (R35); `commons` stays last whatever pins it (R41). An entry that
orders nothing is named in a note (R39). With `--install` and nothing to install, the line is
`red install exit 1` with the reason, and `--dry-run` prints `ok, nothing to install here` (R35).
A repository of components where no component installed anything and none was found installed
already is the same red, after its components' lines; its `--dry-run` stays ok (R40). A plugin is
found at its `source` folder as the file gives it, whatever its last part; its component folder is
the one above a source named `plugin`, else the source folder itself (R14). A plugin is
keyed by its source folder: two entries with two sources below one component folder are two
plugins, each with its line, the folder's `make install` run once a call, and two entries on one source are red for the run, both
named (R25). A component's role, `session` first and `commons` last, is read from the table's
name of its folder, never from the name printed for one of a folder's two plugins (R27) nor from
a marketplace entry's name: a folder the table does not name has no role and installs as any
other component (R31). Every
file is read from S's blob, never through the working tree (R17). The
unpushed, tree and hold reads above run once, before any component (R6). Each component: (1) as
above, from its own `plugin.json` at S, its installed id read by the marketplace entry's name,
then by plugin.json's (R14), and only an id `N@M` with M the marketplace file's `name`: an id of
another marketplace is named in a note, never updated (R15); the marketplace updated once in the
run, before its first plugin (R2); (2) `make install` as a gate job in the component's folder
where its plugin step ran, or where none ran and the gate's newest `make install` result on that
folder is red (R16: a red one is run again by the next call, whatever it placed), read from
every result the gate keeps, in one scan a call before the first component, a result there that
cannot be opened or parsed counted as red (R22); the gate keeps a result 14 days after it ended
(`gate.KEEP`) on this machine's state root, and where it keeps no `make install` result for the
folder (a first call, another machine, a result pruned) the launcher's read below holds, as on
main; or its launcher (the one `agentik-*` file of its plugin folder's `bin` at S, under
`$PREFIX/bin`, else `$HOME/.local/bin`) is absent or its `--version` line does not hold
plugin.json's version (R3). `commons`, which places the suite's `agentik` command and has no
version of its own, runs its `make install` last where any other component's ran in the call, or
where by the same scan another component's newest green `make install` is newer than its own
newest green one, so a call that stopped after a launcher step is made whole by the next (R23),
and is named and not run otherwise (R10). An install recipe that `UNSOUND` matches is never run
unattended: one that runs `uv tool install` (the observer's: its launcher is placed outside a
gate job's tree) or a `claude plugin` install or update of its own; nor is a component with no
version or no launcher to compare; each says `make install not run here`, its reason in a note.
The agentik marketplace's suite commands on PATH must independently describe the correct tool
at S's version or newer, even when the plugin is current or the recipe is skipped. The shared
agentik command has its own VERSION line. A failed verification stops at that component after
publication. Dry runs do not verify commands.

Lines:

  install <repo>/<c>: ok <N>@<M> <old> to <new>[, make install]
  install <repo>/<c>: ok <N>@<M> <new>, already installed[, make install]
  install <repo>/<c>: ok <launcher> <version>, already installed
  install <repo>/<c>: ok, make install
  install <repo>/<c>: ok, not installed for this user
  install <repo>/<c>: ...[,] make install not run here
  install <repo>/<c>: would run <command>; <command>...           --dry-run (R5)
  install <repo>/<c>: red install exit <code>                     the run stops here
  install <repo>/<c>: not run, <repo>/<red c> is red
  install <repo>: ok, <n> components[, --dry-run]                 exit 0
  install <repo>: red install exit <code>                         the first red's code; 1 by R40

A marketplace file that names no plugin found inside the repository, an entry whose folder S
does not hold, or a marketplace `name` that is no plain word is `red install exit 1` for the run,
never a pass on zero targets (R7, R18); so is a root `plugin/.claude-plugin/plugin.json` that S
holds as a symbolic link, or below a linked folder, which is never followed, in a repository with
no marketplace file (R24); where a marketplace file names the plugins, such a root `plugin` is not
read and the components install (R28), unless an entry is read through a link: an entry whose
source is the root `plugin`, or whose `plugin.json` S holds as a link or below a linked folder, is
R24's red, with `--dry-run` and beside a root install rule too (R30). `ok, nothing
to install here` is the line of a repository with no plugin, no marketplace file and no install
rule.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import time

from . import gate, gitinfo, land

HOLDS = ("run", "gate", "plan")
PROGRAMS = ("relay", "agent-" + "relay", "agentik-relay")    # its old name, spelt so
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")     # where `ps -E` starts a process's environment
PART = re.compile(r"[a-z0-9][a-z0-9-]*\Z")          # a plugin id's name and its marketplace
VERSION = re.compile(r"[A-Za-z0-9.+-]{1,64}\Z")     # a version printed as it is (F4)
OWN = ("user", "managed", None)
MAKEFILES = ("GNUmakefile", "makefile", "Makefile")     # make's own order
PS_WALL = 10
VERSION_WALL = 10       # seconds a launcher's `--version` may take (R3)
DROP = land.DROPPED     # the eight names land.main drops (F5)
MARKET = ".claude-plugin/marketplace.json"      # a repository of components (R1)
TABLE = "components.tsv"
ROOT_JSON = "plugin/.claude-plugin/plugin.json"     # a repository that is one plugin
FIRST = "session"       # installs first (R4): the verb's own component
ZERO = "relay"          # installs before FIRST where no pin is declared (R36)
LAST = "commons"        # installs last, where any launcher step ran (R10): it places `agentik`
# A recipe line of an `install` rule that this verb never runs unattended (R3), and why.
UNSOUND = (
    (re.compile(r"\buv\s+tool\s+install\b"),
     "its install runs `uv tool install`, which places its launcher outside a gate job's tree"),
    (re.compile(r"\bplugin\s+(?:install|update)\b"),
     "its install runs a `claude plugin` install or update itself, which would install the plugin "
     "for a user who never had it"),
)


class Red(Exception):
    def __init__(self, code, note=None):
        super().__init__(note or "")
        self.code, self.note = code, note


def shown(version):
    """The version as printed: one plain token, else `?` (review 1, F4)."""
    return version if isinstance(version, str) and VERSION.match(version) else "?"


def note(text):
    print("install-step: " + text, file=sys.stderr, flush=True)


def relay_pid(text):
    """The pid of the first line whose program's base name is `relay`, its old `agent-` name or
    `agentik-relay` with `run`, `gate` or `plan` among its later words, or `agentik relay
    <one of them>`; None when no line holds. The words stop at the first `NAME=value` word, so
    an environment value's text is never a word; each prefix of the words, joined by one space,
    is tried as the program, so a relay under a path with a space holds (agentik-commons'
    update hold, its review 1 F3)."""
    for row in text.splitlines():
        parts = row.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        words = []
        for word in parts[1:]:
            if ASSIGN.match(word):
                break
            words.append(word)
        for k in range(1, len(words) + 1):
            program, rest = os.path.basename(" ".join(words[:k])), words[k:]
            if program in PROGRAMS and any(w in HOLDS for w in rest):
                return parts[0]
            if program == "agentik" and rest[:1] == ["relay"] and len(rest) > 1 \
                    and rest[1] in HOLDS:
                return parts[0]
    return None


def _processes(env):
    """(the list's text, None) or (None, why)."""
    ps = shutil.which("ps", path=env.get("PATH", ""))
    if not ps:
        return None, "no ps on PATH"
    try:
        import agentik_install
    except ImportError:
        return None, "no agentik_install beside the package"
    return agentik_install.processes(ps, timeout=PS_WALL)


def hold(repo, root, env):
    """What is live, as the held line's text, or None (R3)."""
    text, why = _processes(env)
    if text is None:
        return "the process list cannot be read (%s)" % why
    pid = relay_pid(text)
    if pid:
        return "a relay run, pid %s" % pid
    from . import unattended
    try:
        run = unattended.newest_run(env)
        if run is not None:
            try:
                with open(os.path.join(str(run), "ledger.jsonl"), "rb"):
                    pass
            except FileNotFoundError:
                pass
            except OSError as err:      # it exists and cannot be read (review 1, F7)
                return "the unattended run %s's ledger cannot be read (%s)" % (
                    os.path.basename(str(run)), type(err).__name__)
        st = unattended.status(env, time.time())
    except Exception as err:        # unreadable: the safe side
        return "the unattended state cannot be read (%s)" % type(err).__name__
    running = (st or {}).get("running")
    if running:
        return "unattended run %s, row %s" % (st.get("run"), running.get("row"))
    key = gate.repo_key(repo)
    for e in gate.entries(root):
        if gate.entry_key(e) == key and not gate.is_closed(root, e):
            return "gate job %s on %s" % (e.get("id"), gate.key_name(e))
    return None


def main_head(repo):
    """Main's head S, or None."""
    code, s = land.read(repo, "rev-parse", "--verify", "-q", land.MAIN + "^{commit}")
    return s if code == 0 and s else None


def pushed(repo):
    """True where main's head is its remote's main or an ancestor of it (publish's read)."""
    from . import publish
    try:
        remote = publish.remote_of(repo)
    except land.Red:
        return False
    s = main_head(repo)
    if s is None:
        return False
    code, r = land.read(repo, "rev-parse", "--verify", "-q", "refs/remotes/%s/main^{commit}" % remote)
    if code != 0 or not r:
        return False
    return r == s or land.read(repo, "merge-base", "--is-ancestor", s, r)[0] == 0


def off_tree(repo, s):
    """The first thing that keeps the checkout from being S, or None (review 1, F1): main
    checked out at S, every tracked file S (publish's `diff S` read), no untracked file git does
    not ignore, entries under `.claude/` aside."""
    code, head = land.read(repo, "symbolic-ref", "-q", "HEAD")
    at = land.read(repo, "rev-parse", "--verify", "-q", "HEAD^{commit}")[1]
    if code != 0 or head != land.MAIN or at != s:
        return "HEAD, %s at %s, not main at %s" % (head or "detached", at or "nothing", s)
    code, paths = land.read_z(repo, "diff", "--no-ext-diff", "--name-only", "-z",
                              "--ignore-submodules=none", s, "--")
    if code != 0 or paths:
        return paths[0] if paths else "(git diff failed)"
    code, paths = land.read_z(repo, "ls-files", "-z", "--others", "--exclude-standard")
    if code != 0:
        return "(git ls-files failed)"
    for path in paths:
        if not path.startswith(".claude/"):
            return path
    return None


def _json(path):
    """The file's JSON object, {} when absent, unreadable or no object (hooks' own reader)."""
    from pathlib import Path
    from . import hooks
    return hooks._load_json(Path(path))


def _installed_path(env):
    home = env.get("HOME") or ""
    config = env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
    return os.path.join(config, "plugins", "installed_plugins.json")


def _installed(env):
    got = _json(_installed_path(env)).get("plugins")
    return got if isinstance(got, dict) else {}


def ancestry(repo, s, env):
    """0 where S may be installed, else the red's code, each line of the guard in a note. A guard
    that cannot be imported or run is 2, never a pass."""
    try:
        from agentik_core import ancestry as core      # the bundle; never at the module's import
        got = core.guard(repo, _installed_path(env), ref=s, env=env, needed=True,
                         bindir=os.path.join(prefix(env), "bin"))
    except Exception as err:
        note("ancestry: error: the check did not run (%s: %s)" % (type(err).__name__, err))
        return 2
    for text in got.lines:
        note(text)
    return got.code


def ids(env, n):
    """[(id, its version)] of N's ids with an entry of the user's own scope, by name."""
    out = []
    for pid, recs in sorted(_installed(env).items()):
        if not isinstance(pid, str) or pid.partition("@")[0] != n or "@" not in pid:
            continue
        for rec in (recs if isinstance(recs, list) else ()):
            if isinstance(rec, dict) and rec.get("scope") in OWN:
                v = rec.get("version")
                out.append((pid, v if isinstance(v, str) else None))
                break
    return out


def _doc(text):
    """The JSON object of a file's text at S (`blob`), {} where it is absent, does not parse or is
    no object: a file of the repository, never one reached through the working tree (R17)."""
    if text is None:
        return {}
    try:
        doc = json.loads(text)
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def plugin(doc, env, entry=None, market=None):
    """None (no plugin step), or (N, M, old, wanted), from plugin.json's object at S. `entry`, in
    a repository of components, is the marketplace entry's name (a plain word): its installed id
    is read first, then plugin.json's name's (R14); N is the name of the id found. `market`, the
    repository's marketplace file's name: only an id `N@<market>` is taken, and an id of another
    marketplace is named in a note and never updated (R15)."""
    if "name" not in doc:
        return None
    n = doc["name"]
    if not isinstance(n, str) or not PART.match(n):    # present and no plain word (F6)
        raise Red(1, "plugin.json's name %s is not lowercase letters, digits and dashes, so "
                     "it is never a command's word" % repr(n)[:60])
    names = [entry] if entry and entry != n else []
    found = [got for x in names + [n] for got in ids(env, x)]
    if market is not None:
        for pid, _ in found:
            if pid.partition("@")[2] != market:
                note("%s is of another marketplace than the repository's %s, so this verb never "
                     "updates it" % (pid[:80], market))
        found = [got for got in found if got[0].partition("@")[2] == market]
    if not found:
        note("no installed id %s@<marketplace> of the user's scope; no plugin step"
             % " or ".join(names + [n]))
        return None
    pid, old = found[0]
    n = pid.partition("@")[0]
    m = pid.partition("@")[2]
    if not PART.match(m):
        raise Red(1, "the installed id %r has a marketplace that is not lowercase letters, "
                     "digits and dashes, so it is never a command's word" % pid[:80])
    wanted = doc.get("version")
    return n, m, old, wanted if isinstance(wanted, str) else None


def _clean(env):
    return {k: v for k, v in env.items() if k not in DROP}


def install_rule(text):
    """A rule line whose targets hold the word `install` (review 1, F2): a line that is no
    recipe line, with a `:` that opens no assignment (`:=`, `::=`) and no `=` before it."""
    for row in text.splitlines():
        if row.startswith("\t"):
            continue
        head, colon, tail = row.split("#", 1)[0].partition(":")
        if not colon or "=" in head or tail.lstrip(":").startswith("="):
            continue
        if "install" in head.split():
            return True
    return False


def _git_out(repo, *argv: str) -> str | None:
    """Return text or None on nonzero exit. An interrupted read cannot prove absence."""
    try:
        from agentik_core import gitguard   # D1: git refuses a planted folder (way W1)
        p = gitinfo.run_git(gitguard.git_argv(None, argv), cwd=repo, env=gitguard.git_env(),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Red(124, "Git timed out while reading installation inputs.") from None
    except OSError:
        raise Red(1, "Cannot start Git to read installation inputs.") from None
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


def blob(repo, s: str, path: str) -> str | None:
    """The text of `path` at S, or None where S holds no such file."""
    return _git_out(repo, "cat-file", "blob", "%s:%s" % (s, path))


def linked(repo, s, path):
    """The first of `path` and the folders above it that S holds as a symbolic link, else None
    (R24): a link's blob is its text and a path below a linked folder has none, so neither is
    read as the file it names."""
    parts = path.split("/")
    heads = ["/".join(parts[:k]) for k in range(1, len(parts) + 1)]
    text = _git_out(repo, "ls-tree", "-z", s, "--", *heads) or ""
    links = set()
    for row in text.split("\0"):
        meta, _, name = row.partition("\t")
        if meta.split(" ")[0] == "120000":
            links.add(name)
    return next((h for h in heads if h in links), None)


def _through(link, s, whose, path):
    """R24's red: `path`, whose's `plugin.json`, is read through the link `link` at S, which is
    never followed, so nothing is installed (R24, R30)."""
    return Red(1, "%s at %s is a symbolic link, so %s %s is not read through it and nothing is "
                  "installed; commit the file itself" % (link, s[:12], whose, path))


def makefile(repo, s, folder=""):
    """The text of the Makefile make would read at S in `folder` (the repo's top by default),
    or None; read with git alone, so no `make` runs outside the gate job (review 1, F2)."""
    for name in MAKEFILES:
        text = blob(repo, s, posixpath.join(folder, name) if folder else name)
        if text is not None:
            return text
    return None


def has_install(repo, s, folder=""):
    """The Makefile make would read at S, in `folder`, has an `install` rule."""
    text = makefile(repo, s, folder)
    return text is not None and install_rule(text)


def unsound(text):
    """Why the `install` rule's recipe in a Makefile's text is not run unattended (R3), or None:
    a recipe line of a rule whose targets hold `install` matches a pattern of `UNSOUND`."""
    inside = False
    for row in text.splitlines():
        if row.startswith("\t"):
            if inside:
                for rx, why in UNSOUND:
                    if rx.search(row):
                        return why
            continue
        if row.strip() and not row.lstrip().startswith("#"):
            inside = install_rule(row)
    return None


def _inside(path):
    """`path` as a folder of the repository relative to its top, or None: a string, not
    absolute, not the top itself and never above it once normalised."""
    if not isinstance(path, str) or not path.strip() or path.startswith("/"):
        return None
    rel = posixpath.normpath(path.strip())
    if rel in (".", "") or rel == ".." or rel.startswith("../"):
        return None
    return rel


def _label(name, folder):
    """A component's name as printed: one plain word, else its folder's base name, else `?`."""
    for word in (name, posixpath.basename(folder)):
        if isinstance(word, str) and PART.match(word):
            return word
    return "?"


def components(repo, s):
    """The components of a repository of components at S (R1), [(name, folder, plugin folder,
    marketplace entry's name or None, the marketplace file's name or None, role)] in the order
    they install (R4): relay first, then session (R36), then `components.tsv`'s order, then the marketplace's for a
    folder the table does not name. None where S holds a root `plugin/` or neither file names a
    component, so the repository is read as one (today's behaviour). A marketplace file that
    names no plugin found inside the repository is red (R7); in a repository read by its root
    `plugin/` alone, a root `plugin.json` that S holds as a symbolic link, or below a linked
    folder, is red (R24), and beside a marketplace file such a link is not read (R28), so long as
    no entry is read through it or through any link: such an entry is R24's red (R30). A plugin
    is keyed by its source folder: two entries with two sources below one folder are two
    components of that folder, a table's row giving way to its entries' names, and two entries on
    one source are red (R25).
    The role, which `FIRST` and `LAST` are read against, is the table's name of the folder, never
    the printed name of one of a folder's two plugins (R27); a folder the table does not name has
    none (None), whatever its entry's name (R31)."""
    text, market = blob(repo, s, MARKET), None
    link = linked(repo, s, ROOT_JSON)
    if link is not None and text is None:   # never followed, never the zero-target pass (R24)
        raise _through(link, s, "the root plugin's", ROOT_JSON)
    if link is None and blob(repo, s, ROOT_JSON) is not None:
        return None
    found: list[tuple[object, str, str]] = []  # name, folder, unique plugin folder (R25)
    if text is not None:
        market = _doc(text).get("name")
        if not isinstance(market, str) or not PART.match(market):     # the id's M (R15)
            raise Red(1, "%s at %s has the name %s, not lowercase letters, digits and dashes, so "
                         "no id of it is a command's word" % (MARKET, s[:12], repr(market)[:60]))
        named = _doc(text).get("plugins")
        for entry in (named if isinstance(named, list) else ()):
            entry = entry if isinstance(entry, dict) else {}
            src = _inside(entry.get("source"))
            if src is None:
                note("the marketplace's plugin %s has no folder inside the repository; skipped"
                     % _label(entry.get("name"), ""))
                continue
            own = src + "/.claude-plugin/plugin.json"
            through = linked(repo, s, own)
            if through is not None:     # read through a link, the root plugin's too (R24, R30)
                raise _through(through, s, "the root plugin's" if src == "plugin" else
                               "the plugin %s's" % _label(entry.get("name"), src), own)
            if blob(repo, s, own) is None:
                raise Red(1, "%s at %s names the plugin %s in %s, which holds no "
                             ".claude-plugin/plugin.json there, so nothing is installed"
                          % (MARKET, s[:12], _label(entry.get("name"), src), src))
            # the plugin folder as the file gives it, whatever its last part (R14); the
            # component folder is the one above a `plugin`, else the plugin folder itself
            folder = posixpath.dirname(src) if posixpath.basename(src) == "plugin" else src
            twin = [c[0] for c in found if c[2] == src]
            if twin:        # one source, two entries: which id is it? (R25)
                raise Red(1, "%s at %s names the plugins %s and %s on one source %s, so neither is "
                             "installed" % (MARKET, s[:12], _label(twin[0], src),
                                            _label(entry.get("name"), src), src))
            found.append((entry.get("name"), folder, src))
        if not found:
            raise Red(1, "%s at %s names no plugin found inside the repository, so nothing "
                         "would be installed; a marketplace file is never a pass on zero targets"
                         % (MARKET, s[:12]))
        if link is not None:        # no entry is read through it: the file names them (R28)
            note("%s at %s is a symbolic link and is not read; %s names the plugins"
                 % (link, s[:12], MARKET))
    table: list[tuple[str, str]] = []
    for row in (blob(repo, s, TABLE) or "").splitlines():
        cols = row.split("\t")
        if row.startswith("#") or len(cols) < 2:
            continue
        folder = _inside(cols[1])
        if folder is not None and folder not in [f for _, f in table]:
            table.append((cols[0].strip(), folder))
    listed = dict((f, n) for n, f in table)
    out: list[tuple[object, str, str, object, str | None]] = []
    for n, f in table:
        mine = [c for c in found if c[1] == f]   # a folder's plugins, keyed by source (R25)
        if mine:
            out += [(n if len(mine) == 1 else e, f, p, e, n) for e, _, p in mine]
        elif has_install(repo, s, f):
            out.append((n, f, f + "/plugin", None, n))
    out += [(n, f, p, n, None) for n, f, p in found if f not in listed]   # no role (R31)
    if text is None and not out:
        return None
    entries = [(_label(name, f), f, p, e if isinstance(e, str) and PART.match(e) else None,
                market, None if r is None else _label(r, f)) for name, f, p, e, r in out]
    # stable: relay, then session first (R36), commons last (R10), else as read; by the
    # folder's role (R27)
    rank = {ZERO: -1, FIRST: 0, LAST: 2}
    entries.sort(key=lambda c: rank.get(c[5], 1) if c[5] is not None else 1)
    return pinned(repo, s, entries)


def _pins(doc):
    """What plugin.json's `dependencies` pins, (names, other entries): an object's keys, a list's
    strings, or the `name` of each object of a list. An entry in no such form, or a whole value
    that is neither an object nor a list, is among the others; null is no pin (R39)."""
    deps = doc.get("dependencies")
    if deps is None:
        return [], []
    if not isinstance(deps, (dict, list)):
        return [], [deps]
    names, other = [], []
    for d in deps:
        word = d.get("name") if isinstance(d, dict) else d
        if isinstance(word, str):
            names.append(word)
        else:
            other.append(d)
    return names, other


def pinned(repo, s, found):
    """`found` in the order of the version pins (R35): a component whose plugin.json at S (read
    from its blob, R17) names another in `dependencies` installs after it, the pinned one moved
    up to just before the first that pins it; the rest keep their order. An entry that is no pin,
    a pin of no component here and a pin to itself are each named in a note (R39), and so is
    another component's pin of commons, which stays last (R10 over R35, R41); none of them orders
    anything. A pin cycle is red, named, and nothing is installed."""
    by = {}
    for i, c in enumerate(found):
        for word in (c[0], c[3], c[5]):
            by.setdefault(word, i)
    deps = []
    for i, c in enumerate(found):
        mine = []
        names, other = _pins(_doc(blob(repo, s, c[2] + "/.claude-plugin/plugin.json")))
        for x in other:
            note("%s pins %s, which is in no form a pin is read in (an object's key, a list's "
                 "name, a list's object with a name); it orders nothing" % (c[0], repr(x)[:60]))
        for word in names:
            j = by.get(word)
            if j is None:
                note("%s pins %s, which is no component here; the pin orders nothing"
                     % (c[0], word if PART.match(word) else repr(word)[:60]))
            elif j == i:
                note("%s pins itself; the pin orders nothing" % c[0])
            elif found[j][5] == LAST and c[5] != LAST:
                note("%s pins %s, whose make install runs last, after every other component's; "
                     "the pin orders nothing" % (c[0], found[j][0]))
            elif j not in mine:
                mine.append(j)
        deps.append(sorted(mine))
    order, state = [], {}
    for top in range(len(found)):
        path = [(top, iter(deps[top]))]
        if state.get(top):
            continue
        state[top] = 1      # 1: on the path, 2: placed
        while path:
            i, rest = path[-1]
            j = next(rest, None)
            if j is None:
                path.pop()
                state[i] = 2
                order.append(i)
            elif state.get(j) == 1:
                ring = [k for k, _ in path][[k for k, _ in path].index(j):] + [j]
                raise Red(1, "the components' version pins make a pin cycle, %s, so none is "
                             "installed first and nothing is installed"
                          % " pins ".join(found[k][0] for k in ring))
            elif not state.get(j):
                state[j] = 1
                path.append((j, iter(deps[j])))
    return [found[i] for i in order]


def launcher_name(repo, s, folder, plug):
    """The launcher a component's install places: the one `agentik-*` file in the `bin` of its
    plugin folder `plug` at S, `agentik-<name>` where there are several; None where there is
    none."""
    text = _git_out(repo, "ls-tree", "--name-only", "%s:%s/bin" % (s, plug)) or ""
    names = [n for n in text.splitlines() if n.startswith("agentik-") and PART.match(n)]
    own = "agentik-" + posixpath.basename(folder)
    if own in names:
        return own
    return names[0] if len(names) == 1 else None


def prefix(env):
    """The prefix a Makefile's install writes under: `PREFIX` as make reads it, else
    `$HOME/.local` (each component's `PREFIX ?= $(HOME)/.local`)."""
    return env.get("PREFIX") or os.path.join(env.get("HOME") or "/", ".local")


def _external(repo, path):
    """No relative lookup from the caller's cwd and no executable from the source checkout."""
    top = os.path.realpath(repo)
    return os.path.isabs(path) and os.path.commonpath((os.path.realpath(path), top)) != top


def _answer(repo, path, args, env, wall):
    """One uncached command read. Use the doctor's bounded pipe and reap the process group."""
    from . import doctor
    child = _clean(env)
    child["PWD"] = "/"
    child.pop("PYTHONPATH", None)
    child["PATH"] = os.pathsep.join(d for d in child.get("PATH", "").split(os.pathsep)
                                    if _external(repo, d))
    try:
        p = subprocess.Popen([path, *args], cwd="/", env=child, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except (OSError, ValueError):
        return None
    out = doctor._drain(p, wall, 1 << 20)
    if out is not None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return out if p.returncode == 0 else None


def launcher_holds(path, version, env, repo):
    """The prefix check selects the install steps. It never proves which command runs on PATH."""
    if not (_external(repo, path) and os.path.isfile(path) and os.access(path, os.X_OK)):
        return False
    out = _answer(repo, path, ["--version"], env, VERSION_WALL)
    lines = (out or b"").decode("utf-8", "replace").splitlines()
    return bool(lines) and version in lines[0].split()


def _suite_tool(comp, doc):
    """Only known suite identities. The marketplace and manifest must agree with the table.
    The relay's public binary is agentik-relay, not the Python serve helper found in plugin/bin.
    Observer's console script is placed by uv and is absent from plugin/bin altogether."""
    _, folder, _, entry, market, role = comp
    if market == "agentik":
        if role == LAST and entry is None and folder == "packages/commons":
            return LAST
        from . import doctor
        sibling = any(d["name"] == role and d["marketplace"] == market for d in doctor.SIBLINGS)
        if (entry == role == doc.get("name") and
                (sibling or role in ("session", "spec", "agents", "consult", "observer", "harness"))):
            return role
    return None


def _current(actual, wanted):
    from . import install
    have, need = install.order(shown(actual)), install.order(shown(wanted))
    return have is not None and need is not None and have >= need


def _described(out, tool):
    """Return the version only for a description the suite counts (GUIDE §11.2 and §11.3)."""
    try:
        doc = _doc(out.decode("utf-8")) if out else {}
    except (UnicodeError, RecursionError):
        return None
    if (doc.get("schema") != "agentik.describe/1" or doc.get("ok") is not True
            or doc.get("tool") != tool or not all(k in doc for k in ("summary", "repo", "plugin"))
            or not all(isinstance(doc.get(k), list) for k in ("needs", "verbs", "reads"))):
        return None
    seen = set()
    for read in doc["reads"]:
        if (not isinstance(read, dict) or read.get("kind") not in ("config", "doctor", "status")
                or not isinstance(read.get("argv"), list)
                or not all(isinstance(word, str) for word in read["argv"])):
            return None
        if read["kind"] in seen and read["kind"] != "status":
            return None
        seen.add(read["kind"])
    return doc.get("version")


def _verify_command(repo, s, tool, wanted, env, required):
    """Check PATH after installation, even for a skipped recipe. A command not selected for
    installation may be absent. An install that ran must also have left its launcher in place."""
    from . import install
    name = "agentik" if tool == LAST else "agentik-" + tool
    if tool == "relay":
        # Relay installs its Python helper under PREFIX but the public binary in BINDIR.
        bindir = env.get("BINDIR") or os.path.join(env.get("HOME") or "/", ".local", "bin")
    else:
        bindir = os.path.join(prefix(env), "bin")
    placed = os.path.join(bindir, name)
    selected = shutil.which(name, path=env.get("PATH", ""))
    if tool == LAST:
        # The dispatcher forwards describe and even --version to harness. Its installer
        # compares the VERSION line of the file itself.
        source = blob(repo, s, "packages/commons/bin/agentik") or ""
        match = re.search(r"^VERSION=(\S+)$", source, re.M)
        wanted = match.group(1) if match else None
    paths = [placed] if required else []
    if selected and selected not in paths:
        paths.append(selected)
    for path in paths:
        why = None
        if not _external(repo, path):
            why = "is relative or in the source checkout"
        elif not os.path.isfile(path) or not os.access(path, os.X_OK):
            why = "is missing or not executable"
        elif tool == LAST:
            found = install.read_launcher(path)
            if not _current(found and found["version"], wanted):
                why = "has an old or unreadable VERSION"
        else:
            out = _answer(repo, path, ["describe", "--json"], env, 2)
            if not _current(_described(out, tool), wanted):
                why = "failed describe --json or reported an old or invalid version"
        if why:
            where = "on PATH" if path == selected else "under the install prefix"
            if tool == "relay" and required and path == placed:
                where = "in BINDIR" if env.get("BINDIR") else "in $HOME/.local/bin (default BINDIR)"
            raise Red(1, "%s %s %s. Update %s to %s or newer, check PATH order and repeat "
                         "--install" % (name, where, why, name, shown(wanted)))


def _logged(root, gid):
    """The folder the first line of entry `gid`'s log names for a `make install` job (`gate
    <id>: <folder>: make install`, as the runner writes it before the job starts); "" where it
    names a job of another command; None where the log cannot be read or its first line is not
    the runner's."""
    try:
        with open(str(gate.entry_dir(root, gid) / "log"), "rb") as fh:
            first = fh.readline(65536).decode("utf-8", "replace").rstrip("\n")
    except OSError:
        return None
    head, end = "gate %s: " % gid, ": make install"
    if not first.startswith(head) or ": " not in first[len(head):]:
        return None
    if first.endswith(end) and len(first) > len(head) + len(end):
        return first[len(head):-len(end)]
    return ""


def scan(root):
    """Every `make install` result the gate keeps (R22), read once a call: {"last": {folder:
    (counter, id, exit)}, the newest result on each folder; "green": {folder: (counter, id)},
    its newest green one; "blind": (counter, id) or None, the newest result that is there and
    cannot be opened or parsed and whose log names no folder}. A result that cannot be read
    counts as red: on the folder its log's first line names, else on every folder. An entry with
    no result yet (queued or running) is no result. Read only; a gate folder that cannot be
    listed is red for the run."""
    out = {"last": {}, "green": {}, "blind": None}
    try:
        names = gate._result_names(root, strict=True)
    except gate.GateError as err:
        raise Red(1, "the gate's results cannot be read, so no red make install can be told "
                     "from a green one: %s" % err)
    for gid in names:                                   # newest first
        n = gate._counter(gid)
        try:
            r = gate._load(gate.result_path(root, gid), strict=True)
        except gate.GateError:
            r = False                                   # there, not opened or not parsed
        if r is None:
            continue
        if r is False:
            folder, code = _logged(root, gid), None
            if folder is None:
                out["blind"] = out["blind"] or (n, gid)
            if not folder:
                continue
        elif r.get("command") == ["make", "install"] and isinstance(r.get("repo"), str):
            folder, code = r["repo"], r.get("exit")
        else:
            continue
        out["last"].setdefault(folder, (n, gid, code))
        if code == 0:
            out["green"].setdefault(folder, (n, gid))
    return out


def last_red(state, top):
    """(id, exit) of the newest `make install` gate result on the folder `top` where it is not
    0, with exit None for a result that cannot be read, else None (R16, R22). `state` is the
    call's `scan`, every result the gate keeps, so a red step that placed the launcher is run
    again by the next call (land5b F3) for as long as the gate keeps its result: `gate.KEEP`, 14
    days after it ended, on this machine's state root. A newer green `make install` on the folder
    ends it; where the gate keeps none on the folder (a first call, another machine, a result
    pruned), the launcher's read holds, as on main."""
    real = os.path.realpath(top)
    last, blind = state["last"].get(real), state["blind"]
    if blind is not None and (last is None or blind[0] > last[0]):
        return blind[1], None
    if last is not None and last[2] != 0:
        return last[1], last[2]
    return None


def newer_green(state, top, others):
    """The id of a green `make install` result on one of the folders `others` that is newer
    than the newest green one on `top`, else None (R23): commons, which places the suite's
    command, follows a launcher step of a call that stopped before it."""
    own = state["green"].get(os.path.realpath(top), (0, None))[0]
    got = [state["green"][f] for f in others if f in state["green"]]
    best = max(got) if got else None
    return best[1] if best is not None and best[0] > own else None


def _claude(env, *argv):
    note("claude " + " ".join(argv))
    home = env.get("HOME") or ""
    code = land.run(home if os.path.isdir(home) else "/", "claude", *argv)
    if code != 0:
        raise Red(code)


def _make_install(repo, root, env, name):
    note("make install, a gate job on %s" % repo)
    wall = gate._config(env)["wall"]
    sid = env.get("CLAUDE_CODE_SESSION_ID") or ""
    caller = sid if gate._SID.match(sid) else None
    try:
        e = gate.enqueue(root, repo, ["make", "install"], _clean(env), [], wall,
                         "install " + name, caller, time.time())
    except gate.GateError as err:
        raise Red(1, "gate: %s" % err)
    gate.spawn_serve(root)
    note("queued %s on %s; result %s" % (e["id"], e["repo"], gate.result_path(root, e["id"])))
    rc, result = gate.wait(root, e["id"])
    if rc != 0 or result is None:
        raise Red(1, "%s has no result under %s" % (e["id"], gate.gate_dir(root)))
    note(gate.wait_line(result))
    gate.say_store_failed(result)
    code = gate.strict_code(result)
    if code != 0:
        raise Red(code)


def one(repo, s, comp, root, env, dry, run):
    """One component's install (R2, R3): the text after `install <repo>/<name>: `. `run` is the
    call's state: `markets`, each marketplace already updated, so each is updated once, before
    its first plugin; `made`, whether a component's `make install` ran (or, dry, would run), so
    commons's runs last where it did (R10); `scan`, the gate's `make install` results, read once
    before the first component (R22); `folders`, each folder whose `make install` ran, so two
    plugins of one folder run it once (R25); `others`, the folders of the components but commons,
    whose green `make install` newer than commons' own runs commons too (R23); `held`, whether a
    component installed anything or was found installed already (R40), also where its `make
    install` is skipped (R43): commons whose own last one is green, and a launcher at
    plugin.json's version, with no red one after it (R16), under a rule not run here. `role` is the
    folder's name in the table, which says whether it is commons (R27), None for a folder the
    table does not name (R31); `label` is printed."""
    updated = run["markets"]
    label, folder, where, entry, market, role = comp
    top = os.path.join(repo, *folder.split("/"))
    doc = _doc(blob(repo, s, where + "/.claude-plugin/plugin.json"))
    tool = _suite_tool(comp, doc)
    plug = plugin(doc, env, entry, market)
    agreed = bool(plug) and plug[3] is not None and plug[2] == plug[3]
    run["held"] = run["held"] or agreed
    steps, parts = [], ["ok"]
    if plug and not agreed:
        if plug[1] not in updated:
            steps.append(["plugin", "marketplace", "update", plug[1]])
        steps.append(["plugin", "update", "%s@%s" % (plug[0], plug[1])])
    elif agreed:
        parts = ["ok %s@%s %s, already installed" % (plug[0], plug[1], shown(plug[2]))]
    text = makefile(repo, s, folder)
    make, skip = text is not None and install_rule(text), None
    in_place = False
    if make and unsound(text):
        make, skip = False, unsound(text)
        wanted, exe = doc.get("version"), launcher_name(repo, s, folder, where)
        if (not run["held"] and isinstance(wanted, str) and exe is not None
                and last_red(run["scan"], top) is None
                and launcher_holds(os.path.join(prefix(env), "bin", exe), wanted, env, repo)):
            run["held"] = True      # in place, whoever placed it (R43)
    elif make and role == LAST:     # forward-only, no version of its own to compare (R10)
        late = None if run["made"] else newer_green(run["scan"], top, run["others"])
        if late is not None:
            note("%s: another component's make install, %s, is newer than its own last green "
                 "one; run" % (label, late))
        elif not run["made"] and last_red(run["scan"], top) is None:
            make, skip = False, ("no other component's make install ran in this call or since "
                                 "its own last green one")
            if os.path.realpath(top) in run["scan"]["green"]:
                run["held"] = True  # its own last one is green: in place (R43)
    elif make and not steps:        # no plugin step ran: the launcher says whether it is behind
        wanted = doc.get("version")
        exe = launcher_name(repo, s, folder, where)
        red = last_red(run["scan"], top)
        if red is not None:         # a red make install is run again, whatever it placed (R16)
            note("%s: the last make install here, %s, %s; run again"
                 % (label, red[0], "has a result that cannot be read" if red[1] is None
                    else "ended %s" % repr(red[1])[:20]))
        elif not isinstance(wanted, str) or exe is None:
            make, skip = False, ("no plugin.json version or no launcher in its plugin "
                                 "folder's bin at S, so nothing says whether it is behind")
        elif launcher_holds(os.path.join(prefix(env), "bin", exe), wanted, env, repo):
            make, run["held"], in_place = False, True, True
            if not plug:
                parts = ["ok %s %s, already installed" % (exe, shown(wanted))]
    if make and folder in run["folders"]:     # two plugins of one folder (R25): once a call
        make = False
        note("%s: the make install of %s ran in this call already" % (label, folder))
    if skip:
        note("%s: make install is not run %s: %s"
             % (label, "in this call" if role == LAST else "by this verb", skip))
    tail = (", make install" if make else "") + (", make install not run here" if skip else "")
    if dry and (steps or make):
        cmds = ["claude " + " ".join(a) for a in steps] + (["make install"] if make else [])
        updated.update(a[-1] for a in steps if a[1] == "marketplace")
        run["made"] = run["made"] or make
        if make:
            run["folders"].add(folder)
        return "would run %s%s" % ("; ".join(cmds), tail if skip else "")
    if not plug and not make and not skip and parts == ["ok"]:
        parts = ["ok, not installed for this user"]
    if steps:
        n, m, old, wanted = plug
        for argv in steps:
            _claude(env, *argv)
            if argv[1] == "marketplace":
                updated.add(m)
        new = dict(ids(env, n)).get("%s@%s" % (n, m))
        if wanted is not None and new != wanted:
            if tool and not _current(new, wanted):
                raise Red(1, "%s@%s did not reach %s. Check the plugin update and repeat "
                             "--install" % (n, m, shown(wanted)))
            note("the installed version is %s, not plugin.json's %s" % (shown(new), shown(wanted)))
        note("sessions started before this keep %s@%s %s" % (n, m, shown(old)))
        parts = ["ok %s@%s %s to %s" % (n, m, shown(old), shown(new))]
        run["held"] = True
    if make:
        _make_install(top, root, env, label)
        run["made"] = run["held"] = True
        run["folders"].add(folder)
    if tool and not dry:
        _verify_command(repo, s, tool, doc.get("version"), env, make or in_place)
    return "".join(parts) + tail


def each(repo, name, s, found, root, env, dry):
    """A repository of components (R4): one line a component, printed as it ends, then the
    repository's line, returned; a red step stops the run, and the components after it are
    named as not run. Where no component installed anything and none was found installed already,
    the repository's line is red, its reason in a note (R40); a dry run's is not."""
    run = {"markets": set(), "made": False, "held": False, "folders": set(), "scan": scan(root),
           "others": [os.path.realpath(os.path.join(repo, *c[1].split("/")))
                      for c in found if c[5] != LAST]}
    red = None
    for comp in found:
        who = "%s/%s" % (name, comp[0])
        if red is not None:
            print("install %s: not run, %s/%s is red" % (who, name, red[0]), flush=True)
            continue
        try:
            text = one(repo, s, comp, root, env, dry, run)
        except Exception as err:
            fail = err if isinstance(err, Red) else Red(1, "%s: %s" % (type(err).__name__, err))
            if fail.note:
                note("%s: %s" % (who, fail.note))
            red = (comp[0], fail.code)
            text = "red install exit %d" % fail.code
        print("install %s: %s" % (who, text), flush=True)
    if red is not None:
        return "install %s: red install exit %d" % (name, red[1]), red[1]
    if not dry and not run["held"]:     # no installable target is no pass (R35, R40)
        note("--install installed no component of %s at %s and found none installed already: "
             "none has an installed id of the user's scope at this marketplace or an install rule "
             "that runs here, so nothing was installed" % (repo, s[:12]))
        return "install %s: red install exit 1" % name, 1
    return "install %s: ok, %d components%s" % (name, len(found), ", --dry-run" if dry else ""), 0


def turn(arg, root, env, dry=False, would=False):
    from agentik_core import activation
    if dry or not env.get("HOME"):
        return _turn(arg, root, env, dry, would)
    try:
        with activation.exclusive(env):
            return _turn(arg, root, env, dry, would)
    except OSError as err:
        return "install %s: held install: %s" % (os.path.basename(arg), err), 1


def _turn(arg, root, env, dry=False, would=False):
    """One repo's install: (its line, its code). `would`: the publish line was a dry
    `would push`, read as pushed. With `--install` and no installable target, in a repository
    read as one (R35) or in one of components (`each`, R40), the line is red, exit 1, its reason
    in a note; dry, it stays ok."""
    name = os.path.basename(os.path.normpath(arg)) or "?"
    try:
        repo = land.resolve_repo(arg)
        name = os.path.basename(repo)
        if not (would or pushed(repo)):
            note("main of %s is not on its remote's main, so nothing is installed: push it "
                 "first, agentik session gate publish %s --install" % (repo, repo))
            return "install %s: red unpushed exit 1" % name, 1
        s = main_head(repo)
        off = off_tree(repo, s) if s else "no %s" % land.MAIN
        if off:
            note("the checkout %s is not main's head %s, so it would install what was never "
                 "pushed: %s; commit it, remove it or ignore it, then repeat: agentik session "
                 "gate publish %s --install" % (repo, s, off, repo))
            return "install %s: red tree exit 1" % name, 1
        live = hold(repo, root, env)
        if live:
            note("repeat when it is over: agentik session gate publish %s --install" % repo)
            return "install %s: held install: %s" % (name, live), 1
        found = components(repo, s)
        code = ancestry(repo, s, env)
        if code:
            return "install %s: red ancestry exit %d" % (name, code), code
        if found is not None:
            if not dry and any(c[4] == "agentik" and c[5] in ("session", "harness") for c in found):
                from agentik_core import activation
                activation.require(env, explicit=True)
            return each(repo, name, s, found, root, env, dry)
        plug = plugin(_doc(blob(repo, s, ROOT_JSON)), env)
        if not dry and plug and plug[1] == "agentik" and plug[0] in ("session", "harness"):
            from agentik_core import activation
            activation.require(env, explicit=True)
        agreed = bool(plug) and plug[3] is not None and plug[2] == plug[3]
        make = has_install(repo, s)
        steps = []
        if plug and not agreed:
            steps += ["claude plugin marketplace update %s" % plug[1],
                      "claude plugin update %s@%s" % (plug[0], plug[1])]
        if make:
            steps.append("make install")
        if agreed and not steps:
            return "install %s: ok %s@%s %s, already installed" % (name, plug[0], plug[1],
                                                                    shown(plug[2])), 0
        if not steps and dry:
            return "install %s: ok, nothing to install here" % name, 0
        if not steps:       # R35: --install with no installable target is no pass
            raise Red(1, "--install found nothing to install in %s at %s: no plugin with an "
                         "installed id of the user's scope, no marketplace file and no install "
                         "rule, so nothing was installed" % (repo, s[:12]))
        if dry:
            return "install %s: would run %s" % (name, "; ".join(steps)), 0
        parts = [""]
        if agreed:
            parts = [" %s@%s %s, already installed" % (plug[0], plug[1], shown(plug[2]))]
        elif plug:
            n, m, old, wanted = plug
            _claude(env, "plugin", "marketplace", "update", m)
            _claude(env, "plugin", "update", "%s@%s" % (n, m))
            new = dict(ids(env, n)).get("%s@%s" % (n, m))
            if wanted is not None and new != wanted:
                note("the installed version is %s, not plugin.json's %s" % (shown(new),
                                                                             shown(wanted)))
            note("sessions started before this keep %s@%s %s" % (n, m, shown(old)))
            parts = [" %s@%s %s to %s" % (n, m, shown(old), shown(new))]
        if make:
            _make_install(repo, root, env, name)
            parts.append(" make install")
        return "install %s: ok%s" % (name, ",".join(parts)), 0
    except Exception as err:
        red = err if isinstance(err, Red) else Red(1, "%s: %s" % (type(err).__name__, err))
        if red.note:
            note(red.note)
        return "install %s: red install exit %d" % (name, red.code), red.code
