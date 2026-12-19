"""Wish-list row n239: `unattended.unbounded` refuses a make line held in a tool's own option
that runs its text (`agentik session commit --check "make check"`), behind a runner too; a
tool's option that holds no make, and a make word in another tool's option, keep today's result.
"""
from claude_session.unattended import unbounded

REFUSED = [
    'agentik session commit --check "make check" --message-file m.txt a.py',
    'agentik-session commit --check "make check" a.py',
    'claude-session commit --check "make check" a.py',
    'agentik-session commit --check="make check" a.py',
    '/opt/x/bin/agentik session commit --check "gmake -j2 test" a.py',
    'xargs agentik session commit --check "make check"',
    'timeout 60 agentik session commit --check "make check" a.py',
    "agentik session commit --check \"sh -c 'make lint'\" a.py",
    'cd sub && agentik session commit --message-file m --check "make check" a b',
]

PASSED = [
    'agentik session commit --check "scripts/bounded --wall 60 -- true" a.py',
    'agentik session commit --check "python3 -m pytest -q" --message-file m a.py',
    'agentik session status',
    'printf "%s" "make check"',
    'grep -n "make check" Makefile',
]


def test_option_make_refused():
    for line in REFUSED:
        why = unbounded(line)
        assert why, line
        assert "make" in why, (line, why)


def test_option_without_make_passes():
    for line in PASSED:
        assert unbounded(line) == "", line


# Fix 1 (review 1 F1): the commit verb's parser takes any unambiguous prefix of `--check`, so
# the reader takes the value the parser takes, not the literal spelling.
ABBREVIATED = [
    'agentik session commit --che "make check" --message-file m x',
    'agentik session commit --chec="make check" --message-file m x',
    'agentik-session commit --c "make check" x',
    'agentik session commit --message-file m --check "true" --ch "make check" x',
]

# Fix 1 (review 1 F2): this Mac's file system is case-insensitive, so the tool's name in
# another case runs the same launcher.
CASED = [
    'Agentik session commit --check "make check" --message-file m x',
    'AGENTIK-SESSION commit --check "make check" --message-file m x',
    'Claude-Session commit --check "make check" --message-file m x',
    '/opt/x/bin/AGENTIK session commit --chec "make check" x',
]


def test_abbreviated_check_refused():
    for line in ABBREVIATED:
        why = unbounded(line)
        assert why and "make" in why, (line, why)


def test_tool_name_case_blind():
    for line in CASED:
        why = unbounded(line)
        assert why and "make" in why, (line, why)


def test_mirror_holds_commit_parser():
    """The reader's copy of commit's options is the CLI parser's own."""
    from claude_session import cli, unattended
    act = cli.build_parser()._subparsers._group_actions[0]
    real = sorted(s for a in act.choices["commit"]._actions for s in a.option_strings
                  if s not in ("-h", "--help"))
    assert sorted(unattended._COMMIT_OPTIONS) == real
    assert _mirror_differs(act.choices["commit"]) == []


def _mirror_differs(commit):
    """n618: where commit's parser and the reader's copy differ beyond the strings: each value
    option is a plain store of one operand, each flag pair one store_true. `required` is not
    compared: the copy reads a line the verb would refuse for a missing option as well."""
    import argparse
    from claude_session import unattended
    flags = {f: pair for pair in unattended._COMMIT_FLAGS for f in pair}
    out = []
    for a in commit._actions:
        strings = [s for s in a.option_strings if s not in ("-h", "--help")]
        if not strings:
            continue
        if strings[0] in unattended._COMMIT_VALUES:
            want = (argparse._StoreAction, None, (strings[0],))
        else:
            want = (argparse._StoreTrueAction, 0, flags.get(strings[0]))
        got = (type(a), a.nargs, tuple(a.option_strings))
        if got != want:
            out.append((strings[0], got, want))
    return out


def test_mirror_reads_each_action_not_its_strings_only():
    """n618: `--check` as `action="append"`, or a flag that takes an operand, is a difference."""
    import argparse
    from claude_session import cli
    act = cli.build_parser()._subparsers._group_actions[0]
    commit = act.choices["commit"]
    real = next(a for a in commit._actions if "--check" in a.option_strings)
    mutant = argparse.ArgumentParser(add_help=False)
    for a in commit._actions:
        if not a.option_strings or a.option_strings == ["-h", "--help"]:
            continue
        if a is real:
            mutant.add_argument("--check", action="append")
        elif a.nargs == 0:
            mutant.add_argument(*a.option_strings, action="store_true")
        else:
            mutant.add_argument(*a.option_strings)
    assert [d[0] for d in _mirror_differs(mutant)] == ["--check"]


# Fix 2 (review 2 F1): a malformed `--check` the reader cannot parse reads as main read it
# (no make, ""), never an exception; on 3.9 argparse once handed `--check=--` back as a list.
MALFORMED = [
    "agentik session commit --check=-- --message-file m x",
    "agentik session commit --che=-- --message-file m x",
    "agentik session commit --check= --message-file m x",
    "agentik session commit --message-file m x --check",
    "agentik session commit --check",
    "agentik session commit --check --",
    "agentik-session commit --check=-- x",
    "agentik session commit --check -- -- x",
]


def test_malformed_check_reads_as_main():
    for line in MALFORMED:
        assert unbounded(line) == "", line


def test_malformed_check_value():
    """The reader takes a lone `--` as `--check`'s value, as the CLI's parser takes it."""
    from claude_session import unattended
    assert unattended._commit_check(["--check=--", "x"]) == "--"
    assert unattended._commit_check(["--check"]) is None


# Row s3-commit-job-survives-exit R18: `--in-job DIR` is read as any value option of the verb.
IN_JOB = [
    'agentik session commit --in-job d --check "make check" --message-file m x',
    'agentik session commit --in-job=d --check "make check" --message-file m x',
    'agentik session commit --in d --che "make check" x',
    'agentik session commit --check "make check" x --in-job d',
    # its operand missing: the verb's parser refuses the line, and the guard still does
    'agentik session commit --in-job --check "make check" x',
    'agentik session commit --in --chec="make check" x',
    'agentik session commit --check "make check" x --in-job',
]


def test_in_job_hides_no_make():
    for line in IN_JOB:
        why = unbounded(line)
        assert why and "make" in why, (line, why)
    assert unbounded('agentik session commit --in-job d --check "true" x') == ""


def test_in_job_takes_an_operand():
    """The reader refuses what the verb's parser refuses: `--in-job` with no folder."""
    from claude_session import unattended
    assert unattended._commit_check(["--in-job", "d", "--check", "true", "x"]) == "true"
    assert unattended._commit_check(["--in-job", "--check", "true", "x"]) is None
    assert unattended._commit_check(["--check", "true", "x", "--in"]) is None
