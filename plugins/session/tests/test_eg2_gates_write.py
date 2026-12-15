"""Packet eg2-gates-write: `gates write` under the owner's rules. R1, the lines a list may hold;
R2, a list only grows without a code typed at the terminal; R5, that code shown on `/dev/tty`
alone and refused inside a Claude Code session; R6, what the two read; R3, case folding after
the real path. Every test builds its lists in a temp folder with a patched home, passes the
environment in and stubs the ancestor lookup and the terminal, so none reads the test's own
process by accident: a session's Bash (`CLAUDECODE` set, a `claude` ancestor) and the gate
alike see the same answers."""
from __future__ import annotations

import errno
import io
import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_session import cli, gatesconfirm, instructionguard as ig
from test_g2b_gates import _decision, _payload

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
CHECKOUT = "# what is gated here\nCLAUDE.md\ndocs/**\n"
FOLDER = "# every member\n*/CLAUDE.md\n*/SPEC.md\n"
USER = "~/.claude/settings.json\n/srv/notes/CLAUDE.md\n"
CODE = re.compile(rb"type the code ([A-Z0-9]{6})")


def _git(cwd, *words):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false", *words],
                   cwd=cwd, env=env, check=True, capture_output=True)


def _no_tty():
    raise OSError(errno.ENXIO, "Device not configured")


def _no_ask():
    raise AssertionError("the terminal was opened")


class FakeTty:
    """A terminal whose answer is `answer(code)`; `then` runs before the answer is read."""

    def __init__(self, answer=lambda c: c + b"\n", then=None):
        self.said, self.answer, self.then, self.asked = b"", answer, then, 0

    def __call__(self):
        self.asked += 1
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def write(self, b):
        self.said += b

    def readline(self, n=-1):
        if self.then:
            self.then()
        return self.answer(CODE.search(self.said).group(1))


@pytest.fixture
def lw(tmp_path, monkeypatch):
    """home/code/tree holds a folder list and no `.git`; tree/repo is a git checkout whose
    list is committed; the user's list in home/.claude."""
    class B:
        pass
    b = B()
    b.tmp = tmp_path
    b.home = tmp_path / "home"
    (b.home / ".claude").mkdir(parents=True)
    b.ulist = b.home / ".claude" / "edit-gates"
    b.ulist.write_text(USER)
    b.env = {"HOME": str(b.home), "XDG_STATE_HOME": str(tmp_path / "state"),
             "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(b.home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    b.tree = b.home / "code" / "tree"
    (b.tree / ".claude").mkdir(parents=True)
    b.flist = b.tree / ".claude" / "edit-gates"
    b.flist.write_text(FOLDER)
    b.repo = b.tree / "repo"
    (b.repo / ".claude").mkdir(parents=True)
    b.clist = b.repo / ".claude" / "edit-gates"
    b.clist.write_text(CHECKOUT)
    _git(b.repo, "init", "-q")
    _git(b.repo, "add", ".claude/edit-gates")
    _git(b.repo, "commit", "-q", "-m", "the list")
    (b.tmp / "drafts").mkdir()
    b.draft = b.tmp / "drafts" / "draft.txt"
    b.lists = {"checkout": b.clist, "folder": b.flist, "user": b.ulist}
    return b


HOME = "/home/tester"            # made up: no real home folder
FAKE_EXE = {      # eg5 R12 F1: where each name's executable sits, as the kernel would say
    "login": "/usr/bin/login", "sshd": "/usr/sbin/sshd",
    "sshd-session": "/usr/libexec/sshd-session", "launchd": "/sbin/launchd",
    "terminal": "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
    "iterm2": "/Applications/iTerm.app/Contents/MacOS/iTerm2",
    "ghostty": "/Applications/Ghostty.app/Contents/MacOS/ghostty",
    "kitty": "/Applications/kitty.app/Contents/MacOS/kitty"}
ROOTS = ("login", "sshd", "sshd-session", "launchd")      # run as root on a real host


def fake_exe(command: str) -> str:
    """The executable a fake row's command names: a path as it is, iTerm2's server under the
    user's home, a known name at its system path, anything else under `/fake/bin`."""
    if command.startswith("/"):
        return command
    base = os.path.basename(command.split(" ")[0]).lstrip("-")
    if base.casefold().startswith("itermserver"):
        return f"{HOME}/Library/Application Support/iTerm2/{base}"
    return FAKE_EXE.get(base.casefold(), f"/fake/bin/{base}")


def fake_host(dev="ttys009", procs=None, utmp=(), sid=100, user="tester", exe=None, uid=None):
    """eg5 R1: the terminal's checks (2) and (3), faked: the device `term` resolves to, the
    process table `(pid, ppid, tty, command)`, the live `USER_PROCESS` entries
    `(user, line, pid)`,
    the session id and the user's name. By default a person's terminal: a session leader
    `login` whose parent is a terminal application, no agent on the device. eg5 R12: each
    process's executable (`exe`, a dict by pid over `fake_exe` of its command; None for one
    the platform does not give) and its user id (`uid`, root for `ROOTS`, else 501)."""
    table = procs if procs is not None else [
        (50, 1, "??", "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"),
        (100, 50, dev, "login"), (101, 100, dev, "-zsh")]
    cmds = {r[0]: r[3] for r in table}
    exe, uid = dict(exe or {}), dict(uid or {})

    def exe_of(pid):
        return exe[pid] if pid in exe else (fake_exe(cmds[pid]) if pid in cmds else None)

    def uid_of(pid):
        if pid in uid:
            return uid[pid]
        if pid not in cmds:
            return None
        return 0 if os.path.basename(exe_of(pid) or "").casefold() in ROOTS else 501
    return {"device": lambda term: dev, "procs": lambda: list(table),
            "utmp": lambda: list(utmp), "sid": lambda: sid, "user": lambda: user,
            "exe": exe_of, "uid": uid_of, "home": lambda: HOME}


def _lane(b, target, draft, expect=None, env=None, ancestors=lambda: [], tty=_no_tty,
          host=None):
    out, err = io.StringIO(), io.StringIO()
    rc = ig.gates_write(str(target), str(draft), expect, b.env if env is None else env,
                        str(b.tmp), out, err, ancestors=ancestors, tty=tty,
                        host=fake_host() if host is None else host)
    return rc, out.getvalue(), err.getvalue()


def _hash(out):
    return re.search(r"^hash: ([0-9a-f]{16})$", out, re.M).group(1)


def _try(b, target, text, **kw):
    """The draft `text` (str or bytes) written by its preview's hash: (rc, preview, err)."""
    if isinstance(text, str):
        text = text.encode("utf-8")
    b.draft.write_bytes(text)
    h = ig.lane_hash(target.read_bytes() if target.exists() else None, text)
    pre = _lane(b, target, b.draft, None, **kw)
    rc, out, err = _lane(b, target, b.draft, h, **kw)
    return rc, pre, err


# ---- R1: the lines a list may hold ---------------------------------------------------------

REFUSED = ["!CLAUDE.md", "/abs.md", "~/x.md", "~", "../up.md", "a/../b.md", "./a.md",
           "a//b.md", "a/", "a/./b.md"]


@pytest.mark.parametrize("which", ["checkout", "folder"])
@pytest.mark.parametrize("line", REFUSED)
def test_r1_each_refused_kind_is_named_and_writes_nothing(lw, which, line):
    lf = lw.lists[which]
    before = lf.read_bytes()
    rc, pre, err = _try(lw, lf, before.decode() + line + "\n", tty=_no_ask)
    assert rc == 1 and f"`{line}`" in err and "nothing written" in err, err
    assert f"`{line}`" in pre[2] and "hash:" not in pre[1], pre
    assert lf.read_bytes() == before


CONTROLS = ["\x00", "\x07", "\t", "\r", "\x1b", "\x1f", "\x7f", "\x85", " ", " "]


@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
@pytest.mark.parametrize("where", ["a pattern", "a comment"])
@pytest.mark.parametrize("ch", CONTROLS)
def test_r1_a_control_character_is_refused(lw, which, where, ch):
    lf = lw.lists[which]
    before = lf.read_bytes()
    line = f"x{ch}y.md" if where == "a pattern" else f"# a{ch}note"
    rc, pre, err = _try(lw, lf, before.decode() + line + "\n", tty=_no_ask)
    assert rc == 1 and "control character" in err and f"U+{ord(ch):04X}" in err, err
    n = before.decode().count("\n") + 1
    assert f"line {n} " in err and "nothing written" in err, err
    assert lf.read_bytes() == before


@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
def test_r1_a_draft_not_utf8_is_refused(lw, which):
    lf = lw.lists[which]
    before = lf.read_bytes()
    rc, _, err = _try(lw, lf, before + b"caf\xe9.md\n", tty=_no_ask)
    assert rc == 1 and "not UTF-8" in err and "nothing written" in err, err
    assert lf.read_bytes() == before


@pytest.mark.parametrize("which", ["checkout", "folder"])
def test_r1_blank_lines_comments_paths_and_globs_are_written(lw, which):
    lf = lw.lists[which]
    text = lf.read_text() + "\n# a note\n\nsrc/*.py\n**/SPEC.md\n[ab].md\nx/y/z.md\n"
    rc, pre, err = _try(lw, lf, text, tty=_no_ask)
    assert rc == 0, err
    assert lf.read_text() == text


@pytest.mark.parametrize("where", ["inside", "outside"])
def test_r1_a_list_file_that_is_a_link_is_refused(lw, where):
    real = (lw.repo / "lists" if where == "inside" else lw.tmp / "elsewhere") / "edit-gates"
    real.parent.mkdir()
    real.write_text(CHECKOUT)
    lw.clist.unlink()
    lw.clist.symlink_to(real)
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "more.md\n", tty=_no_ask)
    assert rc == 1 and "symbolic link" in err and "nothing written" in err, err
    assert pre[0] == 1 and "symbolic link" in pre[2]
    assert lw.clist.is_symlink() and real.read_text() == CHECKOUT


def test_r1_the_users_list_keeps_absolute_and_home_lines(lw):
    text = USER + "/srv/other/AGENTS.md\n~/notes/CLAUDE.md\n"
    rc, _, err = _try(lw, lw.ulist, text, tty=_no_ask)
    assert rc == 0, err
    assert lw.ulist.read_text() == text


@pytest.mark.parametrize("line", ["!/srv/x.md", "/srv/../etc/x.md", "~/../x.md"])
def test_r1_the_users_list_refuses_a_negation_and_a_dotdot(lw, line):
    before = lw.ulist.read_bytes()
    rc, _, err = _try(lw, lw.ulist, USER + line + "\n", tty=_no_ask)
    assert rc == 1 and f"`{line}`" in err and "nothing written" in err, err
    assert lw.ulist.read_bytes() == before


# ---- R2: a list only grows without a code ---------------------------------------------------

ADDS = {"checkout": "docs/**\n# a changed note\nCLAUDE.md\nCLAUDE.md\nAGENTS.md\n",
        "folder": "*/SPEC.md\n# changed\n*/CLAUDE.md\n*/SPEC.md\n*/AGENTS.md\n",
        "user": "/srv/notes/CLAUDE.md\n~/.claude/settings.json\n~/x.md\n"}


@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
def test_r2_a_draft_that_only_adds_writes_with_no_prompt(lw, which):
    lf = lw.lists[which]
    rc, pre, err = _try(lw, lf, ADDS[which], tty=_no_ask, ancestors=lambda: ["claude"],
                        env=dict(lw.env, CLAUDECODE="1"))
    assert rc == 0, err
    assert "asks: nothing" in pre[1] and "removes:" not in pre[1], pre
    assert lf.read_text() == ADDS[which]


DROPS = {"checkout": ("CLAUDE.md\n", "docs/**"),
         "folder": ("*/CLAUDE.md\n*/SPEC.MD\n", "*/SPEC.md"),
         "user": ("/srv/notes/CLAUDE.md\n", "~/.claude/settings.json")}


@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
def test_r2_a_removal_with_no_terminal_is_refused(lw, which):
    lf = lw.lists[which]
    before = lf.read_bytes()
    text, gone = DROPS[which]
    rc, pre, err = _try(lw, lf, text)
    assert rc == 1 and f"`{gone}`" in err and "no terminal" in err, err
    assert "nothing written" in err and lf.read_bytes() == before
    assert f"removes: {gone}\n" in pre[1] and "asks: the write" in pre[1], pre


def test_r2_a_pattern_gone_from_the_file_and_still_in_head_is_a_removal(lw):
    lw.clist.write_text("CLAUDE.md\n")             # by hand, uncommitted: HEAD keeps docs/**
    rc, pre, err = _try(lw, lw.clist, "CLAUDE.md\nmore.md\n")
    assert rc == 1 and "`docs/**`" in err and "nothing written" in err, err
    assert lw.clist.read_text() == "CLAUDE.md\n"


def test_r2_head_read_with_the_git_variables_taken_out(lw):
    other = lw.tmp / "other"
    other.mkdir()
    _git(other, "init", "-q")
    env = dict(lw.env, GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other),
               GIT_INDEX_FILE=str(other / ".git" / "index"))
    lw.clist.write_text("CLAUDE.md\n")
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", env=env)
    assert rc == 1 and "`docs/**`" in err, err


def test_r2_a_head_read_that_fails_is_a_removal(lw):
    blob = subprocess.run(["git", "rev-parse", "HEAD:.claude/edit-gates"], cwd=lw.repo,
                          capture_output=True, text=True, check=True).stdout.strip()
    (lw.repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "more.md\n")
    assert rc == 1 and "HEAD" in err and "cannot be read" in err, err
    assert "removes: every pattern of HEAD's copy" in pre[1]
    assert lw.clist.read_text() == CHECKOUT


def test_r2_a_path_absent_from_head_counts_no_pattern(lw):
    nested = lw.tmp / "fresh"
    (nested / ".claude").mkdir(parents=True)
    _git(nested, "init", "-q")
    (nested / "x").write_text("x")
    _git(nested, "add", "x")
    _git(nested, "commit", "-q", "-m", "x")
    lf = nested / ".claude" / "edit-gates"
    lf.write_text("a.md\n")
    rc, _, err = _try(lw, lf, "a.md\nb.md\n", tty=_no_ask)
    assert rc == 0, err


@pytest.mark.parametrize("words", [["--yes"], ["--force"], ["-y"]])
def test_r2_no_flag_stands_in(lw, capsys, monkeypatch, words):
    monkeypatch.setattr(gatesconfirm, "open_tty", _no_tty)
    monkeypatch.setattr(gatesconfirm, "ancestor_names", lambda: [])
    before = lw.clist.read_bytes()
    lw.draft.write_text("CLAUDE.md\n")
    h = ig.lane_hash(before, lw.draft.read_bytes())
    with pytest.raises(SystemExit) as e:
        cli.main(["gates", "write", str(lw.clist), "--from", str(lw.draft), "--expect", h,
                  *words])
    assert e.value.code != 0 and lw.clist.read_bytes() == before


@pytest.mark.parametrize("var", ["AGENTIK_GATES_YES", "GATES_WRITE_CONFIRM", "AGENTIK_YES",
                                 "AGENTIK_SESSION_CONFIRM"])
def test_r2_no_variable_stands_in(lw, var):
    before = lw.clist.read_bytes()
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", env=dict(lw.env, **{var: "yes"}))
    assert rc == 1 and "nothing written" in err and lw.clist.read_bytes() == before


def test_r2_a_target_that_is_no_list_now_asks(lw):
    """eg5 R7 replaces eg2's rule here: a gated file that is no list is written only on the
    code typed at the owner's terminal, never on the hash alone."""
    t = lw.repo / "CLAUDE.md"
    t.write_text("one\ntwo\n")
    rc, pre, err = _try(lw, t, "one\n", tty=_no_ask, ancestors=lambda: ["claude"])
    assert rc == 1 and "terminal of your own" in err, err
    assert "removes:" not in pre[1] and "\nasks: the file is gated" in pre[1]
    assert t.read_text() == "one\ntwo\n"


# ---- R2 with R5: the code at a terminal ------------------------------------------------------

def test_r5_the_right_code_writes_and_a_wrong_one_does_not(lw):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", tty=tty)
    assert rc == 0 and tty.asked == 1, err
    assert b"`docs/**`" in tty.said and lw.clist.read_text() == "CLAUDE.md\n"
    lw.clist.write_text(CHECKOUT)
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", tty=FakeTty(lambda c: b"0" + c[1:] + b"\n"))
    assert rc == 1 and "not the code" in err and lw.clist.read_text() == CHECKOUT


def test_r5_a_fresh_code_each_call(lw):
    seen = set()
    for _ in range(3):
        tty = FakeTty(lambda c: b"\n")
        _try(lw, lw.clist, "CLAUDE.md\n", tty=tty)
        seen.add(CODE.search(tty.said).group(1))
    assert len(seen) == 3


def test_r5_a_the_file_changed_during_the_prompt(lw):
    tty = FakeTty(then=lambda: lw.clist.write_text(CHECKOUT + "late.md\n"))
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", tty=tty)
    assert rc == 1 and "preview again" in err and "nothing written" in err, err
    assert lw.clist.read_text() == CHECKOUT + "late.md\n"


@pytest.mark.parametrize("marker", ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "ancestor"])
def test_r5_b_inside_a_session_is_refused_before_any_prompt(lw, marker):
    env = dict(lw.env) if marker == "ancestor" else dict(lw.env, **{marker: "1"})
    names = (lambda: ["zsh", "claude", "launchd"]) if marker == "ancestor" else (lambda: [])
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", env=env, ancestors=names, tty=tty)
    assert rc == 1 and tty.asked == 0 and "terminal of your own" in err, err
    assert lw.clist.read_text() == CHECKOUT


def test_r5_b_ancestors_that_cannot_be_read_refuse(lw):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", ancestors=lambda: None, tty=tty)
    assert rc == 1 and tty.asked == 0 and "cannot be read" in err, err


CHILD = r"""
import fcntl, json, os, sys, termios
a = json.loads(sys.argv[1])
sys.path.insert(0, a["lib"])
sys.path.insert(1, a["lib"] + "/_vendor")  # the vendored bundle (make build-plugins)
fd = os.open(a["pty"], os.O_RDWR)
try:
    fcntl.ioctl(fd, termios.TIOCSCTTY, 0)
except OSError:
    pass
os.close(fd)
from claude_session import gatesconfirm, instructionguard
gatesconfirm.ancestor_names = lambda: a["ancestors"]
line = a["pty"][len("/dev/"):]                       # eg5 R1: the device resolved for real;
gatesconfirm.HOST["procs"] = lambda: [(os.getpid(), os.getppid(), line, "python"),
                                      (2, 1, "??", "Terminal"), (3, 2, line, "login")]
gatesconfirm.HOST["utmp"] = lambda: [(gatesconfirm.HOST["user"](), line, 3)]  # the table faked
gatesconfirm.HOST["exe"] = lambda pid: {                 # eg5 R12 F1: and each executable
    2: "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
    3: "/usr/bin/login"}.get(pid, sys.executable)
gatesconfirm.HOST["uid"] = lambda pid: 0 if pid == 3 else os.getuid()
sys.exit(instructionguard.gates_write(a["file"], a["draft"], a["expect"], a["env"], a["cwd"],
                                      sys.stdout, sys.stderr))
"""


def _on_pty(b, target, text, answer, env=None, ancestors=()):
    """The write run in a child whose controlling terminal is a pseudo-terminal this test
    holds; `answer(code)` is typed at it. (rc, the terminal's bytes, stdout, stderr)."""
    b.draft.write_text(text)
    h = ig.lane_hash(target.read_bytes(), text.encode())
    master, slave = os.openpty()
    args = {"lib": str(LIB), "pty": os.ttyname(slave), "file": str(target),
            "draft": str(b.draft), "expect": h, "env": b.env if env is None else env,
            "cwd": str(b.tmp), "ancestors": list(ancestors)}
    penv = {k: v for k, v in os.environ.items() if k not in gatesconfirm.SESSION_MARKERS}
    o, e = b.tmp / "child.out", b.tmp / "child.err"
    with open(o, "wb") as fo, open(e, "wb") as fe:
        p = subprocess.Popen([sys.executable, "-c", CHILD, json.dumps(args)], stdout=fo,
                             stderr=fe, stdin=subprocess.DEVNULL, start_new_session=True,
                             env=penv)
    seen, sent, end = b"", False, time.monotonic() + 30
    try:
        while time.monotonic() < end:
            done = p.poll() is not None
            r, _, _ = select.select([master], [], [], 0.1)
            chunk = b""
            if r:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    pass
                seen += chunk
            m = CODE.search(seen)
            if m and not sent:
                os.write(master, answer(m.group(1)))
                sent = True
            if done and not chunk:
                break
        rc = p.wait(timeout=10)
    finally:
        if p.poll() is None:
            p.kill()
        os.close(master)
        os.close(slave)
    return rc, seen, o.read_bytes(), e.read_bytes()


def _clean_streams(seen, out, err):
    code = CODE.search(seen).group(1)
    for s in (out, err):
        assert code not in s and b"type the code" not in s, s


def test_r5_under_a_terminal_the_typed_code_writes(lw):
    rc, seen, out, err = _on_pty(lw, lw.clist, "CLAUDE.md\n", lambda c: c + b"\n")
    assert rc == 0, (seen, err)
    assert b"`docs/**`" in seen
    _clean_streams(seen, out, err)
    assert lw.clist.read_text() == "CLAUDE.md\n"


@pytest.mark.parametrize("answer", [lambda c: b"ZZZZZZ\n", lambda c: b"\n", lambda c: b"\x04"],
                         ids=["wrong", "empty", "end"])
def test_r5_under_a_terminal_anything_else_writes_nothing(lw, answer):
    rc, seen, out, err = _on_pty(lw, lw.clist, "CLAUDE.md\n", answer)
    assert rc == 1 and b"nothing written" in err, (seen, err)
    _clean_streams(seen, out, err)
    assert lw.clist.read_text() == CHECKOUT


@pytest.mark.parametrize("marker", ["CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "ancestor"])
def test_r5_b_under_a_terminal_a_session_is_refused_before_any_prompt(lw, marker):
    env = dict(lw.env) if marker == "ancestor" else dict(lw.env, **{marker: "x"})
    names = ["bash", "claude"] if marker == "ancestor" else []
    rc, seen, out, err = _on_pty(lw, lw.clist, "CLAUDE.md\n", lambda c: c + b"\n", env, names)
    assert rc == 1 and b"terminal of your own" in err, (seen, err)
    assert not CODE.search(seen) and lw.clist.read_text() == CHECKOUT


# ---- the preview ---------------------------------------------------------------------------

def test_the_preview_names_each_removal_and_whether_it_asks(lw):
    lw.draft.write_text("CLAUDE.md\nAGENTS.md\n")
    before = lw.clist.read_bytes()
    rc, out, err = _lane(lw, lw.clist, lw.draft, tty=_no_ask)
    assert rc == 0, err
    rows = out.splitlines()
    i = next(n for n, r in enumerate(rows) if r.startswith("hash: "))
    assert rows[i - 1].startswith("bytes: ") and "+AGENTS.md" in rows
    assert rows[i + 1].startswith("on the owner's yes: ")              # eg5 R2: verdict last
    assert rows[i + 2] == "removes: docs/**" and rows[i + 3].startswith("asks: the write")
    assert rows[-1] == rows[i + 3]
    assert lw.clist.read_bytes() == before


# ---- R3: case folding after the real path ---------------------------------------------------

def test_r3_a_case_variant_through_a_links_real_path(lw):
    if not ig._case_blind(str(lw.tmp)):
        pytest.skip("this volume keeps case")
    upper = "DECISION" "S.md"                      # two pieces for the hygiene scan
    (lw.repo / upper).write_text("x\n")
    lw.clist.write_text(CHECKOUT + upper + "\n")
    away = lw.tmp / "away"
    away.mkdir()
    (away / "notes.md").symlink_to(lw.repo / upper.lower())
    out = ig.check(_payload("Edit", away / "notes.md", cwd=away), lw.env)
    assert _decision(out)[0] == "deny", out


# ---- the fix of review 1: R7 to R13 ----------------------------------------------------------

@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
def test_r7_a_refused_preview_exits_1_and_prints_no_hash(lw, which):
    lf = lw.lists[which]
    before = lf.read_bytes()
    lw.draft.write_text(before.decode() + "!x.md\n")
    rc, out, err = _lane(lw, lf, lw.draft, tty=_no_ask)
    n = before.decode().count("\n") + 1
    assert rc == 1 and f"line {n} `!x.md`" in err and "nothing written" in err, err
    assert "hash:" not in out, out
    assert lf.read_bytes() == before


def test_r8_a_case_spelling_still_reads_heads_copy(lw):
    if not ig._case_blind(str(lw.tmp)):
        pytest.skip("this volume keeps case")
    lw.clist.write_text("docs/**\n")               # by hand: HEAD keeps CLAUDE.md
    spelled = lw.repo / ".Claude" / "Edit-Gates"
    rc, pre, err = _try(lw, spelled, "docs/**\nextra.md\n")
    assert "removes: CLAUDE.md\n" in pre[1], pre
    assert rc == 1 and "`CLAUDE.md`" in err and "no terminal" in err, err
    assert lw.clist.read_text() == "docs/**\n"


def _link_claude(b, where):
    """The checkout's `.claude` moved `where` ("outside" the checkout or "inside" it) and
    linked back; the list there loses CLAUDE.md by hand, which HEAD keeps."""
    real = (b.tmp / "outside" if where == "outside" else b.repo / "kept") / "claude"
    real.parent.mkdir()
    os.rename(b.repo / ".claude", real)
    (b.repo / ".claude").symlink_to(real)
    (real / "edit-gates").write_text("docs/**\n")
    return real / "edit-gates"


@pytest.mark.parametrize("where", ["outside", "inside"])
def test_r8_a_list_under_a_linked_claude_folder_is_refused(lw, where):
    real = _link_claude(lw, where)
    rc, pre, err = _try(lw, lw.clist, "docs/**\nmore.md\n", tty=_no_ask)
    assert rc == 1 and "symbolic link" in err and "nothing written" in err, err
    assert pre[0] == 1 and "symbolic link" in pre[2] and "hash:" not in pre[1], pre
    assert real.read_text() == "docs/**\n"


@pytest.mark.parametrize("where", ["outside", "inside"])
def test_r8_a_list_under_a_linked_folder_higher_is_refused(lw, where):
    """`repo/sub` a link; the checkout's list names `sub/.claude/edit-gates`, so that file is
    gated and a list; the link between the checkout's top and the file refuses it."""
    lw.clist.write_text(CHECKOUT + "sub/.claude/edit-gates\n")
    _git(lw.repo, "commit", "-q", "-am", "sub's list")
    real = (lw.tmp / "outside" if where == "outside" else lw.repo / "kept") / "sub"
    (real / ".claude").mkdir(parents=True)
    (real / ".claude" / "edit-gates").write_text("a.md\n")
    (lw.repo / "sub").symlink_to(real)
    lf = lw.repo / "sub" / ".claude" / "edit-gates"
    assert ig.gated(str(lf), lw.env)
    rc, pre, err = _try(lw, lf, "a.md\nb.md\n", tty=_no_ask)
    assert rc == 1 and "symbolic link" in err and "nothing written" in err, err
    assert (real / ".claude" / "edit-gates").read_text() == "a.md\n"


def test_r8_both_checkouts_heads_copies_count(lw):
    """The list by its spelling in one checkout (`repo`) and by its real path in another
    (`other`): `HEAD`'s copy of each counts (the write itself is refused as linked)."""
    other = lw.tmp / "other"
    (other / ".claude").mkdir(parents=True)
    (other / ".claude" / "edit-gates").write_text("OTHER.md\n")
    _git(other, "init", "-q")
    _git(other, "add", ".claude/edit-gates")
    _git(other, "commit", "-q", "-m", "o")
    (lw.repo / ".claude" / "edit-gates").unlink()
    (lw.repo / ".claude").rmdir()
    (lw.repo / ".claude").symlink_to(other / ".claude")
    gone, failed = gatesconfirm.removed(str(lw.clist), b"", b"", lw.env)
    assert failed is None and set(gone) == {"CLAUDE.md", "docs/**", "OTHER.md"}, gone


def test_r9_a_stub_git_first_on_the_callers_path_changes_nothing(lw, monkeypatch):
    stub = lw.tmp / "stubbin"
    stub.mkdir()
    (stub / "git").write_text("#!/bin/sh\nexit 0\n")
    (stub / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub}:{os.environ.get('PATH', '')}")
    env = dict(lw.env, PATH=f"{stub}:/usr/bin:/bin")
    lw.clist.write_text("CLAUDE.md\n")             # HEAD keeps docs/**
    rc, pre, err = _try(lw, lw.clist, "CLAUDE.md\nmore.md\n", env=env)
    assert "removes: docs/**\n" in pre[1], pre
    assert rc == 1 and "`docs/**`" in err and "nothing written" in err, err


CALLER_GIT = ("GIT_DIR", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_EXEC_PATH",
              "GIT_CONFIG_GLOBAL", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def test_r9_the_callers_git_variables_reach_no_git(lw, monkeypatch):
    other = lw.tmp / "other"
    other.mkdir()
    _git(other, "init", "-q")
    caller = {k: str(other / k.lower()) for k in CALLER_GIT}
    for k, v in caller.items():
        monkeypatch.setenv(k, v)
    seen = []
    real_run = subprocess.run

    def spy(argv, *a, **kw):
        seen.append((list(argv), dict(kw.get("env") or {})))
        return real_run(argv, *a, **kw)
    monkeypatch.setattr(gatesconfirm.subprocess, "run", spy)
    gone, failed = gatesconfirm.removed(str(lw.clist), b"CLAUDE.md\n", b"CLAUDE.md\n",
                                        dict(lw.env, LANG="xx", PYTHONPATH="/nowhere", **caller))
    assert failed is None and gone == ["docs/**"], (gone, failed)
    assert seen
    for argv, env in seen:
        assert argv[0] in gatesconfirm.GITS and os.path.isabs(argv[0]), argv
        assert env and not any(env.get(k) == v for k, v in caller.items()), env
        assert "LANG" not in env and "PYTHONPATH" not in env, env
        assert env["LC_ALL"] == "C" and env["PATH"] == gatesconfirm.GIT_PATH, env
        own = {k for k in env if k.startswith("GIT_")}
        assert own <= set(gatesconfirm.GIT_OWN), env


def test_r9_no_git_at_a_fixed_path_is_a_failed_read(lw, monkeypatch):
    monkeypatch.setattr(gatesconfirm, "GITS", ())
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "more.md\n")
    assert "removes: every pattern of HEAD's copy" in pre[1], pre
    assert rc == 1 and "cannot be read" in err and lw.clist.read_text() == CHECKOUT, err


def test_r9_a_new_list_in_a_checkout_with_no_commit_is_written_unasked(lw):
    fresh = lw.tmp / "fresh"
    (fresh / ".claude").mkdir(parents=True)
    _git(fresh, "init", "-q")
    lf = fresh / ".claude" / "edit-gates"
    rc, pre, err = _try(lw, lf, "a.md\n", tty=_no_ask)
    assert rc == 0 and "asks: nothing" in pre[1], (pre, err)
    assert lf.read_text() == "a.md\n"


@pytest.mark.parametrize("how", ["garbled HEAD", "a branch at a missing commit"])
def test_r9_a_head_that_cannot_be_read_otherwise_still_asks(lw, how):
    if how == "garbled HEAD":
        (lw.repo / ".git" / "HEAD").write_text("not a ref\n")
    else:
        ref = subprocess.run(["git", "symbolic-ref", "HEAD"], cwd=lw.repo, capture_output=True,
                             text=True, check=True).stdout.strip()
        (lw.repo / ".git" / "packed-refs").unlink(missing_ok=True)
        (lw.repo / ".git" / ref).write_text("1" * 40 + "\n")
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "more.md\n")
    assert "removes: every pattern of HEAD's copy" in pre[1], pre
    assert rc == 1 and lw.clist.read_text() == CHECKOUT, err


@pytest.mark.parametrize("line", ["/abs.md", "~/x.md"])
def test_r10_a_checkouts_list_keeps_its_grammar_under_claude_config_dir(lw, line):
    env = dict(lw.env, CLAUDE_CONFIG_DIR=str(lw.repo / ".claude"))
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + line + "\n", env=env, tty=_no_ask)
    assert rc == 1 and f"`{line}`" in err and "nothing written" in err, err
    assert pre[0] == 1 and lw.clist.read_text() == CHECKOUT


def test_r10_a_moved_users_list_in_no_checkout_keeps_its_grammar(lw):
    cfg = lw.tmp / "cfg"
    cfg.mkdir()
    (cfg / "edit-gates").write_text(USER)
    env = dict(lw.env, CLAUDE_CONFIG_DIR=str(cfg))
    text = USER + "/srv/other/AGENTS.md\n~/notes/CLAUDE.md\n"
    rc, _, err = _try(lw, cfg / "edit-gates", text, env=env, tty=_no_ask)
    assert rc == 0, err
    assert (cfg / "edit-gates").read_text() == text


@pytest.mark.parametrize("line", ["rel.md", "~other/x.md", "~", "docs/**"])
def test_r11_the_users_list_refuses_a_line_its_reader_drops(lw, line):
    before = lw.ulist.read_bytes()
    rc, pre, err = _try(lw, lw.ulist, USER + line + "\n", tty=_no_ask)
    assert rc == 1 and f"`{line}`" in err and "matches nothing" in err, err
    assert pre[0] == 1 and lw.ulist.read_bytes() == before


@pytest.mark.parametrize("which", ["checkout", "folder", "user"])
def test_r11_a_byte_order_mark_is_refused_on_every_list(lw, which):
    lf = lw.lists[which]
    before = lf.read_bytes()
    rc, _, err = _try(lw, lf, before.decode() + "\ufeff/abs.md\n", tty=_no_ask)
    assert rc == 1 and "U+FEFF" in err and "nothing written" in err, err
    assert lf.read_bytes() == before


def test_r12_a_removed_pattern_reaches_the_terminal_escaped(lw):
    hidden = "zz\x1b[1A\x1b[2K\x07x"               # one line as the reader splits it
    lw.clist.write_text(CHECKOUT + hidden + "\n")  # an old line, by hand
    tty = FakeTty(lambda c: b"ZZZZZZ\n")
    rc, pre, err = _try(lw, lw.clist, CHECKOUT, tty=tty)
    assert rc == 1 and tty.asked == 1, err
    assert b"\x1b" not in tty.said and b"\x07" not in tty.said, tty.said
    assert b"zz\\x1b[1A\\x1b[2K\\x07x" in tty.said, tty.said
    assert "removes: zz\\x1b[1A" in pre[1] and "\x1b" not in pre[1].split("hash:")[1], pre
    rc, _, err = _try(lw, lw.clist, CHECKOUT)       # the refusal with no terminal
    assert rc == 1 and "\x1b" not in err and "zz\\x1b[1A" in err, err


@pytest.mark.parametrize("name", ["Claude", "CLAUDE"])
def test_r13_the_ancestors_name_is_folded(lw, name):
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, "CLAUDE.md\n", ancestors=lambda: ["zsh", name], tty=tty)
    assert rc == 1 and tty.asked == 0 and "terminal of your own" in err, err
    assert lw.clist.read_text() == CHECKOUT


def test_r13_a_list_whose_claude_folder_is_absent_is_refused_in_one_line(lw):
    fresh = lw.tmp / "fresh"
    fresh.mkdir()
    _git(fresh, "init", "-q")
    lf = fresh / ".claude" / "edit-gates"
    lw.draft.write_text("a.md\n")
    for expect in (None, ig.lane_hash(None, b"a.md\n")):
        rc, out, err = _lane(lw, lf, lw.draft, expect, tty=_no_ask)
        assert rc == 1 and err.count("\n") == 1 and "make the folder" in err, err
        assert "nothing written" in err and "Traceback" not in err
    assert not (fresh / ".claude").exists()


# ---- R15: the name git holds, whatever its Unicode form -------------------------------------

@pytest.mark.parametrize("tracked,typed", [("NFD", "NFC"), ("NFC", "NFD")])
def test_r15_a_folder_list_tracked_in_one_form_and_typed_in_the_other(lw, tracked, typed):
    import unicodedata
    repo = lw.home / "code" / "nf"
    stored = unicodedata.normalize(tracked, "café")
    other = unicodedata.normalize(typed, "café")
    lf = repo / stored / ".claude" / "edit-gates"
    lf.parent.mkdir(parents=True)
    lf.write_text("CLAUDE.md\nnotes.md\n")
    spelled = repo / other / ".claude" / "edit-gates"
    if not (spelled.exists() and os.path.samefile(spelled, lf)):
        pytest.skip("this volume does not open one Unicode form by the other")
    _git(repo, "init", "-q")
    _git(repo, "-c", "core.precomposeunicode=false", "add", "-A")
    _git(repo, "-c", "core.precomposeunicode=false", "commit", "-q", "-m", "l")
    names = subprocess.run(["git", "-c", "core.precomposeunicode=false", "ls-files", "-z"],
                           cwd=repo, capture_output=True, check=True).stdout
    if stored.encode() not in names:
        pytest.skip("git did not keep the name in the form it was made in")
    lf.write_text("notes.md\n")                     # by hand: HEAD keeps CLAUDE.md
    rc, pre, err = _try(lw, spelled, "notes.md\nmore.md\n")
    assert "removes: CLAUDE.md\n" in pre[1], pre
    assert rc == 1 and "`CLAUDE.md`" in err and "no terminal" in err, err
    assert lf.read_text() == "notes.md\n"


# ---- R16: a list that takes other lists out of force removes their patterns -----------------

def _plain(b, folder_list=True):
    """home/code/tree/plain: a checkout with no list of its own; with `folder_list`, its
    docs/.claude/edit-gates holds `secret.md`."""
    plain = b.tree / "plain"
    (plain / ".claude").mkdir(parents=True)
    (plain / "README.md").write_text("r\n")
    if folder_list:
        (plain / "docs" / ".claude").mkdir(parents=True)
        (plain / "docs" / ".claude" / "edit-gates").write_text("# docs\nsecret.md\n")
        (plain / "docs" / "secret.md").write_text("s\n")
    _git(plain, "init", "-q")
    _git(plain, "add", "-A")
    _git(plain, "commit", "-q", "-m", "p")
    return plain


def test_r16_a_first_top_list_over_a_folder_list_in_force_asks(lw):
    plain = _plain(lw)
    lf, fl = plain / ".claude" / "edit-gates", plain / "docs" / ".claude" / "edit-gates"
    secret = plain / "docs" / "secret.md"
    assert ig.gated(str(secret), lw.env)
    rc, pre, err = _try(lw, lf, "x.md\n")
    assert pre[0] == 0 and f"removes: secret.md (the list {fl}" in pre[1], pre
    assert "asks: the write" in pre[1], pre
    assert rc == 1 and "`secret.md`" in err and str(fl) in err and "no terminal" in err, err
    assert not lf.exists() and ig.gated(str(secret), lw.env)
    tty = FakeTty()
    rc, _, err = _try(lw, lf, "x.md\n", tty=tty)
    assert rc == 0 and tty.asked == 1, err
    assert b"`secret.md`" in tty.said and str(fl).encode() in tty.said, tty.said
    assert lf.read_text() == "x.md\n"


def test_r16_a_first_top_list_with_no_folder_list_below_is_written_unasked(lw):
    plain = _plain(lw, folder_list=False)            # the tree's folder list sits above it
    lf = plain / ".claude" / "edit-gates"
    rc, pre, err = _try(lw, lf, "x.md\n", tty=_no_ask)
    assert rc == 0 and "asks: nothing" in pre[1], (pre, err)
    assert lf.read_text() == "x.md\n"


def test_r16_a_top_list_that_exists_adds_unasked_over_a_folder_list(lw):
    (lw.repo / "docs" / ".claude").mkdir(parents=True)
    (lw.repo / "docs" / ".claude" / "edit-gates").write_text("secret.md\n")
    rc, pre, err = _try(lw, lw.clist, CHECKOUT + "more.md\n", tty=_no_ask)
    assert rc == 0 and "asks: nothing" in pre[1], (pre, err)
    assert lw.clist.read_text() == CHECKOUT + "more.md\n"


# ---- R17: the escape covers what a terminal acts on -----------------------------------------

def test_r17_c1_bidi_and_zero_width_are_escaped_and_letters_are_not(lw):
    hidden = "a\u009b1Ab‮c​d.md"
    lw.clist.write_text(CHECKOUT + hidden + "\ncafé.md\n")     # old lines, by hand
    tty = FakeTty(lambda c: b"ZZZZZZ\n")
    rc, pre, err = _try(lw, lw.clist, CHECKOUT, tty=tty)
    assert rc == 1 and tty.asked == 1, err
    said = tty.said.decode("utf-8")
    for ch in ("\u009b", "‮", "​"):
        assert ch not in said and ch not in pre[1].split("hash:")[1], repr(ch)
    shown = "a\\x9b1Ab\\u202ec\\u200bd.md"
    assert f"`{shown}`" in said and f"removes: {shown}\n" in pre[1], (said, pre)
    assert "`café.md`" in said and "removes: café.md\n" in pre[1], (said, pre)
    rc, _, err = _try(lw, lw.clist, CHECKOUT)       # the refusal with no terminal
    assert rc == 1 and f"`{shown}`" in err and "`café.md`" in err, err
    assert all(ch not in err for ch in ("\u009b", "‮", "​")), err
