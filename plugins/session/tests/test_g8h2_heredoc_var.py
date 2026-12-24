"""g8h2-heredoc-var: a heredoc's body written and run through a variable the same line assigns
a plain literal before (`X=/p; cat > $X/f <<EOF ... bash $X/f`) is read as a shell's script and
judged strictly (brief R1 to R5); g8h review 1's F1 to F3 (R6b).

Every hook case is a payload through `hooks.pre_tool_use` in g8-refusals' box: P `H/plain` (no
checkout), A `H/tree/armed` (an armed checkout, with `sub`). T and D are variables no test sets.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from claude_session import shellreader, unattended  # noqa: E402
from test_g8_refusals import RM_PASSED, _log, _passed, _refused, box  # noqa: E402, F401

RM = "<<'EOF'\nrm -rf $T\nEOF"
FIRST = "X=/tmp/p; cat > $X/run.sh " + RM + "\nbash $X/run.sh"


def _rule(b, line, cwd):
    _refused(b, line, cwd)
    rows = [r for r in _log(b) if r.get("decision") == "deny"]
    assert rows, line
    return rows[-1]["rule"]


# ---- R5: refused ------------------------------------------------------------------------------

def test_refused_the_first_line_from_any_folder(box):
    for cwd in (box.p, box.a):
        assert _rule(box, FIRST, cwd) == ["rm"], cwd


REFUSED_FORMS = [
    'X=/tmp/p; cat > "$X/run.sh" ' + RM + '\nbash "$X/run.sh"',
    "X=/tmp/p; cat > ${X}/run.sh " + RM + "\nbash ${X}/run.sh",
    'X=/tmp/p; cat > "${X}/run.sh" ' + RM + "\n. $X/run.sh",
    "X='/tmp/p'; tee $X/run.sh " + RM + "\n$X/run.sh",
    'X="/tmp/p"\ncat > $X/run.sh ' + RM + "\nsh $X/run.sh",
    "X=/tmp/q; X=/tmp/p; cat > $X/run.sh " + RM + "\nbash /tmp/p/run.sh",
    "X=/tmp; cat > $X/p/run.sh " + RM + "\nsource /tmp/p/run.sh",
]


def test_refused_the_quoted_and_braced_forms(box):
    for line in REFUSED_FORMS:
        assert _rule(box, line, box.p) == ["rm"], line


def test_refused_through_export(box):
    line = "export X=/tmp/p && cat > $X/run.sh <<'EOF' && bash $X/run.sh\nrm -rf $T\nEOF"
    assert _rule(box, line, box.p) == ["rm"]


def test_refused_through_cd(box):
    line = "X=/tmp/p; cd $X && cat > f <<EOF && bash f\nrm -rf $T\nEOF"
    assert _rule(box, line, box.p) == ["rm"]
    line = "X=sub; cd $X && cat > f " + RM + "\ncd .. && bash sub/f"
    assert _rule(box, line, box.a) == ["rm"]


def test_refused_the_sweep_in_an_armed_checkout(box):
    line = "X=<A>; cat > $X/s.sh <<'EOF'\ngit add -A\nEOF\nsh $X/s.sh"
    assert _rule(box, line, box.a) == ["sweep"]


# ---- R2: the assignments that do not count ----------------------------------------------------

def _use(head):
    return head + "cat > $X/run.sh " + RM + "\nbash $X/run.sh"


def test_passes_a_prefix_assignment(box):
    _passed(box, "X=/tmp/p cat > $X/run.sh " + RM + "\nX=/tmp/p bash $X/run.sh", box.p)
    _passed(box, _use("X=/tmp/p; X=/tmp/p true; "), box.p)


def test_passes_a_substitution(box):
    _passed(box, _use("X=$(mktemp -d); "), box.p)


def test_passes_a_value_that_expands(box):
    _passed(box, _use("X=$HOME/p; "), box.p)
    for v in ("~/p", "/tmp/p*", "`pwd`/p", '"$T"'):
        _passed(box, _use("X=" + v + "; "), box.p)


def test_passes_a_reassignment_to_a_non_literal_before_the_use(box):
    _passed(box, _use("X=/tmp/p; X=$(mktemp -d); "), box.p)
    _passed(box, _use("X=$(mktemp -d); X=/tmp/p; "), box.p)


def test_passes_an_assignment_after_the_use(box):
    _passed(box, "cat > $X/run.sh " + RM + "\nbash $X/run.sh; X=/tmp/p", box.p)
    _passed(box, "cat > $X/run.sh " + RM + "\nX=/tmp/p; bash $X/run.sh", box.p)


def test_passes_the_other_assignments_r2_names(box):
    for head in ("local X=/tmp/p; ", "declare X=/tmp/p; ", "X=/tmp/p; read X; ",
                 "X=/tmp/p; (X=/tmp/q); ", "X=/tmp/p; echo $(X=/tmp/q); ",
                 "X=/tmp/p; f() { X=/tmp/q; }; ", "X=/tmp/p | true; ",
                 "X=/tmp/p; for X in a; do :; done; ", "{ X=/tmp/p; }; ",
                 "X=/tmp/p & ", "env X=/tmp/p; ", "X=/tmp/p; unset X; "):
        _passed(box, _use(head), box.p)


def test_passes_a_path_whose_variable_is_not_leading(box):
    _passed(box, "X=p; cat > /tmp/$X/run.sh " + RM + "\nbash /tmp/$X/run.sh", box.p)
    _passed(box, "X=/tmp/p; cat > ${X}run.sh " + RM + "\nbash ${X}run.sh", box.p)


def test_passes_data_alone(box):
    _passed(box, "X=/tmp/p; cat > $X/run.sh " + RM, box.p)
    for line in RM_PASSED:
        _passed(box, line, box.p)


# ---- R6b: g8h review 1 -------------------------------------------------------------------------

def test_f1_a_write_not_stdouts_last_passes(box):
    for redir in ("2> run.sh", "> out.txt 2> run.sh", "> run.sh > log.txt",
                  "> run.sh 1>&2"):
        _passed(box, "cat <<'EOF' " + redir + "\nrm -rf $T\nEOF\nbash run.sh", box.p)


def test_f1_stdouts_last_write_refused(box):
    for redir in ("2> err.txt > run.sh", "> log.txt > run.sh", "&> run.sh", "1> run.sh",
                  ">| run.sh", "> run.sh 2>&1", "> run.sh 2> x", ">& run.sh"):
        line = "cat <<'EOF' " + redir + "\nrm -rf $T\nEOF\nbash run.sh"
        assert _rule(box, line, box.p) == ["rm"], redir


def test_f2_a_later_write_replaces_the_body(box):
    echo = "<<'EOF'\necho hi\nEOF"
    _passed(box, "cat > run.sh " + RM + "\ncat > run.sh " + echo + "\nbash run.sh", box.p)
    _passed(box, "cat > run.sh " + RM + "\ntee run.sh " + echo + "\nbash run.sh", box.p)


def test_f2_an_append_adds_to_the_body(box):
    echo = "<<'EOF'\necho hi\nEOF"
    for w in ("cat >> run.sh ", "tee -a run.sh ", "tee --append run.sh "):
        line = "cat > run.sh " + RM + "\n" + w + echo + "\nbash run.sh"
        assert _rule(box, line, box.p) == ["rm"], w


def _filled(n):
    return "".join(f"cat > a{i}.sh <<'EOF'\necho k\nEOF\nbash a{i}.sh\n" for i in range(n))


def test_f3_the_bound_on_writes_and_runs(box):
    assert shellreader._FOLLOW_BOUND == 64
    # each filler is one write and one run: 31 of them and the last write and run are 64
    assert _rule(box, _filled(31) + "cat > run.sh " + RM + "\nbash run.sh", box.p) == ["rm"]
    _passed(box, _filled(32) + "cat > run.sh " + RM + "\nbash run.sh", box.p)


def test_f3_a_line_of_900_appends_and_runs_stays_inside_the_hooks_time(box):
    line = "cat >> r.sh <<'EOF'\necho k\nEOF\nbash r.sh\n" * 900 + "rm -rf $T"
    t = time.process_time()
    assert _rule(box, line, box.p) == ["rm"]
    assert time.process_time() - t < 2.5


# ---- R1: what the walk's other readers see ----------------------------------------------------

def test_r1_commands_gives_the_body_at_level_1(box):
    cmds, unread = shellreader.commands(FIRST, str(box.p), box.env)
    assert [(c.name, c.args, c.pre, c.level) for c in cmds] == [
        ("", [], ["X=/tmp/p"], 0), ("cat", [], [], 0), ("bash", ["$X/run.sh"], [], 0),
        ("rm", ["-rf", "$T"], [], 1)]
    assert unread == [shellreader.Unread("data", "rm -rf $T")]


def test_r1_the_other_readers(box):
    assert not shellreader._sinks(FIRST)
    assert shellreader.bash_targets(FIRST, str(box.p), box.env) == [
        ("write", None), ("remove", None)]
    assert unattended.unbounded(FIRST) == ""
    why = unattended.unbounded("X=/tmp/g8; cat > $X/m.sh <<'EOF'\nmake x\nEOF\nbash $X/m.sh")
    assert why.startswith("it runs `make`"), why


def test_r1_a_cd_through_a_variable_moves_the_folder(box):
    line = "X=sub; cd $X && echo > f"
    cmds, _ = shellreader.commands(line, str(box.a), box.env)
    assert cmds[-1].name == "echo" and cmds[-1].heres == [str(box.a / "sub")]
    assert shellreader.bash_targets(line, str(box.a), box.env) == [
        ("write", str(box.a / "sub" / "f"))]
