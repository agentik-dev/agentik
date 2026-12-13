"""Wish-list row n607 (mh1c-session-aliases review 2 N1): the push guard reads land's and
train's option operands by `_run_repo`'s rule, an abbreviation that names options with an
operand only, and holds land's and train's flags beside them, as the parsers have them.
Reads the parser and the guard's lists; writes nothing.
"""
import argparse

from claude_session import cli, lineguard


def _opts(verb, operand):
    p = cli.build_parser()
    for name in ("gate", verb):
        p = next(a for a in p._actions if isinstance(a, argparse._SubParsersAction)).choices[name]
    return {o for a in p._actions if a.option_strings and (a.nargs != 0) == operand
            for o in a.option_strings if o.startswith("--")}


def test_the_land_flags_are_the_parsers():
    assert set(lineguard._LAND_FLAGS) == _opts("land", False) | _opts("train", False)
    assert set(lineguard._LAND_TAKES) == _opts("land", True) == _opts("train", True)


def test_an_abbreviation_a_flag_shares_takes_no_operand(monkeypatch):
    monkeypatch.setattr(lineguard, "_LAND_FLAGS", ("--push", "--wait"), raising=False)
    assert not lineguard._takes("--wa")          # --wall or --wait: argparse's ambiguity
    assert lineguard._takes("--wal") and lineguard._takes("--wall")


def test_today_s_abbreviations_still_take_their_operand():
    for w in ("--se", "--session", "--wa", "--wall", "--ti", "--timeout"):
        assert lineguard._takes(w), w
    for w in ("--pu", "--in", "--wall=9", "--", "-w"):
        assert not lineguard._takes(w), w
