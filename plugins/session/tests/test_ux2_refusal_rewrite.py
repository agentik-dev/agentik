"""ux2-refusal-rewrite: the rm and git-init refusals print the line rewritten (R1 to R3); a
variable the line set to a fixed value, and a cd into a folder the line made, pass (R4, R5:
entry 11 as amended on 2026-12-03).

Every case is a payload through `hooks.pre_tool_use` under a temp home H: A is `H/a`, a checkout;
P is `H/plain`, no checkout. S, T, X, A, B, U and OTHER are variables no test sets.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from claude_session import hooks, resolver  # noqa: E402

HEAD = "agentik-session: refused by"


@pytest.fixture
def box(tmp_path, monkeypatch):
    class B:
        pass
    b = B()
    h = Path(os.path.realpath(tmp_path)) / "h"
    (h / ".claude").mkdir(parents=True)
    b.env = {"HOME": str(h), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    b.a = h / "a"
    (b.a / ".git").mkdir(parents=True)
    b.p = h / "plain"
    b.p.mkdir()
    return b


def _answer(b, command, cwd):
    p = {"session_id": "s1", "transcript_path": "/t.jsonl", "hook_event_name": "PreToolUse",
         "tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": "toolu_1",
         "cwd": str(cwd)}
    out = hooks.pre_tool_use(p, b.env)
    assert '"ask"' not in json.dumps(out)
    h = out.get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


def _refused(b, command, cwd):
    d, reason = _answer(b, command, cwd)
    assert d == "deny" and reason.startswith(HEAD), (command, reason)
    return reason


def _passed(b, command, cwd):
    d, reason = _answer(b, command, cwd)
    assert d is None, (command, reason)


# (the line, its rm as written, the rewrite the refusal prints)
R1_CORPUS = [
    ("S=$(mktemp -d); rm -rf $S/scratch/x", "rm -rf $S/scratch/x", 'rm -rf "${S:?}/scratch/x"'),
    ("for d in a b; do rm -rf \"$d\"; done", 'rm -rf "$d"', 'rm -rf "${d:?}"'),
    ("rm -rf $S/scratch/x", "rm -rf $S/scratch/x", 'rm -rf "${S:?}/scratch/x"'),
    ("rm -rf $A/$B", "rm -rf $A/$B", 'rm -rf "${A:?}/${B:?}"'),
    ('rm -rf $A "$B"/y', 'rm -rf $A "$B"/y', 'rm -rf "${A:?}" "${B:?}"/y'),
    ('rm -rf "$S/scratch/x"', 'rm -rf "$S/scratch/x"', 'rm -rf "${S:?}/scratch/x"'),
    ('rm -rf "$S"/x', 'rm -rf "$S"/x', 'rm -rf "${S:?}"/x'),
    ("rm -rf ${S}/x", "rm -rf ${S}/x", 'rm -rf "${S:?}/x"'),
    ('rm -rf "${T:?}" $U', 'rm -rf "${T:?}" $U', 'rm -rf "${T:?}" "${U:?}"'),
    ("rm -rf $S/*.log", "rm -rf $S/*.log", 'rm -rf "${S:?}"/*.log'),
    ('rm -r -- "$T"', 'rm -r -- "$T"', 'rm -r -- "${T:?}"'),
    ("cd /tmp && rm -rf $S/my\\ dir", "rm -rf $S/my\\ dir", 'rm -rf "${S:?}"/my\\ dir'),
]


def test_r1_each_refusal_holds_its_rewrite_and_the_rewrite_passes(box):
    for line, rm, fix in R1_CORPUS:
        reason = _refused(box, line, box.p)
        assert f"`{fix}`" in reason, (line, reason)
        _passed(box, fix, box.p)
        _passed(box, line.replace(rm, fix), box.p)


def test_r1_a_word_with_no_name_to_guard_keeps_the_generic_example(box):
    reason = _refused(box, 'rm -rf "$(mktemp -d)"/x', box.p)
    assert 'rm -rf "${T:?}"' in reason, reason


def test_r2_the_refusal_names_the_path_an_empty_variable_leaves(box):
    reason = _refused(box, "rm -rf $X/sub", box.p)
    assert "`/sub`" in reason and "absolute" in reason, reason
    assert "where the shell stands" not in reason, reason
    reason = _refused(box, "rm -rf $S/scratch/x build/$T", box.p)
    assert "`/scratch/x`" in reason, reason
    assert "where the shell stands" not in _refused(box, "rm -rf $T", box.p)


def test_r3_cd_then_git_init_gets_the_line_s_own_path(box):
    reason = _refused(box, 'cd "$T/copy" && git init', box.a)
    assert '`git -C "${T:?}/copy" init -q`' in reason, reason
    _passed(box, 'git -C "${T:?}/copy" init -q', box.a)
    reason = _refused(box, "cd /tmp/ux2 && git init -b main", box.a)
    assert '`git -C "/tmp/ux2" init -q -b main`' in reason, reason
    _passed(box, 'git -C "/tmp/ux2" init -q -b main', box.a)
    assert "git -C <folder> init" in _refused(box, "git init", box.a)


R4_FIXED = ["S=/some/path; rm -rf $S/old", "S=/a && rm -rf $S/old",
            "S=/a; for d in x y; do rm -rf $S/$d; done; echo"]
R4_REFUSED = ["export S=/a; rm -rf $S/old", "S=~/x; rm -rf $S/old", "S=/a; S=/b; rm -rf $S/old",
              "S=$(pwd); rm -rf $S/old", "S=$OTHER; rm -rf $S/old", "rm -rf $S/old",
              "for S in a b; do rm -rf $S/old; done", "S=; rm -rf $S/old",
              'S=""; rm -rf $S/old', "rm -rf $S/old; S=/a", "(S=/a); rm -rf $S/old",
              "S=/a rm -rf $S/old", "S=/a; bash -c 'rm -rf $S/old'",
              "S=/a; S=$(pwd); rm -rf $S/old", "if true; then S=/a; fi; rm -rf $S/old",
              "S=`pwd`; rm -rf $S/old", "read S; rm -rf $S/old",
              "S=/a; unset S; rm -rf $S/old", 'S=/a; eval "$X"; rm -rf $S/old',
              "S=/a; . ./env.sh; rm -rf $S/old", "S=/a; source env.sh; rm -rf $S/old"]


def test_r4_a_variable_the_line_set_to_a_fixed_value_passes(box):
    for line in R4_FIXED[:-1]:
        _passed(box, line, box.p)
    reason = _refused(box, R4_FIXED[-1], box.p)          # the loop variable d is still refused
    assert '`rm -rf "${S:?}/${d:?}"`' in reason, reason  # hardening: a loop is no allowed shape
    _passed(box, 'S="/a b" && rm -rf "$S"/x', box.p)     # review 3 F3: the owner's example
    for line in R4_REFUSED:
        reason = _refused(box, line, box.p)
        assert '`rm -rf "${S:?}/old"`' in reason, (line, reason)


R5_PASSED = ["mkdir new && cd new && git init", "mkdir -p new && cd new && git init -q"]
R5_REFUSED = [('mkdir -p "$T/x" && cd "$T/x" && git init', "${T:?}/x"),
              ("mkdir -p new/ && cd new && git init -q", "new"),
              ("cd elsewhere && git init", "elsewhere"),
              ("mkdir new && cd other && git init", "other"),
              ("mkdir new && cd new && cd .. && git init", ".."),
              ("(mkdir new && cd new) && git init", "new"),
              ("mkdir new | cd new && git init", "new"),
              ("cd new && mkdir new && git init", "new"),
              ("mkdir -p . && cd . && git init", "."),
              ("mkdir -p x/.. && cd x/.. && git init", "x/.."),
              ("mkdir -p ./ && cd ./ && git init", "./")]


def test_r5_a_cd_into_a_folder_the_line_made_is_trusted_for_git_init(box):
    for line in R5_PASSED:
        _passed(box, line, box.a)
    for line, word in R5_REFUSED:
        reason = _refused(box, line, box.a)
        if word in (".", "x/..", "./"):     # lg-rewrite-edges R2: where the shell stands
            assert '`git -C "' not in reason and "git -C <folder> init" in reason, (line, reason)
            continue
        assert f'`git -C "{word}" init -q`' in reason, (line, reason)
    reason = _refused(box, "mkdir new && cd new && git init ..", box.a)
    assert '`git -C "new" init -q ..`' in reason, reason
    reason = _refused(box, "mkdir new && cd new && git init -b main --template=t", box.a)
    assert '`git -C "new" init -q -b main --template=t`' in reason, reason
    reason = _refused(box, "mkdir new && cd new && git config user.name x", box.a)
    assert "identity rule" in reason, reason


# ---- fix round 1 of review 1: F1 to F9, each red at 4dee3b64 ----------------------------------

F1_REFUSED = ["false && S=/a; rm -rf $S/x", "test -d /nope && S=/a; rm -rf $S/x",
              "true || S=/a; rm -rf $S/x", '[ -n "$X" ] && S=/a; rm -rf $S/x',
              "case $X in y) S=/a;; esac; rm -rf $S/x",
              "case $X in y) true; S=/a;; esac; rm -rf $S/x",
              "false && { S=/a; }; rm -rf $S/x", "while false; do S=/a; done; rm -rf $S/x",
              "for i in; do S=/a; done; rm -rf $S/x"]
F1_REFUSED += ["false && echo; S=/a; rm -rf $S/x", "S=/a\nrm -rf $S/x",    # hardening
               "true || echo; S=/a; rm -rf $S/x"]
F1_PASSED = ["S=/a && rm -rf $S/x"]


def test_fix_f1_an_assignment_that_may_not_run_is_no_fixed_one(box):
    for line in F1_REFUSED:
        reason = _refused(box, line, box.p)
        assert '`rm -rf "${S:?}/x"`' in reason, (line, reason)
    for line in F1_PASSED:
        _passed(box, line, box.p)


F2_REFUSED = ['S=/a; "unset" S; rm -rf $S/x', "S=/a; 'eval' \"$X\"; rm -rf $S/x",
              "S=/a; u=unset; $u S; rm -rf $S/x", "S=/a; command unset S; rm -rf $S/x",
              "S=/a; builtin unset S; rm -rf $S/x", "S=/a; \\unset S; rm -rf $S/x",
              "S=/a; un''set S; rm -rf $S/x", 'S=/a; "$u" S; rm -rf $S/x',
              "S=/a; `echo unset` S; rm -rf $S/x", "S=/a; $(echo unset) S; rm -rf $S/x",
              "S=/a; command . ./env.sh; rm -rf $S/x", "S=/a; builtin source e; rm -rf $S/x"]


def test_fix_f2_a_quoted_or_computed_unset_empties_a_fixed_variable(box):
    for line in F2_REFUSED:
        reason = _refused(box, line, box.p)
        assert '`rm -rf "${S:?}/x"`' in reason, (line, reason)
    _passed(box, "S=/a; echo unset; rm -rf $S/x", box.p)


F3_REFUSED = ["declare -n S=OTHER; rm -rf $S/x", "S=/a; local -n S=OTHER; rm -rf $S/x",
              "typeset -n S=OTHER; rm -rf $S/x", "readonly -a S=/a; rm -rf $S/x",
              "declare -i S=/a; rm -rf $S/x", "declare -xn S=OTHER; rm -rf $S/x",
              "S=/a; local S; rm -rf $S/x", "S=/a; typeset -n S; rm -rf $S/x"]
F3_REFUSED += ["declare -x S=/a; rm -rf $S/x", "readonly -r S=/a; rm -rf $S/x",  # hardening
               "local S=/a; rm -rf $S/x", "export -n S=/a; rm -rf $S/x"]
F3_PASSED = []


def test_fix_f3_a_declaration_flag_but_x_or_r_makes_no_fixed_value(box):
    for line in F3_REFUSED:
        reason = _refused(box, line, box.p)
        assert '`rm -rf "${S:?}/x"`' in reason, (line, reason)
    for line in F3_PASSED:
        _passed(box, line, box.p)


F4_REFUSED = ['S=" "; rm -rf $S/x', "S='  '; rm -rf $S/x", "S='\t'; rm -rf $S/x",
              'S=" " && rm -rf $S/x']


def test_fix_f4_a_value_of_blanks_counts_as_empty(box):
    for line in F4_REFUSED:
        reason = _refused(box, line, box.p)
        assert '`rm -rf "${S:?}/x"`' in reason, (line, reason)


F5_REFUSED = [("false && mkdir new; cd new && git init", "new"),
              ("for i in; do mkdir new; done; cd new && git init", "new"),
              ("mkdir new; cd new && git init", "new"),
              ("mkdir -m new x; cd new && git init", "new"),
              ("mkdir -m new x && cd new && git init", "new"),
              ("mkdir -pm new x && cd new && git init", "new"),
              ("mkdir --mode new x && cd new && git init", "new"),
              ("mkdir new && cd new && git init; git init", "new"),
              ("mkdir new && cd new; git init", "new"),
              ("mkdir new || cd new && git init", "new"),
              ("false && mkdir new && cd new && git init", "new"),
              ("if true; then mkdir new && cd new && git init; fi", "new"),
              ("mkdir new && true && cd new && git init", "new"),
              ("mkdir new && cd new && true && git init", "new")]
F5_REFUSED += [("true; mkdir new && cd new && git init", "new"),                # hardening
               ("mkdir -m 755 new && cd new && git init", "new"),
               ("mkdir -pm755 new && cd new && git init", "new"),
               ("echo a\nmkdir -- new && cd new && git init", "new")]
F5_PASSED = []


def test_fix_f5_r5_trusts_only_an_unbroken_and_chain_from_mkdir_to_git_init(box):
    for line, word in F5_REFUSED:
        reason = _refused(box, line, box.a)
        assert f'`git -C "{word}" init -q`' in reason, (line, reason)
    for line in F5_PASSED:
        _passed(box, line, box.a)
    for line in ('mkdir -p "$T"; cd "$T" && git init', "mkdir -p $d; cd $d && git init"):
        _refused(box, line, box.a)


F6_REFUSED = ["T=/tmp/q; mkdir -p $T/sub && T=$PWD && cd $T/sub && git init",
              "T=/tmp/q; mkdir -p $T/sub; T=.; cd $T/sub && git init",
              "mkdir -p $T/sub && T=. cd $T/sub && git init",
              "T=. mkdir -p $T/sub && cd $T/sub && git init",
              "mkdir -p $T/sub && read T && cd $T/sub && git init",
              "mkdir -p $T/sub && unset T && cd $T/sub && git init"]


def test_fix_f6_a_cd_word_s_variable_set_again_after_the_mkdir_is_not_trusted(box):
    for line in F6_REFUSED:
        reason = _refused(box, line, box.a)
        assert "init rule" in reason, (line, reason)
    _refused(box, "mkdir -p $T/sub && cd $T/sub && git init", box.a)    # hardening: a variable


# (the line, the rewrite the refusal prints): quotes and escapes kept, each bare name in place
F7_CORPUS = [('rm -rf "$S/*.log"', 'rm -rf "${S:?}/*.log"'),
             ("rm -rf \"$S\"/'*'", "rm -rf \"${S:?}\"/'*'"),
             ("rm -rf $S/a\\ b/*.log", 'rm -rf "${S:?}"/a\\ b/*.log'),
             ("rm -rf \"$S\"/'it''s' -- x", "rm -rf \"${S:?}\"/'it''s' -- x"),
             ("rm -rf \"$S/a b\" 2>/dev/null", 'rm -rf "${S:?}/a b"'),
             ("S=$(mktemp -d); rm -rf \"$S\"/'*.log'", "rm -rf \"${S:?}\"/'*.log'"),
             ("bash -c 'rm -rf \"$S\"/a\\ b'", 'rm -rf "${S:?}"/a\\ b')]


def test_fix_f7_the_rewrite_keeps_the_line_s_quotes_and_escapes(box):
    for line, fix in F7_CORPUS:
        reason = _refused(box, line, box.p)
        assert f"`{fix}`" in reason, (line, reason)
    for line, fix in F7_CORPUS:                           # review 2 F9: every entry
        _passed(box, fix, box.p)
    reason = _refused(box, "rm -rf '$S'/x", box.p)        # a literal: no rewrite, the example
    assert 'rm -rf "${T:?}"' in reason, reason


F8_CORPUS = [("rm -rf $S/{a,b}", 'rm -rf "${S:?}"/{a,b}'),
             ('S=/a; rm -rf "$S"/x $T/{p,q}', 'rm -rf "${S:?}"/x "${T:?}"/{p,q}'),
             ("rm -rf $S/{1..3}", 'rm -rf "${S:?}"/{1..3}'),
             ("rm -rf ${S}{a,b}", 'rm -rf "${S:?}"{a,b}')]


def test_fix_f8_a_brace_list_stays_unquoted_and_only_its_variables_are_quoted(box):
    from claude_session import lineguard
    for line, fix in F8_CORPUS:
        reason = _refused(box, line, box.p)
        assert f"`{fix}`" in reason, (line, reason)
        _passed(box, line[:line.index("rm ")] + fix, box.p)
    assert lineguard._guard("$S/{a,b}", set()) == '"${S:?}"/{a,b}'
    assert lineguard._guard("$S/{1..3}", set()) == '"${S:?}"/{1..3}'
    assert lineguard._guard("$S/{a}", set()) == '"${S:?}/{a}"'


F9_CORPUS = [("cd $T && git init", 'git -C "${T:?}" init -q'),
             ('cd "$T/copy" && git init', 'git -C "${T:?}/copy" init -q'),
             ("cd $T/'a b' && git init -b main", "git -C \"${T:?}\"/'a b' init -q -b main"),
             ("cd 'a $T' && git init", "git -C 'a $T' init -q"),
             ("cd ${T}/x && git init", 'git -C "${T:?}/x" init -q')]


def test_fix_f9_the_init_rewrite_guards_the_cd_word_s_variables(box):
    for line, fix in F9_CORPUS:
        reason = _refused(box, line, box.a)
        assert f"`{fix}`" in reason, (line, reason)
        _passed(box, fix, box.a)
    reason = _refused(box, "cd $(mktemp -d) && git init", box.a)
    assert "git -C <folder> init" in reason, reason


# ---- the hardening round of review 2: R4 and R5 as allowlists, each red at 002e4ada -------------

ALLOW_R4 = ["S=/tmp/x; rm -rf $S/old", "S=/a/b && mkdir -p $S/c && rm -rf ${S}/c",
            "S='/a/b'; cd /tmp && echo go; rm -rf -- $S/c ${S}/d.log",
            "S=/a/b; git -C $S status && test -d $S/c && rm -rf $S/c",
            "S=/a/b; [ -d $S/c ] && touch $S/c/x; rm -rf $S/c"]
# one character off the shape: each judged as main judges it, refused with R1's rewrite
NEAR_R4 = ["S=/tmp/../x; rm -rf $S/old", "S=/tmp/x; rm -rf $S/../old", "S=~/x; rm -rf $S/old",
           "S=/tmp/x || rm -rf $S/old",
           "S=/tmp/x\nrm -rf $S/old", "S=/tmp/x; S=/y; rm -rf $S/old", "S=/; rm -rf $S/old",
           "S=//; rm -rf $S/old", "S=tmp/x; rm -rf $S/old", "S=/tmp/x; rm -rf $S/ol*",
           "S=/tmp/x; echo S=y; rm -rf $S/old", "S=/tmp/x; true; rm -rf $S/old",
           "x=1; S=/tmp/x; rm -rf $S/old", "S=/tmp/x; rm -rf $S/old; echo",
           "S=/tmp/x; rm -rf $S/old >/dev/null", "S=/tmp/x& rm -rf $S/old",
           "S=/tmp/x; rm -rf $S/old #", "S=/tmp/x; echo $(unset S); rm -rf $S/old",
           "S=/tmp/x; rm -rf $S/ol\\d", "S=/tmp/x; X=1 echo; rm -rf $S/old",
           "S=/tmp/x;\nrm -rf $S/old", "S=/tmp/x; rm -rf $S", "S=/tmp/x; rm -rf $S/",
           "S=/a'b'; rm -rf $S/old", "S=/tmp/x; mkdir -p $S || rm -rf $S/old"]
SPECIAL_R4 = ["IFS=/a; rm -rf $IFS/x", "SECONDS=/a; rm -rf $SECONDS/x",
              "RANDOM=/a; rm -rf $RANDOM/x", "path=/a; rm -rf $path/x", "_=/a; rm -rf $_/x"]
# review 2's repros of R4, F1 to F5: each passed at 002e4ada
REVIEW2_R4 = ["false &&\nS=/a; rm -rf $S/x", "true ||\nS=/a; rm -rf $S/x",
              "false && # c\nS=/a; rm -rf $S/x", "false &&\\\nS=/a; rm -rf $S/x",
              "[ -d /nope ] &&\nS=/a\nrm -rf $S/x", "local S=/a; rm -rf $S/x",
              "S=/a; S[0]=; rm -rf $S/x", 'S=/a; S[0]=""; rm -rf $S/x',
              "S=/a; : ${S::=}; rm -rf $S/x", "S=/a; trap 'unset S' DEBUG; rm -rf $S/x",
              'S=/a; trap "S=" DEBUG; rm -rf $S/x', "S=/a; noglob unset S; rm -rf $S/x",
              "S=/a; nocorrect unset S; rm -rf $S/x", "S=/a; wait -p S; rm -rf $S/x"]


def test_allowlist_r4_the_one_shape_passes(box):
    for line in ALLOW_R4:
        _passed(box, line, box.p)


def test_allowlist_r4_a_near_miss_and_review_2_s_repros_are_refused(box):
    for line in NEAR_R4 + REVIEW2_R4:
        reason = _refused(box, line, box.p)
        assert "${S:?}" in reason or 'rm -rf "${T:?}"' in reason, (line, reason)
    for line in SPECIAL_R4:
        _refused(box, line, box.p)
    reason = _refused(box, "IFS=x; S=x; rm -rf $S/y", box.p)      # review 2 F5
    assert '`rm -rf "${S:?}/y"`' in reason, reason


ALLOW_R5 = ["mkdir new && cd new && git init", "mkdir -p a/b && cd a/b && git init -q",
            "mkdir -p n && cd n && git init && echo ok", "mkdir n-1.x && cd n-1.x && git init"]
NEAR_R5 = ["mkdir -p ../n && cd ../n && git init", "mkdir -p ~/n && cd ~/n && git init",
           'mkdir -p "n" && cd "n" && git init', "mkdir n && cd n || git init",
           "mkdir n || cd n && git init", "mkdir n && cd n && git init\ngit init",
           "mkdir n\ncd n && git init", "mkdir n && cd n/ && git init",
           "mkdir /tmp/n && cd /tmp/n && git init", "mkdir -p . && cd . && git init",
           "mkdir -p -m 700 n && cd n && git init", "mkdir n && cd n && git init -b main",
           "x=1; mkdir n && cd n && git init", "mkdir n && cd n && git init; git init",
           "mkdir n && cd n && git init --separate-git-dir ../x", " mkdir n && cd n && git  init q",
           "mkdir '[n]ew2' && cd [n]ew2 && git init", "mkdir --mod 700 x && cd 700 && git init",
           "mkdir -p sub && cd sub && git init"]
# review 2's repros of R5, F6 and F7, run from <checkout>/sub: each passed at 002e4ada
REVIEW2_R5 = ['mkdir -p "$PWD" && cd "$PWD" && git init', "mkdir -p ../sub && cd ../sub && git init",
              "mkdir -p ~ && cd ~ && git init", 'mkdir -p "$HOME" && cd "$HOME" && git init',
              "mkdir -p ~/x && cd ~/x && git init", "CDPATH=/tmp; mkdir new && cd new && git init",
              "eval 'function mkdir { :; }'; mkdir new && cd new && git init",
              "hash -p /usr/bin/true mkdir; mkdir new && cd new && git init",
              'T="a b"; mkdir "$T" && cd $T && git init']


def test_allowlist_r5_the_one_shape_passes(box):
    for line in ALLOW_R5:
        _passed(box, line, box.a)


def test_allowlist_r5_a_near_miss_and_review_2_s_repros_are_refused(box):
    (box.a / "sub").mkdir()
    for line in NEAR_R5:
        reason = _refused(box, line, box.a)
        assert "init rule" in reason, (line, reason)
    for line in REVIEW2_R5:
        reason = _refused(box, line, box.a / "sub")
        assert "init rule" in reason, (line, reason)


# review 2 F8 and F9: (the line, the rewrite the refusal prints), each fed back passes
REWRITES_2 = [("rm -rf ~root/$S", 'rm -rf ~root/"${S:?}"', "p"),
              ("rm -rf ~+/$S", 'rm -rf ~+/"${S:?}"', "p"),
              ("rm -rf ~/$S/x", 'rm -rf ~/"${S:?}/x"', "p"),
              ("cd ~bob/x && git init", 'git -C ~bob/"x" init -q', "a"),
              ("cd ~bob && git init", "git -C ~bob init -q", "a")]


def test_rewrites_of_review_2_keep_a_tilde_prefix_and_never_an_escaped_dollar(box):
    for line, fix, where in REWRITES_2:
        cwd = box.p if where == "p" else box.a
        reason = _refused(box, line, cwd)
        assert f"`{fix}`" in reason, (line, reason)
        _passed(box, fix, cwd)
    for line in ("rm -rf $S/a\\$b", 'rm -rf "$S/a\\$b"', "rm -rf $S/a\\`b"):
        reason = _refused(box, line, box.p)
        assert 'rm -rf "${T:?}"' in reason and "\\$b`" not in reason, (line, reason)
    reason = _refused(box, "cd $T/a\\$b && git init", box.a)
    assert "git -C <folder> init" in reason, reason


# review 3 F1: zsh's cd reads `+N`/`-N` as a stack entry and `-` as OLDPWD, so a W that starts
# with anything but a word character is not R5's shape
REVIEW3_R5 = ["mkdir +0 && cd +0 && git init", "mkdir -p +1 && cd +1 && git init",
              "mkdir -- -x && cd -- -x && git init", "mkdir -p - && cd - && git init",
              "mkdir .x && cd .x && git init", "mkdir @x && cd @x && git init",
              "mkdir -p -x && cd -x && git init",
              "mkdir -p ./n && cd ./n && git init && echo ok"]


def test_review3_f1_r5_s_folder_starts_with_a_word_character(box):
    (box.a / "sub").mkdir()
    for line in REVIEW3_R5:
        reason = _refused(box, line, box.a / "sub")
        assert "init rule" in reason, (line, reason)
    for line in ("mkdir new && cd new && git init", "mkdir _n && cd _n && git init",
                 "mkdir 0n && cd 0n && git init"):
        _passed(box, line, box.a / "sub")


# review 3 F2: under zsh `~$S` expands the name, then the tilde; a quoted rewrite would name a
# literal relative folder, so a `~` with no `~prefix/` gets the generic example
REVIEW3_TILDE = ["rm -rf ~$S/x", "rm -rf ~${S}/x", "rm -rf ~$S", 'rm -rf ~"$S"/x', "rm -rf ~$S/*.log"]


def test_review3_f2_a_tilde_before_a_variable_gets_the_generic_example(box):
    for line in REVIEW3_TILDE:
        reason = _refused(box, line, box.p)
        assert 'rm -rf "${T:?}"' in reason and "~" not in reason.split("Write", 1)[-1], (line, reason)
    reason = _refused(box, "cd ~$S/x && git init", box.a)
    assert "git -C <folder> init" in reason, reason


# review 3 F3: the owner's two examples of session answer 26 pass again, double-quoted forms only
ALLOW_F3_R4 = ['S="/a b" && rm -rf "$S"/x', 'S="/a b"; rm -rf "${S}/x"', 'S="/a b"; rm -rf "$S/x"',
               'S="/a b"; rm -rf "${S}"/x/y', 'S=/a; rm -rf "$S"', 'S="/tmp/x"; rm -rf $S/old',
               'S=/tmp/x; rm -rf "$S"/old', "S='/a/b'; mkdir -p \"$S/c\" && rm -rf \"$S/c\""]
NEAR_F3_R4 = ['S="$HOME"; rm -rf "$S"/x', 'S="/a"; S=/b; rm -rf "$S"/x', 'S="/a b"; rm -rf "$S"/../x',
              'S="/a b"; rm -rf "$S/../x"', 'S="/a b"; echo S=c; rm -rf "$S"/x',
              'S="/a b"; cd /tmp && S=/c; rm -rf "$S"/x', "S=\"/a b\"; rm -rf '$S'/x",
              'S="/a`pwd`"; rm -rf "$S"/x', 'S="/a b"; rm -rf $S/x', 'S="~/a"; rm -rf "$S"/x',
              'S="/a\\b"; rm -rf "$S"/x', 'S="/a b"; rm -rf "$S/"', 'S="/a b"; rm -rf "$S"/.',
              'S="/"; rm -rf "$S"/x', 'S="a b"; rm -rf "$S"/x', 'S="/a b"; rm -rf "$Sx"/y',
              'S="/a b"; rm -rf "${S}x"', 'S="/a b"; rm -rf "$S$T"', 'S="/a $T"; rm -rf "$S"/x',
              'S="/a b"; rm -rf "$S"/x*', 'IFS="/a"; rm -rf "$IFS"/x']


def test_review3_f3_r4_s_double_quoted_shape_passes_and_its_near_misses_are_refused(box):
    for line in ALLOW_F3_R4:
        _passed(box, line, box.p)
    for line in NEAR_F3_R4:
        _refused(box, line, box.p)


def test_review3_f3_r5_s_folder_under_a_name_the_line_set_passes(box):
    p = str(box.p)
    for line in (f'T={p}; mkdir -p "$T/x" && cd "$T/x" && git init',
                 f'T="{p}/a b" && mkdir -p "$T" && cd "$T" && git init -q',
                 f'T={p}; mkdir "${{T}}"/n && cd "${{T}}"/n && git init && echo ok'):
        _passed(box, line, box.a)
    (box.p / "old").mkdir()
    near = ['mkdir -p "$T/x" && cd "$T/x" && git init',
            f'T="$HOME"; mkdir -p "$T/x" && cd "$T/x" && git init',
            f'T={p}/old; mkdir -p "$T" && cd "$T" && git init',
            f'T={p}; mkdir -p "$T/old" && cd "$T/old" && git init',
            f'T={p}; mkdir -p "$T/x/.." && cd "$T/x/.." && git init',
            f'T={p}; mkdir -p "$T"/.. && cd "$T"/.. && git init',
            f'T={p}; mkdir -p "$T/x" && cd "$T"/x && git init',
            f"T={p}; mkdir -p '$T/x' && cd '$T/x' && git init",
            f'T={p}; T=/b; mkdir -p "$T/x" && cd "$T/x" && git init',
            f'T={p}; mkdir -p "$T/x" && T=/b && cd "$T/x" && git init',
            f'T="{p}`pwd`"; mkdir -p "$T/x" && cd "$T/x" && git init',
            f'HOME={p}; mkdir -p "$HOME/x" && cd "$HOME/x" && git init',
            f'CDPATH={p}; mkdir -p "$CDPATH/x" && cd "$CDPATH/x" && git init',
            f'T={p}; mkdir -p $T/x && cd $T/x && git init',
            f'T={p}; mkdir -p "$U/x" && cd "$U/x" && git init',
            f'T={p} || mkdir -p "$T/x" && cd "$T/x" && git init',
            f'T={p}; x=1; mkdir -p "$T/x" && cd "$T/x" && git init',
            f'T={p}; mkdir -p "$T/x" && cd "$T/x" && git init -b main']
    for line in near:
        reason = _refused(box, line, box.a)
        assert "init rule" in reason, (line, reason)


# review 4 F1: the words after `git init` take the same tilde guard as the cd word; under zsh
# `~$S/y` expands the name, then the tilde, so a quoted rewrite would name a literal folder
REVIEW4_TILDE = ["cd $X && git init ~$S/y", "cd $X && git init ~${S}/y", 'cd $X && git init ~"$S"/y',
                 "cd $X && git init -q ~$S"]


def test_review4_f1_a_tilde_before_a_variable_after_git_init_gets_the_generic_example(box):
    for line in REVIEW4_TILDE:
        reason = _refused(box, line, box.a)
        assert '"~$S/y"' not in reason and '"~${S:?}/y"' not in reason, (line, reason)
        assert "git -C <folder> init" in reason and "~" not in reason.split("Write", 1)[-1], (line, reason)
    reason = _refused(box, "cd $X && git init ~/y", box.a)       # a tilde prefix keeps its rewrite
    assert 'git -C "${X:?}" init -q ~/y' in reason, reason
