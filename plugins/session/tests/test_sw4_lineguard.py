"""sw4-lineguard: wish-list rows n276, n294, n305, n308, n489, n509 and n599 of the line guard.

Every case is a payload through `hooks.pre_tool_use` under a temp home H. The box: `H/tree/CLAUDE.md`
arms `Pushes` and `Commits`; A is `H/tree/armed` (a checkout, with `sub`); P is `H/plain` (no
checkout). The tool's paths are made up and never run; no line is run.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from claude_session import hooks, lineguard, resolver  # noqa: E402


def _lineguard_alone(test):
    """Row s2-live-wiring-bash-hook (ruling at build 2): a case of lineguard's own scope, where
    the hook's parser-free checks (`hooks._bash_checks`) refuse by design, is judged with them
    passing."""
    return mock.patch.object(hooks, "_bash_checks", lambda payload, env: None)(test)

SID, TUID = "s1", "toolu_1"
HEAD = "agentik-session: refused by"
HELPER = {"agent_id": "agent-1"}


@pytest.fixture
def box(tmp_path, monkeypatch):
    class B:
        pass
    b = B()
    h = Path(os.path.realpath(tmp_path)) / "h"
    b.h = h
    (h / ".claude").mkdir(parents=True)
    b.env = {"HOME": str(h), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    b.state = resolver.state_dir(b.env)
    (h / "tree").mkdir()
    (h / "tree" / "CLAUDE.md").write_text("# The tree\n\n5. **Pushes.** The sitting pushes.\n"
                                          "36. **Commits.** Commit by explicit path.\n")
    b.a = h / "tree" / "armed"
    (b.a / ".git").mkdir(parents=True)
    (b.a / "sub").mkdir()
    b.p = h / "plain"
    b.p.mkdir()
    return b


def _run(b, command, cwd, **more):
    shutil.rmtree(resolver.session_dir(b.state, SID) / "refused", ignore_errors=True)
    p = {"session_id": SID, "transcript_path": "/t.jsonl", "hook_event_name": "PreToolUse",
         "tool_name": "Bash", "tool_input": {"command": command.replace("<A>", str(b.a))},
         "tool_use_id": TUID, "cwd": str(cwd), **more}
    out = hooks.pre_tool_use(p, b.env)
    assert '"ask"' not in json.dumps(out)
    h = out.get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


# ---- n276: a length bound ------------------------------------------------------------------------

def test_n276_a_line_past_the_bound_is_refused_at_once(box):
    line = "git log '" + "x" * (lineguard.LINE_BYTES + 1) + "'"
    t0 = time.process_time()
    got, why = _run(box, line, box.p)
    assert time.process_time() - t0 < 1.0
    assert got == "deny" and why.startswith(f"{HEAD} its own bound") and str(lineguard.LINE_BYTES) in why
    marks = resolver.session_dir(box.state, SID) / "refused" / TUID
    assert marks.read_text() == "error\n"


def test_n276_a_long_line_with_no_rule_word_and_one_under_the_bound_pass(box):
    assert _run(box, "echo '" + "x" * (lineguard.LINE_BYTES + 9) + "'", box.p)[0] is None
    assert _run(box, "git log '" + "x" * 20000 + "'", box.p)[0] is None
    assert lineguard.LINE_BYTES <= 262144


# ---- n294: a remote's main written through gh ------------------------------------------------------

GH_PUSHES = ["gh pr merge 12 --merge", "gh repo sync", "gh api -X POST repos/o/r/merges -f base=main",
             "gh api repos/o/r/merges -f base=main -f head=x", "gh api --method=PUT repos/o/r/pulls/3/merge",
             "gh api -XPATCH repos/o/r/git/refs/heads/main -f sha=1", "timeout 9 gh pr merge 1",
             "/opt/x/bin/gh repo sync o/r -b main"]
GH_PASSES = ["gh pr view 12", "gh api repos/o/r/merges", "gh api -X GET repos/o/r/merges -f a=1",
             "gh pr list", "echo gh pr merge 1", "gh repo view"]


@pytest.mark.parametrize("line", GH_PUSHES)
def test_n294_a_helpers_gh_merge_in_an_armed_checkout_is_a_push(box, line):
    got, why = _run(box, line, box.a, **HELPER)
    assert got == "deny" and "the push rule" in why, line


@_lineguard_alone
@pytest.mark.parametrize("line", GH_PASSES)
def test_n294_reads_and_lists_pass(box, line):
    assert _run(box, line, box.a, **HELPER)[0] is None, line


def test_n294_the_main_thread_and_an_unarmed_folder_pass(box):
    assert _run(box, "gh pr merge 12 --merge", box.a)[0] is None
    assert _run(box, "gh pr merge 12 --merge", box.p, **HELPER)[0] is None


def test_n294_unread_text_reads_loosely(box):
    got, why = _run(box, 'eval "$X"; x=$(gh pr merge 3 --squash)', box.a, **HELPER)
    assert got == "deny" and "the push rule" in why


# ---- n305: a gate run's shell script read as its commands ---------------------------------------

RUN = "agentik session gate run <A> --label r -- /bin/sh -c "


@pytest.mark.parametrize("script", ["'git stash push -m wip && make check'", "'git log --grep=push'",
                                    "'git log --grep=push && make check'"])
@_lineguard_alone
def test_n305_a_runs_script_is_judged_as_the_same_sh_c_alone(box, script):
    assert _run(box, RUN + script, box.a, **HELPER)[0] is None
    assert _run(box, "/bin/sh -c " + script, box.a, **HELPER)[0] is None


def test_n305_a_push_in_a_runs_script_is_still_refused(box):
    got, why = _run(box, RUN + "'make check && git push'", box.a, **HELPER)
    assert got == "deny" and "the push rule" in why
    got, why = _run(box, RUN + "'rm -rf $D'", box.a, **HELPER)
    assert got == "deny" and "rm" in why


# ---- n308: the issue rule reads behind a runner ----------------------------------------------------

ISSUE_WRAPPED = ["timeout 60 agentik issue send x", "xargs agentik issue send x",
                 "uvx agentik-suite issue send x", "uv run agentik issue send x",
                 "/usr/bin/env agentik issue send x", "script -q /dev/null agentik issue send x",
                 "watch agentik issue send x", "timeout 9 sh -c 'agentik issue send x'",
                 "nohup timeout 9 bash -c 'agentik issue send x'", "pipx run agentik-suite issue send"]


@pytest.mark.parametrize("line", ISSUE_WRAPPED)
def test_n308_a_runner_before_issue_send_is_refused(box, line):
    got, why = _run(box, line, box.p)
    assert got == "deny" and "the issue rule" in why, line


@pytest.mark.parametrize("line", ["echo agentik issue send x", "timeout 60 agentik issue send --help",
                                  "timeout 60 agentik issue list", "grep -r 'agentik issue send' .",
                                  "timeout 9 sh -c 'agentik issue list'"])
def test_n308_a_printer_or_another_verb_passes(box, line):
    assert _run(box, line, box.p)[0] is None, line


# ---- n509: a heredoc a shell behind a runner reads -----------------------------------------------

def test_n509_a_heredoc_behind_timeout_is_read_as_the_shells(box):
    got, why = _run(box, "timeout 9 bash <<'EOF'\nrm -rf $X\nEOF", box.p)
    assert got == "deny" and "rm" in why
    assert _run(box, "bash <<'EOF'\nrm -rf $X\nEOF", box.p)[0] == "deny"


def test_n509_a_guarded_body_and_a_printers_body_pass(box):
    assert _run(box, "timeout 9 bash <<'EOF'\nrm -rf \"${X:?}\"\nEOF", box.p)[0] is None
    assert _run(box, "cat <<'EOF'\nrm -rf $X\nEOF", box.p)[0] is None
    assert _run(box, "cat > f.sh <<'EOF'\nrm -rf $X\nEOF", box.p)[0] is None


# ---- n489: a veiled value of land's options and a bare glob ----------------------------------------

LAND = "agentik session gate "


@pytest.mark.parametrize("tail", ["land <A> --wall $W", "land <A> --session $S", "train <A> --wall $W",
                                  "land <A> --pu*", "land <A> --pus[h]", "land <A> *",
                                  "train <A> --p?sh", "land <A> --wa $W"])
def test_n489_a_bare_veil_or_glob_may_be_push(box, tail):
    got, why = _run(box, LAND + tail, box.p, **HELPER)
    assert got == "deny" and "the push rule" in why, tail


@pytest.mark.parametrize("tail", ['land <A> --wall "$W"', "land <A> --wall 5", "land <A> '--pu*'",
                                  'land <A> "*"', "land <A> --session s1", "land <A> -- --pu*x"])
def test_n489_a_quoted_or_plain_value_passes(box, tail):
    assert _run(box, LAND + tail, box.p, **HELPER)[0] is None, tail


# ---- n599: the shell's folder named through `..` or chained -C ------------------------------------

@pytest.mark.parametrize("line", ["git -C sub -C .. init", "git -C .. -C armed init",
                                  "git -C sub -C ../sub -C .. init", "git -C sub/.. init"])
def test_n599_a_chain_of_c_that_names_the_cwd_is_a_bare_init(box, line):
    got, why = _run(box, line, box.a)
    assert got == "deny" and "init" in why, line


@pytest.mark.parametrize("line", ["git -C sub init", "git -C .. -C plain init", "git -C sub -C x init"])
def test_n599_a_chain_that_lands_elsewhere_passes(box, line):
    assert _run(box, line, box.a)[0] is None, line


@pytest.mark.parametrize("line", ["cd ~+/sub/.. && git init", "cd $PWD/sub/.. && git init",
                                  "cd ../armed && git init", "cd sub/.. && git init"])
def test_n599_a_cd_that_names_the_cwd_gets_no_c_rewrite(box, line):
    got, why = _run(box, line, box.a)
    assert got == "deny" and "init" in why
    assert "-C ~+" not in why and "sub/.." not in why and '"../armed"' not in why, why


def test_n599_here_word_reads_lexically():
    assert lineguard._here_word("../a", "/x/a") and lineguard._here_word("~+/s/..", None)
    assert not lineguard._here_word("../b", "/x/a") and not lineguard._here_word("../a", None)
    assert lineguard._here_word("${PWD:?}/s/../.", "/x/a") and not lineguard._here_word("$D/..", "/x/a")


# ---- fix 1 (review 1 F1-F4) -------------------------------------------------------------------

F1_PUSHES = ["gh pr -R o/armed merge 3 --squash", "gh pr --repo=o/armed merge 3",
             "gh pr -R o/other merge 3", "gh pr --repo o/r merge 3", "gh pr -Ro/r merge 3",
             "gh repo -R o/r sync", "timeout 9 gh pr -R o/r merge 3"]


@pytest.mark.parametrize("line", F1_PUSHES)
def test_f1_gh_repo_flag_before_the_verb_is_still_a_merge(box, line):
    got, why = _run(box, line, box.a, **HELPER)
    assert got == "deny" and "the push rule" in why, line


def test_f1_unread_text_with_a_repo_flag_reads_loosely(box):
    got, why = _run(box, 'eval "$Q"; gh pr -R o/r merge 3', box.a, **HELPER)
    assert got == "deny" and "the push rule" in why


@pytest.mark.parametrize("line", ["gh pr -R o/r view 3", "gh pr --repo o/r list", "gh pr -R merge view 3",
                                  "gh pr merge --help", "gh repo sync -h", "gh pr -R o/r merge -h"])
@_lineguard_alone
def test_f1_reads_and_help_pass(box, line):
    assert _run(box, line, box.a, **HELPER)[0] is None, line


F2_PUSHES = ["gh api -X PUT repos/o/r/pulls/3/merge?merge_method=squash",
             "gh api -X POST repos/o/r/branches/main/rename -f new_name=old",
             "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
             "gh api graphql -f query='mutation { updateRef(input: {}) { clientMutationId } }'",
             "gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { commit { oid } } }'",
             "gh api graphql -F query=@m.graphql", "gh api graphql --input m.json",
             'gh api graphql -f query="$Q"',
             "gh api -X PUT repos/o/r/contents/README.md -f message=m -f content=eA== -f branch=main",
             "gh api -X DELETE repos/o/r/contents/a.txt -f sha=1 -f message=m",
             'gh api -X PUT "$U"', "gh api -X POST repos/o/r/merges?x=1 -f base=main"]


@pytest.mark.parametrize("line", F2_PUSHES)
def test_f2_gh_api_writes_that_merge_or_move_a_branch(box, line):
    got, why = _run(box, line, box.a, **HELPER)
    assert got == "deny" and "the push rule" in why, line


@pytest.mark.parametrize("line", ["gh api repos/o/r/pulls/3/merge?x=1", "gh api repos/o/r/contents/README.md",
                                  "gh api repos/o/r/branches/main", 'gh api "$U"',
                                  "gh api -X POST repos/o/r/issues/3/comments -f body=x",
                                  "gh api graphql -f query='query { viewer { login } }'",
                                  "gh api graphql -f query='mutation { addComment(input: {}) { clientMutationId } }'"])
@_lineguard_alone
def test_f2_gh_api_reads_and_other_writes_pass(box, line):
    assert _run(box, line, box.a, **HELPER)[0] is None, line


@_lineguard_alone
@pytest.mark.parametrize("script", ["'git push'", "'make check && git push origin main'"])
def test_f3_a_runs_script_is_judged_in_the_runs_folder(box, script):
    got, why = _run(box, RUN + script, box.p, **HELPER)
    assert got == "deny" and "the push rule" in why, script
    assert _run(box, RUN.replace("<A>", str(box.p)) + script, box.a, **HELPER)[0] is None


def test_f3_a_runs_script_from_the_plain_folder_otherwise_passes(box):
    assert _run(box, RUN + "'make check'", box.p, **HELPER)[0] is None


@pytest.mark.parametrize("tail", ["land <A> {--push,}", "land <A> {-,}-push", "land <A> $X",
                                  "land <A> ${X}", "land <A> {a,b}", "land $X <A>"])
def test_f4_a_brace_list_or_bare_variable_in_land_is_push(box, tail):
    got, why = _run(box, LAND + tail, box.p, **HELPER)
    assert got == "deny" and "the push rule" in why, tail


@pytest.mark.parametrize("tail", ['land <A> "$X"', "land <A>", "land <A> -- $X", "land <A> '{--push,}'"])
@_lineguard_alone
def test_f4_a_quoted_or_plain_land_passes(box, tail):
    assert _run(box, LAND + tail, box.p, **HELPER)[0] is None, tail
