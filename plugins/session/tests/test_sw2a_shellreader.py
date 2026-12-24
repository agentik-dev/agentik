"""Row sw2a-shellreader: wish-list rows n174, n176, n180, n181 and n183 of the shell reader.

n174: a `#` after the `)` of `<(...)`, `>(...)` or `a=(...)` is a word's, a heredoc's word
`EOF#c` is the delimiter whole, and a `<<` in `((...))` or `$[...]` opens no heredoc.
n176, n181: where the loose reading calls a line not plain, each target it lists is tried
again joined to each `cd` word before it and to their chain.
n180: a `cd` behind `&&` or `||` adds a folder and replaces none; one a runner (`env`, `sudo`,
`exec`, `nohup`, `nice`) runs moves none.
n183: the moves of one line copy at most `_MOVE_BOUND` stack entries; past it, the line is
denied unread, at once.
"""
import time

import pytest

from claude_session import instructionguard, shellreader

E = {"HOME": "/sw2a/home"}
PY = "python3 -c \"open('W.md','w')\""        # a write the loose reading does not list


def _strict(line, cwd="/sw2a/r"):
    return sorted({p for _, p in shellreader.bash_targets(line, cwd, E) if p})


@pytest.fixture
def gate(monkeypatch):
    held: set = set()
    monkeypatch.setattr(instructionguard, "gated", lambda p, env, cache=None: p in held)
    monkeypatch.setattr(instructionguard, "_removes_list", lambda p, env, cache: None)
    monkeypatch.setattr(instructionguard, "before", lambda *a, **k: None)

    def run(line, cwd, gated):
        held.clear()
        held.update(gated)
        return instructionguard._bash_gated({"tool_input": {"command": line}, "cwd": cwd}, E)
    return run


# ---- n174: the strict reading's misreads ------------------------------------------------

N174 = ["cat <(echo a)#c; " + PY,
        "echo >(cat)#c; " + PY,
        "a=(x)#c; " + PY,
        "cat <<EOF#c\nx\nEOF#c\n" + PY,
        "(( x = 1 << 2 ))\n" + PY,
        "echo $[ 1 << 2 ]\n" + PY,
        "echo $(true)#c <<EOF\nx\nEOF\n" + PY,
        "case a\nin a) true;; esac; " + PY,          # fix 1 F1: `in` on a line of its own
        "case a\nin\na) true;;\nesac\n" + PY,
        "case a\n\nin a) true;; esac; " + PY]


@pytest.mark.parametrize("line", N174, ids=[str(i) for i in range(len(N174))])
def test_n174_the_hidden_write_is_read(line, gate):
    assert "W.md" not in {w for _, w in shellreader.loose_targets(line)}
    assert "/sw2a/r/W.md" in _strict(line)
    assert gate(line, "/sw2a/r", {"/sw2a/r/W.md"}) == ("/sw2a/r/W.md", instructionguard.STRICT)


def test_n174_a_comment_still_ends_a_line():
    assert "/sw2a/r/W.md" not in _strict("(cd x) #c; " + PY)
    assert "/sw2a/r/W.md" in _strict("echo a #c <<EOF\n" + PY)
    assert "/sw2a/r/W.md" in _strict("cat <<EOF # c\nx\nEOF\n" + PY)


# ---- n176, n181: the loose reading tries each `cd` word ---------------------------------

def test_n181_a_trailing_backslash(gate):
    line = "if false; then cd sub; fi; : > /sw2a/box/CLAUDE.md; cd /sw2a/r; cp a CLAUDE.md \\"
    assert gate(line, "/sw2a/box", {"/sw2a/r/CLAUDE.md"}) == ("/sw2a/r/CLAUDE.md",
                                                             instructionguard.LOOSE)


def test_n176_the_rows_line_one_cd_away(gate):
    line = "cat <(echo a)#c; cd ..; cp a CLAUDE.md"   # as the strict reading misread it at
    gate("", "/", {"/sw2a/r/CLAUDE.md"})              # the pin: no target, no folder but cwd
    assert instructionguard._loose_gated(line, "/sw2a/r/sub", E, {}, [], {"/sw2a/r/sub"}) == \
        "/sw2a/r/CLAUDE.md"


def test_n176_the_chain_and_popd():
    got = [t for t in shellreader._loose("(true); cd a; cd b; popd; cd c; cp x W") if t[3] == -1]
    assert [w for _, w, _, _ in got] == ["a/W", "b/W", "a/b/W", "c/W"]
    assert shellreader.loose_targets("(true); cd a; cp x W") == [("write", "W")]


def test_n176_a_plain_line_gains_nothing():
    assert all(t[3] != -1 for t in shellreader._loose("cd a; cd b; cp x W"))


def test_n176_the_joins_are_bounded():
    line = "".join("(cd d%d; echo '> f%d'); " % (n, n) for n in range(3000))
    began = time.process_time()
    got = shellreader._loose(line)
    assert time.process_time() - began < 2.0
    assert sum(t[3] == -1 for t in got) == shellreader._JOIN_BOUND


# ---- n180: a `cd` the shell may not run -------------------------------------------------

@pytest.mark.parametrize("line,want", [
    ("false && cd docs; cp a W", ["/sw2a/r/W", "/sw2a/r/docs/W"]),
    ("true || cd docs; cp a W", ["/sw2a/r/W", "/sw2a/r/docs/W"]),
    ("env cd docs; cp a W", ["/sw2a/r/W"]),
    ("nohup cd docs; cp a W", ["/sw2a/r/W"]),
    ("sudo -u bob cd sub && cp a W", ["/sw2a/r/W"]),
    ("command cd docs; cp a W", ["/sw2a/r/docs/W"]),      # a builtin: it moves, as before
    ("builtin cd docs; cp a W", ["/sw2a/r/docs/W"]),
    ("X=1 cd docs; cp a W", ["/sw2a/r/docs/W"]),
    ("cd docs && cp a W", ["/sw2a/r/docs/W"]),
])
def test_n180_a_cd_moves_only_where_it_runs(line, want):
    assert _strict(line) == want


def test_n180_the_rows_lines_are_denied(gate):
    for line in ("false && cd docs; cp a CLAUDE.md", "env cd docs; cp a CLAUDE.md"):
        assert gate(line, "/sw2a/r", {"/sw2a/r/CLAUDE.md"}) == ("/sw2a/r/CLAUDE.md",
                                                               instructionguard.STRICT)


# ---- n183: a line's moves are bounded ---------------------------------------------------

def _pushes(n, tail):
    return "if false; then " + "".join("pushd d%d; " % i for i in range(n)) + "fi; " + tail


def test_n183_the_100kb_line_is_denied_at_once(gate):
    line = _pushes(10000, "cp a CLAUDE.md")
    assert len(line) > 100 * 1024
    began = time.process_time()
    with pytest.raises(shellreader._Bound):
        shellreader._strict(line, "/sw2a/r", E, 0, False, True, set())
    out = gate(line, "/sw2a/r", set())
    assert time.process_time() - began < 1.0
    assert out is not None and out[1] == instructionguard.STRICT


def test_n183_the_8kb_line_is_read_at_once():
    line = _pushes(800, "echo x > out")         # under the bound: read, as before
    began = time.process_time()
    found = shellreader._strict(line, "/sw2a/r", E, 0, False, True, set())
    assert time.process_time() - began < 1.0
    assert found and all(f[1].endswith("/out") for f in found)


# ---- fix 1 F2, left: past the cap on folder states (16) a dropped folder goes unjudged ---
# A sound bound on the 2^k states of k may-run `cd`s denied `cd pK && make > lK && cd ..`
# repeated 9 times (274 bytes, nothing gated), which the pin passed (F3), so the row is left;
# these lines pin the bypass until a reading that needs no folder list closes it.

STEPS = "false && cd d1; false && cd d2; false && cd d3; false && cd d4; true && cd d5; "
CP = "cp a CLAUDE" + ".md"


@pytest.mark.xfail(strict=True, reason="sw2a fix 1 F2 left: a folder past the cap is dropped")
@pytest.mark.parametrize("gated", ["/sw2a/r/d5/", "/sw2a/r/d1/d5/"])
def test_f2_left_a_dropped_folder_is_not_judged(gate, gated):
    gated += "CLAUDE.md"
    assert gate(STEPS + CP, "/sw2a/r", {gated}) == (gated, instructionguard.STRICT)


def test_f2_the_kept_folders_are_judged(gate):
    gated = "/sw2a/r/d2/d4/CLAUDE" + ".md"
    assert gate(STEPS + CP, "/sw2a/r", {gated}) == (gated, instructionguard.STRICT)


def test_f2_many_may_run_cds_deny_no_ordinary_line(gate):
    for shape in ("cd p%d && make > l%d && cd ..; ", "if test -d p%d; then cd p%d; fi; "):
        line = "".join(shape % (k, k) for k in range(20)) + "echo y > last"
        assert gate(line, "/sw2a/r", set()) is None


# ---- fix 1 F3: joins never deny a line that names no gated file ------------------------

@pytest.mark.parametrize("shape", ["cd p%d && make 2>&1 | tee log%d; cd ..; ",
                                   "(cd p%d && make > ../log%d); ",
                                   "pushd d%d; ls | tee o%d; popd; ",
                                   "echo | cat; cd d%d; echo x > o%d; "])
def test_f3_ordinary_lines_with_joins_pass(gate, shape):
    line = "".join(shape % (k, k) for k in range(40))
    assert gate(line, "/sw2a/r", set()) is None


def test_f3_the_12kb_line_passes(gate):
    line = "echo | cat; " + "cd a; " * 2000 + "echo x > out"
    assert gate(line, "/sw2a/r", set()) is None


def test_f3_a_join_still_finds_the_gated_file(gate):
    line = "".join("cd p%d && make 2>&1 | tee log%d; cd ..; " % (k, k) for k in range(40))
    gated = "/sw2a/r/p7/CLAUDE" + ".md"
    assert gate(line + "cd p7; cp a CLAUDE" + ".md", "/sw2a/r", {gated}) is not None
