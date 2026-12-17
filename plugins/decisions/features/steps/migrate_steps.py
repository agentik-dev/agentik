"""Steps of features/migrate.feature: fixture L of tests/test_d65_migrate_import.py, the made-up
spool daemon's format-1 ledger, moved with PATH holding stubs alone."""

import os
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


@step(r"migrate (--plan|--import) runs over the ledger")
def migrate(ctx, flag):
    ctx.p = ctx.home.run(["--ledger", "DECISIONS.md", "migrate", flag], ctx.repo, env=ctx.env)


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
