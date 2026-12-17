"""sw8-lineguard-gh: wish-list rows n611 to n615, the push rule's reading of gh.

Every case is a payload through `hooks.pre_tool_use` under a temp home H, as in
`test_sw4_lineguard.py`: `H/tree/CLAUDE.md` arms `Pushes`; A is `H/tree/armed`, a checkout. The
repos and paths are made up and no line is run.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from claude_session import hooks, resolver  # noqa: E402


def _lineguard_alone(test):
    """Row s2-live-wiring-bash-hook (ruling at build 2): a case of lineguard's own scope, where
    the hook's parser-free checks (`hooks._bash_checks`) refuse by design, is judged with them
    passing."""
    return mock.patch.object(hooks, "_bash_checks", lambda payload, env: None)(test)

SID, TUID = "s1", "toolu_1"
HELPER = {"agent_id": "agent-1"}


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
    b.state = resolver.state_dir(b.env)
    (h / "tree").mkdir()
    (h / "tree" / "CLAUDE.md").write_text("# The tree\n\n5. **Pushes.** The sitting pushes.\n")
    b.a = h / "tree" / "armed"
    (b.a / ".git").mkdir(parents=True)
    return b


def _run(b, command, **more):
    shutil.rmtree(resolver.session_dir(b.state, SID) / "refused", ignore_errors=True)
    p = {"session_id": SID, "transcript_path": "/t.jsonl", "hook_event_name": "PreToolUse",
         "tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": TUID,
         "cwd": str(b.a), **HELPER, **more}
    out = hooks.pre_tool_use(p, b.env)
    assert '"ask"' not in json.dumps(out)
    h = out.get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


def _refused(b, line):
    got, why = _run(b, line)
    assert got == "deny" and "the push rule" in why, line


MUTATION = "'mutation { mergePullRequest(input:{pullRequestId:\"x\"}) { clientMutationId } }'"

# ---- n611: `-h` or `--help` as a flag's value is no help -------------------------------------

N611_PUSHES = ["gh pr merge 3 --squash --body --help", "gh pr merge 3 --squash -b -h",
               "gh pr merge 3 --squash --subject --help", "gh pr merge 3 --squash -t -h",
               "gh pr merge 3 -db --help", "gh pr merge 3 --body-file -h",
               "gh pr merge 3 --match-head-commit --help", "gh repo sync -b --help",
               "gh repo sync --source -h"]
N611_PASSES = ["gh pr merge --help", "gh pr merge 3 -s --help", "gh pr merge 3 --body x --help",
               "gh pr merge 3 -bx -h", "gh pr merge 3 --body=x --help", "gh repo sync -h",
               "gh pr -R o/r merge -h", "gh repo sync -s o/r --help"]


@pytest.mark.parametrize("line", N611_PUSHES)
def test_n611_help_as_a_flags_value_is_a_merge(box, line):
    _refused(box, line)


@_lineguard_alone
@pytest.mark.parametrize("line", N611_PASSES)
def test_n611_a_help_word_that_is_no_value_passes(box, line):
    assert _run(box, line)[0] is None, line


def test_n611_the_main_thread_passes(box):
    p = {"session_id": SID, "transcript_path": "/t.jsonl", "hook_event_name": "PreToolUse",
         "tool_name": "Bash", "tool_input": {"command": "gh pr merge 3 --body --help"},
         "tool_use_id": TUID, "cwd": str(box.a)}
    assert not (hooks.pre_tool_use(p, box.env).get("hookSpecificOutput") or {})


# ---- n612: `gh api /graphql` and the full URL are GraphQL ------------------------------------

@pytest.mark.parametrize("path", ["/graphql", "https://api.github.com/graphql", "graphql?x=1",
                                  "/graphql#x", "https://ghe.example.test/api/graphql"])
def test_n612_a_graphql_path_spelled_another_way_is_read(box, path):
    _refused(box, f"gh api {path} -f query={MUTATION}")


@pytest.mark.parametrize("path", ["/graphql", "https://api.github.com/graphql"])
def test_n612_a_read_query_there_passes(box, path):
    assert _run(box, f"gh api {path} -f query='query {{ viewer {{ login }} }}'")[0] is None


# ---- n613: a GraphQL query the guard cannot read fails closed --------------------------------

N613_PUSHES = ["gh api graphql --input=q.json", "gh api graphql --field=query=@m.graphql",
               "gh api graphql -Fquery=@m.graphql", 'gh api graphql --raw-field=query="$Q"',
               'gh api graphql -f query="mutation { $Q }"', 'gh api graphql -fquery="$Q"',
               'gh api graphql -f query="mutation { $(cat m.graphql) }"',
               'gh api graphql -f query="mutation { ${Q} }"']
N613_PASSES = ["gh api graphql --raw-field=query='query { viewer { login } }'",
               "gh api graphql -fquery='query { viewer { login } }'",
               "gh api graphql -f query='query($n: String!) { repository(owner: \"o\", name: $n) "
               "{ id } }' -f n=r"]


@pytest.mark.parametrize("line", N613_PUSHES)
def test_n613_an_unread_query_is_refused(box, line):
    _refused(box, line)


@pytest.mark.parametrize("line", N613_PASSES)
def test_n613_a_read_query_with_its_own_variables_passes(box, line):
    assert _run(box, line)[0] is None, line


# ---- n614: a URL fragment is dropped as a query is -------------------------------------------

@pytest.mark.parametrize("line", ["gh api -X PUT 'repos/o/r/pulls/3/merge#x'",
                                  "gh api -X PUT 'repos/o/r/pulls/3/merge#'",
                                  "gh api 'repos/o/r/merges#x' -f base=main -f head=x",
                                  "gh api -X PATCH 'repos/o/r/git/refs/heads/main#x' -f sha=1"])
def test_n614_a_merge_path_with_a_fragment_is_a_push(box, line):
    _refused(box, line)


def test_n614_a_read_with_a_fragment_passes(box):
    assert _run(box, "gh api 'repos/o/r/pulls/3/merge#x'")[0] is None


# ---- n615: unread text with a `gh api` merge write ------------------------------------------

N615_PUSHES = ["eval 'gh api -X PUT repos/o/r/pulls/3/merge'",
               "eval 'gh api -XPUT repos/o/r/pulls/3/merge'",
               "eval 'gh api --method=PATCH repos/o/r/git/refs/heads/main -f sha=1'",
               "eval 'gh api repos/o/r/merges -f base=main -f head=x'",
               "eval 'gh api graphql --input m.json'",
               "eval 'gh -R o/r api -X POST repos/o/r/branches/main/rename'"]
N615_PASSES = ["eval 'gh api repos/o/r/pulls/3/merge'", "eval 'gh api -X GET repos/o/r/git/refs'",
               "eval 'gh api -X POST repos/o/r/issues/3/comments -f body=x'",
               "eval 'gh pr view 3'"]


@pytest.mark.parametrize("line", N615_PUSHES)
def test_n615_eval_of_a_gh_api_merge_write_is_refused(box, line):
    _refused(box, line)


@_lineguard_alone
@pytest.mark.parametrize("line", N615_PASSES)
def test_n615_eval_of_a_gh_api_read_or_other_write_passes(box, line):
    assert _run(box, line)[0] is None, line


# ---- fix round B1 (n613): a `$` the shell fills is unread, whatever the query declares ------

N613_FILLED = ['gh api graphql -f query="mutation { $Q } # \\$Q:"',
               'gh api graphql -f query="mutation { $Q } # "\'$Q:\'',
               'gh api /graphql -f query="mutation { $Q } # \\$Q:"',
               'bash -c \'gh api graphql -f query="mutation { $Q } # \\$Q:"\'',
               'gh api graphql -f query="mutation(\\$Q: String) { $Q }"',
               'gh api graphql -f query="mutation($Q: String) { $Q }"',
               'gh api graphql -f "query=mutation { $Q } # \\$Q:"',
               'gh api graphql -f query="mutation { $1 }"',
               "gh api graphql -f query='mutation { x(a: $Q) } # $Q:'",
               "gh api graphql -f query='mutation { x(a: $Q) { y(b: \"$Q:\") } }'"]
N613_READ = ['gh api graphql -f query="query(\\$n: String!) { repository(owner: \\"o\\", '
             'name: \\$n) { id } }" -f n=r',
             "gh api graphql -f query='query { search(query: \"cost $5\", type: ISSUE, "
             "first: 1) { issueCount } }'",
             "gh api graphql -f query='query { search(query: \"a $b\", type: ISSUE, "
             "first: 1) { issueCount } }'",
             "gh api graphql --paginate -f query='query($endCursor: String) { viewer { "
             "repositories(first: 1, after: $endCursor) { nodes { name } } } }'",
             "gh api graphql -f query='query Q($n: Int = 5) { viewer { login } } # $n'",
             "gh api graphql -f query='query { viewer { login } }' -f x=\"$X\""]


@pytest.mark.parametrize("line", N613_FILLED)
def test_n613_a_query_the_shell_fills_or_declares_falsely_is_refused(box, line):
    _refused(box, line)


@pytest.mark.parametrize("line", N613_READ)
def test_n613_a_read_query_spelled_literally_passes(box, line):
    assert _run(box, line)[0] is None, line


# ---- fix round B2 (n615): a method the shell fills counts as a write in unread text --------

N615_FILLED = ["eval 'gh api -X $m repos/o/r/pulls/3/merge'",
               "eval 'gh api -X ${m} repos/o/r/pulls/3/merge'",
               'eval "gh api -X $m repos/o/r/pulls/3/merge"',
               "eval 'gh api -X \"$m\" repos/o/r/pulls/3/merge'",
               "eval 'gh api --method $m repos/o/r/pulls/3/merge'",
               "eval 'gh api --method=$m repos/o/r/pulls/3/merge'",
               "eval 'gh api -X$m repos/o/r/pulls/3/merge'"]


@pytest.mark.parametrize("line", N615_FILLED)
def test_n615_eval_with_a_filled_method_is_refused(box, line):
    _refused(box, line)


@_lineguard_alone
def test_n615_eval_with_a_filled_method_elsewhere_passes(box):
    assert _run(box, "eval 'gh api -X $m repos/o/r/issues/3'")[0] is None


# ---- hardening round F1 (n613): zsh's `$=Q`, `$~Q`, `$^Q`, `$+Q` are the shell's too ------

N613_ZSH = ['gh api graphql -f query="mutation { $%s }"' % f
            for f in ("=Q", "~Q", "^Q", "+Q", "{=Q}", "[1]", "%Q")] + [
    'gh api graphql -f query=mutation{$=Q}', 'gh api graphql -f "query=mutation { $=Q }"']


@pytest.mark.parametrize("line", N613_ZSH)
def test_n613_a_query_zsh_fills_is_refused(box, line):
    _refused(box, line)


def test_n613_a_dollar_before_a_blank_or_the_quote_stays_a_dollar(box):
    line = 'gh api graphql -f query="query { search(query: \\"cost $ 5\\", type: ISSUE) { a } }$"'
    assert _run(box, line)[0] is None


# ---- hardening round F2 (n615): a method `eval` fills from `\$m`, a backtick or `$(...)` ----

N615_EVAL_FILLED = ["eval 'gh api -X `echo PUT` repos/o/r/pulls/3/merge'",
                    'eval "gh api -X \\$m repos/o/r/pulls/3/merge"',
                    "eval 'gh api -X $(echo PUT) repos/o/r/pulls/3/merge'",
                    "eval 'gh api --method=`echo PUT` repos/o/r/pulls/3/merge'",
                    'eval "gh api -X \\"\\$m\\" repos/o/r/pulls/3/merge"']


@pytest.mark.parametrize("line", N615_EVAL_FILLED)
def test_n615_eval_with_a_method_eval_fills_is_refused(box, line):
    _refused(box, line)


@pytest.mark.parametrize("line", ["eval 'gh api -X GET repos/o/r/pulls/3/merge'",
                                  "eval 'gh api -X \"GET\" repos/o/r/pulls/3/merge'",
                                  "eval \"gh api --method='get' repos/o/r/pulls/3/merge\""])
def test_n615_eval_with_get_still_passes(box, line):
    assert _run(box, line)[0] is None, line
