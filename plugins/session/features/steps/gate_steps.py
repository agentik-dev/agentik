"""Steps of features/gate-results.feature, gate-run.feature, gate-verbs.feature and
check-env.feature: `agentik-session gate` in a child interpreter over a fixture state root and a
fixture repository.

The child runs the session's `cli.main` with the gate's `spawn_serve` replaced: `held`, no
runner, so a queued job stays queued; or `inline`, the runner run in the child itself until the
queue is empty, as the suite's own fixture does, so no detached runner outlives the scenario.
The repository is `proj` with one commit, its worktree `work` under `.claude/worktrees`, and a
`check:` target that counts its runs and writes its environment to a folder outside the tree.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import world  # noqa: E402

from gherkin_run import step  # noqa: E402

GATE = r'''
import os, subprocess, sys, time
reap_code = getattr(getattr(subprocess.Popen, "_wait", None), "__code__", None)
from claude_session import cli, gate
log = os.environ.get("FEATURE_GATE_WAITS")
if log:                     # 29.5 (review 1 F3, review 2 F3): each wait the verb takes, and on
    inside = []             # which job's id; each sleep, and the wait it sleeps in ("-" for none,
    sleep = time.sleep      # a poll of its own); and the verb's own time, start-up excluded

    def note(*words):
        with open(log, "a") as f:
            f.write(" ".join(str(w) for w in words) + "\n")

    def logged(fn):
        def wrapped(root, gid, *a, **k):
            note(fn.__name__, gid)
            inside.append(gid)
            try:
                return fn(root, gid, *a, **k)
            finally:
                inside.pop()
        return wrapped
    gate.wait, gate.wait_chain = logged(gate.wait), logged(gate.wait_chain)

    def noted_sleep(s):
        # time is shared. Only the immediate caller can identify Popen's timed reap.
        try:
            reaping = reap_code is not None and sys._getframe(1).f_code is reap_code
        except Exception:  # Keep observing if frame access is unavailable.
            reaping = False
        note("reap" if reaping else "sleep", inside[-1] if inside else "-", s)
        sleep(s)
    time.sleep = noted_sleep
    began = time.monotonic()
    try:
        rc = 1
        if sys.argv[1] == "held":
            gate.spawn_serve = lambda root, popen=None: False
        rc = cli.main(sys.argv[2:])
    except SystemExit as e:
        rc = e.code
    finally:
        note("main", "-", "%.3f" % (time.monotonic() - began))
    sys.exit(rc)
if sys.argv[1] == "held":
    gate.spawn_serve = lambda root, popen=None: False
else:
    def inline(root, popen=None):
        if not gate.entries(root):
            return False
        gate.serve(root, gate.Fx(idle=0, poll=0.05))
        return True
    gate.spawn_serve = inline
sys.exit(cli.main(sys.argv[2:]))
'''

STATE = r'''
import json, os
from claude_session import config, gate
root = config.state_dir(os.environ)
done = sorted(n for n in (os.listdir(gate.gate_dir(root)) if gate.gate_dir(root).is_dir() else [])
              if gate.ID.match(n) and gate.result_path(root, n).exists())
print(json.dumps({"queued": [e["id"] for e in gate.entries(root)], "done": done}))
'''

PRUNE = r'''
import json, os, sys, time
from claude_session import config, gate
root, now = config.state_dir(os.environ), float(sys.argv[2])     # review 2 F6: a fixed clock
ages = json.loads(sys.argv[1])
for n, age in enumerate(ages, 1):
    gid = "20261101-000000-%d" % n
    gate.entry_dir(root, gid).mkdir(parents=True)
    gate.result_path(root, gid).write_text(json.dumps(
        {"id": gid, "exit": 0, "ended": now - age, "command": ["/bin/true"]}))
gate._prune(root, now)
print(json.dumps({"keep": gate.KEEP,
                  "kept": [a for n, a in enumerate(ages, 1)
                           if gate.result_path(root, "20261101-000000-%d" % n).exists()]}))
'''

VERBS = r'''
import json
from claude_session import cli
p = cli.build_parser()
top = next(a for a in p._actions if getattr(a, "choices", None) and "gate" in a.choices)
g = top.choices["gate"]
sub = next(a for a in g._actions if getattr(a, "choices", None) and "run" in a.choices)
out = {}
for name, sp in sub.choices.items():
    out[name] = [{"flags": list(a.option_strings), "dest": a.dest, "help": a.help or ""}
                 for a in sp._actions]
print(json.dumps({"verbs": out, "help": {n: sp.format_help() for n, sp in sub.choices.items()}}))
'''

# A flag or a verb that would reverse a merge or skip the check of the tree being landed.
UNSAFE = re.compile(r"revert|undo|roll-?back|reset|unmerge|unland|back-?out|skip|no-?check|"
                    r"no-?verify|no-?tests?|untested|force|bypass|unsafe|unchecked|ignore-?check",
                    re.I)


def repo(ctx):
    """`proj` with one commit and its worktree `work`; `check:` counts and writes its env."""
    r = getattr(ctx, "repo", None)
    if r is not None:
        return r
    w = world(ctx)
    ctx.out = w.path("out")
    os.makedirs(ctx.out)
    top = w.path("proj")
    os.makedirs(top)
    w.git(top, "init", "-q", "-b", "main")
    with open(os.path.join(top, "Makefile"), "w") as f:
        f.write("check:\n\t@echo run >> %(o)s/count\n\t@env | LC_ALL=C sort > %(o)s/env\n"
                "\t@test ! -e %(o)s/red\n" % {"o": ctx.out})
    with open(os.path.join(top, ".gitignore"), "w") as f:
        f.write(".claude/worktrees/\n.venv\n.venv-floor\n")
    for rel, text in getattr(ctx, "extra", {}).items():
        os.makedirs(os.path.dirname(os.path.join(top, rel)) or top, exist_ok=True)
        with open(os.path.join(top, rel), "w") as f:
            f.write(text)
    w.git(top, "add", "Makefile", ".gitignore", *getattr(ctx, "extra", {}))
    w.git(top, "commit", "-qm", "base")
    ctx.top = top
    ctx.repo = os.path.join(top, ".claude", "worktrees", "work")
    w.git(top, "worktree", "add", "-q", "-b", "work", ctx.repo, "main")
    return ctx.repo


def gate(ctx, mode, *argv, env=None, timeout=60):
    start = time.monotonic()
    p = world(ctx).child(GATE, mode, "gate", *argv, env=env, timeout=timeout)
    ctx.elapsed = time.monotonic() - start
    ctx.p = p
    return p


def state(ctx):
    p = world(ctx).child(STATE)
    assert p.returncode == 0, ("the state read failed", p.stderr[-600:])
    return json.loads(p.stdout)


def count(ctx):
    path = os.path.join(ctx.out, "count")
    return len(open(path).read().split()) if os.path.exists(path) else 0


def queued_id(text):
    m = re.search(r"(?m)^queued (\d{8}-\d{6}-\d+)", text)
    assert m, ("no queued line", text[-600:])
    return m.group(1)


# ---- the fixture -------------------------------------------------------------------------------

@step(r"a fixture repository with a worktree whose check passes")
def fixture_repo(ctx):
    repo(ctx)


@step(r"the fixture repository's top holds (\S+) with the text (.+), tracked")
def top_holds(ctx, rel, text):
    assert getattr(ctx, "repo", None) is None, "the repository is made after its files are named"
    extra = ctx.extra = getattr(ctx, "extra", {})
    extra[rel] = text.strip('"').replace("\\n", "\n")


@step(r"the check fails")
def check_fails(ctx):
    open(os.path.join(ctx.out, "red"), "w").close()


@step(r"a job of the worktree is queued and held, with no runner")
def held_job(ctx):
    p = gate(ctx, "held", "run", repo(ctx), "--label", "held", "--", "/bin/sleep", "30")
    assert p.returncode == 0, ("the held job was not queued", p.returncode, p.stderr[-600:])
    ctx.held = queued_id(p.stdout + p.stderr)


# ---- runs --------------------------------------------------------------------------------------

@step(r"`gate run` queues a command in the worktree with no runner, neither --no-queue nor "
      r"--within given")
def run_plain_held(ctx):
    ctx.before = count(ctx)
    gate(ctx, "held", "run", repo(ctx), "--", "/bin/sleep", "30")


@step(r"`gate run --within 1` queues a command in the worktree that runs longer, with no runner")
def run_within_held(ctx):
    gate(ctx, "held", "run", repo(ctx), "--within", "1", "--", "/bin/sleep", "30")


@step(r"`gate run --check --no-queue` runs in the worktree")
def run_check_noqueue(ctx):
    gate(ctx, "inline", "run", repo(ctx), "--check", "--no-queue", env=getattr(ctx, "env", None))


@step(r"`gate run --no-queue -- make check` runs in the worktree")
def run_command_noqueue(ctx):
    """The command form: the check run as a command, not as `--check` (30.3, review-1 F1)."""
    gate(ctx, "inline", "run", repo(ctx), "--no-queue", "--", "make", "check",
         env=getattr(ctx, "env", None))


@step(r"`gate run --check` runs in the worktree, neither --no-queue nor --fresh given")
def run_check_plain(ctx):
    gate(ctx, "inline", "run", repo(ctx), "--check")


@step(r"`gate run --no-queue( --json)?` asks to run a command in the worktree")
def run_noqueue_busy(ctx, as_json):
    ctx.ran = os.path.join(ctx.out, "ran")
    argv = ["run", repo(ctx), "--no-queue"] + (["--json"] if as_json else []) + \
        ["--", "/bin/sh", "-c", "echo ran >> " + ctx.ran]
    gate(ctx, "inline", *argv)


@step(r"`gate (.+)` is asked of the held job's id")
def asked_of_held(ctx, words):
    argv = [repo(ctx) if x == "<worktree>" else ctx.held if x == "<id>" else x
            for x in words.split()]
    ctx.waits = os.path.join(ctx.out, "waits")
    gate(ctx, "held", *argv, env={"FEATURE_GATE_WAITS": ctx.waits}, timeout=20)


def child_log(ctx):
    """The child's log, each line as its words: `wait <id>`, `wait_chain <id>`,
    `sleep <id or -> <seconds>`, `reap <id or -> <seconds>` and `main - <seconds>`."""
    if not os.path.exists(ctx.waits):
        return []
    with open(ctx.waits) as f:
        return [ln.split() for ln in f.read().splitlines() if ln]


def waits_taken(ctx):
    """The (function, job id) of each wait the verb took, read from the child's log."""
    return [(w[0], w[1]) for w in child_log(ctx) if w[0] in ("wait", "wait_chain")]


def own_time(ctx):
    """The verb's own time in the child, its interpreter's start-up excluded (review 2 F3: the
    bound sits below one mutant's wait however loaded the machine is at start-up)."""
    mains = [float(w[2]) for w in child_log(ctx) if w[0] == "main"]
    assert len(mains) == 1, ("the child logged its time once", child_log(ctx))
    return mains[0]


@step(r"the gate's parser is read")
def parser_read(ctx):
    p = world(ctx).child(VERBS)
    assert p.returncode == 0, ("the parser was not read", p.stderr[-600:])
    ctx.verbs = json.loads(p.stdout)


# ---- outcomes ----------------------------------------------------------------------------------

@step(r"it exits (\d+)")
def exits(ctx, code):
    p = ctx.p
    assert p.returncode == int(code), ("exit", p.returncode, p.stdout[-600:], p.stderr[-900:])
    assert "Traceback" not in p.stderr, ("a traceback", p.stderr[-900:])


@step(r"its standard output is the queued line")
def queued_line(ctx):
    ctx.gid = queued_id(ctx.p.stdout)
    assert len(ctx.p.stdout.splitlines()) == 1, ("more than the queued line", ctx.p.stdout)


@step(r"its standard output says the job is queued, and to end the turn")
def queued_75(ctx):
    ctx.gid = queued_id(ctx.p.stdout)
    assert "write the id in your hand-back and end your turn" in ctx.p.stdout, ctx.p.stdout


@step(r"the job is queued and has no result")
def is_queued(ctx):
    st = state(ctx)
    assert ctx.gid in st["queued"] and ctx.gid not in st["done"], ("not queued", ctx.gid, st)


@step(r"the check has run (\d+) times?")
def runs_counted(ctx, n):
    assert count(ctx) == int(n), ("the check's runs", count(ctx), int(n))


@step(r"nothing more was queued, and the command did not run")
def nothing_queued(ctx):
    st = state(ctx)
    assert st["queued"] == [ctx.held] and st["done"] == [], ("the queue changed", st)
    assert not os.path.exists(ctx.ran), "the command ran"


@step(r"its standard output is one JSON object, busy, with the held job alone ahead and the "
      r"position (\d+) the job would take")
def one_object(ctx, pos):
    out = ctx.p.stdout.strip()
    assert out and len(out.splitlines()) == 1, ("not one line", ctx.p.stdout)
    doc = json.loads(out)
    assert isinstance(doc, dict) and doc.get("busy") is True, ("not busy", doc)
    assert doc.get("ahead") == [ctx.held], ("the jobs ahead", doc)
    # review 1 F4: the place exactly, one plain job ahead, so the next place (gate.busy_slot)
    assert doc.get("position") == int(pos), ("the position", doc)


@step(r"its standard output says busy, one job ahead at position (\d+), and that nothing was "
      r"queued")
def busy_text(ctx, pos):
    out = ctx.p.stdout
    assert out.startswith("busy: ") and "queued nothing" in out, out
    assert "busy: 1 of this repo's jobs ahead, position %d;" % int(pos) in out, out


@step(r"no wait was taken on the held job: it is still queued, and no result line of it shows")
def no_wait(ctx):
    st = state(ctx)
    assert ctx.held in st["queued"] and ctx.held not in st["done"], ("the held job moved", st)
    shown = ctx.p.stdout + ctx.p.stderr
    assert not re.search(r"gate %s .*: exit " % re.escape(ctx.held), shown), shown[-600:]
    no_wait_logged(ctx)


def no_wait_logged(ctx):
    held = [w for w in waits_taken(ctx) if w[1] == ctx.held]
    assert not held, ("a wait was taken on the held job", held)
    polled = [w for w in child_log(ctx) if w[0] == "sleep" and w[1] in ("-", ctx.held)]
    assert not polled, ("a sleep outside a wait on the verb's own job", polled)


@step(r"no wait was taken on the held job")
def no_wait_only(ctx):
    no_wait_logged(ctx)


@step(r"the held job is gone, its result an exit of 130")
def dropped(ctx):
    st = state(ctx)
    assert ctx.held not in st["queued"] and ctx.held in st["done"], ("the held job", st)


@step(r"it is refused, or returns within ([\d.]+) seconds")
def refused_or_at_once(ctx, bound):
    assert ctx.p.returncode in (0, 1, 2, 3, 75), ("exit", ctx.p.returncode, ctx.p.stderr[-600:])
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-900:]
    took = own_time(ctx)
    assert took < float(bound), ("it took", took, "seconds", float(bound))


@step(r"it waited on the held job and gave up at its timeout")
def waited(ctx):
    assert ctx.p.returncode == 1 and ctx.p.stdout == "", ("exit", ctx.p.returncode, ctx.p.stdout)
    assert ("wait", ctx.held) in waits_taken(ctx), ("no wait on the held job", waits_taken(ctx))


@step(r"no verb or flag of any gate subcommand reverses a merge or skips the check")
def nothing_unsafe(ctx):
    bad = []
    for verb, actions in ctx.verbs["verbs"].items():
        if UNSAFE.search(verb):
            bad.append(verb)
        for a in actions:
            bad.extend("%s %s" % (verb, f) for f in a["flags"] + [a["dest"]] if UNSAFE.search(f))
    assert not bad, ("a flag or verb that reverses or skips", bad)


@step(r"the gate's subcommands and the flags of each are exactly these:")
def flags_pinned(ctx):
    """review 1 F5, review 2 F4: a subcommand or a flag added to any of them reds this, to be read
    by hand and the table moved; the word scan stays a second check."""
    rows = ctx.table
    assert rows and rows[0] == ["verb", "flags"], ("a verb and flags table", rows)
    want = {verb: sorted(flags.split()) for verb, flags in rows[1:]}
    assert sorted(want) == sorted(ctx.verbs["verbs"]), \
        ("the subcommands differ", sorted(want), sorted(ctx.verbs["verbs"]))
    got = {verb: sorted(f for a in ctx.verbs["verbs"][verb] for f in a["flags"]) for verb in want}
    diff = {v: {"added": sorted(set(got[v]) - set(want[v])),
                "gone": sorted(set(want[v]) - set(got[v]))} for v in want if got[v] != want[v]}
    assert not diff, ("the flags differ", diff)


@step(r"no subcommand's help offers to reverse a merge or skip the check")
def help_clean(ctx):
    bad = []
    for verb, text in ctx.verbs["help"].items():
        for line in text.splitlines():
            if re.search(r"(?<![\w-])--[\w-]+", line) and UNSAFE.search(line):
                bad.append((verb, line.strip()))
    assert not bad, ("help offers it", bad)


# ---- results kept ------------------------------------------------------------------------------

AGE = re.compile(r"(\d+(?:\.\d+)?) days?(?: less (\d+(?:\.\d+)?) s)?")
NOW = 1800000000.0          # a fixed clock, whole seconds, so each age below is exact


@step(r"gate results that ended at these ages are pruned, the clock fixed:")
def pruned(ctx):
    rows = ctx.table
    assert rows and rows[0] == ["age", "kept"], ("an age and kept table", rows)
    ctx.ages = {}
    for age, kept in rows[1:]:
        m = AGE.fullmatch(age)
        assert m and kept in ("yes", "no"), ("an age and yes or no", age, kept)
        ctx.ages[float(m.group(1)) * 86400 - float(m.group(2) or 0)] = (age, kept == "yes")
    p = world(ctx).child(PRUNE, json.dumps(sorted(ctx.ages)), repr(NOW))
    assert p.returncode == 0, ("the prune failed", p.stderr[-600:])
    ctx.pruned = json.loads(p.stdout)


@step(r"each result is kept or pruned as the table says")
def survive(ctx):
    kept = set(ctx.pruned["kept"])
    wrong = [age for secs, (age, want) in sorted(ctx.ages.items()) if (secs in kept) != want]
    assert not wrong, ("kept or pruned against the table", wrong)


@step(r"the gate's keep reads 14 days")
def keep_14(ctx):
    assert ctx.pruned["keep"] == 14 * 86400, ("KEEP", ctx.pruned["keep"])


# ---- the check's environment and the repository's posture (check-env.feature) ------------------

READER = r'''
import runpy, sys
sys.argv = ["repo_config", sys.argv[1]]
runpy.run_module("agentik_core.repo_config", run_name="__main__")
'''


@step(r"the caller's environment holds git's config variables:")
def caller_env(ctx):
    rows = ctx.table
    assert rows and rows[0] == ["name", "value"], ("a name and value table", rows)
    ctx.env = {name: value for name, value in rows[1:]}


@step(r"the check's environment holds no git config variable")
def no_git_config(ctx):
    got = check_env_names(ctx)
    assert not got, ("git config variables reached the check", got)


@step(r"the check's environment holds exactly these git config variables:")
def exactly(ctx):
    rows = ctx.table
    want = {name: value for name, value in rows[1:]}
    assert check_env_names(ctx) == want, ("the check's git config variables",
                                          check_env_names(ctx), want)


def check_env_names(ctx):
    with open(os.path.join(ctx.out, "env")) as f:
        pairs = [ln.split("=", 1) for ln in f.read().splitlines() if "=" in ln]
    return {k: v for k, v in pairs if k == "GIT_CONFIG_PARAMETERS" or k == "GIT_CONFIG_COUNT"
            or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}


@step(r"the repository names no role and has no \.claude/edit-gates")
def no_role(ctx):
    top = ctx.top
    assert not os.path.exists(os.path.join(top, ".claude", "edit-gates")), "an edit-gates file"
    assert not os.path.exists(os.path.join(top, ".claude", "agentik", "config.yaml")), "a role"


@step(r"the repository's reader reads its role as (\w+)")
def role_read(ctx, role):
    p = world(ctx).child(READER, ctx.top)
    assert p.returncode == 0, ("the reader refused the fixture", p.stderr[-600:])
    assert json.loads(p.stdout).get("role") == role, ("the role read", p.stdout[-600:])


@step(r"its \.claude/edit-gates is (tracked|absent)")
def gates_state(ctx, how):
    tracked = world(ctx).git(ctx.top, "ls-files", "--", ".claude/edit-gates")
    present = os.path.exists(os.path.join(ctx.top, ".claude", "edit-gates"))
    if how == "tracked":
        assert tracked == ".claude/edit-gates" and present, ("not tracked", tracked)
    else:
        assert not tracked and not present, ("present", tracked)
