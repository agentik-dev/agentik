"""Steps of features/confirm.feature: `gatesconfirm.confirm` in a child interpreter.

The child opens a pseudo-terminal and hands its follower side to `confirm` as the terminal; a
thread reads the leader side, which is what the terminal showed, and types the case's answer
once a prompt is there (a bare return where the case gives none, so no prompt waits). The
process table, each process's executable and the ancestors are the case's fixtures (`confirm`'s
own `host` and `ancestors` parameters); the terminal's device is the pseudo-terminal's own.
Every child is walled, so a read that never ends fails the step.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import world  # noqa: E402

from gherkin_run import step  # noqa: E402

TERMINAL = "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"
# A git command that discards work (review 1 F2, review 2 F2), read word by word rather than by one
# pattern: git's global options may stand between `git` and its subcommand (`-C <d>`, `-c <k=v>`,
# `--git-dir=<d>`, ...); then a checkout or switch of paths or forced (`--`, `.`, `-f`, `--force`,
# `--discard-changes`, `-p`, `-m`), a checkout with any operand (`checkout <file>`,
# `checkout HEAD <file>`, `checkout .`: a refusal prints no branch switch, so every operand counts;
# spotcheck F1), any checkout-index, any restore, a hard reset, a clean, a stash dropped or cleared.
GIT_TAKES_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                   "--config-env", "--exec-path")
CHECKOUT_DISCARDS = ("--", ".", "-f", "--force", "--discard-changes", "-p", "--patch",
                     "--overwrite-ignore", "--merge", "-m")


def _words(line):
    """The line's words, stripped of quotes, brackets and backticks; a word that closes a clause
    (a trailing comma, semicolon or colon, or a closing backtick) is followed by None."""
    out = []
    for raw in line.split():
        w = raw.strip("`'\"()").rstrip(",;:")
        if w:
            out.append(w)
        if raw.rstrip("`'\")").endswith((",", ";", ":")) or (raw.endswith("`") and len(raw) > 1):
            out.append(None)
    return out


def discarding(line):
    """The first git command in `line` that discards work, as its words, or None."""
    ws = _words(line)
    for i, w in enumerate(ws):
        if w is None or not (w == "git" or w.endswith("/git")):
            continue
        j = i + 1
        while j < len(ws) and ws[j] is not None and ws[j].startswith("-"):
            j += 1 if "=" in ws[j] or ws[j] not in GIT_TAKES_VALUE else 2
        if j >= len(ws) or ws[j] is None:
            continue
        sub, rest = ws[j], []
        for x in ws[j + 1:]:
            if x is None:
                break
            rest.append(x)
        operands = [x for x in rest if not x.startswith("-")]
        said = " ".join(["git", sub] + rest)
        if sub in ("checkout", "switch") and any(x in CHECKOUT_DISCARDS for x in rest):
            return said
        if sub == "checkout" and operands:
            return said
        if sub in ("checkout-index", "restore", "clean") or (sub == "reset" and "--hard" in rest):
            return said
        if sub == "stash" and operands[:1] in (["drop"], ["clear"]):
            return said
    return None
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

CHILD = r'''
import io, json, os, pty, select, sys, threading, time
from claude_session import gatesconfirm as gc
case = json.loads(sys.argv[1])
opened = []
if case["no_terminal"]:
    tty, dev, master = None, None, None
else:
    master, follower = pty.openpty()
    dev = gc._dev(os.ttyname(follower))

    class Unread(io.FileIO):
        def readline(self, size=-1):
            raise OSError(5, "Input/output error")

    def tty():
        opened.append(1)
        if case.get("read_fails"):
            return Unread(os.dup(follower), "r+b")
        return os.fdopen(os.dup(follower), "r+b", buffering=0)
procs = [(pid, ppid, dev if t == "@" else t, cmd) for pid, ppid, t, cmd in case["procs"]]
exes = {int(k): v for k, v in case["exes"].items()}
host = {"procs": lambda: procs, "exe": lambda pid: exes.get(pid), "utmp": lambda: [],
        "sid": lambda: case["sid"], "user": lambda: "proj", "home": lambda: os.environ["HOME"],
        "uid": lambda pid: 501}
if case.get("procs_unread"):
    host["procs"] = lambda: None
if case.get("device_unnamed"):
    host["device"] = lambda term: None
seen, stop = bytearray(), [False]


def read():
    sent, end = False, time.monotonic() + 8
    while not stop[0] and time.monotonic() < end:
        if not select.select([master], [], [], 0.05)[0]:
            continue
        try:
            seen.extend(os.read(master, 4096))
        except OSError:
            return
        text = seen.decode("utf-8", "replace")
        if not sent and "and press return" in text:     # no answer given: a bare return
            code = text.split("type the code ", 1)[1].split()[0]
            os.write(master, (case["answer"] or "\n").replace("CODE", code).encode())
            sent = True


reader = threading.Thread(target=read, daemon=True)
if master is not None:
    reader.start()
err = io.StringIO()
ok = gc.confirm("proj/.claude/edit-gates", ["*.lock"], None, case["env"], err, "gates write: ",
                ancestors=lambda: case["ancestors"], tty=tty, host=host)
time.sleep(0.3)
stop[0] = True
if master is not None:
    reader.join(2)
print(json.dumps({"ok": ok, "err": err.getvalue(), "terminal": seen.decode("utf-8", "replace"),
                  "opened": len(opened)}))
'''


def case(ctx):
    """The case: a person's terminal session, nothing of an agent's, no answer typed."""
    c = getattr(ctx, "case", None)
    if c is None:
        w = world(ctx)
        c = ctx.case = {
            "env": {"HOME": w.home, "PATH": "/usr/bin:/bin", "TERM": "xterm-256color",
                    "CLAUDE_CONFIG_DIR": os.path.join(w.home, ".claude")},
            "ancestors": ["zsh", "login"],
            # the leader, a login shell on the terminal, under the terminal application
            "procs": [[4100, 4000, "@", "-zsh"], [4000, 1, "??", "Terminal"]],
            "exes": {"4100": "/bin/zsh", "4000": TERMINAL}, "sid": 4100,
            "answer": None, "no_terminal": False}
    return c


@step(r"the confirmation's environment holds (\w+)")
def env_holds(ctx, name):
    case(ctx)["env"][name] = "1"


@step(r"the confirmation's ancestors are zsh, (\S+) and login")
def ancestors(ctx, agent):
    case(ctx)["ancestors"] = ["zsh", agent, "login"]


@step(r"an agent process (\S+) is attached to the pseudo-terminal")
def attached(ctx, path):
    c = case(ctx)
    c["procs"].append([4200, 4100, "@", path + " --resume"])
    c["exes"]["4200"] = path


@step(r"the terminal's session leader is a child of (\S+)")
def leader_parent(ctx, path):
    c = case(ctx)
    c["procs"][1][3] = os.path.basename(path)
    c["exes"]["4000"] = path


@step(r"the answer typed at the terminal is (.+)")
def answer(ctx, what):
    # CODE stands for the code the prompt shows; \n for the return key.
    case(ctx)["answer"] = what.strip('"').replace("\\n", "\n")


@step(r"the process has no controlling terminal")
def no_terminal(ctx):
    case(ctx)["no_terminal"] = True


@step(r"the refusal case is (.+)")
def refusal_case(ctx, name):
    c = case(ctx)
    if name == "an agent's variable":
        c["env"]["CLAUDE_CODE_SESSION_ID"] = "1"
    elif name == "an agent ancestor":
        c["ancestors"] = ["zsh", "claude", "login"]
    elif name == "an agent on the terminal":
        attached(ctx, "/opt/proj/bin/claude")
    elif name == "a parent that is no terminal":
        leader_parent(ctx, "/usr/bin/python3")
    elif name == "a wrong answer":
        c["answer"] = "000000\n"
    elif name == "no terminal":
        c["no_terminal"] = True
    elif name == "an unread terminal":
        c["read_fails"] = True
    elif name == "an unread process table":
        c["procs_unread"] = True
    elif name == "an unnamed terminal device":
        c["device_unnamed"] = True
    else:
        raise AssertionError(("no such refusal case", name))


@step(r"the confirmation runs")
def runs(ctx):
    c = case(ctx)
    p = world(ctx).child(CHILD, json.dumps(c), timeout=20, new_session=c["no_terminal"])
    assert p.returncode == 0 and p.stdout.strip(), ("the child failed", p.returncode,
                                                    p.stderr[-800:])
    ctx.got = json.loads(p.stdout.strip().splitlines()[-1])


@step(r'it is refused, saying "(.+)"')
def refused_saying(ctx, words):
    got = ctx.got
    assert got["ok"] is False, ("confirmed", got)
    assert words in got["err"], ("the refusal differs", words, got["err"])


@step(r"it is refused")
def refused(ctx):
    assert ctx.got["ok"] is False, ("confirmed", ctx.got)
    assert ctx.got["err"].strip(), ("refused with no words", ctx.got)


@step(r"it is confirmed")
def confirmed(ctx):
    assert ctx.got["ok"] is True, ("refused", ctx.got)
    assert ctx.got["err"] == "", ("words on the error stream", ctx.got["err"])


@step(r"nothing was written to the terminal")
def nothing_written(ctx):
    assert ctx.got["terminal"] == "", ("the terminal showed", ctx.got["terminal"])
    assert "type the code" not in ctx.got["err"], ("a code on the error stream", ctx.got["err"])


@step(r"the terminal was never opened")
def never_opened(ctx):
    assert ctx.got["opened"] == 0, ("the terminal was opened", ctx.got)


@step(r"the terminal showed one prompt with one code of 6 characters")
def one_prompt(ctx):
    shown = re.findall(r"type the code (\S+) and press return", ctx.got["terminal"])
    assert len(shown) == 1, ("prompts shown", shown, ctx.got["terminal"])
    assert len(shown[0]) == 6 and set(shown[0]) <= set(CODE_CHARS), ("the code", shown[0])
    assert shown[0] not in ctx.got["err"], ("the code on the error stream", ctx.got["err"])


@step(r"no line of the refusal or the terminal holds a command that discards work")
def no_discard(ctx):
    text = ctx.got["err"] + "\n" + ctx.got["terminal"]
    for line in text.splitlines():
        hit = discarding(line)
        assert not hit, ("a discarding command", hit, line)
