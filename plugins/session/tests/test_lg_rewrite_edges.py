"""lg-rewrite-edges: the line guard's rewrites and new-folder reading close ux2's leftovers
(session NICE n576, n578 to n581).

Every case is a payload through `hooks.pre_tool_use` under a temp home H: A is `H/a`, a checkout.
S and T are variables no test sets.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from claude_session import hooks, lineguard  # noqa: E402

HEAD = "agentik-session: refused by"
GENERIC = "git -C <folder> init"


@pytest.fixture
def a(tmp_path, monkeypatch):
    h = Path(os.path.realpath(tmp_path)) / "h"
    (h / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (h / "a" / ".git").mkdir(parents=True)
    env = {"HOME": str(h), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    return env, h / "a"


def _answer(a, command):
    env, cwd = a
    p = {"session_id": "s1", "transcript_path": "/t.jsonl", "hook_event_name": "PreToolUse",
         "tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": "toolu_1",
         "cwd": str(cwd)}
    h = hooks.pre_tool_use(p, env).get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


def _refused(a, command):
    d, reason = _answer(a, command)
    assert d == "deny" and reason.startswith(HEAD), (command, reason)
    return reason


def _passed(a, command):
    d, reason = _answer(a, command)
    assert d is None, (command, reason)


# R1 (n576): `--separate-git-dir`'s operand is a folder word, so `_made` is never consulted
R1_REFUSED = ["mkdir new && cd new && git init --separate-git-dir ../x",
              "mkdir new && cd new && git init --separate-git-dir=../x",
              "mkdir -p new && cd new && git init -q --separate-git-dir ../x"]


def test_r1_separate_git_dir_names_a_folder(a):
    for line in R1_REFUSED:
        _refused(a, line)
    assert not lineguard._no_folder(["--separate-git-dir", "../x"])
    assert not lineguard._no_folder(["--separate-git-dir=../x"])
    assert not lineguard._no_folder(["-q", "--separate-git-dir", "x"])


def test_r1_other_init_options_keep_their_reading(a):
    assert lineguard._no_folder(["-b", "main"])
    assert lineguard._no_folder(["--template", "t", "-q"])
    assert lineguard._no_folder(["--initial-branch=main"])
    assert '`git -C "new" init -q -b main`' in _refused(a, "mkdir new && cd new && git init -b main")
    _passed(a, "mkdir new && cd new && git init")


# R2 (n578): a cd word that is the folder the shell stands in, read lexically, gets no rewrite
R2_HERE = [".", "./", "./.", '"."', "'./'", ".//."]


def test_r2_a_cd_into_where_the_shell_stands_gets_the_generic_line(a):
    for w in R2_HERE:
        reason = _refused(a, f"cd {w} && git init")
        assert "`git -C \"" not in reason and "`git -C ." not in reason, (w, reason)
        assert GENERIC in reason, (w, reason)
    reason = _refused(a, "cd . && git init -b main")
    assert "`git -C \"" not in reason and GENERIC in reason, reason


def test_r2_other_cd_words_keep_their_rewrite(a):
    assert '`git -C "new" init -q`' in _refused(a, "cd new && git init")
    assert '`git -C "${S:?}/.." init -q`' in _refused(a, "cd $S/.. && git init")
    assert '`git -C "./new" init -q`' in _refused(a, "cd ./new && git init")


# R3 (n579): zsh's read-only specials are no fixed name; a zsh modifier gets no rewrite
R3_SPECIAL = ["zsh_eval_context", "functions_source", "termcap", "terminfo"]
R3_MODIFIER = ["rm -rf $S:h/x", "rm -rf $S:t", "rm -rf $S:r", "rm -rf $S:e/x", "rm -rf $S:a",
               'rm -rf "$S:h"/x', "rm -rf /tmp/$S:h", "S=/a/b; rm -rf $S:h/x",
               "rm -rf $S/x $T:h"]


def test_r3_zsh_s_read_only_specials_are_no_fixed_name(a):
    for name in R3_SPECIAL:
        assert name in lineguard._SPECIAL
        _refused(a, f"{name}=/a; rm -rf ${name}/x")
        _refused(a, f"{name}=/a && rm -rf ${{{name}}}/x")


def test_r3_a_zsh_modifier_gets_no_guarded_rewrite(a):
    for line in R3_MODIFIER:
        reason = _refused(a, line)
        assert "${S:?}" not in reason and "stops on an empty variable" not in reason, (line, reason)
        assert "stops when T is empty" in reason, (line, reason)      # the generic example
    reason = _refused(a, "cd $T:h && git init")
    assert "`git -C \"" not in reason and GENERIC in reason, reason


def test_r3_a_braced_name_then_a_colon_keeps_its_rewrite(a):
    assert '`rm -rf "${S:?}:h/x"`' in _refused(a, "rm -rf ${S}:h/x")
    assert '`rm -rf "${S:?}/x"`' in _refused(a, "rm -rf $S/x")


# R4 (n580, its second half): a glob cd word and GNU mkdir's mode options are not read as R5's
R4_REFUSED = ["mkdir '[n]ew2' && cd [n]ew2 && git init", "mkdir 'n?w' && cd n?w && git init",
              "mkdir 'n*' && cd n* && git init", "mkdir new && cd n[e]w && git init",
              "mkdir --mod 700 new && cd new && git init", "mkdir --mod=700 new && cd new && git init",
              "mkdir --mode 700 new && cd new && git init",
              "mkdir --mode=700 new && cd new && git init", "mkdir -m 700 new && cd new && git init",
              "mkdir -m700 new && cd new && git init", "mkdir --mod 700 x && cd 700 && git init",
              "mkdir -m 700 && cd 700 && git init", "mkdir -p --mode=700 a && cd a && git init"]


def test_r4_a_glob_cd_word_or_a_mkdir_mode_option_is_refused(a):
    for line in R4_REFUSED:
        _refused(a, line)
    _passed(a, "mkdir -p new && cd new && git init -q")


# R5 (n581): `wait -p NAME` sets NAME (bash 5.1), so it joins the commands that set a name
R5_REFUSED = ["S=/a; wait -p S; rm -rf $S/x", "S=/a && wait -p S && rm -rf $S/x",
              "S=/a; wait -n -p S; rm -rf $S/x", "S=/a; wait; rm -rf $S/x"]


def test_r5_wait_p_sets_its_name(a):
    for line in R5_REFUSED:
        _refused(a, line)
    cmds, _ = lineguard.shellreader.commands("S=/a; wait -p S; echo $S", "/", {})
    assert [k for k, _v, _l, _a in lineguard._assigns(cmds)["S"]] == [0, 1]
    cmds, _ = lineguard.shellreader.commands("wait 12 %1; echo", "/", {})
    assert lineguard._assigns(cmds) == {}


# Review 1 F1: `~+`, `$PWD` and the cwd's own absolute path name where the shell stands too
F1_HERE = ["~+", "~+/", "~+/.", "~+/./.", "$PWD", '"$PWD"', "${PWD}", '"${PWD}"', '"${PWD:?}"',
           "$PWD/."]


def test_f1_the_shell_s_own_folder_by_any_spelling_gets_the_generic_line(a):
    here = str(a[1])
    for w in F1_HERE + [here, here + "/", here + "/.", f'"{here}"', here + "//."]:
        reason = _refused(a, f"cd {w} && git init")
        assert reason.count("`git -C ") == 1 and GENERIC in reason, (w, reason)


def test_f1_other_words_keep_their_rewrite(a):
    here = str(a[1])
    assert "`git -C ~+/" in _refused(a, "cd ~+/new && git init")
    assert '`git -C "${PWD:?}/new" init -q`' in _refused(a, "cd $PWD/new && git init")
    assert f'`git -C "{here}/new" init -q`' in _refused(a, f"cd {here}/new && git init")
    assert '`git -C "/elsewhere" init -q`' in _refused(a, "cd /elsewhere && git init")
    for w in ("~+x", "$PWDx", "${PWDx}", "~+/..", "~", "~-", "$PWD/..", "/", here + "/.."):
        assert not lineguard._here_word(w, here), w
    assert lineguard._here_word(here + "/./", here) and not lineguard._here_word(here, None)


# Review 1 N1: zsh's flag forms and the positional and special parameters are variables too
N1_REFUSED = ["rm -rf $~S/x", "rm -rf $=S/x", "rm -rf $^S/x", 'rm -rf "$~S"/x',
              "rm -rf -- $~S/x", "S=/tmp/x; rm -rf $~S/old", "rm -rf $1/x", "rm -rf $1:h/x",
              'rm -rf "$@"/y', "rm -rf $*/z", "rm -rf $+S/x", "rm -rf $#S/x", "rm -rf $0/x",
              "rm -rf $9/x", 'rm -rf -- "$1"/x', "rm -rf $!/x", "S=/tmp/x; rm -rf $^S/old"]


def test_n1_a_zsh_flag_or_positional_dollar_form_is_refused_with_the_generic_line(a):
    for line in N1_REFUSED:
        reason = _refused(a, line)
        assert "stops on an empty variable" not in reason, (line, reason)
        assert "stops when T is empty" in reason, (line, reason)      # the generic example
    _passed(a, "S=/tmp/x; rm -rf $S/old")
    _passed(a, "rm -rf /tmp/x.$$")


# Review 1 N2: zsh's KEYBOARD_HACK reads back other than assigned
def test_n2_keyboard_hack_is_no_fixed_name(a):
    assert "KEYBOARD_HACK" in lineguard._SPECIAL
    _refused(a, "KEYBOARD_HACK=/tmp/x; rm -rf $KEYBOARD_HACK/old")


# Review 1 N3: a `-C` word that names where the shell stands is no elsewhere
N3_REFUSED = ["git -C . init", 'git -C "." init -q', "git -C ./ init", 'git -C "${PWD:?}" init -q',
              "git -C ~+ init -q", "git -C $PWD init", "git -C . -C ./. init",
              'git -C ~+/"." init -q']
N3_PASSED = ["git -C sub init", "git -C . -C sub init", "git -C sub -C . init",
             "git --git-dir=x -C . init", "GIT_DIR=x git -C . init", "git -C ~+/sub init"]


def test_n3_git_c_here_init_is_judged_as_a_bare_init(a):
    here = str(a[1])
    for line in N3_REFUSED + [f"git -C {here} init", f"git -C {here}/ init -q"]:
        _refused(a, line)
    for line in N3_PASSED:
        _passed(a, line)
