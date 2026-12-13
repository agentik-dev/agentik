"""Wish-list row n592 (ux9 review 2 B1, N3): a verb typo's `choose from` list keeps the
metavar's order, and argparse's own `maybe you meant` (on by default from 3.15) never names a
verb help leaves out. Every case runs in the conftest's temp HOME.
"""
import re

import pytest

from claude_session import cli


def _sub(parser, *path):
    for word in path:
        act = parser._subparsers._group_actions[0]
        parser = act.choices[word]
    return parser


def _typo(capsys, *argv):
    with pytest.raises(SystemExit) as e:
        cli.main(list(argv))
    assert e.value.code == 2
    return capsys.readouterr().err


def test_n3_choose_from_keeps_the_metavar_order(capsys):
    err = _typo(capsys, "gate", "wiat")
    listed = re.search(r"choose from ([^)]*)\)", err.replace("\n", " ")).group(1)
    names = re.findall(r"'([\w-]+)'", listed)
    act = _sub(cli.build_parser(), "gate")._subparsers._group_actions[0]
    order = [n for n in act.metavar.split("|") if n in {a.dest for a in act._choices_actions}]
    assert names == order, (names, order)


def test_b1_a_suggestion_of_a_hidden_subverb_is_dropped():
    line = _sub(cli.build_parser(), "line")
    message = ("argument send|list|show|close: invalid choice: 'wiat', maybe you meant "
               "'wait'? (choose from 'send', 'list', 'show', 'close', 'wait')")
    got = cli._listed_choices(line, message)
    assert "maybe you meant" not in got and not re.search(r"\bwait\b", got), got
    assert got.startswith("argument send|list|show|close: invalid choice: 'wiat' (choose from")


def test_b1_a_suggestion_of_a_listed_subverb_stays():
    line = _sub(cli.build_parser(), "line")
    message = ("argument send|list|show|close: invalid choice: 'sned', maybe you meant "
               "'send'? (choose from 'send', 'list', 'show', 'close', 'wait')")
    got = cli._listed_choices(line, message)
    assert ", maybe you meant 'send'? (choose from 'send'" in got, got


def test_b1_on_a_runtime_that_suggests_no_hidden_subverb_is_named(capsys):
    parser = cli.build_parser()
    line = _sub(parser, "line")
    line.suggest_on_error = True                # read from 3.14 on, ignored before
    with pytest.raises(SystemExit):
        parser.parse_args(["line", "wiat"])
    err = capsys.readouterr().err
    assert "invalid choice" in err and not re.search(r"\bwait\b", err), err
