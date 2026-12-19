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
Under an agent's session a file on the repository's edit-gate list is left as it is, exit 2, with
the line for the person's own terminal.
"""
import fnmatch
import os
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


def _gate(top, plan):
    """(the list, why) where an edit-gate list of the repository names the plan's file, or cannot
    be read; else None. The lists are `.claude/edit-gates` and the one the file's own `edit_gates:`
    names. A line counts by any reading the suite's gates have: the path, its last name, and a glob
    whose `*` crosses folders or does not, in any case."""
    fence, _, repo_config, _ = _core()
    named = repo_config.load(plan.new.decode("utf-8"), plan.path)[0].get("edit_gates")
    rel = os.path.relpath(plan.path, top)
    for listing in [GATES] + ([named] if isinstance(named, str) and named.strip() else []):
        path = os.path.join(top, listing)
        if not os.path.lexists(path):
            continue
        data = agentik_install.read_regular(path)
        if data is None:
            return listing, "cannot be read"
        for line in data.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if fnmatch.fnmatchcase(rel.lower(), line.lower()) or line.lower() == os.path.basename(rel) \
                    or fence.glob_match(rel, line, case_sensitive=False):
                return listing, "names it: " + line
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
        held = _gate(top, plan) if write else None
        agent = _agent(cmd.env) if held else None
        if agent:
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
