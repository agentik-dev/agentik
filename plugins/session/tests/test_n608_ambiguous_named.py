"""Wish-list row n608 (mh1c-session-aliases review 2 N2): an ambiguous abbreviation's refusal
names the abbreviation the caller gave, never the last argument, which 3.12.7's argparse names.
Each case only parses; none runs a command or reads the live state.
"""
import pytest

from claude_session import cli


def _refused(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.main(list(argv))
    assert e.value.code == 2
    return " ".join(capsys.readouterr().err.split())


def test_the_refusal_names_the_abbreviation_not_the_command(capsys, tmp_path):
    err = _refused(capsys, "gate", "run", str(tmp_path), "--light", "--wa", "600", "--", "true")
    assert "ambiguous option: --wa could match" in err, err
    assert "true could match" not in err, err


def test_a_line_with_no_double_dash_names_the_abbreviation(capsys, tmp_path):
    """sw9b review 1 B1: with no `--`, 3.12.7 named `true`, a word the caller gave too."""
    err = _refused(capsys, "gate", "run", str(tmp_path), "--wa", "600", "true")
    assert "ambiguous option: --wa could match" in err, err
    assert "true could match" not in err, err


@pytest.mark.parametrize("given, named", [
    (["r", "--wa", "600", "true"], "true"),
    (["true", "--light", "--wa", "600", "--", "true"], "true"),
    (["r", "--light", "--wa", "600", "--", "600"], "600"),
    (["r", "--wa", "6", "--", "--w"], "--w"),            # sw9b review 2 F1
    (["r", "--wa", "6", "--", "ls", "--w"], "--w"),
])
def test_a_given_word_that_is_no_abbreviation_is_replaced(given, named):
    """sw9b review 1 B1: the three lines of its repro, as 3.12.7 words them, on any runtime."""
    msg = f"ambiguous option: {named} could match --wall, --wait"
    got = cli._ambiguous_named(given, msg)
    assert got == "ambiguous option: --wa could match --wall, --wait", got


def test_a_command_word_after_the_double_dash_is_never_named(capsys, tmp_path):
    """sw9b review 2 F1: 3.12.7 named `--w`, the command's last word, after `--`."""
    err = _refused(capsys, "gate", "run", str(tmp_path), "--wa", "600", "--", "ls", "--w")
    assert "ambiguous option: --wa could match" in err, err
    assert "--w could match" not in err, err


def test_a_message_that_names_a_given_word_is_kept():
    msg = "ambiguous option: --wa could match --wall, --wait"
    assert cli._ambiguous_named(["r", "--wa", "6"], msg) == msg


def test_the_abbreviation_is_read_before_the_double_dash_only():
    msg = "ambiguous option: x could match --wall, --wait"
    assert cli._ambiguous_named(["r", "--", "--wa", "x"], msg) == msg
    got = cli._ambiguous_named(["r", "--wa=6", "--", "x"], msg)
    assert got == "ambiguous option: --wa could match --wall, --wait"


def test_any_other_message_is_kept():
    for msg in ("unrecognized arguments: --zz", "argument --wall: expected one argument"):
        assert cli._ambiguous_named(["--zz"], msg) == msg
