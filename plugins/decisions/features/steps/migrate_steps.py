"""Steps of features/migrate.feature: fixture L of tests/test_d65_migrate_import.py, the made-up
spool daemon's format-1 ledger, moved with PATH holding stubs alone."""

import json
import os
import subprocess
import sys

from gherkin_run import step
from tests.test_d64_migrate_plan import LEDGER
from tests.test_d65_migrate_import import QUESTIONS

fx = sys.modules["gherkin_steps__fixture"]

# Every program a migrate could plausibly start: each stub records its name and exits 0.
STUBS = ("git", "claude", "sh", "bash", "zsh", "env", "ps", "python", "python3", "agentik",
         "agentik-decisions", "decisions", "respeak", "make", "uv", "pyenv", "node", "auggie",
         "agy", "gemini", "cat", "cp", "mv", "rm", "ls", "sed")
STUB = "#!/bin/sh\nprintf '%s %s\\n' \"${{0##*/}}\" \"$*\" >> {record}\n{tail}\n"
# git records its start, then runs: the tool finds a ledger's top and records folder with git's
# read-only queries (common.git_top, common.records_of), which no move can do without
GIT_READS = ("rev-parse", "config", "symbolic-ref", "ls-files", "check-ignore", "cat-file",
             "show", "log", "ls-tree", "merge-base", "rev-list", "for-each-ref", "worktree list")

# An audit hook that records each program its process starts, by name or by absolute path
# (subprocess, os.exec*, os.posix_spawn*, os.spawn*, os.system), as [event, program, argv, path,
# who]; a stub sees only a program looked up on PATH. `path` is the PATH a subprocess start looks
# its program up on: its own env's, else the process's at that moment. `who` is "tool" for the
# tool's process, "child" for the records resolver's child.
HOOK = """import json, os, sys
def text(value):
    return os.fsdecode(value) if isinstance(value, (str, bytes, os.PathLike)) else str(value)
def search(env):
    if env is None:
        return os.environ.get("PATH")
    try:
        value = env.get("PATH", env.get(b"PATH"))
    except Exception as error:
        return "unreadable env: %r" % error
    return text(value) if value is not None else None
def hook(event, args):
    path = None
    if event == "subprocess.Popen":
        program, argv = args[0], args[1]
        path = search(args[3])
    elif event in ("os.exec", "os.posix_spawn"):
        program, argv = args[0], args[1]
    elif event == "os.spawn":
        program, argv = args[1], args[2]
    elif event == "os.system":
        program, argv = args[0], [args[0]]
    else:
        return
    argv = [text(a) for a in argv] if isinstance(argv, (list, tuple)) else [text(argv)]
    with open(LOG, "a") as handle:
        handle.write(json.dumps([event, text(program) if program is not None else None,
                                 argv, path, WHO]) + "\\n")
"""
# The tool: sys.executable is the wrapper below, so the resolver child it starts
# (common._child_argv: sys.executable -I -S -c CODE LIB KEY) runs under the same hook.
STARTS = HOOK + """import runpy
LOG, WHO = sys.argv[1], "tool"
sys.addaudithook(hook)
sys.executable = sys.argv[2]
sys.argv = ["decisions"] + sys.argv[3:]
runpy.run_module("decisions", run_name="__main__", alter_sys=True)
"""
# The wrapper the tool takes for its interpreter: it accepts the resolver child's form alone and
# runs the real interpreter, still isolated (-I -S), on CHILD, which installs the hook and then
# runs the child's own code with the child's own arguments.
WRAPPER = """#!/bin/sh
[ "$1 $2 $3" = "-I -S -c" ] || {{ echo "not the resolver child's form: $*" >&2; exit 97; }}
shift 3
exec {python} -I -S {child} {log} "$@"
"""
CHILD = HOOK + """LOG, WHO = sys.argv[1], "child"
code = sys.argv[2]
sys.argv = ["-c"] + sys.argv[3:]
sys.addaudithook(hook)
exec(compile(code, "<string>", "exec"), {"__name__": "__main__", "__builtins__": __builtins__})
"""
# The one start of the tool's own interpreter it may make: the records resolver's child
# (common._child_argv), which runs the tool's own code isolated (-I -S) and reaches git
# through PATH, so its starts are the stubs' to record and its hook's.
OWN_CHILD = ["-I", "-S", "-c"]


@step(r"a repository holding a format-1 ledger and its question file, committed")
def format1_repo(ctx):
    home = ctx.home
    ctx.repo = os.path.join(home.repos, "spoold")
    os.makedirs(ctx.repo)
    home.git(ctx.repo, "init", "-q", "-b", "main")
    fx.write(os.path.join(ctx.repo, "DECISIONS.md"), LEDGER)
    fx.write(os.path.join(ctx.repo, "OPEN-QUESTIONS.md"), QUESTIONS)
    home.git(ctx.repo, "add", "DECISIONS.md", "OPEN-QUESTIONS.md")
    home.git(ctx.repo, "commit", "-q", "-m", "the ledger")


@step(r"PATH holds only a folder of recording stubs")
def stubs(ctx):
    home = ctx.home
    ctx.record = os.path.join(home.top, "started.txt")
    folder = os.path.join(home.top, "stubs")
    for name in STUBS:
        path = os.path.join(folder, name)
        tail = 'exec /usr/bin/git "$@"' if name == "git" else "exit 0"
        fx.write(path, STUB.format(record=ctx.record, tail=tail))
        os.chmod(path, 0o755)
    ctx.env = home.child_env(PATH=folder)
    ctx.hook = os.path.join(home.top, "starts.py")
    fx.write(ctx.hook, STARTS)
    ctx.starts = os.path.join(home.top, "starts.jsonl")
    child = os.path.join(home.top, "child_starts.py")
    fx.write(child, CHILD)
    ctx.wrapper = os.path.join(home.top, "own-python")
    fx.write(ctx.wrapper, WRAPPER.format(python=sys.executable, child=child, log=ctx.starts))
    os.chmod(ctx.wrapper, 0o755)


@step(r"migrate (--plan|--import) runs over the ledger")
def migrate(ctx, flag):
    ctx.p = subprocess.run([sys.executable, ctx.hook, ctx.starts, ctx.wrapper, "--ledger",
                            "DECISIONS.md", "migrate", flag], cwd=ctx.repo, env=ctx.env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=fx.WALL)


@step(r"it exits 0")
def exits_0(ctx):
    p = ctx.p
    assert p.returncode == 0, ("exit", p.returncode, p.stdout[-600:], p.stderr[-600:])
    assert "Traceback" not in p.stderr, p.stderr[-600:]


@step(r"it exits 0 and prints the plan of the entries in force")
def planned(ctx):
    exits_0(ctx)
    assert ctx.p.stdout.strip(), ("the plan printed nothing", ctx.p.stderr[-400:])
    assert not os.path.exists(os.path.join(ctx.repo, "decisions")), "the plan wrote a folder"


@step(r"the ledger is a format-2 ledger with its decisions folder")
def moved(ctx):
    text = fx.read(os.path.join(ctx.repo, "DECISIONS.md")).decode("utf-8")
    assert text.startswith("---\nformat: 2\n"), ("not format 2", text[:200])
    folder = os.path.join(ctx.repo, "decisions")
    adrs = [n for n in os.listdir(folder) if n[:4].isdigit() and n.endswith(".md")]
    assert adrs, ("no ADR in decisions/", sorted(os.listdir(folder)))
    assert os.path.isfile(os.path.join(folder, "log.jsonl")), sorted(os.listdir(folder))


def subcommand(words):
    """git's subcommand: the first word after its options and their values."""
    k = 0
    while k < len(words) and words[k].startswith("-"):
        k += 2 if words[k] in ("-c", "-C") else 1
    if k < len(words) and words[k] == "worktree":
        return " ".join(words[k:k + 2])
    return words[k] if k < len(words) else ""


@step(r"no stub but git was started, and git only read")
def none_started(ctx):
    started = fx.read(ctx.record).decode() if os.path.exists(ctx.record) else ""
    lines = [line.split() for line in started.splitlines() if line.strip()]
    others = [" ".join(w) for w in lines if w[0] != "git"]
    assert not others, ("a stub was started", others[:10])
    writes = [" ".join(w) for w in lines if subcommand(w[1:]) not in GIT_READS
              or (subcommand(w[1:]) == "config" and not {"--get", "--get-all", "--list", "-l",
                                                         "--get-regexp"} & set(w))]
    assert not writes, ("git was started to change something", writes[:10])


@step(r"no program was started by path but the tool's own resolver child")
def none_by_path(ctx):
    with open(ctx.starts) if os.path.exists(ctx.starts) else open(os.devnull) as handle:
        starts = [json.loads(line) for line in handle if line.strip()]
    others, children, seen = [], 0, set()
    for event, program, argv, path, who in starts:
        seen.add(who)
        first = program if program is not None else (argv[0] if argv else "")
        if event == "subprocess.Popen" and first == "git" and path == ctx.env["PATH"]:
            continue  # looked up on the stubs' PATH: the git stub records it and its words
        if (who == "tool" and event == "subprocess.Popen" and first == ctx.wrapper
                and argv[1:4] == OWN_CHILD):
            children += 1
            continue
        others.append([who, event, first] + argv[1:3])
    assert not others, ("a program was started", others[:10])
    # each hook recorded: the tool started its resolver child, and the child its git
    assert children and seen == {"tool", "child"}, ("a hook recorded nothing", children, seen)
