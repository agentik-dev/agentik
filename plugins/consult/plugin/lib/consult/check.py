"""`check [PATH...] [--json]`: one report from the suite's existing checkers (packet c1-check
R1 to R7; ADR 1.1 to 1.3).

Each PATH answers its repository's top (discover.py); each checker of the table (table.py) that
applies runs. Another tool's command runs as a child: the first `agentik-<tool>` on PATH, run by
its absolute path and never where it resolves inside a repo under review. A script checker is
this plugin's own copy under `checkers/`, run in this process (inprocess.py, packet
cn1-consult-inprocess-m2 R1): its function or its `main` is called with the child's environment,
in the repo's top, its output captured, and an exception it raises is one fail row (R2).
A child gets stdin /dev/null, `PYTHONDONTWRITEBYTECODE=1`, `GIT_OPTIONAL_LOCKS=0`,
`core.fsmonitor=false` as its only git config item from the environment, its own process group
and a wall, after which the group is killed. No file of the repo under review is
executed, and nothing is written.
"""

import os
import shlex
import shutil
import io
import signal
import subprocess

from agentik_term import term

from . import discover, gaps, inprocess, table
from .activity import activity

OUT_BYTES = 1 << 20
# seconds the pipes of a child killed at its wall are still read
REAP = 3
# the kinds no checker reads today, whose files get a note (c1 R5); the kinds a host loads
# are read by check's own rules (gaps.py, packet c2-gaps R5)
UNCHECKED = ("design",)
STATUSES = ("fail", "unknown", "warn", "note", "ok")
# characters of a row's detail the text form shows; --json keeps it whole (c2-gaps R6, n4)
DETAIL_CUT = 300


class Timeout(Exception):
    pass


def child_env(env):
    out = {k: v for k, v in discover.git_env(env).items()
           if k not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP")}
    out["PYTHONDONTWRITEBYTECODE"] = "1"
    return out


def bounded(argv, cwd, env, wall, cap=OUT_BYTES):
    """(exit, stdout, stderr) of `argv`, killed with its process group at `wall` seconds; each
    stream is cut at `cap` bytes."""
    child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
    try:
        out, err = child.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            child.communicate(timeout=REAP)
        except subprocess.TimeoutExpired:
            # a process that left the group holds a pipe: the pipes are let go, and the child,
            # the group's leader and killed with it, is waited for
            for pipe in (child.stdout, child.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
            try:
                child.wait(timeout=REAP)
            except subprocess.TimeoutExpired:
                pass
        raise Timeout()
    decode = lambda b: b[:cap].decode("utf-8", errors="replace")
    return child.returncode, decode(out), decode(err)


def row(repo, run, status, detail, remedy=None, line=None, command=None, kind=None, about=None):
    about = run.about if about is None else about
    shown = getattr(about, "shown", about)
    return {"name": "%s %s" % (run.checker, shown), "status": status, "detail": detail,
            "remedy": remedy, "repo": repo.top, "kind": getattr(about, "kind", kind),
            "checker": run.checker, "file": shown, "line": line, "command": command}


def identity(path):
    """(st_dev, st_ino) of `path`, or None where it cannot be read."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_dev, st.st_ino


def inside(path, folders):
    """The first of `folders` that holds `path`'s real path, or None.

    Decided by file identity, never by the paths' strings: a spelling in another letter case on
    a case-insensitive volume, or through another mount path of the same volume, is inside. A
    folder that cannot be read is the same as none."""
    real = os.path.realpath(path)
    parents = set()
    here = os.path.dirname(real)
    while True:
        seen = identity(here)
        if seen:
            parents.add(seen)
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
    for f in folders:
        if f and identity(f) in parents:
            return f
    return None


def exit_code(exc):
    """The exit a SystemExit carries, as the interpreter would give it."""
    code = exc.code
    if code is None:
        return 0
    return code if isinstance(code, int) and not isinstance(code, bool) else 1


def in_process(repo, checker, run, env):
    """The rows of one run of a script checker in this process (cn1-consult-inprocess-m2 R1,
    R2): the call's verdict as data, or its main's exit and printed lines read as a child's were.
    An exception, or a SystemExit outside the checker's passing and finding exits, is one fail
    row naming the checker and the exception's class, and a main that returns anything but an
    int is one naming the value's type (R8); what the load and the call printed is not shown."""
    command = list(run.argv)
    out, err = io.StringIO(), io.StringIO()
    try:
        with inprocess.as_child(child_env(env), repo.top):
            # what the load prints is thrown away: `out` and `err`, which are read as the
            # checker's output, hold the call's alone (R7, R9), by a kept stream too (R11)
            mod = inprocess.load(run.script)
            with inprocess.printing_to(out, err):
                got = checker.call(mod, run)
    except inprocess.NotStarted as exc:
        return [row(repo, run, "unknown", "could not start: %s" % exc, command=command)], True
    except table.Usage as exc:
        rows = [row(repo, run, "unknown", "no verdict: %s: %s" % (run.script, exc),
                    command=command)]
        return mark_read(checker, run, rows), True
    except SystemExit as exc:
        got = exit_code(exc)
        if got not in checker.ok + checker.finding:
            return [row(repo, run, "fail", "%s raised SystemExit (exit %s), so it gave no "
                        "verdict" % (checker.id, exc.code), command=command)], True
        if checker.parse is None:
            got = table.Found(got in checker.finding, [])
    except Exception as exc:
        return [row(repo, run, "fail", "%s raised %s, so it gave no verdict"
                    % (checker.id, type(exc).__name__), command=command)], True
    if not isinstance(got, table.Found) and (not isinstance(got, int) or isinstance(got, bool)):
        # a main's verdict is its exit code; any other value is read as no verdict (R8)
        return [row(repo, run, "fail", "%s's main returned %s, not an exit code, so it gave no "
                    "verdict" % (checker.id, type(got).__name__), command=command)], True
    if isinstance(got, table.Found):
        rows = [row(repo, run, status, detail, line=line, command=command)
                for status, detail, line in got.rows]
        if got.finding and not any(r["status"] == "fail" for r in rows):
            rows.append(row(repo, run, "fail", "a finding with no line of its own",
                            command=command))
        if not rows:
            rows = [row(repo, run, "ok", got.ok or "clean", command=command)]
        return mark_read(checker, run, rows), True
    return mark_read(checker, run, verdict_rows(repo, checker, run, got, out.getvalue(),
                                                err.getvalue(), command)), True


def mark_read(checker, run, rows):
    """A finding is a verdict. A failed or unreadable invocation gives no coverage."""
    if any(r["status"] == "unknown" for r in rows):
        return rows
    for f in run.reads:
        if checker.id not in f.read:
            f.read.append(checker.id)
    return rows


def verdict_rows(repo, checker, run, code, out, err, command):
    """The rows of a finished run from its exit and its output, by the checker's table entry."""
    if code not in checker.ok + checker.finding:
        said = next(iter(table.lines(err) + table.lines(out)), "")
        return [row(repo, run, "unknown", "exit %d, outside its table%s"
                    % (code, ": " + said if said else ""), command=command)]
    finding = code in checker.finding
    try:
        found = checker.parse(run, code, out, err, finding)
    except table.Unread as exc:
        return [row(repo, run, "unknown", "exit %d, and %s" % (code, exc), command=command)]
    if finding and not any(status == "fail" for status, _, _ in found):
        found.append(("fail", "exit %d with no line of its own" % code, None))
    rows = [row(repo, run, status, detail, line=line, command=command)
            for status, detail, line in found]
    if not rows:
        rows = [row(repo, run, "ok", table.ok_detail(checker.id, code, out, err),
                    command=command)]
    return rows


def one_run(repo, checker, run, env, walls, under=()):
    """The rows of one run of `checker` (R5); `under`, the tops of every repo under review."""
    if run.script:
        return in_process(repo, checker, run, env)
    if run.tool:
        exe = shutil.which(run.tool, path=env.get("PATH"))
        if not exe:
            return [row(repo, run, "unknown", "%s not on PATH, so %s gave no verdict"
                        % (run.tool, checker.id), remedy=table.REMEDY[run.tool])], False
        # an empty or relative PATH entry answers from this process's folder: the path is made
        # absolute here, since the child runs in the repo's top
        exe = os.path.abspath(exe)
        held = inside(exe, [repo.top, repo.records] + list(under))
        if held:
            return [row(repo, run, "unknown", "the %s found on PATH, %s, is inside the repo under "
                        "review %s, so it is not run and %s gave no verdict"
                        % (run.tool, exe, held, checker.id),
                        remedy=table.inside_remedy(run.tool))], False
        argv = [exe] + run.argv[1:]
    else:
        return [row(repo, run, "unknown", "no command to run", command=run.argv)], False
    wall = walls.get(checker.id, walls.get("*", run.wall))
    try:
        code, out, err = bounded(argv, repo.top, child_env(env), wall)
    except Timeout:
        return [row(repo, run, "unknown", "no verdict inside its wall of %d s" % wall,
                    command=argv)], True
    except OSError as exc:
        return [row(repo, run, "unknown", "could not start: %s" % (exc.strerror or exc),
                    command=argv)], True
    return mark_read(checker, run, verdict_rows(repo, checker, run, code, out, err, argv)), True


def context(env, under=()):
    """The run's context for check's own rules: each tool's describe runs once, bounded."""
    return gaps.Context(env, under, run=bounded, inside=inside, child_env=child_env,
                        timeout=Timeout)


def check_repo(top, env, walls, under=(), ctx=None, repo=None, leave=()):
    """(rows, the repo's files, how many checkers ran) for the repository at `top`; `repo`, its
    discover.Repo where the caller has read it; `leave`, the ids of checkers not run (review's,
    c9 R9)."""
    repo = repo or discover.Repo(top, env)
    rows, ran = [], 0
    for f in repo.files:
        f.read.clear()
        f.bytes = f.tokens = None
    if repo.unread:
        rows.append({"name": "files", "status": "unknown", "detail": repo.unread, "remedy": None,
                     "repo": top, "kind": None, "checker": None, "file": ".", "line": None,
                     "command": None})
    if repo.records_state in ("unset", "broken"):
        rows.append({"name": "records", "status": "unknown",
                     "detail": "the records folder is %s (%s), so it is not read"
                     % (repo.records_state, repo.records_why), "remedy": None, "repo": top,
                     "kind": None, "checker": None, "file": ".", "line": None, "command": None})
    for checker in table.TABLE:
        if checker.id in leave:
            continue
        runs = checker.runs(repo)
        started = False
        for run in runs:
            got, began = one_run(repo, checker, run, env, walls, under)
            rows += got
            started = started or began
        ran += started
    rows += gaps.check_repo(repo, ctx or context(env, under))
    for f in repo.files:
        if f.kind in UNCHECKED and f.read in ([], ["hygiene"]):
            rows.append({"name": "%s %s" % (f.kind, f.shown), "status": "note",
                         "detail": "not checked: no checker reads %s yet" % f.kind,
                         "remedy": None, "repo": top, "kind": f.kind, "checker": None,
                         "file": f.shown, "line": None, "command": None})
    return rows, repo.files, ran


def counting(top, files, ran, rows):
    kinds = {}
    for f in files:
        if f.kind:
            kinds[f.kind] = kinds.get(f.kind, 0) + 1
    shown = ", ".join("%d %s" % (kinds[k], k) for k in discover.KINDS if k in kinds)
    loaded = gaps.totals(files)
    if loaded:
        shown = "%s; %s" % (shown, loaded)
    statuses = [r["status"] for r in rows]
    counts = ", ".join("%d %s" % (statuses.count(s), s) for s in STATUSES if s in statuses)
    return {"path": top, "files": len(files), "kinds": shown or "none of a kind",
            "checkers": ran, "rows": counts or "no rows"}


def cut(detail):
    """`detail` as the text form shows it: its first DETAIL_CUT characters and how many more."""
    if detail is None or len(detail) <= DETAIL_CUT:
        return detail
    return "%s \u2026(%d more)" % (detail[:DETAIL_CUT], len(detail) - DETAIL_CUT)


def unread_row(folder, child, why):
    """The row of a child of a folder of checkouts that is not checked (c2-gaps R6, n10, B2):
    `why` is discover's (the cause, the remedy); the remedy's child is quoted for a shell (fix 2's
    N7), so it is copied and run as shown."""
    cause, remedy = why
    return {"name": "checkout %s" % child, "status": "unknown",
            "detail": "%s, so it is not checked" % cause.format(child=child),
            "remedy": remedy.format(child=shlex.quote(child)), "repo": folder, "kind": None,
            "checker": None, "file": child, "line": None, "command": None}


def of_machine(r):
    """n8: a row about this machine, not its repo. check_repo keeps it a warn, as `review` and
    `ledger` take it; only check's run picks it out (review 1 B3)."""
    return r["status"] == "warn" and bool(table.MACHINE_WARNING.search(r["detail"] or ""))


def machine_rows(found):
    """n8: each line a checker gave about this machine, not a repo, once a run: a warn row of
    no repo, named `machine`, the first run that gave it its command."""
    rows, seen = [], set()
    for r in found:
        if r["detail"] in seen:
            continue
        seen.add(r["detail"])
        rows.append(dict(r, name="machine", status="warn", repo=None, kind=None, file=None))
    return rows


def run_check(t, paths, as_json, env, walls=None, *, components=False):
    walls = walls or {}
    unread = []
    try:
        with activity(t, "live.check", "live.discover", as_json) as phase:
            tops = discover.repos_of(paths or ["."], env, unread)
            every, listing, reports = [], [], []
            # n12: every repo's top and records folder is under review, for the runner's inside test
            # and the describe cache alike, so each repo is read before any checker runs
            repos = [discover.Repo(top, env) for top in tops]
            under = list(tops) + [r.records for r in repos if r.records and r.records not in tops]
            ctx = context(env, under)
            machine = []
            for index, (top, repo) in enumerate(zip(tops, repos), 1):
                phase("live.repo", index=index, total=len(tops))
                leave = ("hygiene",) if components else ()
                rows, files, ran = check_repo(top, env, walls, under, ctx, repo, leave)
                if components:
                    from .components import checks
                    rows.extend(checks(repo, env, in_process, row))
                    ran += 1
                machine += [r for r in rows if of_machine(r)]
                rows = [r for r in rows if not of_machine(r)]
                every += rows
                listing += [{"repo": top, "file": f.shown, "kind": f.kind, "checkers": f.read,
                             "bytes": f.bytes, "tokens": f.tokens} for f in files]
                reports.append((top, rows, counting(top, files, ran, rows)))
    except discover.Refused as exc:
        t.error("usage.check_path", path=exc.args[0])
        return 2
    machine = machine_rows(machine)
    every = machine + every
    held = {}  # one report a folder, however many of its children are not checked (N8)
    for folder, child, why in unread:
        every.append(unread_row(folder, child, why))
        if folder not in held:
            held[folder] = []
            reports.append((folder, held[folder], None))
        held[folder].append(every[-1])
    statuses = [r["status"] for r in every]
    code = term.grade_exit(statuses)
    if as_json:
        payload = {"schema": "agentik.doctor/1", "ok": True, "tool": "consult",
                   "failed": statuses.count("fail"), "warned": statuses.count("warn"),
                   "checks": every, "files": listing}
        if "unknown" in statuses:
            payload["unknown"] = statuses.count("unknown")
        t.json(payload)
        return code
    if machine:
        t.line("check.machine")
        t.table([(r["status"], [r["name"], cut(r["detail"])], None) for r in machine])
    for top, rows, count in reports:
        shown = [r for r in rows if r["status"] != "ok"]
        if shown:
            t.line("check.repo", path=top)
            t.table([(r["status"], [r["name"], cut(r["detail"])],
                      ("fix: %s" % r["remedy"]) if r["remedy"] else None) for r in shown])
        if count:
            t.line("check.count", **count)
    return code
