"""Row sw2b-shellreader: wish-list rows n185, n186, n187, n188, n424 and n556 of the shell reader.

n185: one line's deep folders cost the guard one look each: `_top` and the real path are kept
in the call's cache (`instructionguard`, since the reader itself reads the 100 KB line in a
tenth of a second).
n186: the loose reading splits at a separator after an even run of backslashes, and at the
`&` of `\\>&` only after an odd one.
n187: `ln` is read as a writer, as `cp` is.
"""
import os

import pytest

from claude_session import instructionguard, shellreader
from test_g10_push_guard import box  # noqa: F401

E = {"HOME": "/sw2b/home"}


def _strict(line, cwd="/sw2b/r"):
    return sorted({p for _, p in shellreader.bash_targets(line, cwd, E) if p})


def _loose(line):
    return {w for _, w in shellreader.loose_targets(line)}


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


# ---- n185: a line's deep folders, one look each ------------------------------------------

def _deep(n):
    return "".join("cd d%d; echo x > f%d; " % (i, i) for i in range(n))


def test_n185_deep_folders_cost_one_look_each(tmp_path, monkeypatch):
    home, box = tmp_path / "home", tmp_path / "home" / "box"
    (box / ".git").mkdir(parents=True)
    env = {"HOME": str(home)}
    calls = [0]
    real_lstat = os.lstat

    def lstat(p, *a, **k):
        calls[0] += 1
        return real_lstat(p, *a, **k)
    monkeypatch.setattr(os, "lstat", lstat)
    n = 300
    got = instructionguard._bash_gated({"tool_input": {"command": _deep(n)},
                                        "cwd": str(box)}, env)
    assert got is None
    assert calls[0] < 60 * n           # 12,312 now (linear); 241,650 at the pin (by level)


def _tree(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "f").write_text("x")
    os.symlink(str(tmp_path / "a"), str(tmp_path / "ln"))
    os.symlink(str(tmp_path / "nowhere"), str(tmp_path / "dangle"))
    os.symlink("b", str(tmp_path / "a" / "rel"))
    return [str(tmp_path / x) for x in (
        "a", "a/b", "a/f", "a/f/g", "ln", "ln/b", "ln/b/c/d/e", "ln/rel/x/y", "dangle",
        "dangle/x/y", "missing", "missing/x/y/z", "a/b/missing/q")] + [
        "rel/x", str(tmp_path / "a/../ln/b"), str(tmp_path / "a/b/")]


def test_n185_the_kept_real_path_is_realpath(tmp_path):
    cache: dict = {}
    for p in _tree(tmp_path) * 2:
        assert instructionguard._real(p, cache) == os.path.realpath(p), p


def test_n185_the_kept_top_is_the_nearest_checkout(tmp_path):
    (tmp_path / "o" / ".git").mkdir(parents=True)
    (tmp_path / "o" / "s" / ".git").mkdir(parents=True)
    cache: dict = {}
    for p, top in (("o/s/x/y/f", "o/s"), ("o/x/y/f", "o"), ("o/s/f", "o/s"), ("o/f", "o"),
                   ("q/f", None)):
        for c in (cache, None):
            got = instructionguard._top(str(tmp_path / p), cache=c)
            assert got == (str(tmp_path / top) if top else instructionguard._top(
                str(tmp_path / p))), p
    assert instructionguard._top(str(tmp_path / "o" / "s"), True, cache) == str(tmp_path / "o/s")


# ---- n186: the loose reading counts the backslashes before a separator --------------------

C = "/sw2b/r/CLAUDE.md"
N186 = [r"eval 'echo x \\>& CLAUDE.md'",          # review 3 F1: `\\>&` is a redirect
        r"eval 'echo \\>&CLAUDE.md'",
        r"eval 'echo a\\>&./CLAUDE.md'",
        r"eval 'echo \\& cp a CLAUDE.md'",         # lead 3: `\\&`, `\\;`, `>\\&` split
        r"eval 'echo \\; cp a CLAUDE.md'",
        r"eval 'echo x >\\& cp a CLAUDE.md'",
        r"eval 'echo \\\\\\\\; cp a CLAUDE.md'"]


@pytest.mark.parametrize("line", N186, ids=[str(i) for i in range(len(N186))])
def test_n186_an_even_run_escapes_nothing(line, gate):
    assert shellreader.bash_targets(line, "/sw2b/r", E) == []     # `eval`: the loose alone
    assert gate(line, "/sw2b/r", {C}) == (C, instructionguard.LOOSE)


@pytest.mark.parametrize("line", [r"eval 'echo a\; cp a CLAUDE.md'",
                                  r"eval 'echo a\\\; cp a CLAUDE.md'",
                                  r"eval 'echo a\& cp a CLAUDE.md'"])
def test_n186_an_odd_run_escapes_the_separator(line, gate):
    assert "CLAUDE.md" not in _loose(line)
    assert gate(line, "/sw2b/r", {C}) is None


def test_n186_an_escaped_redirect_still_runs_the_next_command(gate):
    for line in (r"eval 'echo \\\>& cp a CLAUDE.md'", r"eval 'cp a \>& cp b CLAUDE.md'"):
        assert gate(line, "/sw2b/r", {C}) == (C, instructionguard.LOOSE)
    assert _loose("echo x >&2; echo y >& CLAUDE.md") == {"CLAUDE.md"}
    assert _loose("cat a 2>&1 | tee b") == {"b"}


# ---- n187: `ln` writes its link --------------------------------------------------------

N187 = ["ln -f a CLAUDE.md", "ln -sf /x/CLAUDE.md", "ln -s ../a CLAUDE.md",
        "ln -sfn a CLAUDE.md", "ln -t . /x/CLAUDE.md", "ln --target-directory=. /x/CLAUDE.md",
        r"cp a \>& ln -f a CLAUDE.md", r"tee \<& ln -f a CLAUDE.md",
        r"bash -lc 'cp a \>& ln -f a CLAUDE.md'", "cd /sw2b/r && ln -S .b -f a CLAUDE.md"]


@pytest.mark.parametrize("line", N187, ids=[str(i) for i in range(len(N187))])
def test_n187_ln_is_a_writer(line, gate):
    assert C in _strict(line)
    assert gate(line, "/sw2b/r", {C}) == (C, instructionguard.STRICT)


def test_n187_ln_in_a_line_no_reading_splits(gate):
    line = "eval 'ln -f a CLAUDE.md'"
    assert _loose(line) == {"CLAUDE.md"}
    assert gate(line, "/sw2b/r", {C}) == (C, instructionguard.LOOSE)


def test_n187_ln_elsewhere_passes(gate):
    for line in ("ln -s a b", "ln -sf /x/CLAUDE.md sub/", "ln a sub/CLAUDE.md"):
        assert gate(line, "/sw2b/r", {C}) is None, line
    assert _strict("ln -s a b c") == ["/sw2b/r/c"]


# ---- n188: left; the cap's lost state meets n176's cost -------------------------------------

def _p188(tail):
    return "".join("if true; then cd %s; fi; " % x for x in "pqrs") + tail


@pytest.mark.xfail(strict=True, reason="n188 left: denying past _CAP_STATES denies the "
                   "ordinary line below (sw2a F2's wall)")
def test_n188_left_the_fifth_conditional_cd(gate):
    line = _p188("if cd /nonexistent-zz; then :; fi; python3 -c \"open('../../../../CLAUDE.md','w')\"")
    assert gate(line, "/sw2b/r", {C}) is not None


def test_n188_the_ordinary_lines_the_cap_keeps(gate):
    for line in ("".join("cd p%d && make > l%d && cd ..; " % (k, k) for k in range(5)),
                 "".join("if test -d p%d; then cd p%d; fi; echo x > o%d; " % (k, k, k)
                         for k in range(5))):
        assert gate(line, "/sw2b/r", {C}) is None


# ---- n424: `_sub_end` counts a `case` in a `function NAME {` body, none after a redirection ---

SWEEP = "git add -" + "A"


def _names(line):
    return [(c.name, c.args) for c in shellreader.commands(line, "/sw2b/r", E)[0]]


@pytest.mark.parametrize("line", [
    "echo $(function f { case x in a) %s;; esac; }; f)" % SWEEP,
    "echo $(function f\n{ case x in a) %s;; esac; }; f)" % SWEEP,
    "echo \"$(function f { case x in a) %s;; esac; }; f)\"" % SWEEP])
def test_n424_the_case_in_a_function_body_is_counted(line):
    assert ("git", ["add", "-A"]) in _names(line)


@pytest.mark.parametrize("op", ["&>", ">|", ">&", ">", "2>&1 >|", "<"])
def test_n424_a_redirection_word_starts_no_command(op, gate):
    for word in ("function f {", ""):
        line = "echo $(echo x %s %s case x in a); cd sub; cp a CLAUDE.md" % (op, word)
        assert ("cd", ["sub"]) in _names(line), line
        g = "/sw2b/r/sub/CLAUDE.md"
        assert gate(line, "/sw2b/r", {g}) == (g, instructionguard.STRICT), line


def test_n424_the_sweep_rule_reads_the_body(box):
    from test_g10_push_guard import HEAD, _reason, _run
    d, reason = _reason(_run(box, "echo $(function f { case x in a) %s;; esac; }; f)" % SWEEP,
                             box.a))
    assert d == "deny" and reason.startswith(HEAD) and "the sweep rule" in reason


def test_n424_the_readings_it_keeps():
    assert ("cd", ["sub"]) in _names("echo $(case y in b) :;; function) echo { case;; esac); cd sub")
    assert ("cd", ["sub"]) in _names("echo $(echo \\>& case x in a) :;; esac); cd sub")
    assert _names("echo $(function) ok")[0][1] == ["$(function)", "ok"]


# ---- fix 1 (review 1): the run is counted after the quoting layer the line passes through ----

R1_F1 = [r'eval "tee \\| CLAUDE.md"', r'eval "tee x \\; CLAUDE.md"', r'eval "tee x \\& CLAUDE.md"',
         r'eval "tee x \\( CLAUDE.md"', r'eval "tee x \\) CLAUDE.md"', r'eval "tee x \\` CLAUDE.md"',
         r'eval "tee x \\{ CLAUDE.md"', r'bash -c "tee x \\; CLAUDE.md"',
         r'sh -c "tee x \\| CLAUDE.md"']
R1_F2 = [r'grep "foo\\|tee" CLAUDE.md', r'grep -E "a\\|tee" CLAUDE.md',
         r'git log --grep="fix\\|tee" -- CLAUDE.md', r'git grep -n "foo\\|tee" -- CLAUDE.md',
         r'grep "a\\|ln" CLAUDE.md', r'echo "x\\;tee" CLAUDE.md']


@pytest.mark.parametrize("line", R1_F1, ids=[str(i) for i in range(len(R1_F1))])
def test_fix1_f1_a_double_quoted_even_run_is_odd_for_the_inner_shell(line, gate):
    assert "CLAUDE.md" in _loose(line)
    assert (gate(line, "/sw2b/r", {C}) or (None,))[0] == C


@pytest.mark.parametrize("line", R1_F2, ids=[str(i) for i in range(len(R1_F2))])
def test_fix1_f2_a_quoted_alternation_is_no_pipe(line, gate):
    assert gate(line, "/sw2b/r", {C}) is None


def test_fix1_the_row_holds_through_the_quoting_layer(gate):
    for line in (r'bash -c "echo \\\\; cp a CLAUDE.md"',     # inner `\\;`: a separator
                 r'eval "echo \\\; cp a CLAUDE.md"',         # inner `\\;` from three
                 r'eval "echo \\>& cp a CLAUDE.md"',         # inner `\>&`: `&` runs cp
                 r"eval 'echo \\; cp a CLAUDE.md'", r"echo \\; cp a CLAUDE.md"):
        assert (gate(line, "/sw2b/r", {C}) or (None,))[0] == C, line
    assert gate(r'eval "echo \\; tee CLAUDE.md"', "/sw2b/r", {C}) is None    # review 1 note 3


R1_F3 = [("ln -st . x/CLAUDE.md", C), ("ln -fst sub x/CLAUDE.md", "/sw2b/r/sub/CLAUDE.md"),
         ("ln -st. x/CLAUDE.md", C), ("cp -rt . x/CLAUDE.md", C), ("mv -ft . x/CLAUDE.md", C),
         ("install -Dt . x/CLAUDE.md", C), ("install -Dt sub x/CLAUDE.md", "/sw2b/r/sub/CLAUDE.md"),
         ("cp --target-dir=. x/CLAUDE.md", C), ("mv --target-directory=. x/CLAUDE.md", C),
         ("ln -s --target-directory . x/CLAUDE.md", C)]


@pytest.mark.parametrize("line,dst", R1_F3, ids=[str(i) for i in range(len(R1_F3))])
def test_fix1_f3_a_t_anywhere_in_a_short_group_names_the_folder(line, dst, gate):
    assert dst in _strict(line)
    assert (gate(line, "/sw2b/r", {dst}) or (None,))[0] == dst
    assert dst.replace("/sw2b/r/", "") in {os.path.normpath(w) for w in _loose("eval '%s'" % line)}


def test_fix1_f3_an_option_that_takes_a_word_ends_the_group():
    assert _strict("cp -fSt a b") == ["/sw2b/r/b"]        # `-S t`: the suffix, no folder
    assert _strict("install -Dmt a b") == ["/sw2b/r/b"]     # `-m t`: the mode, no folder
    assert _strict("ln -sS .b a b") == ["/sw2b/r/b"]


# ---- fix 2 (review 2): a heredoc body is no quoting; a single-quoted run splits for a shell ----

def _nl(*lines):
    return "\n".join(lines)


R2_B1 = [_nl("cat <<E", 'say "hi', "E", r"eval 'echo \\; cp a CLAUDE.md'"),
         _nl("cat <<E", '"', "E", r"eval 'echo \\| tee CLAUDE.md'"),
         _nl("cat <<E", 'say "hi', "E", r"eval 'echo \\& cp a CLAUDE.md'")]
R2_B2 = [_nl("cat <<'E' > /tmp/n", "it's", "E", r'grep "foo\\|tee" CLAUDE.md'),
         _nl("cat <<E", "don't", "E", r'grep "a\\|tee" CLAUDE.md'),
         _nl("cat <<E", 'say "hi', "E", r'grep "a\\|tee" CLAUDE.md')]


@pytest.mark.parametrize("line", R2_B1, ids=[str(i) for i in range(len(R2_B1))])
def test_fix2_b1_a_quote_in_a_heredoc_body_hides_no_split(line, gate):
    assert "CLAUDE.md" in _loose(line)
    assert (gate(line, "/sw2b/r", {C}) or (None,))[0] == C


@pytest.mark.parametrize("line", R2_B2, ids=[str(i) for i in range(len(R2_B2))])
def test_fix2_b2_a_quote_in_a_heredoc_body_opens_no_quoting(line, gate):
    assert gate(line, "/sw2b/r", {C}) is None


R2_SQ_PASS = [r"grep 'foo\\|tee' CLAUDE.md", r"grep -E 'a\\|ln' CLAUDE.md",
              r"git grep -n 'x\\|tee' -- CLAUDE.md", r"sed -n '/a\\|tee/p' CLAUDE.md"]
R2_SQ_SHELL = [r"eval 'echo \\; cp a CLAUDE.md'", r"bash -c 'echo \\; cp a CLAUDE.md'",
               r"sh -c 'tee x \\| CLAUDE.md'", r"/bin/sh -c 'echo \\& cp a CLAUDE.md'",
               r"trap 'echo \\; tee CLAUDE.md' EXIT", r"xargs sh -c 'echo \\; cp a CLAUDE.md'",
               r"grep 'a\\|b' x; eval 'echo \\; cp a CLAUDE.md'",
               r"sudo bash -lc 'echo \\; tee CLAUDE.md'"]


@pytest.mark.parametrize("line", R2_SQ_PASS, ids=[str(i) for i in range(len(R2_SQ_PASS))])
def test_fix2_note1_a_single_quoted_run_for_no_shell_splits_nothing(line, gate):
    assert gate(line, "/sw2b/r", {C}) is None


@pytest.mark.parametrize("line", R2_SQ_SHELL, ids=[str(i) for i in range(len(R2_SQ_SHELL))])
def test_fix2_note1_a_single_quoted_run_for_a_shell_still_splits(line, gate):
    assert (gate(line, "/sw2b/r", {C}) or (None,))[0] == C
