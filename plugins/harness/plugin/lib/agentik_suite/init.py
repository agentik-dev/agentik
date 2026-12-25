"""init: a fresh coordinating repo, an hq, written into an empty folder (packet ak11-init).

`init --kind KIND DIR [--dry-run] [--yes]` copies the scaffold `lib/scaffold/KIND` into DIR, a
folder that is absent or holds nothing but `.git` and `.DS_Store`, and runs `git init` there
where DIR holds no `.git`; a `.git` counts only where git reads it as a repository. It stages
nothing and commits nothing. Its two answers, the kind and the folder, come from `_answers`
alone (R12): nothing is asked in this build. A refusal is exit 2 with one line and nothing
written (R4); a failed write or `git init` is exit 1, DIR left as it was (R5), but for a file
another program put there, which init never removes.

`init --upgrade [DIR] [--dry-run]` and `doctor --fix [DIR] [--dry-run]` are one act, `upgrade`
(row s3-config-flow-to-block): the one repository that holds DIR, the working folder where none is
given, gets its `.claude/agentik/config.yaml` rewritten as block YAML where it holds a flow value,
and nothing else is written, staged or committed. `repo_config_block` makes and proves the text.
Under an agent's session a file is left as it is, exit 2, with the line for the person's own
terminal, where a list by which the suite's own gate refuses an agent's Edit of it names it
(`_gate`, R7), or is there and cannot be read whole. A person's run reads no list.
"""
import fnmatch
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile

import agentik_install

from . import inbox, settings, term

SCHEMA = "agentik.init/1"
UPGRADE_SCHEMA = "agentik.config-upgrade/1"
UPGRADES = {"init": "--upgrade", "doctor": "--fix"}  # the verb and the flag that rewrites
GATES = os.path.join(".claude", "edit-gates")  # the repository's edit-gate list
KEPT = (".git", ".DS_Store")  # what an empty folder may hold already (R4.6)
SKIP = (".DS_Store",)  # never copied from the scaffold
WALL = 10.0  # git init's wall, in seconds (R5)
NAMED = 3  # the entries a refusal names before `and N more`
NAME_CUT = 100  # the bytes of DIR's name the stage's name holds (packet ci1-init-undo R1; n343)


def scaffold(lib):
    return os.path.join(lib, "scaffold")


def kinds(lib):
    """The kinds, sorted: each folder under the scaffold's."""
    root = scaffold(lib)
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sorted(n for n in names if not n.startswith(".") and os.path.isdir(os.path.join(root, n)))


def _answers(cmd, nouns):
    """R12: what to write and where, each from its place on the command line, `--kind` and the
    word DIR; nothing is asked and no byte of stdin is read. Raises R4's refusals 1 and 2. A later
    row puts the suite's picker behind this one function, for a person on a terminal; the flag
    and the word still give every answer then."""
    found = kinds(cmd.lib)
    shown = {"kinds": ", ".join(found), "first": found[0] if found else "hq"}
    kind = cmd.opts["kind"]
    if not kind:
        raise cmd.Usage("no_kind", "err.init.kind.none", None, **shown, **cmd.slots())
    if kind not in found:
        raise cmd.Usage("bad_kind", "err.init.kind", None, kind=kind, **shown, **cmd.slots())
    if not nouns:
        raise cmd.Usage("no_dir", "err.init.dir", None, kind=kind, **cmd.slots())
    if len(nouns) > 1:
        raise cmd.Usage("extra_word", "err.init.extra", None, word=nouns[1], **cmd.slots())
    return {"kind": kind, "dir": nouns[0]}


def files(root):
    """Each file's path under `root`: README.md first, the rest in sorted order (R6)."""
    found = []
    for here, dirs, names in os.walk(root):
        dirs.sort()
        found += [os.path.relpath(os.path.join(here, n), root) for n in names if n not in SKIP]
    rest = sorted(f for f in found if f != "README.md")
    return (["README.md"] if "README.md" in found else []) + rest


def _above(path):
    """The nearest folder above `path` holding `.git`, by walking up with no process, or None."""
    here = os.path.dirname(os.path.realpath(path))
    while True:
        if os.path.lexists(os.path.join(here, ".git")):
            return here
        up = os.path.dirname(here)
        if up == here:
            return None
        here = up


def _is_kind(path, kind):
    """True where DIR's own repo file reads `suite.kind` as `kind`; a fault there reads as no."""
    try:
        tree = settings.read(os.path.join(path, ".claude", "agentik", "config.yaml"))[1]
    except (settings.Fault, OSError, ValueError):
        return False
    for section_name in ("harness", "suite"):
        section = tree.get(section_name)
        if isinstance(section, dict) and section.get("kind") == kind:
            return True
    return False


def _found(names):
    if len(names) > NAMED:
        return "%s and %d more" % (", ".join(names[:NAMED]), len(names) - NAMED)
    return names[0] if len(names) == 1 else "%s and %s" % (", ".join(names[:-1]), names[-1])


def _mode(path):
    with open(path, "rb") as fh:
        return 0o755 if fh.read(2) == b"#!" else 0o644


def _call(git, args, env):
    """(exit, what git said) for `git ARGS`, stdin closed, no `GIT_*` variable, under WALL."""
    env = {k: v for k, v in env.items() if not k.startswith("GIT_")}  # no GIT_DIR from a hook
    try:
        p = subprocess.Popen([git] + list(args), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    except OSError as e:
        return 1, e.strerror or str(e)
    try:
        out, err = p.communicate(timeout=WALL)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return 1, (err or out).decode("utf-8", "replace")
    except BaseException:  # ci1-init-undo R2: git stopped first, so it writes nothing after the undo
        p.kill()
        with p:  # its pipes closed and git reaped, by Popen's own exit (term's writer rule)
            pass
        raise
    return p.returncode, (err or out).decode("utf-8", "replace") if p.returncode else ""


def _git(git, stage, env):
    """`git init -q -b main <stage>` by `_call`."""
    return _call(git, ["init", "-q", "-b", "main", stage], env)


def _is_repo(git, path, env):
    """True where `git -C DIR rev-parse --git-dir` exits 0, under init's own env and wall (review
    1 F2): a `.git` git cannot read is no repository, so it is not kept."""
    return _call(git, ["-C", path, "rev-parse", "--git-dir"], env)[0] == 0


def _made(stage):
    """{top entry: its paths under it, the deepest first, each (path under stage, is a folder)}:
    what init wrote in the stage, so an undo removes that alone (review 1 F1)."""
    made = {}
    for here, dirs, names in os.walk(stage):
        for n in dirs + names:
            rel = os.path.relpath(os.path.join(here, n), stage)
            full = os.path.join(here, n)
            folder = os.path.isdir(full) and not os.path.islink(full)
            made.setdefault(rel.split(os.sep)[0], []).append((rel, folder))
    return {top: sorted(paths, key=lambda p: -p[0].count(os.sep)) for top, paths in made.items()}


def _undo(moved, made, path):
    """Remove what init moved into DIR, each path it wrote and no other: a file is unlinked, a
    folder removed only where it is empty, so another program's file in it stays (review 1 F1)."""
    for top in reversed(moved):
        for rel, folder in made.get(top, []):
            try:
                (os.rmdir if folder else os.unlink)(os.path.join(path, rel))
            except OSError:
                pass


def _back(there, moved, made, path, stage, renamed):
    """The undo after a failure or an interruption (ci1-init-undo R2): what init moved into DIR;
    where DIR was absent and this run's rename made it (`renamed`), each path init wrote there and
    DIR itself, where it is then empty. A stage gone without that rename is another program's
    doing, and DIR, if any, is its own (n344). SIGINT and SIGTERM are ignored from its start until
    `_write` restores them, so it always finishes (F1)."""
    _ignore()
    if there or not renamed:
        _undo(moved, made, path)
        return
    _undo(sorted(made), made, path)
    try:
        os.rmdir(path)
    except OSError:
        pass


def _core():
    """agentik_core's modules of the rewrite, read here alone: `init --kind` needs none."""
    import agentik_harness  # noqa: F401  (its import puts `_vendor` on sys.path)
    from agentik_core import content_fence, external_target, repo_config, repo_config_block
    return content_fence, external_target, repo_config, repo_config_block


def upgrade_takes(verb, o, nouns):
    """True where `init --upgrade` or `doctor --fix` takes these flags and words: one folder at
    most, and --dry-run beside the shared flags."""
    return len(nouns) <= 1 and not (o["kind"] if verb == "init" else o["all"] or o["host"])


def flow_plan(folder, env):
    """(the top of the git checkout that holds `folder`, its config's plan): the top None where git
    reads none, the plan None where it holds no such file; a RepoConfigError on a refusal."""
    _, external_target, _, block = _core()
    top = external_target.git_toplevel(folder, env=env)
    return (top, None) if top is None else (top, block.plan(top))


def _bytes(path):
    """The list file at `path`, at most one byte past the bound; None where it cannot be read."""
    return agentik_install.read_regular(path, _core()[0].EDIT_GATES_CAP + 1)


def _named(rel, line):
    """True where a list's `line` names `rel`, both from the list's folder: the same path, or a glob
    whose `*` stays in one segment; as written, and in any letter case (a class such as `[!A-Z]`
    may hold in one of the two alone). `line` comes stripped once, as the gate strips it; its `./`
    goes here and nothing more, so a name that starts with a blank keeps it (R13)."""
    bare = line
    while bare.startswith("./"):
        bare = bare[2:]
    return bare.casefold() == rel.casefold() or any(
        _core()[0].glob_match(rel, line, case_sensitive=c) for c in (True, False))


def _unmatched(line):
    """True where `line` holds a class with a reversed range, such as `[w-2]`, that Python 3.9's
    fnmatch raises on and a later one reads as matching nothing: read by its classes here, so
    every Python reads the line alike (R13). It is read as written and case folded, as `_named` and
    `_named_own` match it: `[Z-a]` is reversed in the second alone (R17)."""
    return _reversed(line) or _reversed(line.casefold())


def _reversed(line):
    """True where a class of `line`, as it stands, holds a reversed range."""
    i, n = 0, len(line)
    while i < n:
        i = line.find("[", i)
        if i < 0:
            return False
        j = i + 1
        if line[j:j + 1] == "!":
            j += 1
        if line[j:j + 1] == "]":  # a `]` first in the class is one of its letters
            j += 1
        j = line.find("]", j)
        if j < 0:
            return False
        stuff, k = line[i + 1:j], 0
        if stuff.startswith("!"):
            stuff = stuff[1:]
        while k + 2 < len(stuff):
            if stuff[k + 1] == "-" and stuff[k] > stuff[k + 2]:
                return True
            k += 3 if stuff[k + 1] == "-" else 1
        i = j + 1
    return False


def _named_own(rel, line):
    """`_named` for the repository's own lists, by any reading the suite's gates have: the file's
    last name, and a glob whose `*` crosses folders, too."""
    low, fold = rel.casefold(), line.casefold()
    return (_named(rel, line) or fold == os.path.basename(low)
            or fnmatch.fnmatchcase(rel, line) or fnmatch.fnmatchcase(low, fold))


def _listed(data, names):
    """Why a list of these bytes counts as naming the file, by `names(line)`, or None. One that
    cannot be read whole (None), or is past the gate's bound, counts."""
    cap = _core()[0].EDIT_GATES_CAP
    if data is None:
        return "cannot be read"
    if len(data) > cap:
        return "is past %d bytes" % cap
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if _unmatched(line):
                return "cannot be read: no Python matches the line alike: " + line
            if names(line):
                return "names it: " + line
        except re.error:
            return "cannot be read: the line cannot be matched: " + line
    return None


def _common(top):
    """The common git directory the `.git` entry of `top` leads to, read as a plain file, so that
    one git refuses to read is found too; None where it leads to none."""
    at = os.path.join(top, ".git")
    if not os.path.isdir(at):
        said = agentik_install.read_regular(at, 4096) or b""
        if not said.startswith(b"gitdir:"):
            return None
        at = os.path.normpath(os.path.join(top, os.fsdecode(said[len(b"gitdir:"):]).strip()))
        if not os.path.isdir(at):
            return None
    more = os.fsdecode(agentik_install.read_regular(os.path.join(at, "commondir"), 4096) or b"").strip()
    return os.path.normpath(os.path.join(at, more)) if more else at


def _main_list(top, env):
    """(there, its bytes) of the edit-gate list `refs/heads/main` holds in the repository at `top`,
    the bytes None where it cannot be read: a damaged ref or object, a list that is a link, or a
    reftable, which the suite's gate does not read. Git reads it with no replacement, no fetch and
    no variable of the caller's."""
    common = _common(top)
    if common is None:
        return False, None
    if os.path.lexists(os.path.join(common, "reftable")):
        return True, None
    env = dict({k: v for k, v in env.items() if not k.startswith("GIT_")}, GIT_NO_LAZY_FETCH="1")

    def git(*args):
        try:
            p = subprocess.run(["git", "--no-replace-objects", "-c", "protocol.allow=never", "--git-dir",
                                os.path.join(top, ".git")] + list(args), cwd=top, env=env, timeout=WALL,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return None
        return p.stdout if p.returncode == 0 else None

    oid = git("rev-parse", "--verify", "--quiet", "refs/heads/main")
    if not oid:  # no `main`, or one git cannot read
        packed = os.path.join(common, "packed-refs")
        refs = agentik_install.read_regular(packed) if os.path.lexists(packed) else b""
        return (os.path.isfile(os.path.join(common, "refs", "heads", "main")) or refs is None
                or any(r.endswith(b" refs/heads/main") for r in refs.splitlines())), None
    found = git("ls-tree", "-z", "--full-tree", oid.decode("ascii").strip(), "--", GATES)
    if not found:
        return found is None, None
    mode, kind, blob = found.split(b"\t", 1)[0].split()
    if mode == b"120000":
        return True, None
    return (True, git("cat-file", "blob", blob.decode("ascii"))) if kind == b"blob" else (False, None)


class _Lists:
    """Where the suite's gate looks for the lists that reach a file, besides the repository's own:
    the session plugin's `instructionguard`, whose code the harness does not load (R7). A test runs
    the two beside each other. `fold` folds the letter case of a path's parts; the gate tries both."""

    def __init__(self, env, fold):
        self.fold = fold
        home = env.get("HOME") or os.path.expanduser("~")
        self.homes = {os.path.abspath(home), os.path.realpath(home)}
        self.user = os.path.join(_user_folder(env, home), "edit-gates")
        folder = os.path.dirname(self.user)
        self.users = {self._case(os.path.join(f, "edit-gates"))
                      for f in (os.path.abspath(folder), os.path.realpath(folder))}

    def _case(self, path):
        return path.casefold() if self.fold else path

    def in_home(self, path):
        return any(self._case(path).startswith(self._case(h).rstrip("/") + "/") for h in self.homes)

    def member(self, folder):
        """`<member>` where `folder` is `<member>/.claude/worktrees/<name>`, else None."""
        up = os.path.dirname(folder)
        over = os.path.dirname(up)
        if up == folder or [self._case(os.path.basename(d)) for d in (over, up)] != [".claude", "worktrees"]:
            return None
        return os.path.dirname(over)

    def tops(self, folder):
        """The folders from `folder` up that hold a `.git` entry, nearest first, up to a worktree's
        top; one whose list is the user's is left out."""
        found = []
        while True:
            end = self.member(folder) is not None
            if end or os.path.lexists(os.path.join(folder, ".git")):
                found.append(folder)
            up = os.path.dirname(folder)
            if end or up == folder:
                return [t for t in found if self._case(os.path.join(t, GATES)) not in self.users]
            folder = up

    def folders(self, path):
        """(folder, the file's path from it) for each folder list that reaches `path`: those inside
        the home folder, above each repository there that holds a list of its own."""
        if not self.in_home(path):
            return
        here, seen = os.path.dirname(path), path
        tops = self.tops(here)
        member = self.member(tops[-1]) if tops else None
        if member is not None:
            here, seen = os.path.dirname(member), member + path[len(tops[-1]):]
            tops = self.tops(member)
        governed = [t for t in tops if self.in_home(t) and (
            self.member(t) is not None or os.path.lexists(os.path.join(t, GATES)))]
        if governed:
            here = os.path.dirname(governed[-1])
        while self.in_home(here):
            yield here, seen[len(here):].lstrip("/")
            here = os.path.dirname(here)


def _user_folder(env, home):
    """The folder of the user's own list: CLAUDE_CONFIG_DIR, else `~/.claude`."""
    moved = env.get("CLAUDE_CONFIG_DIR")
    if not moved:
        return os.path.join(home, ".claude")
    return home + moved[1:] if moved == "~" or moved.startswith("~/") else moved


def _named_whole(path, line, home):
    """True where the user's `line`, `~/` or absolute, names the file at `path`: as written, and
    with its folders before the first glob read through their links."""
    if not line.startswith(("/", "~/")):
        return False
    line = os.path.normpath(home + line[1:] if line.startswith("~") else line)
    parts = line.split("/")
    plain = next((n for n, part in enumerate(parts) if set(part) & set("*?[")), len(parts))
    real = os.path.join(os.path.realpath("/".join(parts[:plain]) or "/"), *parts[plain:])
    return any(_named(path.lstrip("/"), one.lstrip("/")) for one in {line, real})


def _spellings(path, folders):
    """The file's real path, and its path by each link above the folders the run was given."""
    disk_case = _core()[2].disk_case
    found = [path]
    for here in map(os.path.abspath, folders):
        while True:
            real = disk_case(os.path.realpath(here)).rstrip("/") + "/"
            if path.startswith(real):
                found.append(os.path.join(here, path[len(real):]))
            up = os.path.dirname(here)
            if up == here:
                break
            here = up
    return list(dict.fromkeys(found))


def _gate(top, plan, env, folders):
    """(the list, why) of the first edit-gate list that names the plan's file, or that is there and
    cannot be read whole; else None. The lists are those by which the suite's own gate refuses an
    agent's Edit of the file (R7): the repository's, `.claude/edit-gates` on disk and as
    `refs/heads/main` holds it and the one the file's own `edit_gates:` names; the content fence's
    default under `role: content`; those of each repository and each folder above; the user's."""
    fence, _, repo_config, _ = _core()
    doc = repo_config.load(plan.new.decode("utf-8"), plan.path)[0]
    named, rel = doc.get("edit_gates"), os.path.relpath(plan.path, top)
    copy = "%s as refs/heads/main holds it"
    for listing in [GATES] + ([named] if isinstance(named, str) and named.strip() else []):
        path = os.path.join(top, listing)
        why = os.path.lexists(path) and _listed(_bytes(path), lambda line: _named_own(rel, line))
        if why:
            return listing, why
    there, data = _main_list(top, env)
    why = there and _listed(data, lambda line: _named_own(rel, line))
    if why:
        return copy % GATES, why
    if doc.get("role") == "content":
        why = _listed("\n".join(fence.DEFAULT_GOVERNANCE_PATTERNS).encode(), lambda line: _named(rel, line))
        if why:
            return "role: content's own list", why
    home, mains = env.get("HOME") or os.path.expanduser("~"), {top: (False, None)}
    for path in _spellings(plan.path, folders):
        for lists in (_Lists(env, False), _Lists(env, True)):
            above = [(t, path[len(t):].lstrip("/")) for t in lists.tops(os.path.dirname(path))]
            for folder, seen in above + list(lists.folders(path)):
                at = os.path.join(folder, GATES)
                why = os.path.lexists(at) and _listed(_bytes(at), lambda line: _named(seen, line))
                if why:
                    return at, why
            for folder, seen in above:
                if folder not in mains:
                    mains[folder] = _main_list(folder, env)
                there, data = mains[folder]
                why = there and _listed(data, lambda line: _named(seen, line))
                if why:
                    return copy % os.path.join(folder, GATES), why
            why = os.path.lexists(lists.user) and _listed(
                _bytes(lists.user), lambda line: _named_whole(path, line, home))
            if why:
                return lists.user, why
    return None


def _agent(env):
    """Why this run is an agent's session's, by `inbox answer --yes`'s test (inbox._at_terminal): a
    marker in the environment, an agent among this process's ancestors or a listing that cannot
    say; None for a person's."""
    key = next((k for k in sorted(env) if k not in inbox.OWNER_NAMES
                and (k in inbox.MARKERS or k.startswith(inbox.FAMILIES))), None)
    if key is not None:
        return "the environment holds %s" % key
    names = inbox.HOST["ancestors"]()
    if names is None:
        return "this process's ancestors cannot be read"
    agent = next((n for n in (os.path.basename(n.strip()).lstrip("-").casefold() for n in names)
                  if n in inbox.AGENTS), None)
    return None if agent is None else "an ancestor process is `%s`" % agent


def _folders(cmd, typed):
    """The folder the run is for, as the caller spells it: from the working folder, and from the
    shell's own name of that, PWD, which keeps a link."""
    pwd = cmd.env.get("PWD") or ""
    try:
        linked = os.path.isabs(pwd) and os.path.samefile(pwd, cmd.cwd)
    except (OSError, ValueError):
        linked = False
    return [os.path.join(d, typed) for d in ([cmd.cwd, pwd] if linked else [cmd.cwd])]


def upgrade(cmd, nouns):
    """`init --upgrade [DIR]` and `doctor --fix [DIR]`: the flow values of one repository's config
    as block YAML. Exit 0 where it is written, planned, or nothing is to rewrite; 2 for a refusal,
    the file as it was; 1 for a write that failed, the file as it was."""
    o, t, verb = cmd.opts, cmd.t, cmd.verb
    flag, usage = UPGRADES[verb], cmd.say("help", verb)
    if len(nouns) > 1:
        raise cmd.Refusal("extra_word", "err.upgrade.extra", usage, verb=verb, flag=flag, word=nouns[1])
    if not upgrade_takes(verb, o, nouns):
        raise cmd.Refusal("extra_flag", "err.upgrade.flag", usage, verb=verb, flag=flag)
    typed = nouns[0] if nouns else "."
    if not typed:  # an unset variable in a script names no repository (R9)
        raise cmd.Refusal("not_a_folder", "err.upgrade.notdir", usage, dir="''")
    folder = os.path.join(cmd.cwd, typed)
    if not os.path.isdir(folder):
        raise cmd.Refusal("not_a_folder", "err.upgrade.notdir", usage, dir=typed)
    _, _, repo_config, block = _core()
    try:
        top, plan = flow_plan(folder, cmd.env)
        if top is None:
            raise cmd.Refusal("no_repository", "err.upgrade.repo", usage, dir=typed)
        changes = plan.changes if plan else ()
        write = bool(changes) and not o["dry_run"]
        agent = _agent(cmd.env) if write else None
        held = _gate(top, plan, cmd.env, _folders(cmd, typed)) if agent else None
        if held:
            raise cmd.Refusal("gated", "err.upgrade.gated", cmd.say(verb, flag, top), path=plan.path,
                              list=held[0], why=held[1], agent=agent)
        if write:
            block.write(plan)
    except repo_config.RepoConfigError as e:
        raise cmd.Refusal("refused", "err.upgrade.refused", None, why=str(e))
    except OSError as e:
        raise cmd.Refusal("write_failed", "err.upgrade.write", None, exit_code=1, path=plan.path,
                          why=e.strerror or str(e))
    path = plan.path if plan else os.path.join(top, *repo_config.PARTS)
    if o["json"]:
        t.json({"schema": UPGRADE_SCHEMA, "ok": True, "dry_run": bool(o["dry_run"]), "path": path,
                "written": write,
                "changes": [{"line": c.line, "old": c.old, "new": list(c.new)} for c in changes]})
        return 0
    if not changes:
        t.line("upgrade.none" if plan else "upgrade.absent", path=path)
        return 0
    t.line("upgrade.done" if write else "upgrade.dry", path=path, count=len(changes))
    wide = len(str(changes[-1].line))
    for c in changes:  # each line whole, as the file has it
        t.marked("  %*d - %s" % (wide, c.line, c.old), [])
        for new in c.new:
            t.marked("  %*s + %s" % (wide, "", new), [])
    return 0


def do_init(cmd, nouns):
    if cmd.opts["upgrade"]:
        return upgrade(cmd, nouns)
    o, t = cmd.opts, cmd.t
    answers = _answers(cmd, nouns)
    kind, typed = answers["kind"], answers["dir"]
    slots = dict(cmd.slots(), kind=kind, dir=typed)
    git = shutil.which("git", path=cmd.env.get("PATH") or os.defpath)
    if git is None:
        raise cmd.Usage("no_git", "err.init.git", None, **slots)
    path = os.path.abspath(os.path.join(cmd.cwd, typed))
    parent = os.path.dirname(path)
    parent_shown = os.path.dirname(typed.rstrip("/")) or "."
    as_typed = os.path.dirname(os.path.join(cmd.cwd, typed.rstrip("/") or typed))  # F5: `nope/..`
    if not os.path.isdir(parent) or not os.path.isdir(as_typed):
        raise cmd.Usage("no_parent", "err.init.parent", None, parent=parent_shown, **slots)
    if os.path.lexists(path) and not os.path.isdir(path):
        raise cmd.Usage("not_a_folder", "err.init.notdir", None, **slots)
    top = _above(path)
    if top:
        raise cmd.Usage("inside_repo", "err.init.inside", None, top=top, **slots)
    there = os.path.isdir(path)
    try:
        entries = sorted(os.listdir(path)) if there else []
    except OSError as e:
        raise cmd.Usage("write_failed", "err.init.write", None, exit_code=1, path=typed,
                        why=e.strerror or str(e), **slots)
    kept = ".git" in entries and _is_repo(git, path, cmd.env)
    extra = [e for e in entries if e not in KEPT or (e == ".git" and not kept)]
    if extra and _is_kind(path, kind):
        raise cmd.Usage("already", "err.init.already", None, **slots)
    if extra:
        raise cmd.Usage("not_empty", "err.init.full", None, found=_found(extra), **slots)
    source = os.path.join(scaffold(cmd.lib), kind)
    listed = files(source)
    if not o["dry_run"]:
        said = _write(cmd, source, listed, path, parent, there, kept, git, slots, parent_shown)
        if said is not None:
            return _git_failed(cmd, said, slots)
    if o["json"]:
        t.json({"schema": SCHEMA, "ok": True, "kind": kind, "dir": path, "dry_run": bool(o["dry_run"]),
                "git": "kept" if kept else "made", "files": listed})
        return 0
    title = "init.title.dry" if o["dry_run"] else "init.title.kept" if kept else "init.title.made"
    t.line(title, dir=typed, count=len(listed))
    t.table([(None, [term.path(f)], None) for f in listed])
    if o["dry_run"]:
        t.hint("hint.init.dry")
    else:
        t.hint("hint.init", command="cd %s && make check" % shlex.quote(typed))  # the command a slot: sc4 R2 F6
    return 0


def _stage_name(path):
    """The stage's prefix, `.<DIR's name>.init-<pid>.`: hidden, and a leftover says whose it is
    (packet ci1-init-undo R1); the name cut to NAME_CUT bytes, whole characters only, under a file
    system bounded in bytes (n343)."""
    name = os.path.basename(path)
    while len(os.fsencode(name)) > NAME_CUT:
        name = name[:-1]
    return ".%s.init-%d." % (name, os.getpid())


def _ignore():
    """SIGINT and SIGTERM ignored until `_write` restores them, so an undo begun runs to its end
    (ci1-init-undo F1; as `apply._ignore`)."""
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, signal.SIG_IGN)
        except ValueError:  # not the main thread
            pass


def _term(signum, frame):
    """SIGTERM, or SIGINT where Python's own handler was in place, while init writes (R3, F1):
    both ignored from the first on, and the first raised inside the process, so the undo runs to
    its end; the exit is 143 for SIGTERM, the KeyboardInterrupt's for SIGINT."""
    _ignore()
    if signum == signal.SIGINT:
        raise KeyboardInterrupt
    raise SystemExit(128 + signum)


def _write(*args):
    """`_staged` with SIGTERM and SIGINT turned into its undo, each handler before restored after
    (R3, F1); a SIGINT handler other than Python's own is left in place until the undo, and a
    SIGTERM the process inherited as ignored stays ignored (n342). The handlers are set inside
    the `try`, so a signal on the way in still restores them (n347)."""
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        try:
            if saved[signal.SIGTERM] != signal.SIG_IGN:
                signal.signal(signal.SIGTERM, _term)
            if saved[signal.SIGINT] is signal.default_int_handler:
                signal.signal(signal.SIGINT, _term)
        except ValueError:  # not the main thread: the handlers stay
            saved = {}
            return _staged(*args)
        return _staged(*args)
    finally:
        for sig, was in saved.items():
            signal.signal(sig, signal.SIG_DFL if was is None else was)


def _hold():
    """SIGINT and SIGTERM held (blocked, not ignored) until `_release`, so one sent while the stage
    is made arrives once its name is bound (n341); None where the mask cannot be set."""
    try:
        return signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGINT, signal.SIGTERM))
    except (AttributeError, ValueError, OSError):
        return None


def _release(mask):
    if mask is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def _staged(cmd, source, listed, path, parent, there, kept, git, slots, parent_shown):
    """R5: the tree staged beside DIR, then moved in; None when done, git's text when git init
    failed. An OSError is exit 1 with DIR as it was; any other exception, an interrupt among them,
    is undone the same way and raised again (ci1-init-undo R2). The undo runs from the `finally`,
    so a signal while an exception is handled still undoes (n345); once the last move is done the
    signals are ignored, so the stage is always removed (n346)."""
    mask = _hold()
    try:
        stage = tempfile.mkdtemp(prefix=_stage_name(path), dir=parent)
    except OSError as e:
        _release(mask)
        raise cmd.Usage("write_failed", "err.init.write", None, exit_code=1, path=parent_shown,
                        why=e.strerror or str(e), **slots)
    except BaseException:
        _release(mask)
        raise
    moved, made, ok, renamed = [], {}, False, False
    try:
        _release(mask)  # a signal held across mkdtemp arrives here, with the stage bound (n341)
        os.chmod(stage, 0o755)
        for rel in listed:
            to = os.path.join(stage, rel)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(os.path.join(source, rel), to)
            os.chmod(to, _mode(to))
        for here, dirs, _ in os.walk(stage):
            for d in dirs:
                os.chmod(os.path.join(here, d), 0o755)
        if not kept:
            code, said = _git(git, stage, cmd.env)
            if code != 0:
                ok = True
                return said
        made = _made(stage)  # before the rename, so an interruption after it undoes the whole
        if not there:
            held = _hold()  # n344: the flag is set with the rename, so no signal falls between
            try:
                os.rename(stage, path)
                renamed = True
            finally:
                _release(held)
            _ignore()  # n346: done; `_write` restores the handlers
            ok = True
            return None
        for name in sorted(os.listdir(stage)):
            to = os.path.join(path, name)
            if os.path.lexists(to):  # review 1 F1: another program made it since DIR was read
                raise cmd.Usage("not_empty", "err.init.full", None, found=name, **slots)
            os.rename(os.path.join(stage, name), to)
            moved.append(name)
        _ignore()  # n346: done; `_write` restores the handlers
        ok = True
        return None
    except OSError as e:
        where = e.filename if isinstance(e.filename, str) else path
        if where == stage or where.startswith(stage + os.sep):
            where = os.path.join(slots["dir"], os.path.relpath(where, stage))
        raise cmd.Usage("write_failed", "err.init.write", None, exit_code=1, path=where,
                        why=e.strerror or str(e), **slots)
    finally:  # ci1-init-undo R2: a refusal, an interrupt, any other: undone, then on (n345)
        try:
            if not ok:
                try:
                    _back(there, moved, made, path, stage, renamed)
                except BaseException:  # a signal before its `_ignore`: `_term` ignored the rest
                    _back(there, moved, made, path, stage, renamed)
                    raise
        finally:
            if os.path.isdir(stage):
                shutil.rmtree(stage, ignore_errors=True)


def _git_failed(cmd, said, slots):
    """Exit 1: the gitfail line, then git's own text whole under it (R5)."""
    t = cmd.t
    said = said.rstrip("\n")
    if cmd.opts["json"]:
        t.json({"schema": SCHEMA, "ok": False,
                "error": {"code": "git_failed", "message": t.text("err.init.gitfail", **slots),
                          "remedy": None, "said": said}})
        return 1
    t.refusal_card(
        label="init",
        state="failed",
        why=t.text("err.init.gitfail", **slots),
        err=True,
    )
    for line in said.splitlines():
        t.line("init.said", err=True, text=line)
    return 1
