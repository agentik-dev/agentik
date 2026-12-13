"""Packet ux9-help-profiles: the top help lists the daily verbs and names no packet (R1), an
unknown verb gets the nearest one (R2), and the profile list opens with a header, lists starter
first and marks the shipped default and the user's apart (R3). Every case runs in the conftest's
temp HOME, or one of its own under tmp_path; none reads the live user file or state.
"""
import argparse
import json
import re

import pytest

from claude_session import cli

HIDDEN = ("mod", "admission", "measure", "describe", "heavy")
PACKET = re.compile(r"\bpacket [a-z0-9]")
# Review 1 B2: an id with no word "packet", such as `hw6 B1`; n592 (review 2 N1, N2): read
# anywhere in the text, not only inside parentheses, and a percentile such as `p50` or `P95`
# and a known word with a digit (`sha256`, `utf8`, `ipv4`, ...) are no id.
KNOWN_WORDS = r"(?i:sha\d+|utf\d+|ipv[46]|x86|md5|k8s|i18n|s3|h[23])"
BARE_ID = re.compile(r"\b(?![pP]\d+[a-z]?\b)(?!" + KNOWN_WORDS + r"\b)[A-Za-z]{1,4}\d+[a-z]?\b")


def _help(capsys, monkeypatch, *argv):
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as e:
        cli.main([*argv, "--help"])
    return e.value.code, capsys.readouterr().out


def _listed(text):
    """The verbs the top help's command list names, each the first word of its row."""
    rows = text.split("positional arguments:", 1)[1].split("\n\n", 1)[0].splitlines()
    return {r.split()[0] for r in rows[2:] if r.startswith("    ") and r.split()}


# ---- R1: the daily verbs, no packet id --------------------------------------------------

def test_r1_top_help_lists_no_internal_verb(capsys, monkeypatch):
    code, out = _help(capsys, monkeypatch)
    assert code == 0
    listed = _listed(out)
    assert {"start", "status", "run", "gate", "line", "profile", "machine"} <= listed
    for verb in HIDDEN + ("hook",):
        assert verb not in listed, verb
        assert not re.search(rf"\b{verb}\b", out), verb
    assert "packet " not in out


@pytest.mark.parametrize("verb", HIDDEN + ("hook",))
def test_r1_each_hidden_verb_keeps_its_help(capsys, monkeypatch, verb):
    code, out = _help(capsys, monkeypatch, verb)
    assert code == 0 and out.startswith("usage: agentik session " + verb)


def test_r1_line_lists_no_wait_and_wait_still_parses(capsys, monkeypatch):
    code, out = _help(capsys, monkeypatch, "line")
    assert code == 0 and not re.search(r"\bwait\b", out)
    args = cli.build_parser().parse_args(["line", "wait"])
    assert args.line_verb == "wait" and args.func is cli.cmd_line


def test_r1_no_help_text_names_a_packet(capsys, monkeypatch):
    parser = cli.build_parser()
    seen = []

    def walk(p):
        seen.append(p.format_help())
        for a in p._actions:
            if isinstance(a, argparse._SubParsersAction):
                for sp in a.choices.values():
                    walk(sp)
    monkeypatch.setenv("COLUMNS", "500")
    walk(parser)
    bad = [t.splitlines()[0] for t in seen if PACKET.search(t)]
    assert not bad, bad
    bare = [(t.splitlines()[0], m.group(0)) for t in seen for m in BARE_ID.finditer(t)]
    assert not bare, bare


def test_r1_the_bare_id_pattern_reads_an_id_and_no_percentile():
    assert BARE_ID.search("the job's cores (hw6 B1); else") is not None
    assert BARE_ID.search("the waits (p50, p95) of the last day") is None


@pytest.mark.parametrize("word", ["(sha256)", "(utf8)", "(UTF8)", "(ipv4)", "(x86)", "(md5)",
                                  "(k8s)", "(i18n)", "(e.g. s3)", "(h2 and h3)", "(P95)",
                                  "(p50s)"])
def test_n592_the_bare_id_pattern_passes_a_known_word(word):
    assert BARE_ID.search(word) is None, word


@pytest.mark.parametrize("text", ["names hw6 B1 here", "a cut, hw6; then", "see sw3."])
def test_n592_the_bare_id_pattern_reads_an_id_outside_parentheses(text):
    assert BARE_ID.search(text) is not None, text


def test_r1_describe_lists_no_hidden_verb_and_no_empty_summary(capsys):
    assert cli.main(["describe", "--json"]) == 0
    verbs = json.loads(capsys.readouterr().out)["verbs"]
    assert verbs and all(v["summary"] for v in verbs), [v["name"] for v in verbs
                                                        if not v["summary"]]
    assert not {v["name"] for v in verbs} & set(cli.HIDDEN_VERBS)


def test_r1_a_subverb_typo_names_no_hidden_subverb(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["line", "wiat"])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "invalid choice" in err
    assert "'send'" in err and "'close'" in err and not re.search(r"\bwait\b", err), err
    with pytest.raises(SystemExit):
        cli.main(["gate", "wiat"])              # a listed subverb named wait stays named
    assert "'wait'" in capsys.readouterr().err


# ---- R2: a typo gets the nearest verb ---------------------------------------------------

def test_r2_typo_names_the_nearest_verb(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["statsu"])
    got = capsys.readouterr()
    assert e.value.code == 2
    assert got.err.splitlines()[-1] == "  fix         agentik session status"
    assert "invalid choice" not in got.err and "choose from" not in got.err


def test_r2_a_word_near_nothing_names_no_verb(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["zzqqxx"])
    got = capsys.readouterr()
    assert e.value.code == 2
    assert got.err.splitlines()[-1] == "  fix         agentik session --help"
    assert "choose from" not in got.err


def test_r2_the_nearest_is_never_a_hidden_verb():
    assert cli._nearest_verb("mood") != "mod"
    assert cli._nearest_verb("heavyy") is None
    assert cli._nearest_verb("gat") == "gate"


# ---- R3: the profile list ---------------------------------------------------------------

def _rows(capsys):
    assert cli.cmd_profile(argparse.Namespace(name=None)) == 0
    return capsys.readouterr().out.splitlines()


def test_r3_header_first_then_starter(capsys):
    rows = _rows(capsys)
    assert rows[0].split() == ["profile", "model", "effort", "helpers", "posture", "description"]
    assert rows[1].split()[0] == "starter"
    assert not any("everyday default" in r.lower() for r in rows)


def test_r3_header_words_stand_over_their_columns(capsys):
    rows = _rows(capsys)
    head, frontier = rows[0], next(r for r in rows if r.startswith("frontier "))
    for word, cell in (("model", "opus"), ("effort", "high"), ("helpers", "build="),
                       ("posture", "signal")):
        assert frontier.index(cell, len("frontier")) == head.index(word), word


def test_r3_shipped_and_user_default_marked_apart(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    rows = _rows(capsys)
    assert [r.split()[0] for r in rows if "(" in r and r.endswith(")")
            and (cli.SHIPPED_MARK in r or cli.USER_MARK in r)] == ["starter"]
    assert rows[1].endswith(" (shipped default)")
    user = tmp_path / "home" / ".claude" / "agentik" / "profiles.yaml"
    user.parent.mkdir(parents=True)
    user.write_text("defaults:\n  profile: frontier\n")
    rows = _rows(capsys)
    assert rows[1].endswith(" (shipped default)")
    assert [r.split()[0] for r in rows if r.endswith(" (your default)")] == ["frontier"]
    user.write_text("defaults:\n  profile: starter\n")
    rows = _rows(capsys)
    assert rows[1].endswith(" (shipped default, your default)")
    assert sum(cli.USER_MARK in r for r in rows) == 1
