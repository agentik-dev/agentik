"""Row mh1c-session-aliases (design/48 section 1.1): the standard term beside the old spelling.
`gate batch-merge` is `gate train` (R1), `--timeout` is `--wall` on gate run, land and train
(R2), `--handoff` is `--charter` on checkpoint (R3). The old spelling parses as before; giving
both spellings of one option exits 2. Fix 1 (review 1): the push guard skips every operand of
gate run's options (F1), the --light refusal names the spelling given (F2), `checkpoint --h` is
help again (F3). No command runs; the hook and the refusal run under a temp HOME.
"""
import argparse

import pytest

from claude_session import cli, lineguard
from test_g10_push_guard import HELPER, box, _refused as _hook_refused  # noqa: F401 (fixture)

CARS = ["crate", "b1", "s1", "m1", "b2", "s2", "m2"]


def _parse(*argv):
    return vars(cli.build_parser().parse_args(list(argv)))


def _refused(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.build_parser().parse_args(list(argv))
    return e.value.code, capsys.readouterr().err


# ---- R1: gate batch-merge is gate train ---------------------------------------------------

def test_r1_batch_merge_parses_as_train():
    for extra in ([], ["--push"], ["--wall", "60", "--install"], ["--session", "sid"]):
        old = _parse("gate", "train", *CARS, *extra)
        new = _parse("gate", "batch-merge", *CARS, *extra)
        assert new == old
        assert new["gate_verb"] == "train"


def test_r1_help_names_both(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["gate", "--help"])
    out = capsys.readouterr().out
    assert "batch-merge" in out and "train" in out
    line = next(ln for ln in out.splitlines() if "batch-merge" in ln and "land two" in ln)
    assert "train" in line


def test_r1_guard_reads_batch_merge_as_train():
    for tail in (["--push"], ["--pu"], ["--wall", "9", "--push"]):
        old = lineguard._pushing_verb(["gate", "train", *CARS, *tail])
        new = lineguard._pushing_verb(["gate", "batch-merge", *CARS, *tail])
        assert new == old == ["crate"]
    assert lineguard._pushing_verb(["gate", "batch-merge", *CARS]) is None
    assert lineguard._loose_push("agentik session gate batch-merge %s --push" % " ".join(CARS))
    assert not lineguard._loose_push("agentik session gate batch-merge %s" % " ".join(CARS))


# ---- R2: --timeout is --wall on gate run, land and train ----------------------------------

WALLED = (["gate", "run", "/tmp/crate", "--label", "x"],
          ["gate", "land", "crate", "b1", "s1", "m1"],
          ["gate", "train", *CARS],
          ["gate", "batch-merge", *CARS])


@pytest.mark.parametrize("head", WALLED, ids=lambda h: h[1])
def test_r2_timeout_parses_as_wall(head):
    tail = ["--", "make", "check"] if head[1] == "run" else []
    old = _parse(*head, "--wall", "600", *tail)
    new = _parse(*head, "--timeout", "600", *tail)
    assert new == old
    assert new["wall"] == 600 and "timeout" not in new
    assert _parse(*head, *tail)["wall"] is None


@pytest.mark.parametrize("head", WALLED, ids=lambda h: h[1])
def test_r2_both_given_exit_2(capsys, head):
    code, err = _refused(capsys, *head, "--wall", "600", "--timeout", "600")
    assert code == 2 and "--timeout" in err and "--wall" in err
    code, _ = _refused(capsys, *head, "--timeout", "0")
    assert code == 2                        # the same type as --wall: a positive integer


def test_r2_guard_takes_timeouts_operand():
    """A `gate run`'s repo is the word after --timeout's value, as after --wall's."""
    for flag in ("--wall", "--timeout"):
        words = ["gate", "run", flag, "9", "/tmp/crate", "--", "git", "push"]
        assert lineguard._run_repo(words) == "/tmp/crate"


# ---- R3: --handoff is --charter on checkpoint ----------------------------------------------

@pytest.mark.parametrize("extra", [[], ["--state", "s.md"], ["-m", "act 2"]])
def test_r3_handoff_parses_as_charter(extra):
    old = _parse("checkpoint", "--respawn", "--charter", "next.md", *extra)
    new = _parse("checkpoint", "--respawn", "--handoff", "next.md", *extra)
    assert new == old
    assert new["charter"] == "next.md" and "handoff" not in new
    assert _parse("checkpoint", *extra)["charter"] is None


def test_r3_both_given_exit_2(capsys):
    code, err = _refused(capsys, "checkpoint", "--respawn", "--charter", "a.md",
                         "--handoff", "b.md")
    assert code == 2 and "--handoff" in err and "--charter" in err


# ---- fix 1: F1, the push guard's gate run operands ----------------------------------------

def _takes(*verb, operand=True):
    """The long options of `gate <verb>` that take an operand (else those that take none), read
    from the parser."""
    p = cli.build_parser()
    for name in ("gate", *verb):
        p = next(a for a in p._actions if isinstance(a, argparse._SubParsersAction)).choices[name]
    return {o for a in p._actions if a.option_strings and (a.nargs != 0) == operand
            for o in a.option_strings if o.startswith("--")}


@pytest.mark.parametrize("flag", ["--within 100", "--cpu 2", "--mem 512", "--wi 100",
                                  "--lock /tmp/x", "--session sid", "--timeout 9", "--wall 9"])
def test_f1_run_repo_after_any_operand(box, flag):  # noqa: F811
    """Review 1's N1 repro, through the PreToolUse hook: called from another folder, a push in a
    `gate run` job of an armed checkout is refused whatever option comes before the repo."""
    _hook_refused(box, "agentik session gate run %s H/tree/armed -- git push" % flag, box.o,
                  **HELPER)


def test_f1_guard_lists_match_the_parsers():
    """The guard's lists are the parsers' value options: a new one on `gate run`, land or train
    fails here until the guard skips its operand too."""
    assert set(lineguard._RUN_TAKES) == _takes("run")
    assert set(lineguard._RUN_FLAGS) == _takes("run", operand=False)
    assert set(lineguard._LAND_TAKES) == _takes("land") == _takes("train")
    words = ["gate", "run", "--within", "100", "/tmp/crate", "--", "git", "push"]
    assert lineguard._run_repo(words) == "/tmp/crate"


# ---- fix 1: F2, F3 ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", ["--wall", "--timeout"])
def test_f2_light_refusal_names_the_spelling_given(tmp_path, monkeypatch, capsys, flag):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    with pytest.raises(SystemExit) as e:
        cli.main(["gate", "run", str(tmp_path), "--light", flag, "600", "--", "true"])
    err = capsys.readouterr().err
    other = {"--wall": "--timeout", "--timeout": "--wall"}[flag]
    assert e.value.code == 2 and ("not %s 600" % flag) in err and other not in err, err
    assert not (tmp_path / "state").exists()


def test_f3_checkpoint_h_is_help(capsys):
    for flag in ("--h", "-h", "--help"):
        code, _ = _refused(capsys, "checkpoint", flag)
        assert code == 0
    code, _ = _refused(capsys, "checkpoint", "--ha", "x.md", "--charter", "y.md")
    assert code == 2                        # --ha is still --handoff
