"""g8h-heredoc-run: a heredoc's body the same call writes to a file and runs by a literal path is
read as a shell's script and judged strictly (brief R1 to R7); data alone still passes.

Every hook case is a payload through `hooks.pre_tool_use` in g8-refusals' box: P `H/plain` (no
checkout), A `H/tree/armed` (an armed checkout, with `sub`). T and D are variables no test sets.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from claude_session import shellreader, unattended  # noqa: E402
from test_g8_refusals import RM_PASSED, _log, _passed, _refused, box  # noqa: E402, F401

RM = "<<'EOF'\nrm -rf $T\nEOF"


def _rule(b, line, cwd):
    _refused(b, line, cwd)
    rows = [r for r in _log(b) if r.get("decision") == "deny"]
    assert rows, line
    return rows[-1]["rule"]


# ---- L9's two lines ---------------------------------------------------------------------------

def test_l9_rm_run_by_bash_refused_from_any_folder(box):
    line = "cat > run.sh " + RM + "\nbash run.sh"
    for cwd in (box.p, box.a):
        assert _rule(box, line, cwd) == ["rm"], cwd


def test_l9_sweep_run_by_sh_refused_in_an_armed_checkout(box):
    line = "cat > s.sh <<'EOF'\ngit add -A\nEOF\nsh s.sh"
    assert _rule(box, line, box.a) == ["sweep"]


# ---- R2: the writers ----------------------------------------------------------------------------

R2_WRITERS = [
    "cat > run.sh " + RM + "\nbash run.sh",
    "cat >> run.sh " + RM + "\nbash run.sh",
    "cat <<'EOF' > run.sh\nrm -rf $T\nEOF\nbash run.sh",
    "cat - > run.sh " + RM + "\nbash run.sh",
    "tee run.sh " + RM + "\nbash run.sh",
    "tee -a run.sh " + RM + "\nbash run.sh",
    "tee run.sh <<'EOF' > /dev/null\nrm -rf $T\nEOF\nbash run.sh",
]
R2_NOT_WRITERS = [                         # an interpreter, `dd`, a here-string: data still
    "python3 - > run.sh " + RM + "\nbash run.sh",
    "dd of=run.sh " + RM + "\nbash run.sh",
    "cat > run.sh <<< 'rm -rf $T'\nbash run.sh",
    "cat x > run.sh " + RM + "\nbash run.sh",
]


def test_r2_each_writer_refused(box):
    for line in R2_WRITERS:
        assert _rule(box, line, box.p) == ["rm"], line


def test_r2_another_writer_passes(box):
    for line in R2_NOT_WRITERS:
        _passed(box, line, box.p)


# ---- R3: the runners, and "later" -------------------------------------------------------------

R3_RUNNERS = [
    "bash run.sh", "bash -eu run.sh", "sh -x run.sh", "zsh run.sh", "dash run.sh",
    "source run.sh", ". run.sh", "./run.sh", "H/plain/run.sh", "bash H/plain/run.sh",
    "bash ./run.sh", "sudo bash run.sh", "env X=1 sh run.sh", "exec ./run.sh",
    "command . ./run.sh", "X=1 bash run.sh",
]


def test_r3_each_runner_refused(box):
    for run in R3_RUNNERS:
        line = "cat > run.sh " + RM + "\n" + run
        assert _rule(box, line, box.p) == ["rm"], run


def test_r3_a_path_in_a_folder_refused(box):
    line = "cat > sub/r.sh " + RM + "\nsub/r.sh"
    assert _rule(box, line, box.a) == ["rm"]


def test_r3_each_separator_refused(box):
    for sep in (" ; ", " && ", " || ", " | "):
        line = "cat > run.sh <<'EOF'" + sep + "bash run.sh\nrm -rf $T\nEOF"
        assert _rule(box, line, box.p) == ["rm"], sep


def test_r3_a_run_before_the_write_passes(box):
    _passed(box, "bash run.sh\ncat > run.sh " + RM, box.p)
    _passed(box, "./run.sh; cat > run.sh " + RM, box.p)


def test_r3_a_shell_reading_its_input_or_c_runs_no_file(box):
    _passed(box, "cat > run.sh " + RM + "\nbash -c 'echo run.sh'", box.p)
    _passed(box, "cat > run.sh " + RM + "\nbash -s run.sh < /dev/null", box.p)


# ---- R4: the path, R5: the reading ------------------------------------------------------------

def test_r4_cd_followed_to_one_file_refused(box):
    line = "cd sub && cat > f <<'EOF' && cd .. && bash sub/f\nrm -rf $T\nEOF"
    assert _rule(box, line, box.a) == ["rm"]


def test_r4_cd_to_another_file_passes(box):
    _passed(box, "cd sub && cat > f <<'EOF' && cd .. && bash f\nrm -rf $T\nEOF", box.a)


def test_r4_a_word_not_literal_passes(box):
    for run in ("bash $D/run.sh", "bash run.s?", 'bash "$(pwd)/run.sh"', "bash ${D}run.sh"):
        _passed(box, "cat > run.sh " + RM + "\n" + run, box.p)


def test_r5_the_unquoted_delimiter_refused(box):
    line = "cat > run.sh <<EOF\nrm -rf $T\nEOF\nbash run.sh"
    assert _rule(box, line, box.p) == ["rm"]


def test_r5_a_guarded_body_passes(box):
    _passed(box, "cat > run.sh <<'EOF'\nrm -rf \"${T:?}\"\nEOF\nbash run.sh", box.p)


def test_r5_a_heredoc_in_the_body_is_below_and_unread(box):
    body = "<<'EOF'\nbash <<'IN'\necho x\nIN\nEOF"
    cmds, unread = shellreader.commands("cat > run.sh " + body + "\nbash run.sh", str(box.p),
                                        box.env)
    assert ("bash", 1) in [(c.name, c.level) for c in cmds]
    assert ("below", "echo x") in [(u.why, u.text) for u in unread]


# ---- R6: not covered ----------------------------------------------------------------------------

def test_r6_a_variable_path_passes(box):
    _passed(box, "cat > \"$T/r.sh\" <<'EOF'\nrm -rf $T\nEOF\nbash \"$T/r.sh\"", box.p)


def test_r6_another_program_passes(box):
    _passed(box, "cat > r.py " + RM + "\npython3 r.py", box.p)
    _passed(box, "cat > mk <<'EOF'\nx:\n\trm -rf $T\nEOF\nmake -f mk", box.p)


def test_r6_a_run_in_a_later_call_passes(box):
    _passed(box, "cat > run.sh " + RM, box.p)
    _passed(box, "bash run.sh", box.p)


def test_r6_data_alone_passes(box):
    data = ["cat > run.sh <<'EOF'\nrm -rf $T\nEOF", "cat > run.sh <<EOF\nrm -rf $T\nEOF"]
    assert all(d in RM_PASSED for d in data)
    for cwd in (box.p, box.a):
        for line in data:
            _passed(box, line, cwd)


# ---- R1: the walk's other readers -------------------------------------------------------------

L9_RM = "cat > run.sh " + RM + "\nbash run.sh"
L9_SWEEP = "cat > s.sh <<'EOF'\ngit add -A\nEOF\nsh s.sh"


def test_r1_commands_gives_the_body_at_level_1(box):
    cmds, unread = shellreader.commands(L9_RM, str(box.p), box.env)
    assert [(c.name, c.args, c.level) for c in cmds] == [
        ("cat", [], 0), ("bash", ["run.sh"], 0), ("rm", ["-rf", "$T"], 1)]
    assert unread == [shellreader.Unread("data", "rm -rf $T")]
    cmds, _ = shellreader.commands(L9_SWEEP, str(box.a), box.env)
    assert ("git", ["add", "-A"], 1) in [(c.name, c.args, c.level) for c in cmds]


def test_r1_the_other_readers(box):
    assert not shellreader._sinks(L9_RM) and not shellreader._sinks(L9_SWEEP)
    assert shellreader.bash_targets(L9_RM, str(box.p), box.env) == [
        ("write", str(box.p / "run.sh")), ("remove", None)]
    assert shellreader.bash_targets(L9_SWEEP, str(box.a), box.env) == [
        ("write", str(box.a / "s.sh"))]
    why = unattended.unbounded("cat > m.sh <<'EOF'\nmake x\nEOF\nbash m.sh")   # no folder:
    assert why.startswith("a heredoc's body or a here-string holds `make`"), why  # data, as at
    why = unattended.unbounded("cat > /tmp/g8/m.sh <<'EOF'\nmake x\nEOF\nbash /tmp/g8/m.sh")
    assert why.startswith("it runs `make`"), why                     # the pin; a path: read
