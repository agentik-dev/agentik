"""g9-guard-read: `agentik session guard`, its `describe` line, the doctor's titled guards.

The box is a temp home H and a temp state root. `H/tree/CLAUDE.md` arms `Pushes` (entry 5, line 3).
A is `H/tree/a`, a checkout (with `sub`) whose own file arms `Commits` (entry 36, line 4); B
`H/tree/b`, a checkout with no file; F `H/fenced` (both entries in a fence); T `H/retitled` (both
titles changed); N `H/tree/none` and P `H/plain` are in no checkout. Every entry is made up.
"""

from __future__ import annotations

import errno
import json
import os
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
sys.path.insert(0, str(LIB))

from _timing import scaled  # noqa: E402
from claude_session import (cli, config, hooks, instructionguard, instructions,  # noqa: E402
                            lineguard, meter, policystore, resolver, sessionconfig)

SID, OTHER = "g9-sess-0000-1111", "g9-sess-2222-3333"
GIT_RULES = ("init", "identity", "sweep", "push")
ROW_KEYS = ["name", "by", "title", "armed", "file", "entry", "line", "helpers_only", "refusals"]
BREAKS = {"init": "git init", "identity": "git config user.name made-up",
          "sweep": "git add -A", "push": "git push origin main"}


@pytest.fixture
def box(tmp_path, monkeypatch):
    class B:
        pass
    b = B()
    b.root = Path(os.path.realpath(tmp_path))
    b.h = h = b.root / "h"
    (h / ".claude").mkdir(parents=True)
    b.xdg = b.root / "state"
    b.env = {"HOME": str(h), "XDG_STATE_HOME": str(b.xdg), "PATH": "/usr/bin:/bin"}
    for k, v in b.env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    b.state = resolver.state_dir(b.env)
    (h / "tree" / "none").mkdir(parents=True)
    (h / "tree" / "CLAUDE.md").write_text("# The tree\n\n- 5 Pushes (The suite)\n")
    for name, rel in (("a", "tree/a"), ("b", "tree/b"), ("f", "fenced"), ("t", "retitled")):
        setattr(b, name, h / rel)
        (h / rel / ".git").mkdir(parents=True)
    (b.a / "sub").mkdir()
    (b.a / "CLAUDE.md").write_text("# A\n\nRules:\n36. **Commits.** Commit by explicit path.\n")
    (b.f / "CLAUDE.md").write_text("# F\n\n```\n36. **Commits.** x\n- 5 Pushes (y)\n```\n")
    (b.t / "CLAUDE.md").write_text("# T\n\n36. **Commit rules.** x\n- 5 Pushing (y)\n")
    b.n, b.p = h / "tree" / "none", h / "plain"
    b.p.mkdir()
    return b


def _raw(capsys, monkeypatch, cwd, *argv, sid=None):
    monkeypatch.chdir(cwd)
    if sid is None:
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    rc = cli.main(["guard", *argv])
    got = capsys.readouterr()
    assert rc == 0 and got.err == "", (rc, got.err)
    return got.out


def _read(capsys, monkeypatch, cwd, sid=None):
    d = json.loads(_raw(capsys, monkeypatch, cwd, "--json", sid=sid))
    assert list(d)[:2] == ["schema", "ok"] and d["schema"] == "agentik.guard/1" and d["ok"] is True
    assert set(d) >= {"folder", "checkout", "session", "guards", "errors", "changed"}
    return d, {g["name"]: g for g in d["guards"]}


def _where(row):
    return row["armed"], row["file"], row["entry"], row["line"]


def _logged(b, text, sid=SID):
    sdir = resolver.session_dir(b.state, sid)
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / instructionguard.LOG).write_text(text)
    return sdir


def _deny(*rule):
    return json.dumps({"at": 1.0, "decision": "deny", **({"rule": list(rule)} if rule else {})})


# ---- lines 1 and 2: what is armed, by which line --------------------------------------------

def test_g9_1_the_titled_guards_with_their_lines(box, capsys, monkeypatch):
    for cwd in (box.a, box.a / "sub"):
        d, rows = _read(capsys, monkeypatch, cwd)
        assert (d["folder"], d["checkout"], d["session"]) == (str(cwd), str(box.a), None)
        assert _where(rows["sweep"]) == (True, str(box.a / "CLAUDE.md"), "36", 4)
        assert _where(rows["push"]) == (True, str(box.h / "tree" / "CLAUDE.md"), "5", 3)
        assert (rows["sweep"]["by"], rows["sweep"]["title"]) == ("title", "Commits")
        assert (rows["push"]["by"], rows["push"]["title"]) == ("title", "Pushes")
        assert [n for n, r in rows.items() if r["helpers_only"]] == ["push"]
        for name in ("rm", "init", "identity", "issue", "reply"):
            assert _where(rows[name]) == (True, None, None, None)
            assert (rows[name]["by"], rows[name]["title"]) == ("product", None)
    assert all(list(r)[:len(ROW_KEYS)] == ROW_KEYS for r in rows.values())
    _, rows = _read(capsys, monkeypatch, box.b)
    assert _where(rows["sweep"]) == (False, None, None, None) and rows["push"]["armed"]
    (box.h / ".claude" / "CLAUDE.md").write_text("8. **Commits.** The user's.\n")
    _, rows = _read(capsys, monkeypatch, box.b)
    assert _where(rows["sweep"]) == (True, str(box.h / ".claude" / "CLAUDE.md"), "8", 1)


def test_g9_1_the_edit_gates_row(box, capsys, monkeypatch):
    _, rows = _read(capsys, monkeypatch, box.a)
    assert rows["edit-gates"] == {"name": "edit-gates", "by": "list", "title": None,
                                  "armed": False, "file": None, "entry": None, "line": None,
                                  "helpers_only": False, "refusals": None, "gated": 0}
    (box.a / ".claude").mkdir()
    (box.a / ".claude" / "edit-gates").write_text("CLAUDE.md\nnotes/**\n")
    _, rows = _read(capsys, monkeypatch, box.a)
    n = instructionguard.count_here(box.env, box.a)
    assert n == 2 and (rows["edit-gates"]["armed"], rows["edit-gates"]["gated"]) == (True, n)
    assert [x for x, r in rows.items() if "gated" in r] == ["edit-gates"]


def test_g9_2_a_fenced_or_retitled_entry_and_no_checkout(box, capsys, monkeypatch):
    for cwd in (box.f, box.t):
        d, rows = _read(capsys, monkeypatch, cwd)
        assert d["checkout"] == str(cwd)
        assert _where(rows["sweep"]) == _where(rows["push"]) == (False, None, None, None)
        assert (rows["sweep"]["title"], rows["push"]["title"]) == ("Commits", "Pushes")
        assert rows["init"]["armed"] and rows["identity"]["armed"]
    for cwd in (box.n, box.p):          # N's own folder is under the file that holds Pushes
        d, rows = _read(capsys, monkeypatch, cwd)
        assert (d["folder"], d["checkout"]) == (str(cwd), None)
        assert all(_where(rows[n]) == (False, None, None, None) for n in GIT_RULES)
        assert all(rows[n]["armed"] for n in ("rm", "issue", "reply"))


# ---- line 3: the read and the judge agree ---------------------------------------------------

def test_g9_3_the_judge_denies_exactly_where_the_row_says_armed(box, capsys, monkeypatch):
    seen = set()
    for cwd in (box.a, box.a / "sub", box.b, box.f, box.t, box.n, box.p):
        _, rows = _read(capsys, monkeypatch, cwd)
        for name in GIT_RULES:
            payload = {"session_id": OTHER, "tool_name": "Bash", "tool_use_id": "toolu_1",
                       "cwd": str(cwd), "tool_input": {"command": BREAKS[name]}}
            if rows[name]["helpers_only"]:
                assert lineguard.check(dict(payload), box.env) == {}, (cwd, name)
                payload["agent_id"] = "agent-1"
            out = lineguard.check(payload, box.env)
            denied = (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"
            assert denied is rows[name]["armed"], (cwd, name, out)
            seen.add((name, denied))
    assert seen == {(n, x) for n in GIT_RULES for x in (True, False)}


# ---- line 4: the table is the one list ------------------------------------------------------

def test_g9_4_the_names_are_the_tables(box, capsys, monkeypatch):
    d, _ = _read(capsys, monkeypatch, box.a)
    assert [g["name"] for g in d["guards"]] == [r[0] for r in lineguard.RULES] + ["edit-gates"]
    (box.a / "CLAUDE.md").write_text("7. **Made up.** x\n")
    none = lambda *a: False  # noqa: E731
    monkeypatch.setattr(lineguard, "RULES", (("made-up", "Made up", none, none),
                                             *lineguard.RULES,
                                             ("unmet", "Not there", none, none)))
    _logged(box, _deny("made-up") + "\n")
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert [g["name"] for g in d["guards"]] == [r[0] for r in lineguard.RULES] + ["edit-gates"]
    assert _where(rows["made-up"]) == (True, str(box.a / "CLAUDE.md"), "7", 1)
    assert rows["made-up"]["refusals"] == 1 and not rows["unmet"]["armed"]
    row = instructionguard.doctor_row(box.env, box.a)
    assert row.index("; made-up: entry 7 of ") < row.index("; sweep: ") < row.index("; unmet: no")


# ---- lines 5 and 6: this session's refusals -------------------------------------------------

LOG = "\n".join([
    _deny("init", "sweep"), _deny("sweep"), _deny(), _deny("error"),
    json.dumps({"decision": "open", "why": "RuntimeError"}),
    json.dumps({"decision": "open", "why": "the line cannot be split"}),
    json.dumps({"decision": "changed", "path": "/w/CLAUDE.md"}),
    json.dumps({"decision": "pass", "why": "x"}),
    '{"decision": "deny", "rule": ["swe', _deny("no-such-rule")]) + "\n"


def test_g9_5_the_refusals_by_rule(box, capsys, monkeypatch):
    sdir = _logged(box, LOG)
    _logged(box, _deny("rm") + "\n", sid=OTHER)
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert d["session"] == SID and (d["errors"], d["changed"]) == (2, 1)
    assert {n: r["refusals"] for n, r in rows.items()} == {
        "rm": 0, "init": 1, "identity": 0, "sweep": 2, "push": 0, "issue": 0, "reply": 0,
        "edit-gates": 1}
    assert instructionguard.counts(sdir) == (0, 5, 1, 1)                  # as at the pin


def test_g9_5_a_line_of_another_shape_and_the_cap(box, capsys, monkeypatch):
    """A `rule` that is no list names no rule; a decision of another kind is no line; a name
    twice in one line counts once. Past the bytes `counts` reads, no line counts."""
    odd = [json.dumps({"decision": "deny", "rule": "rm"}),
           json.dumps({"decision": "deny", "rule": [["rm"], 3, "rm", "rm"]}),
           json.dumps({"decision": ["deny"]}), json.dumps(["deny"]), "[" * 20000]
    sdir = _logged(box, "\n".join(odd) + "\n")
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert {n: r["refusals"] for n, r in rows.items() if r["refusals"]} == {"rm": 1}
    assert instructionguard.counts(sdir) == (0, 2, 0, 0)
    line = _deny("rm") + "\n"
    read = instructionguard.LOG_CAP + 4096
    _logged(box, line + " " * (read - len(line)) + "\n" + line)
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert rows["rm"]["refusals"] == 1 and instructionguard.counts(sdir) == (0, 1, 0, 0)


def test_g9_5_a_real_refusal_of_each_kind(box, capsys, monkeypatch):
    (box.a / ".claude").mkdir()
    (box.a / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    at = {"session_id": SID, "cwd": str(box.a), "tool_use_id": "toolu_1"}
    lineguard.check({**at, "tool_name": "Bash",
                     "tool_input": {"command": "git init && git add -A"}}, box.env)
    instructionguard.check({**at, "tool_name": "Edit",
                            "tool_input": {"file_path": str(box.a / "CLAUDE.md")}}, box.env)
    lineguard.failed({**at, "tool_name": "Bash", "tool_input": {"command": "git status"}},
                     box.env, RuntimeError("x"))
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert {n: r["refusals"] for n, r in rows.items() if r["refusals"]} == {
        "init": 1, "sweep": 1, "edit-gates": 1}
    assert (d["errors"], d["changed"]) == (1, 0)


@pytest.mark.parametrize("sid", [None, "../x", "../outside-root", "g9 sess 0000", "x" * 129])
def test_g9_6_no_session(box, capsys, monkeypatch, sid):
    _logged(box, LOG, sid=OTHER)
    if sid == "../outside-root":
        _logged(box, LOG, sid=sid)
    d, rows = _read(capsys, monkeypatch, box.a, sid=sid)
    assert (d["session"], d["errors"], d["changed"]) == (None, None, None)
    assert all(r["refusals"] is None for r in rows.values())
    assert "refusals" not in _raw(capsys, monkeypatch, box.a, sid=sid)


def test_g9_6_a_session_with_no_log(box, capsys, monkeypatch):
    d, rows = _read(capsys, monkeypatch, box.a, sid=SID)
    assert (d["session"], d["errors"], d["changed"]) == (SID, 0, 0)
    assert all(r["refusals"] == 0 for r in rows.values())


# ---- line 7: nothing written, nothing started, nothing raised -------------------------------

_DRIVER = """
import sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(1, sys.argv[1] + "/_vendor")  # the vendored bundle (make build-plugins)
BAD = ("subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec")
def hook(event, args):
    if event in BAD:
        sys.__stderr__.write("started: " + event)
        sys.__stderr__.flush()
sys.addaudithook(hook)
from claude_session import cli
raise SystemExit(cli.main(sys.argv[2:]))
"""


def _snapshot(*roots):
    out = {}
    for root in roots:
        for p in [root, *sorted(root.rglob("*"))] if root.exists() else []:
            st = p.lstat()
            out[str(p)] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return out


def _absent_state(b):
    return b.a


def _unreadable_file(b):
    (b.a / "CLAUDE.md").chmod(0)
    return b.a


def _a_folder_for_a_file(b):
    (b.b / "CLAUDE.md").mkdir()
    return b.b


def _no_checkout(b):
    return b.p


def _log_is_a_folder(b):
    (resolver.session_dir(b.state, SID) / instructionguard.LOG).mkdir(parents=True)
    return b.a


def _state_is_a_file(b):
    b.state.parent.mkdir(parents=True, exist_ok=True)
    b.state.write_text("x")
    return b.a


def _unreadable_state(b):
    _logged(b, LOG)
    b.state.chmod(0)
    return b.a


@pytest.mark.parametrize("case", [_absent_state, _unreadable_file, _a_folder_for_a_file,
                                  _no_checkout, _log_is_a_folder, _state_is_a_file,
                                  _unreadable_state])
def test_g9_7_a_read_writes_and_starts_nothing(box, case):
    cwd = case(box)
    if case in (_unreadable_file, _unreadable_state) and os.geteuid() == 0:
        pytest.skip("root reads a mode 000 file")
    locked = box.state if case is _unreadable_state else None
    env = {**box.env, "XDG_CACHE_HOME": str(box.root / "cache"), "CLAUDE_CODE_SESSION_ID": SID}
    try:
        before = _snapshot(box.h, box.xdg) if locked is None else _snapshot(box.h)
        for argv in (["guard", "--json"], ["guard"]):
            p = subprocess.run([sys.executable, "-I", "-B", "-c", _DRIVER, str(LIB), *argv],
                               cwd=str(cwd), env=env, capture_output=True, text=True, timeout=60)
            assert (p.returncode, p.stderr) == (0, ""), p.stderr
            if "--json" in argv:
                d = json.loads(p.stdout)
                assert d["schema"] == "agentik.guard/1" and d["session"] == SID
                assert d["folder"] == str(cwd) and len(d["guards"]) == len(lineguard.RULES) + 1
        after = _snapshot(box.h, box.xdg) if locked is None else _snapshot(box.h)
        assert after == before
        assert locked is None or stat.S_IMODE(locked.stat().st_mode) == 0
        assert case is not _absent_state or not box.xdg.exists()
    finally:
        if locked is not None:
            locked.chmod(0o700)


def test_g9_7_the_launcher_and_a_folder_that_is_gone(box):
    """The shipped launcher answers; a working folder that is gone is P4's error form."""
    tool = ROOT / "plugin" / "bin" / "agentik-session"
    env = {**box.env, "XDG_CACHE_HOME": str(box.root / "cache")}
    p = subprocess.run([str(tool), "guard", "--json"], cwd=str(box.a), env=env,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and json.loads(p.stdout)["checkout"] == str(box.a)
    line = 'cd "$1" && rmdir "$1" && shift && exec "$@"'
    for argv in (["--json"], []):
        gone = box.root / "gone"
        gone.mkdir()
        p = subprocess.run(["/bin/sh", "-c", line, "sh", str(gone), str(tool), "guard", *argv],
                           env=env, capture_output=True, text=True, timeout=60)
        assert p.returncode == 2 and "Traceback" not in p.stderr, p.stderr
        if argv:
            d = json.loads(p.stdout)
            assert list(d) == ["schema", "ok", "tool", "error"] and d["ok"] is False
            assert (d["schema"], d["error"]["code"]) == ("agentik.guard/1", "no_cwd")
        else:
            assert p.stdout == "" and "the working directory is gone" in p.stderr


# ---- after review 1: X1, the working folder -------------------------------------------------

def _no_folder(argv, rc, out, err, message):
    """P4's error form with `--json`, one plain line without; exit 2 and no traceback. The
    launcher's shell may say a line of its own on stderr first, before the tool starts."""
    assert rc == 2 and "Traceback" not in err, err
    if argv:
        assert json.loads(out) == {
            "schema": "agentik.guard/1", "ok": False, "tool": "session",
            "error": {"code": "no_cwd", "message": message, "remedy": None}}
    else:
        assert out == "" and err.endswith(f"agentik-session: guard: {message}\n"), err


@pytest.mark.parametrize("argv", [["--json"], []])
def test_x1_a_folder_above_that_cannot_be_read(box, argv):
    tool = ROOT / "plugin" / "bin" / "agentik-session"
    locked = box.root / "locked"
    (locked / "in").mkdir(parents=True)
    line = 'cd "$1/in" && chmod 0 "$1" && shift && exec "$@"'

    def run(*cmd):
        try:
            return subprocess.run(["/bin/sh", "-c", line, "sh", str(locked), *cmd],
                                  env={**box.env, "XDG_CACHE_HOME": str(box.root / "cache")},
                                  capture_output=True, text=True, timeout=60)
        finally:
            locked.chmod(0o700)
    if run(sys.executable, "-I", "-c", "import os; os.getcwd()").returncode == 0:
        pytest.skip("this system names a folder under one it cannot read")
    p = run(str(tool), "guard", *argv)
    _no_folder(argv, p.returncode, p.stdout, p.stderr,
               f"the working directory cannot be read ({os.strerror(errno.EACCES)})")
    for words in ["doctor"], *[["describe", "config"]] * len(argv):      # lp1: P3, as the guard
        q = run(str(tool), *words, *argv)
        if argv or words[-1] != "doctor":
            assert (q.returncode, q.stdout, q.stderr) == (
                2, *(text.replace("guard", words[-1]) for text in (p.stdout, p.stderr)))
        else:
            msg = f"the working directory cannot be read ({os.strerror(errno.EACCES)})"
            assert q.returncode == 2 and q.stdout == ""
            assert "doctor" in q.stderr and msg in q.stderr


@pytest.mark.parametrize("argv", [["--json"], []])
@pytest.mark.parametrize("code", [errno.ENOENT, errno.EACCES, errno.EPERM, errno.EIO,
                                  errno.ESTALE, errno.ENAMETOOLONG])
def test_x1_only_a_folder_that_is_gone_is_called_gone(box, capsys, monkeypatch, code, argv):
    def fails():
        raise OSError(code, os.strerror(code))
    monkeypatch.setattr(os, "getcwd", fails)
    rc = cli.main(["guard", *argv])
    got = capsys.readouterr()
    message = "the working directory is gone" if code == errno.ENOENT else \
        f"the working directory cannot be read ({os.strerror(code)})"
    _no_folder(argv, rc, got.out, got.err, message)
    assert got.err == ("" if argv else f"agentik-session: guard: {message}\n")


# ---- after review 1: X2, a `CLAUDE.md` that is no regular file -------------------------------

# Each reader in its own process, which its own alarm ends after 5 s: a held read is a red.
_READER = """
import json, os, signal, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(1, sys.argv[1] + "/_vendor")  # the vendored bundle (make build-plugins)
from claude_session import cli, instructionguard, lineguard
what, cwd, payload = sys.argv[2:]
signal.signal(signal.SIGALRM, signal.SIG_DFL)
signal.alarm(5)
if what == "read":
    raise SystemExit(cli.main(["guard", "--json"]))
env = dict(os.environ)
print(json.dumps(instructionguard.guard_row(env, cwd) if what == "doctor"
                 else lineguard.check(json.loads(payload), env)))
"""


def _reader(b, cwd, what):
    payload = {"session_id": OTHER, "tool_name": "Bash", "tool_use_id": "toolu_1",
               "cwd": str(cwd), "tool_input": {"command": BREAKS["sweep"]}}
    p = subprocess.run([sys.executable, "-I", "-B", "-c", _READER, str(LIB), what, str(cwd),
                        json.dumps(payload)], cwd=str(cwd), env=b.env, capture_output=True,
                       text=True, timeout=60)
    assert (p.returncode, p.stderr) == (0, ""), (what, p.returncode, p.stderr)
    return json.loads(p.stdout)


@pytest.mark.parametrize("above", [True, False])
@pytest.mark.parametrize("what", ["read", "doctor", "hook"])
@pytest.mark.parametrize("kind", ["pipe", "link", "fed"])
def test_x2_a_pipe_holds_no_reader_and_the_next_file_arms(box, kind, what, above):
    """`fed` is a pipe with a writer and a title in it, which arms nothing."""
    tree = box.h / "tree" / "CLAUDE.md"
    tree.write_text("# The tree\n\n" + ("- 36 Commits (The suite)\n" if above else ""))
    pipe = box.root / "pipe" if kind == "link" else box.b / "CLAUDE.md"
    os.mkfifo(pipe)
    if kind == "link":
        (box.b / "CLAUDE.md").symlink_to(pipe)
    fd = os.open(pipe, os.O_RDWR | os.O_NONBLOCK) if kind == "fed" else None
    try:
        if fd is not None:
            os.write(fd, b"7. **Commits.** Made up.\n")
        got = _reader(box, box.b, what)
    finally:
        if fd is not None:
            os.close(fd)
    if what == "read":
        [sweep] = [g for g in got["guards"] if g["name"] == "sweep"]
        assert _where(sweep) == ((True, str(tree), "36", 3) if above else
                                 (False, None, None, None))
    elif what == "doctor":
        named = f"entry 36 of {tree}, line 3" if above else "no line here arms it"
        assert got == [f"on; 0 gated here; no session of {box.b} has a log to count its "
                       f"refusals; sweep: {named}; push: no line here arms it", False]
    elif above:
        said = got["hookSpecificOutput"]
        assert said["permissionDecision"] == "deny"
        assert f"of {tree}, line 3" in said["permissionDecisionReason"]
    else:
        assert got == {}


def test_x2_every_other_kind_of_file_reads_as_before(box):
    """Green before the change too: the files a title was read from, and those it was not."""
    d = box.root / "kinds"
    d.mkdir()
    (d / "file").write_text("# K\n\n36. **Commits.** Made up.\n")
    (d / "link").symlink_to(d / "file")
    (d / "chain").symlink_to(d / "link")
    (d / "dangling").symlink_to(d / "none")
    (d / "loop").symlink_to(d / "loop")
    (d / "folder").mkdir()
    (d / "to-folder").symlink_to(d / "folder")
    (d / "empty").write_text("")
    title = "- 5 Commits (Made up)"
    (d / "last").write_text("x" * (lineguard.ARM_BYTES - len(title) - 1) + "\n" + title + "\n")
    (d / "past").write_text("x" * lineguard.ARM_BYTES + "\n" + title + "\n")
    got = {n: lineguard._title_in(str(d / n), "Commits")
           for n in ("file", "link", "chain", "dangling", "loop", "folder", "to-folder", "empty",
                     "last", "past", "none", "file/under")}
    assert {n: v for n, v in got.items() if v} == {
        "file": ("36", 3), "link": ("36", 3), "chain": ("36", 3), "last": ("5", 2)}
    if os.geteuid() != 0:
        (d / "file").chmod(0)
        assert lineguard._title_in(str(d / "link"), "Commits") is None


def test_x2_no_descriptor_is_left_open(box):
    (box.b / "CLAUDE.md").mkdir()
    for path in (box.a / "CLAUDE.md", box.b / "CLAUDE.md", box.root / "none"):
        before = os.dup(0)
        os.close(before)
        lineguard._title_in(str(path), "Commits")
        after = os.dup(0)
        os.close(after)
        assert after == before, path


def test_n515_a_terminal_with_a_title_in_it_arms_nothing(box):
    """n515 F1: only a regular file is read, not "anything but a pipe". A link to a terminal's
    side holding a title line arms nothing; a `_title_in` that refused pipes alone reads it."""
    import pty
    master, slave = pty.openpty()
    try:
        link = box.b / "CLAUDE.md"
        link.symlink_to(os.ttyname(slave))
        os.write(master, b"7. **Commits.** Made up.\n")
        assert stat.S_ISCHR(os.stat(link).st_mode)
        assert lineguard._title_in(str(link), "Commits") is None
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize("swap", ["folder", "pipe"])
def test_n515_the_kind_is_the_opened_files_not_the_paths(box, monkeypatch, swap):
    """n515 F2: the kind test reads the descriptor it opened. The path is swapped for a folder or
    a pipe right after the open; the opened file's title is still read, where a kind test that
    read the path again would see the swapped one and give None."""
    path = box.b / "CLAUDE.md"
    path.write_text("# B\n\n36. **Commits.** Made up.\n")
    real_open, swapped = os.open, []

    def open_then_swap(p, *a, **kw):
        fd = real_open(p, *a, **kw)
        if str(p) == str(path) and not swapped:
            path.unlink()
            path.mkdir() if swap == "folder" else os.mkfifo(path)
            swapped.append(p)
        return fd

    monkeypatch.setattr(os, "open", open_then_swap)
    got = lineguard._title_in(str(path), "Commits")
    assert swapped and not path.is_file()
    assert got == ("36", 3)


def test_g9_7_it_takes_no_operand(box, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["guard", "x"])
    assert e.value.code == 2 and "Traceback" not in capsys.readouterr().err


# ---- line 8: the plain form -----------------------------------------------------------------

def test_g9_8_one_line_a_guard(box, capsys, monkeypatch):
    out = _raw(capsys, monkeypatch, box.b)
    assert out.splitlines() == [
        "rm: armed, product",
        "init: armed, product",
        "identity: armed, product",
        "sweep: not armed, no line here arms it (title `Commits`)",
        f"push: armed, entry 5 of {box.h / 'tree' / 'CLAUDE.md'}, line 3 (a helper's calls alone)",
        "issue: armed, product",
        "reply: armed, product",
        "edit-gates: not armed, 0 gated here"]
    _logged(box, LOG)
    (box.a / ".claude").mkdir()
    (box.a / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    out = _raw(capsys, monkeypatch, box.a, sid=SID).splitlines()
    assert len(out) == len(lineguard.RULES) + 1
    assert out[0] == "rm: armed, product; refusals: 0"
    assert out[3] == f"sweep: armed, entry 36 of {box.a / 'CLAUDE.md'}, line 4; refusals: 2"
    assert out[7] == "edit-gates: armed, 1 gated here; refusals: 1"
    out = _raw(capsys, monkeypatch, box.p, sid=SID).splitlines()
    assert out[1] == "init: not armed, product (no checkout here); refusals: 1"
    assert out[4] == ("push: not armed, no line here arms it (title `Pushes`) "
                      "(a helper's calls alone); refusals: 0")


def test_g9_8_no_control_character_is_printed_raw(box, capsys, monkeypatch):
    bad = box.h / "tree" / "e\x1b[31m\x9b \nvil"
    (bad / ".git").mkdir(parents=True)
    (bad / "CLAUDE.md").write_text("36. **Commits.** x\n")
    monkeypatch.setattr(lineguard, "RULES", (*lineguard.RULES, (
        "made-up", "Made\x1b up", None, None)))
    out = _raw(capsys, monkeypatch, bad)
    assert len(out.splitlines()) == out.count("\n") == len(lineguard.RULES) + 1
    assert "\x1b" not in out and "\x9b" not in out
    assert f"entry 36 of {box.h}/tree/e[31mvil/CLAUDE.md, line 1" in out
    assert "(title `Made up`)" in out
    row = instructionguard.doctor_row(box.env, bad)
    assert "sweep: entry 36 of " in row and len(row.split("; sweep: ")[1].splitlines()) == 1
    assert "\x1b" not in row.split("; sweep: ")[1]
    out = _raw(capsys, monkeypatch, bad, "--json")
    assert "\x1b" not in out and json.loads(out)["checkout"] == str(bad)


# ---- line 9: describe (tests/test_ak5_plug.py holds its pins) -------------------------------

def test_g9_9_describe_names_the_read_and_claims_the_word(box, capsys, monkeypatch):
    monkeypatch.chdir(box.a)
    assert cli.main(["describe", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert len(d["reads"]) == 8 and d["reads"][-1] == {"kind": "status", "name": "guard",
                                                       "argv": ["guard", "--json"]}
    assert [v["name"] for v in d["verbs"] if v["top"]] == ["guard"]
    assert all(v["top"] is (v["name"] == "guard") for v in d["verbs"])
    assert cli.main(d["reads"][-1]["argv"]) == 0
    assert json.loads(capsys.readouterr().out)["schema"] == "agentik.guard/1"


# ---- line 10: the doctor's row --------------------------------------------------------------

def _loaded(b, repo, sid=SID):
    d = resolver.session_dir(b.state, sid)
    d.mkdir(parents=True, exist_ok=True)
    (d / instructions.LOG).write_text(json.dumps(
        {"at": 200, "file_path": str(repo / "CLAUDE.md"), "cwd": str(repo)}) + "\n")


def test_g9_10_the_doctors_row_names_each_titled_guard(box):
    today = f"on; 0 gated here; no session of {box.a} has a log to count its refusals"
    assert instructionguard.guard_row(box.env, box.a) == (
        f"{today}; sweep: entry 36 of {box.a / 'CLAUDE.md'}, line 4; "
        f"push: entry 5 of {box.h / 'tree' / 'CLAUDE.md'}, line 3", False)
    _loaded(box, box.t)
    assert instructionguard.guard_row(box.env, str(box.t)) == (
        f"on; 0 gated here; session {SID}: 0 refusals, 0 guard errors, 0 gated files changed by "
        "an unread line; sweep: no line here arms it; push: no line here arms it", False)
    instructionguard.log({"session_id": SID}, box.env, "changed", "/w/CLAUDE.md")
    detail, warn = instructionguard.guard_row(box.env, box.t)
    assert warn and detail.endswith("1 gated files changed by an unread line; "
                                    "sweep: no line here arms it; push: no line here arms it")
    row = instructionguard.doctor_row(box.env, box.p)
    assert row.endswith("; sweep: no line here arms it; push: no line here arms it")


def test_g9_10_a_fault_there_leaves_todays_text(box, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(lineguard, "arming", boom)
    today = f"on; 0 gated here; no session of {box.a} has a log to count its refusals"
    assert instructionguard.guard_row(box.env, box.a) == (today, False)


def test_r10_the_doctor_counts_a_line_refusal_and_a_gate_refusal(box):
    """R10: green at the pin too, by the part of the row before g9's."""
    (box.a / ".claude").mkdir()
    (box.a / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    _loaded(box, box.a)
    at = {"session_id": SID, "cwd": str(box.a), "tool_use_id": "toolu_1"}
    out = lineguard.check({**at, "tool_name": "Bash",
                           "tool_input": {"command": "git add -A"}}, box.env)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    out = instructionguard.check({**at, "tool_name": "Edit",
                                  "tool_input": {"file_path": str(box.a / "CLAUDE.md")}}, box.env)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert instructionguard.doctor_row(box.env, box.a).startswith(
        f"on; 1 gated here; session {SID}: 2 refusals, 0 guard errors, 0 gated files changed by "
        "an unread line")


# ---- line 11: the two manifests (tests/test_mod.py's criterion 1 holds hooks.json's events) --

def test_g9_11_the_manifests_keywords():
    man = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert set(man["keywords"]) >= {"session", "profiles", "configuration", "budget", "guards"}


def test_g9_11_the_hooks_description():
    doc = json.loads((ROOT / "plugin" / "hooks" / "hooks.json").read_text())
    said = doc["description"]
    assert list(doc)[0] == "description" and "guards" in said and "\n" not in said
    assert said.endswith(".") and said.count(".") == 1      # one sentence


@pytest.mark.parametrize("tool, given", [("Bash", {"command": 'rm -rf "$T"/x'}),
                                         ("Edit", {"file_path": "CLAUDE.md"})])
def test_lp1_a_pipe_as_the_log_loses_no_refusal(box, tool, given):
    (box.a / ".claude").mkdir()
    (box.a / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    log, said = _logged(box, "") / instructionguard.LOG, []
    call = {"session_id": SID, "cwd": str(box.a), "tool_name": tool, "tool_input": given}
    for make in log.touch, lambda: (log.unlink(), os.mkfifo(log)):
        make()
        said.append(subprocess.run(
            [ROOT / "plugin" / "hooks" / "run", "PreToolUse"], input=json.dumps(call), text=True,
            env={**box.env, "CLAUDE_PLUGIN_ROOT": str(ROOT / "plugin")}, capture_output=True,
            timeout=30).stdout)
    assert '"deny"' in said[0] and said[1] == said[0]


@pytest.mark.parametrize("fed", [False, True])      # fed: the pipe has a reader, and a line in it
def test_lp1_a_pipe_as_a_log_is_neither_read_nor_written(box, request, fed):
    was = signal.signal(signal.SIGALRM, lambda *_: pytest.fail("a pipe held a call"))
    request.addfinalizer(lambda: (signal.alarm(0), signal.signal(signal.SIGALRM, was)))
    signal.alarm(int(scaled(5)))
    sdir, fds, line = _logged(box, ""), [], b'{"decision": "deny", "file_path": "/x"}\n'
    (sdir / instructionguard.LOG).unlink()
    for pipe in sdir / instructionguard.LOG, sdir / instructions.LOG:
        os.mkfifo(pipe)
        if fed:
            fds.append(os.open(pipe, os.O_RDWR | os.O_NONBLOCK))
            os.write(fds[-1], line)
    instructionguard.log({"session_id": SID}, box.env, "deny", None)
    instructions.record({"session_id": SID, "file_path": "/x"}, box.env)
    assert instructionguard.counts(sdir) == (0, 0, 0, 0)
    assert instructionguard.refusals(sdir) == ({}, 0, 0) and instructions.read_log(sdir) == []
    assert [os.read(fd, 4096) for fd in fds] == [line] * len(fds)


@pytest.fixture(scope="module")
def warm(tmp_path_factory):
    """The hook's bytecode, written once by an event that writes it (a PreToolUse hook writes
    none), as the timed calls' environment names it. A call held to the hook's own deadline
    answers with that denial, which the comparison with the first call's answer shows."""
    cache = {"XDG_CACHE_HOME": os.environ["XDG_CACHE_HOME"]}
    subprocess.run([ROOT / "plugin" / "hooks" / "run", "PostToolUse"], input="{}", text=True,
                   env={"HOME": str(tmp_path_factory.mktemp("g9-warm")), "PATH": "/usr/bin:/bin",
                        "CLAUDE_PLUGIN_ROOT": str(ROOT / "plugin"), **cache},
                   capture_output=True, timeout=scaled(30))
    return cache


@pytest.mark.parametrize("name", ["model.json", "meter.json", "resolved.json",
                                  f"../../overlays/{SID}.json", "jobs/toolu_1"])
def test_lp2_a_pipe_as_a_record_never_holds_the_answer(box, warm, name):
    sdir, at, said = _logged(box, ""), _logged(box, "") / name, []
    for rel, doc in {"model.json": {"model": "opus"},
                     "meter.json": {"model": "opus", "pct_context": 99, "pct_turns": 1},
                     "resolved.json": {"session": {"posture": "deny",
                                                   "tiers": {"build": {"model": "sonnet"}}}},
                     f"../../overlays/{SID}.json": {}, "jobs/toolu_1": {"at": 1.0}}.items():
        (sdir / rel).parent.mkdir(exist_ok=True)
        (sdir / rel).write_text(json.dumps(doc))
    job = name.startswith("jobs")       # a job with no record is none: its pipe is an empty one
    call = {"session_id": SID, "cwd": str(box.p), **(
        {"tool_name": "Bash", "tool_input": {"command": "agentik session checkpoint --respawn"}}
        if job else {"tool_name": "Agent", "tool_input": {"model": "haiku",
                                                          "prompt": "tier: build"}})}
    for make in at.touch if job else lambda: None, lambda: os.mkfifo(at):
        at.unlink(missing_ok=True)
        make()
        said.append(subprocess.run(
            [ROOT / "plugin" / "hooks" / "run", "PreToolUse"], input=json.dumps(call), text=True,
            env={**box.env, **warm, "CLAUDE_PLUGIN_ROOT": str(ROOT / "plugin")},
            capture_output=True, timeout=scaled(4)).stdout)
    assert said[0] and said[1] == said[0]
    assert "reached its deadline" not in said[0]        # two calls cut there would match too
    assert ('"deny"' in said[1]) is (name not in ("meter.json", "resolved.json"))


@pytest.fixture
def alarm():
    was = signal.signal(signal.SIGALRM, lambda *_: pytest.fail("a pipe held a call"))
    signal.alarm(int(scaled(5)))
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, was)


@pytest.mark.parametrize("fed", [False, True])      # fed: a writer is open, its object in the pipe
@pytest.mark.parametrize("load, none", [(hooks._load_json, {}), (meter._load, None)])
def test_lp2_a_pipe_as_json_is_not_read(tmp_path, alarm, load, none, fed):
    os.mkfifo(tmp_path / "p")
    if fed:
        fd = os.open(tmp_path / "p", os.O_RDWR | os.O_NONBLOCK)
        os.write(fd, b'{"a": 1}')
    assert load(tmp_path / "p") == none
    assert not fed or os.read(fd, 99) == b'{"a": 1}'


@pytest.mark.parametrize("kind", ["pipe", "pipe with a reader", "file", "link"])
def test_lp2_a_records_temp_is_always_a_new_file(tmp_path, alarm, kind):
    folder, kept, fd = tmp_path / "f", tmp_path / "kept", None
    tmp = folder / f".r.json.{os.getpid()}.tmp"
    folder.mkdir()
    kept.write_text("kept")
    if kind == "file":
        tmp.write_text("left over, and longer than the record")
    elif kind == "link":
        tmp.symlink_to(kept)
    else:
        os.mkfifo(tmp)
        fd = os.open(tmp, os.O_RDONLY | os.O_NONBLOCK) if "reader" in kind else None
    instructionguard._write_record(folder, "r.json", {"a": 1})
    assert os.lstat(folder / "r.json").st_mode == stat.S_IFREG | 0o600
    assert (folder / "r.json").read_text() == '{"a": 1}' and os.listdir(folder) == ["r.json"]
    assert kept.read_text() == "kept" and (fd is None or os.read(fd, 99) == b"")


@pytest.mark.parametrize("name", ["configs.json", "policy.json", f"overlays/{SID}.json"])
def test_lp3_a_pipe_as_a_configuration_never_holds_the_answer(box, warm, name):
    sdir, at, said = _logged(box, ""), box.state / name, []
    (sdir / "meter.json").write_text('{"pct_context": 95, "pct_turns": 1}')
    (sdir / "resolved.json").write_text('{"session": {"posture": "deny"}}')
    at.parent.mkdir(exist_ok=True)
    call = {"session_id": SID, "cwd": str(box.p), "tool_name": "Agent", "tool_input": {}}
    env = {**box.env, **warm, "CLAUDE_PLUGIN_ROOT": str(ROOT / "plugin"),
           **({"CLAUDE_CODE_SESSION_ID": SID} if "overlays" in name else {})}
    for make in lambda: None, lambda: os.mkfifo(at):
        make()
        said.append(subprocess.run(
            [ROOT / "plugin" / "hooks" / "run", "PreToolUse"], input=json.dumps(call), text=True,
            env=env, capture_output=True, timeout=scaled(4)).stdout)
    assert '"deny"' in said[0] and "reserve" in said[0] and said[1] == said[0]


@pytest.mark.parametrize("fed", [False, True])      # fed: a writer is open, its object in the pipe
@pytest.mark.parametrize("name, load", [
    ("configs.json", sessionconfig.stored), ("active.json", sessionconfig.last_started),
    ("policy.json", policystore.load_policy),
    (f"overlays/{SID}.json", lambda: sessionconfig.load_overlay(SID))])
def test_lp3_a_pipe_as_a_configuration_is_not_read(tmp_path, monkeypatch, alarm, name, load, fed):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    at, text, none = tmp_path / config.APP / name, b'{"name": {}, "reserve_pct": 7}', load()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_bytes(text)
    assert load() != none               # each reads the object from a plain file
    at.unlink()
    os.mkfifo(at)
    if fed:
        fd = os.open(at, os.O_RDWR | os.O_NONBLOCK)
        os.write(fd, text)
    try:
        assert load() == none
        assert not fed or os.read(fd, 99) == text
    finally:
        if fed:
            os.close(fd)


@pytest.mark.parametrize("at, tool, given, times", [     # the folder whose list is a pipe
    ("h", "Edit", {"file_path": "link.md"}, 8),          # its two paths are tried in any order
    ("h", "Bash", {"command": "echo x > free.md; echo x > CLAUDE.md"}, 1),
    ("h/tree/a", "Edit", {"file_path": "folder.md"}, 1),
    ("h/tree", "Edit", {"file_path": "user.md"}, 1)])
def test_lp4_a_pipe_as_a_list_never_holds_the_answer(box, warm, at, tool, given, times):
    for d, line in ("h", "~/tree/a/user.md"), ("h/tree", "a/folder.md"), ("h/tree/a", "CLAUDE.md"):
        (box.root / d / ".claude").mkdir(exist_ok=True)
        (box.root / d / ".claude" / "edit-gates").write_text(line + "\n")
    (box.a / "link.md").symlink_to("CLAUDE.md")
    pipe, said = box.root / at / ".claude" / "edit-gates", []
    pipe.unlink()
    call = {"session_id": SID, "cwd": str(box.a), "tool_name": tool, "tool_input": given}
    for make in [lambda: None, lambda: os.mkfifo(pipe)] + [lambda: None] * (times - 1):
        make()
        said.append(subprocess.run(
            [ROOT / "plugin" / "hooks" / "run", "PreToolUse"], input=json.dumps(call), text=True,
            env={**box.env, **warm, "CLAUDE_PLUGIN_ROOT": str(ROOT / "plugin")},
            capture_output=True, timeout=scaled(4)).stdout)
    assert '"deny"' in said[0] and " is gated" in said[0] and set(said) == {said[0]}


@pytest.mark.parametrize("fed", [False, True])      # fed: a writer is open, its line in the pipe
def test_lp4_a_pipe_as_a_list_is_not_read(tmp_path, alarm, fed):
    at, cache = str(tmp_path / "p"), {}
    os.mkfifo(at)
    if fed:
        fd = os.open(at, os.O_RDWR | os.O_NONBLOCK)
        os.write(fd, b"CLAUDE.md\n")
    free = os.dup(0)
    os.close(free)
    assert instructionguard._read_list(at, cache) == [] and cache == {at: []}
    now = os.dup(0)
    os.close(now)
    assert now == free                  # no descriptor is left open
    assert not fed or os.read(fd, 99) == b"CLAUDE.md\n"
