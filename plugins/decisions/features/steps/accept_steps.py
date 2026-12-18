"""Steps of features/accept.feature: the batch `accept` of row dc2-batch-accept-fold over the
made-up spool daemon's drafts of tests/test_d48_format2_writes.py, in two repositories, run
as a child at a pseudo-terminal (features/steps/_fixture.py, `Home.at_terminal`)."""

import hashlib
import json
import os
import re
import subprocess
import sys

from gherkin_run import step
from tests.test_d48_format2_writes import PROSE_ADR3, PROSE_ADR5, PROSE_ADR10

fx = sys.modules["gherkin_steps__fixture"]
TARGETS = ["north/DECISIONS.md:3,5", "south/DECISIONS.md:10"]
ALPHABET = set("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
PROMPT = re.compile(r"type the code (\S+) and press return")
DIGEST = re.compile(r"^batch: sha256 [0-9a-f]{64}$", re.M)

CHALLENGE = """import sys
from decisions.batchaccept import TerminalChallenge
from decisions.common import Refusal
try:
    TerminalChallenge()("0" * 64, sys.stderr)
except Refusal as exc:
    sys.stderr.write(str(exc) + "\\n")
    sys.exit(2)
print("confirmed")
"""

# The tool run with an audit hook that records each rename (os.rename and os.replace both
# raise the event `os.rename`, before the rename) as [source, destination, the sha256 of the
# source's bytes as staged, or None where it is no file], the paths made absolute.
RENAMES = """import hashlib, json, os, runpy, sys
log = sys.argv[1]
def hook(event, args):
    if event == "os.rename":
        pair = [os.path.abspath(os.fsdecode(args[0])), os.path.abspath(os.fsdecode(args[1]))]
        digest = None
        if os.path.isfile(pair[0]):
            with open(pair[0], "rb") as staged:
                digest = hashlib.sha256(staged.read()).hexdigest()
        with open(log, "a") as handle:
            handle.write(json.dumps(pair + [digest]) + "\\n")
sys.addaudithook(hook)
sys.argv = ["decisions"] + sys.argv[2:]
runpy.run_module("decisions", run_name="__main__", alter_sys=True)
"""

# The tool run with an audit hook that records, anywhere on the filesystem, each open with a flag
# that writes, makes, truncates or appends, and each event that makes, renames, removes, links or
# changes a path's mode, owner, times, flags or attributes, as [event, path, ...]; the hook writes
# its log with itself held off, so its own writes are not recorded.
WRITES = """import json, os, runpy, sys
log = sys.argv[1]
BITS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
EVENTS = {"os.rename", "os.remove", "os.rmdir", "os.mkdir", "os.symlink", "os.link",
          "os.truncate", "os.chmod", "os.chown", "os.utime", "os.chflags", "os.lchflags",
          "os.setxattr", "os.removexattr", "shutil.copyfile", "shutil.copymode",
          "shutil.copystat", "shutil.copytree", "shutil.rmtree", "shutil.move",
          "shutil.make_archive", "shutil.unpack_archive", "sqlite3.connect"}
busy = []
def text(value):
    return os.fsdecode(value) if isinstance(value, (str, bytes, os.PathLike)) else repr(value)
def hook(event, args):
    if busy or event == "open" and args[0] == log:
        return
    if event == "open":
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        mode = args[1] if isinstance(args[1], str) else ""
        if not (flags & BITS or set(mode) & set("wax+")):
            return
    elif event not in EVENTS:
        return
    busy.append(1)
    try:
        with open(log, "a") as handle:
            handle.write(json.dumps([event] + [text(a) for a in args]) + "\\n")
    finally:
        busy.pop()
sys.addaudithook(hook)
with open(log, "a") as handle:
    handle.write(json.dumps(["installed"]) + "\\n")
sys.argv = ["decisions"] + sys.argv[2:]
runpy.run_module("decisions", run_name="__main__", alter_sys=True)
"""
# The one path the preview's own process may open with a writing flag: subprocess opens the
# null device read-write for a child's standard input.
NULL_DEVICE = {os.devnull}

# A process with a name of no agent between the terminal's driver and the tool, so the driver
# is the tool's grandparent: it starts the tool, the terminal's descriptor 3 kept open, and
# exits with its code.
MIDDLE = """import subprocess, sys
sys.exit(subprocess.call(sys.argv[1:], pass_fds=(3,)))
"""


@step(r"two repositories, north with drafts 3 and 5 and south with draft 10, committed")
def two(ctx):
    home = ctx.home
    ctx.north = home.repo("north", {3: PROSE_ADR3, 5: PROSE_ADR5})
    ctx.south = home.repo("south", {10: PROSE_ADR10})
    ctx.before = fx.snapshot(home.repos)
    ctx.before_top = fx.snapshot(home.top)


@step(r"no file or folder under the fixture's home, state, config, temp or repositories "
      r"folders changed")
def unchanged(ctx):
    """The whole scenario folder: `HOME`, `XDG_STATE_HOME`, `XDG_CONFIG_HOME`, `TMPDIR` and
    the repositories, so a file written outside the ledgers is seen too."""
    found = [p for p in fx.changed(ctx.before_top, fx.snapshot(ctx.home.top))
             if p != ctx.writes]  # the hook's own log, made before the snapshot
    assert not found, ("paths written, made or removed", found)


@step(r"no file under the two repositories changed")
def no_file_changed(ctx):
    """Each file's bytes, mtime and mode, and no file made or removed; a folder's mtime may
    move, since the batch takes each ledger's lock (a file made and removed) before it asks."""
    after = fx.snapshot(ctx.home.repos)
    files = [p for p in fx.changed(ctx.before, after)
             if "file" in (ctx.before.get(p, ("",))[0], after.get(p, ("",))[0])]
    assert not files, ("files written, made or removed", files)


@step(r"accept runs over both ledgers with --preview, each write of its process recorded")
def preview(ctx):
    home = ctx.home
    hook = os.path.join(home.top, "writes.py")
    fx.write(hook, WRITES)
    ctx.writes = os.path.join(home.bin, "writes.jsonl")
    fx.write(ctx.writes, "")
    ctx.before_top = fx.snapshot(home.top)
    ctx.p = subprocess.run([sys.executable, hook, ctx.writes, "accept"] + TARGETS
                           + ["--preview"], cwd=home.repos, env=home.env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=fx.WALL)


@step(r"its process wrote, made, renamed or removed no path anywhere")
def wrote_nothing(ctx):
    """Anywhere the process can reach, not the scenario's folder alone: a write by absolute
    path to a folder outside it (a fixed temp folder, the account's real home) is recorded."""
    with open(ctx.writes) as handle:
        found = [json.loads(line) for line in handle if line.strip()]
    assert found[:1] == [["installed"]], ("the hook did not run", found[:3])
    found = [w for w in found[1:] if not (w[0] == "open" and w[1] in NULL_DEVICE)]
    assert not found, ("the preview's process wrote", found[:10])


@step(r"it exits 0 and prints one batch digest")
def previewed(ctx):
    p = ctx.p
    assert p.returncode == 0, ("exit", p.returncode, p.stdout[-600:], p.stderr[-600:])
    assert len(DIGEST.findall(p.stdout)) == 1, ("no one digest line", p.stdout[-600:])
    assert "north/DECISIONS.md" in p.stdout and "south/DECISIONS.md" in p.stdout, \
        ("a ledger is not previewed", p.stdout[-600:])


@step(r"the terminal challenge runs in a child at a terminal, and (the code with one character "
      r"changed|the code|a wrong code|an empty line) is typed(?:, then the right one)?")
def challenge(ctx, answer):
    home = ctx.home
    ctx.r = home.at_terminal([sys.executable, "-c", CHALLENGE], home.top, answer=answer)


@step(r"the terminal showed one prompt with a code of 6 characters of the code alphabet")
def one_prompt(ctx):
    r = ctx.r
    assert r["orphan_parent"] == 1, ("the driver kept a parent", r["orphan_parent"])
    codes = PROMPT.findall(r["terminal"])
    assert len(codes) == 1, ("prompts shown", len(codes), r["terminal"][-600:], r["stderr"])
    code = codes[0]
    assert len(code) == 6 and set(code) <= ALPHABET, ("the code", code)
    ctx.code = code


@step(r"the code is in neither standard output nor standard error")
def code_kept(ctx):
    assert ctx.code not in ctx.r["stdout"] + ctx.r["stderr"], "the code left the terminal"


@step(r"the challenge confirmed")
def confirmed(ctx):
    r = ctx.r
    assert r["exit"] == 0 and r["stdout"].strip() == "confirmed", (r["exit"], r["stdout"],
                                                                   r["stderr"][-400:])


@step(r"the challenge refused the answer")
def refused_answer(ctx):
    r = ctx.r
    assert len(r["typed"]) == 2 and r["typed"][1] == ctx.code, ("typed", r["typed"])
    assert r["exit"] == 2, ("exit", r["exit"], r["stdout"], r["stderr"][-400:])
    assert "the answer was not the code shown" in r["stderr"], r["stderr"][-400:]
    assert "confirmed" not in r["stdout"], r["stdout"]


@step(r"the batch accept runs at a terminal under an? (parent|grandparent|(\d+)-level ancestor) "
      r"named (\w+) with (?:(\w+) set|no agent's variable set)")
def batch_at_terminal(ctx, kin, levels, parent, variable):
    """The terminal's driver, saved under the name `parent`, starts the tool; where `kin` is
    grandparent, it starts `MIDDLE`, saved as bin/shell-step, which starts the tool; where it
    is an N-level ancestor, a chain of N - 1 such middles stands between the driver and the
    tool, so a walk of the ancestors bounded below N levels never reaches the driver."""
    home = ctx.home
    env = home.child_env(**({variable: "1"} if variable else {}))
    argv = home.tool("accept", *TARGETS)
    depth = {"parent": 1, "grandparent": 2}.get(kin) or int(levels)
    if depth > 1:
        middle = os.path.join(home.bin, "shell-step")
        fx.write(middle, MIDDLE)
        argv = [sys.executable, middle] * (depth - 1) + argv
    ctx.r = home.at_terminal(argv, home.repos, parent=parent, answer="a wrong code", env=env)


def refused_batch(r, why):
    assert r["exit"] == 2, ("exit", r["exit"], r["stdout"][-400:], r["stderr"][-400:])
    found = " ".join(r["stderr"].split())
    assert why in found, ("the refusal", found[-600:])


@step(r"the batch is refused naming the variable (\w+)")
def refused_variable(ctx, variable):
    refused_batch(ctx.r, "runs inside an agent's session (the environment holds %s)" % variable)


@step(r"the batch is refused naming the ancestor (\w+)")
def refused_ancestor(ctx, agent):
    assert ctx.r["orphan_parent"] == 1, ("the driver kept a parent", ctx.r["orphan_parent"])
    refused_batch(ctx.r, "runs inside an agent's session (an ancestor process is `%s`)" % agent)


@step(r"the batch is refused for the wrong code")
def refused_code(ctx):
    refused_batch(ctx.r, "the answer was not the code shown at the terminal")


@step(r"the terminal showed no prompt")
def no_prompt(ctx):
    assert "type the code" not in ctx.r["terminal"], ("a prompt", ctx.r["terminal"][-400:])


@step(r"the batch accept runs at a terminal with each rename recorded, and the code is typed")
def batch_recorded(ctx):
    home = ctx.home
    hook = os.path.join(home.top, "renames.py")
    fx.write(hook, RENAMES)
    ctx.log = os.path.join(home.top, "renames.jsonl")
    ctx.r = home.at_terminal([sys.executable, hook, ctx.log, "accept"] + TARGETS, home.repos)


@step(r"it exits 0 and the three drafts are accepted")
def accepted(ctx):
    r = ctx.r
    assert r["exit"] == 0, ("exit", r["exit"], r["stdout"][-400:], r["stderr"][-600:])
    for repo, numbers in ((ctx.north, (3, 5)), (ctx.south, (10,))):
        folder = os.path.join(repo, "decisions")
        for n in numbers:
            assert not os.path.exists(os.path.join(folder, "proposed", "%04d-draft.md" % n)), \
                ("draft %d is still proposed" % n)
            assert any(name.startswith("%04d-" % n) for name in os.listdir(folder)), \
                ("ADR %d is not in decisions/" % n)


@step(r"each file the batch wrote was renamed into place from a temp file beside it")
def beside(ctx):
    with open(ctx.log) as handle:
        ctx.renames = [json.loads(line) for line in handle if line.strip()]
    assert ctx.renames, "no rename recorded"
    tmp = os.path.realpath(ctx.home.tmp)
    for src, dst, _digest in ctx.renames:
        assert os.path.dirname(src) == os.path.dirname(dst), ("staged elsewhere", src, dst)
        assert not os.path.realpath(src).startswith(tmp + os.sep), ("staged in TMPDIR", src)


@step(r"each file the batch made or changed under the two repositories was renamed into place")
def every_changed_renamed(ctx):
    """Every file outside git's own folder whose bytes differ from the scenario's start, or
    which is new, is the destination of a recorded rename from its own folder: a file staged
    elsewhere and copied into place leaves no rename, so it is seen."""
    after = fx.snapshot(ctx.home.repos)
    into = {os.path.realpath(dst): src for src, dst, _digest in ctx.renames}
    written = [path for path, held in sorted(after.items()) if held[0] == "file"
               and (os.sep + ".git" + os.sep) not in path
               and ctx.before.get(path, ("", None))[:2] != held[:2]]
    assert written, "the batch changed no file"
    missed = [path for path in written if os.path.realpath(path) not in into]
    assert not missed, ("written in place, not renamed from a file beside it", missed)
    for path in written:
        src = into[os.path.realpath(path)]
        assert os.path.dirname(os.path.realpath(src)) == os.path.dirname(
            os.path.realpath(path)), ("staged elsewhere", src, path)
    ctx.written = written


@step(r"each file renamed into place held, as staged, the bytes the file holds at the end")
def staged_whole(ctx):
    """The last file renamed onto each file the batch made or changed held, at the rename, the
    bytes that file holds at the end: a stand-in renamed into place and the bytes then written
    into the live file leave a digest that differs, so it is seen."""
    staged = {os.path.realpath(dst): digest for _src, dst, digest in ctx.renames}
    for path in ctx.written:
        final = hashlib.sha256(fx.read(path)).hexdigest()
        assert staged[os.path.realpath(path)] == final, \
            ("the file renamed into place did not hold the final bytes", path)


@step(r"each ledger's files were written")
def both_ledgers(ctx):
    for repo in (ctx.north, ctx.south):
        top = os.path.realpath(repo) + os.sep
        mine = [dst for _src, dst, _digest in ctx.renames
                if os.path.realpath(dst).startswith(top)]
        assert any(os.path.basename(dst) == "DECISIONS.md" for dst in mine), \
            ("the ledger's view was not renamed into place", repo, mine)
    assert all(any(os.path.realpath(dst).startswith(os.path.realpath(r) + os.sep)
                   for r in (ctx.north, ctx.south)) for _src, dst, _digest in ctx.renames), \
        ("a rename outside the two repositories", ctx.renames)


@step(r"it previews each draft's decision in its ledger's fold")
def folds_previewed(ctx):
    """Each ledger's fold is previewed, not the first alone: each draft's decision line, which
    only the fold's diff prints, is in the preview."""
    for line in ("`spoold` serves `Diag.Dump` on TCP port `7070`", "`spoold` keeps at most",
                 "`spool submit` exits 3 when `spoold`"):
        assert line in ctx.p.stdout, ("a draft's fold is not previewed", line,
                                      ctx.p.stdout[-600:])
