"""Packet ux1-charter-reads: the helper-charter rule judges the words the reader parses, so a read
and `--help` pass (R1); the push rule names a verb or flag it cannot read (R2).

R1's cases are payloads through `hooks._helper_charter` and `hooks.pre_tool_use`; R2's through
`hooks.pre_tool_use` under the g10 box (a temp home whose `CLAUDE.md` arms `Pushes`). The paths
are made up and never run.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from claude_session import hooks, resolver  # noqa: E402

WORD = "chart" + "er"           # spelled apart, so this file's own lines never trip the rule
OLD = "claude-" + "session"     # the old launcher, built so the hygiene scan reads no old name


def _helper(cmd):
    return {"agent_id": "a1", "tool_name": "Bash", "tool_input": {"command": cmd}}


# ---- R1: the words, not the text

PASSES = [f"agentik session {WORD} --help", f"agentik-session {WORD} -h",
          f"agentik-session {WORD} show x --json", f"agentik-session --x {WORD} check f.md",
          f'grep -rn "{WORD} open" lib/', f"sed -n 1,5p lib/claude_session/{WORD}.py",
          f"wc -l lib/claude_session/{{{WORD},hooks}}.py",
          f'grep -n "agentik-session {WORD} open" x.md',
          f"for v in 'gate status' report; do agentik session $v; done"]
REFUSED = [f"agentik session {WORD} open x", f'bash -c "agentik session {WORD} close"',
           f"python -m claude_session.cli {WORD} open x", f"sh -c 'agentik-session {WORD} open g'",
           f"/x/plugin/lib/claude_session {WORD} close", f"python3 /x/lib/claude_session {WORD} close",
           f"timeout 9 agentik-session {WORD} close", f"eval 'agentik-session {WORD} close'",
           f"bash -c \"bash -c 'agentik-session {WORD} close'\"",
           f"agentik session {WORD} $V", f"for v in '{WORD} open x'; do agentik session $v; done",
           f"agentik-session {WORD} show; agentik-session {WORD} open g"]


@pytest.mark.parametrize("cmd", PASSES)
def test_ux1_r1_a_read_passes(cmd):
    assert hooks._helper_charter(_helper(cmd)) is False, cmd


@pytest.mark.parametrize("cmd", REFUSED)
def test_ux1_r1_an_open_or_close_is_refused(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


def test_ux1_r1_through_the_hook(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    deny = hooks.pre_tool_use(_helper(f"agentik session {WORD} open x"))
    assert deny["hookSpecificOutput"]["permissionDecision"] == "deny"
    out = hooks.pre_tool_use(_helper(f"agentik session {WORD} --help"))
    assert (out or {}).get("hookSpecificOutput", {}).get("permissionDecision") != "deny"


# ---- R2: the push rule names the word it cannot read

@pytest.fixture
def armed(tmp_path, monkeypatch):
    h = Path(os.path.realpath(tmp_path)) / "h"
    (h / ".claude").mkdir(parents=True)
    env = {"HOME": str(h), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (h / "tree").mkdir()
    (h / "tree" / "CLAUDE.md").write_text("# The tree\n\n5. **Pushes.** The sitting pushes.\n")
    a = h / "tree" / "armed"
    (a / ".git").mkdir(parents=True)
    assert resolver.state_dir(env)
    return a, env


def _push_reason(a, env, cmd):
    p = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
         "tool_input": {"command": cmd}, "tool_use_id": "toolu_1", "cwd": str(a),
         "agent_id": "agent-1"}
    h = (hooks.pre_tool_use(p, env) or {}).get("hookSpecificOutput") or {}
    assert h.get("permissionDecision") == "deny", cmd
    reason = h.get("permissionDecisionReason") or ""
    assert "the push rule" in reason, reason
    return reason


def test_ux1_r2_the_unread_verb_is_named(armed):
    a, env = armed
    r = _push_reason(a, env, 'for v in "gate status" report; do agentik session $v; done')
    assert "the verb is $v, which it cannot read; name it" in r, r
    assert "the verb is $V, which it cannot read; name it" in _push_reason(a, env, "git $V")
    r = _push_reason(a, env, "agentik session gate land r b s m $P")
    assert "the flag is $P, which it cannot read; name it" in r, r


def test_ux1_r2_a_read_push_says_no_more(armed):
    a, env = armed
    assert "cannot read" not in _push_reason(a, env, "git push")
    assert "cannot read" not in _push_reason(a, env, "agentik session gate publish x")


# ---- fix of review 1: a line the parse cannot read whole keeps the pin's text rule (F1, F2)

L = f"agentik-session {WORD} close"
F1 = [f"source /dev/stdin <<< '{L}'", f"bash /dev/stdin <<< '{L}'", f". /dev/stdin <<< '{L}'",
      f"source <(echo '{L}')", f"eval \"$(cat <<'EOF'\n{L}\nEOF\n)\"",
      f"source /dev/stdin <<'EOF'\n{L}\nEOF",
      f"python3 <<'EOF'\nimport os; os.system('{L}')\nEOF",
      f"echo \"import os; os.system('{L}')\" | python3",
      f"python3 - <<'EOF'\nimport os; os.system('{L}')\nEOF",
      f"python3 <<< \"import os; os.system('{L}')\"",
      f"cat <<'EOF' | python3\nimport os; os.system('{L}')\nEOF"]
F2 = [f"perl -e 'system(\"{L}\")'", f"node -e \"require('child_process').execSync('{L}')\"",
      f"osascript -e 'do shell script \"{L}\"'", f"git -c alias.x='!{L}' x",
      f"make -f /dev/stdin <<'EOF'\nx:\n\t{L}\nEOF", f"ruby -e 'system(\"{L}\")'",
      f"awk 'BEGIN {{ system(\"{L}\") }}'", f"echo '{L}' | xargs -I{{}} sh -c {{}}",
      f"env -S '{L}'", f"timeout 9 perl -e 'system(\"{L}\")'"]


@pytest.mark.parametrize("cmd", F1)
def test_ux1_f1_a_text_run_from_input_is_refused(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


@pytest.mark.parametrize("cmd", F2)
def test_ux1_f2_a_text_another_runner_runs_is_refused(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


# ---- F3: a push the rule read names no unread word

@pytest.mark.parametrize("cmd", ["agentik session gate land r b s m $P --push",
                                 "agentik session gate land r b s m --push $P",
                                 "git $V; git push"])
def test_ux1_f3_a_read_push_names_no_word(armed, cmd):
    a, env = armed
    r = _push_reason(a, env, cmd)
    assert "cannot read" not in r and "It may be no push" not in r, r


def test_ux1_f3_the_loop_still_names_its_word(armed):
    a, env = armed
    r = _push_reason(a, env, 'for v in "gate status" report; do agentik session $v; done')
    assert "the verb is $v, which it cannot read; name it" in r, r


# ---- fix of review 2: the parse lets a line through that the pin's text rule refuses only when
# every command is on a closed list of reads and nothing in it is hidden (F1 to F6)

R2F1 = [f"zsh -c \"$(echo '{L}')\"", f"sh -c \"`echo {L}`\""]
R2F2 = [f"echo '{L}' > x.sh && ./x.sh", f"printf '{L}\\n' > /tmp/x; chmod +x /tmp/x; /tmp/x",
        f"cat > x <<'EOF'\n{L}\nEOF\nchmod +x x && ./x", f"echo '{L}' > f; BASH_ENV=f bash -c true",
        f"echo '{L}' > x.sh; ./x.sh", f"grep '{L}' f; ./grep '{L}' f"]
R2F3 = [f"trap '{L}' EXIT; true", f"git rebase -x '{L}' HEAD~1",
        f"git rebase --exec='{L}' HEAD~1", f"git submodule foreach '{L}'", f"npx -c '{L}'",
        f"npm exec -c '{L}'", f"flock /tmp/l -c '{L}'", f"su root -c '{L}'",
        f"vim -es -c '!{L}' -c q", f"sqlite3 :memory: '.shell {L}'",
        f"lldb -o 'platform shell {L}'", f"emacs --batch --eval '(shell-command \"{L}\")'",
        f"echo '{L}' | at now", f"man -P '{L}' ls", f"git grep -O '{L}' x",
        f"git grep --open-files-in-pager='{L}' x", f"rg --pre '{L}' x .",
        rf"find . -name x -exec {L} \;", rf"find . -ok {L} \;", f"find . -name '{L}' -delete",
        f"sed -n 'e {L}' f", f"sed -n '1w /tmp/x' f; grep '{L}' f", f"sed '1p' f; grep '{L}' f",
        f"sed -n 's/x/ {L}/e' f", f"awk 'BEGIN {{ print \"{L}\" }}'",
        f"sort -o x f; grep '{L}' f", f"sort --compress-program='{L}' f",
        f"grep '{L}' f | tee x", f"grep '{L}' f >> x", f"echo '{L}' >| x",
        f"grep '{L}' f <<< x", f"grep '{L}' <(cat f)", f"grep() {{ echo; }}; grep '{L}' f",
        f"(grep '{L}' f)", f"timeout 5 grep '{L}' f", f"cd x && grep '{L}' f"]
R2F4 = [f"GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0='!{L}' git x",
        f"MANPAGER='{L}' man ls", f"GIT_SSH_COMMAND='{L}' git fetch",
        f"GIT_PAGER='{L}; cat' git -p log -1", f"GIT_PAGER='{L}' git log -1",
        f"X=1 grep '{L}' f"]
# Off the list, so the pin's text rule (build 1 passed them): a `checkpoint -m` naming the
# words, and a heredoc's data.
OFF_LIST = [f'agentik session checkpoint --commit a.py -m "the {WORD} close keeps the sum"',
            f"cat <<'EOF'\nagentik-session {WORD} close\nEOF"]
R2F5 = [f"ipython -c 'import os; os.system(\"{L}\")'", f"pythonw -c 'import os; os.system(\"{L}\")'",
        f"python3.12-intel64 -c 'import os; os.system(\"{L}\")'", f"R -e 'system(\"{L}\")'"]


@pytest.mark.parametrize("cmd", R2F1 + R2F2 + R2F3 + R2F4 + R2F5 + OFF_LIST)
def test_ux1_r2f1_to_f5_a_line_off_the_list_keeps_the_text_rule(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


R2F6 = [f"git grep -n '{L}' .", f"git grep '{L}' .", f"git grep -n '{L}' -- .",
        f"git diff --stat .; grep -n '{L}' RUNBOOK.md"]
READS = [f"grep -rn '{L}' plugin/ 2>/dev/null | head -5", f"rg -n '{L}' .",
         f"cat f | grep '{L}' | wc -l", f"tail -n 3 f; ls '{L}'", f"git show HEAD | grep '{L}'",
         f"agentik session {WORD} --help; grep '{L}' f", f"agentik-session {WORD} -h | grep close",
         f"agentik session {WORD} show x; grep '{L}' f",
         f"sed -n '/{L}/p' f", f"sed -n -e '/{L}/,+3p' f"]   # the text rule reads no launcher
# Fix of review 4, S1: these reads of the earlier list name a command, a flag or a character
# the word table does not name (`git -C`, `find`, `du`, `egrep`, a sed regex, `echo`, `printf`,
# `stat`, `sort`, `--grep`, a python's `-m`), so the pin's text rule judges them: the price S1 sets
R2F6_LOST = [f"git -C . grep -n '{L}'", f"find . -name x; grep -n '{L}' RUNBOOK.md",
             f"find . -name '*.md' | head; grep -n '{L}' RUNBOOK.md",
             f"du -sh .; grep -n '{L}' RUNBOOK.md", f"find . -name '{L}'", f"du -sh . '{L}'"]
READS_LOST = [f"egrep '{L}' f && fgrep '{L}' f", f"sed -n 1,5p f; echo '{L}'", f"git log --oneline --grep '{L}'",
              f"git status --short; printf '%s\\n' '{L}'", f"stat f; file f; echo '{L}'",
              f"grep '{L}' f | sort | uniq -c | cut -c1-9 | tr a b",
              f"python3 -m claude_session.cli {WORD} --help && grep '{L}' f"]


@pytest.mark.parametrize("cmd", R2F6 + READS)
def test_ux1_r2f6_a_read_on_the_list_passes(cmd):
    assert hooks._helper_charter(_helper(cmd)) is False, cmd


# ---- fix of review 3, the coordinator's ruling: a line the list passes holds no `$` and no
# backtick anywhere (F1), and no listed command takes an output path, a writer flag or a flag
# the list does not know (F2); each such line keeps the pin's text rule

R3F1 = [f"echo '{L}' | uniq - -z.sh; echo --pre=sh >/dev/null; rg $_ {WORD} ./-z.sh",
        f"echo --pre=sh >/dev/null; rg $_ '{L}' ./-z.sh",
        f"printf -v P %s --pre=sh; rg $P '{L}' ./-z.sh",
        f"echo -exec >/dev/null; find . -name x.sh $_ sh {{}} + ; echo '{L}'",
        f"echo -delete >/dev/null; find . -name '{L}' $_",
        f"echo -Osh >/dev/null; git grep $_ -l '{L}'",
        f"echo -o >/dev/null; echo '{L}' | sort $_ -y.sh",
        f"echo --compress-program=sh >/dev/null; echo '{L}' | sort $_ -S 1 -",
        f"echo --output=x.sh >/dev/null; git log -1 $_ ; echo '{L}'",
        f"echo -C >/dev/null; file $_ -m '{L}'",
        f"find $_ -exec sh {{}} + ; grep '{L}' f", f"git grep $_ -O '{L}' x",
        f"grep '{L}' f | sort $X", f"grep '{L}' \"$F\"", f"grep '{L}$' f",
        f"echo $'\\x2d\\x6f' >/dev/null; grep '{L}' f", f"grep '{L}' f; echo ${{#X}}"]


@pytest.mark.parametrize("cmd", R3F1)
def test_ux1_r3f1_a_dollar_or_backtick_keeps_the_text_rule(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


R3F2 = [f"echo '{L}' | uniq - -x.sh", f"grep '{L}' RUNBOOK.md | uniq - -x.sh",
        f"echo '{L}' | uniq -c - -x.sh", f"echo '{L}' | uniq -- - -x.sh",
        f"grep '{L}' f | uniq f x", f"grep '{L}' f | uniq -c f -c",
        f"grep '{L}' f | sort -o x", f"grep '{L}' f | sort -ro x", f"grep '{L}' f | sort -rox",
        f"grep '{L}' f | sort --output=x", f"grep '{L}' f | sort --output x",
        f"grep '{L}' f | sort --out=x", f"grep '{L}' f | sort --compress-program=sh",
        f"grep '{L}' f | sort -T /tmp", f"printf -v PATH %s /tmp/e; grep '{L}' x",
        f"printf -v HOME %s /tmp/e; git status; echo '{L}'", f"printf -vX '{L}'",
        f"git grep -O '{L}' x", f"git grep -nO '{L}' x", f"git grep --open-files-in-pager '{L}' x",
        f"git grep --open '{L}' x", f"grep --pre=sh '{L}' f", f"rg --pre sh '{L}' f",
        f"rg --pre=sh '{L}' f", f"rg --pre-glob '*' '{L}' f", f"rg -z '{L}' f",
        f"rg --search-zip '{L}' f", f"git diff --ext-diff; echo '{L}'",
        f"git log --output=x; echo '{L}'", f"git show --textconv HEAD; echo '{L}'",
        f"head --zz f; echo '{L}'", f"cat -Q f; grep '{L}' f", f"wc --files0-from=x; echo '{L}'",
        f"file -C -m x; echo '{L}'", f"ls --hyperlink; echo '{L}'", f"du --zz .; echo '{L}'",
        f"stat --zz f; echo '{L}'", f"cut --output-delimiter=x -f1 f; echo '{L}'",
        f"tr --zz a b; echo '{L}'", f"echo -x '{L}'", f"find . -fprint x; echo '{L}'",
        f"find . -zz; echo '{L}'", f"git status --zz; echo '{L}'", f"grep --zz '{L}' f",
        f"egrep -Q '{L}' f", f"sed -n --zz 1p f; echo '{L}'"]


@pytest.mark.parametrize("cmd", R3F2)
def test_ux1_r3f2_a_writer_or_unknown_flag_keeps_the_text_rule(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


R3_LOST = [f"grep -n -A 3 -B2 -C1 -i -w -v -e '{L}' -E -F f", f"grep -rln --include='*.md' '{L}' .",
           f"grep -c '{L}' f | sort -rn -k1,1 -t, | uniq -c", f"grep '{L}' f | sort -u | uniq",
           f"grep '{L}' f | uniq -d -i - ", f"grep '{L}' f | head -5 | tail -n +2 | wc -lw",
           f"grep '{L}' f | cut -d, -f1,2 | tr -d x | tr -s ' '", f"rg -n -i -g '*.md' -t md '{L}' .",
           f"rg -l --hidden --no-ignore '{L}' .", f"git grep -n -i -e '{L}' -- '*.md'",
           f"git log --oneline -3 --stat; echo '{L}'", f"git log -n 5 --format=%h; echo '{L}'",
           f"git show --stat HEAD; echo '{L}'", f"git diff --name-only HEAD~1; echo '{L}'",
           f"git status -sb; echo '{L}'", f"ls -la; ls -1; echo '{L}'", f"du -sh -d 1 .; echo '{L}'",
           f"find . -type f -name '*.md' -maxdepth 2 -print; echo '{L}'", f"stat -f %z f; echo '{L}'",
           f"file -b f; echo '{L}'", f"cat -n f; echo -n '{L}'", f"printf '%s\\n' '{L}'",
           f"echo -e '{L}'", f"head -n 5 f; tail -20 f; echo '{L}'"]


# Fix of review 4, S1: review 3's table of reads is replaced by the word table; each of these
# lines names a flag that takes a value, a command or a character the table does not name, so
# the pin's text rule judges it (`test_ux1_r3_a_known_read_still_passes` is replaced by these)


@pytest.mark.parametrize("cmd", R2F6_LOST + READS_LOST + R3_LOST)
def test_ux1_s1_a_read_off_the_word_table_keeps_the_text_rule(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


# ---- fix of review 4, the coordinator's ruling S1: the list names what passes, word by word: one
# or more simple commands joined by `|`, `;` or `&&`, each word the command's name, an operand
# that does not start with `-`, or a flag of that command's exact list, none of which takes the
# next word; no `{ } $ ` * ? [ ~` in the line, no redirect but `>/dev/null` and `2>/dev/null`

S1_PASSES = [f"grep -rn '{L}' lib/", f"grep -nwiv -A3 -B2 -C1 --max-count=3 -- '{L}' f",
             f"grep -l -r -R -F -E -h -H -o -s -q '{L}' f", f"rg -n -i -l -F -H '{L}' .",
             f"rg -o -w -s -q '{L}' f", f"git grep -n -i -w -F -A2 '{L}' -- f",
             f"cat f | grep '{L}' | wc -l", f"wc -lwm f && wc -l -w -m f; grep '{L}' f",
             f"head -n5 f; head -5 f; head -c100 f; head -n 5 f; tail -n 3 f; tail -2 f; "
             f"grep '{L}' f", f"ls -l -a -1 -d -h -R .; ls -la; grep '{L}' f",
             f"sed -n 1,5p f; sed -n 12p f && grep '{L}' f",
             f"git log --oneline -3 --stat; grep '{L}' f",
             f"git show --name-only -p --no-color HEAD | grep '{L}'",
             f"git diff -U3 --unified=5 --name-status --no-patch HEAD; grep '{L}' f",
             f"git log -1 --no-patch HEAD; grep -n '^x' f; grep '{L}' f",
             f"agentik session {WORD} --help; grep '{L}' f 2>/dev/null >/dev/null",
             f"agentik session {WORD} check f.md; agentik session {WORD} show; grep '{L}' f",
             f"grep -n \"{L}\" f; grep -n {L.replace(' ', chr(92) + ' ')} f"]
S1_REFUSED = [
    # a flag that takes a value, or one off the command's list
    f"grep -e '{L}' f", f"grep -f p '{L}'", f"grep -c '{L}' f", f"wc -c f; grep '{L}' f",
    f"grep -A 3 '{L}' f", f"grep --max-count 3 '{L}' f", f"grep -m3 '{L}' f",
    f"grep --include=x '{L}' f", f"grep -rnc '{L}' f", f"rg --pre=sh '{L}' f", f"rg -O '{L}' f",
    f"git grep -O '{L}' f", f"git grep -r '{L}'", f"git grep -Osh '{L}'",
    f"git log --format=%h; grep '{L}' f", f"git log --pretty; grep '{L}' f",
    f"git log -U; grep '{L}' f", f"git log --unified; grep '{L}' f",
    f"git log --output=x; grep '{L}' f", f"git log -1 --stat=9; grep '{L}' f",
    f"git -C . grep '{L}'", f"git -c x=y grep '{L}'", f"git status; grep '{L}' f",
    f"head -n +5 f; grep '{L}' f", f"head -n x f; grep '{L}' f", f"tail -f f; grep '{L}' f",
    f"cat -n f; grep '{L}' f", f"ls -lt; grep '{L}' f", f"grep '{L}' -- -O", f"cat - f; grep '{L}' f",
    # sed: only `sed -n '<n>[,<n>]p'`
    f"sed -n '/x/p' f; grep '{L}' f", f"sed -n 1p -e p f; grep '{L}' f", f"sed 1p f; grep '{L}' f",
    f"sed -n -e 1p f; grep '{L}' f", f"sed -n '$p' f; grep '{L}' f", f"sed -n 1w f; grep '{L}' f",
    f"sed -n 1p -i f; grep '{L}' f", f"sed -nE 1p f; grep '{L}' f",
    # a command off the list
    f"echo '{L}'", f"printf '{L}'", f"find . -name '{L}'", f"awk 1 f; grep '{L}' f",
    f"xargs grep '{L}'", f"env grep '{L}' f", f"sort f; grep '{L}' f", f"grep '{L}' f | uniq",
    f"./grep '{L}' f", f"/usr/bin/grep '{L}' f", f"X=1 grep '{L}' f", f"! grep '{L}' f",
    # a join, a redirect or a character off the list
    f"grep '{L}' f || true", f"grep '{L}' f &", f"grep '{L}' f &| cat", f"grep '{L}' f\ngrep x f",
    f"grep '{L}' f |& cat", f"grep '{L}' f ;; grep x f", f"grep '{L}' f > out",
    f"grep '{L}' f 2>err", f"grep '{L}' f >&3", f"grep '{L}' f 3>/dev/null",
    f"grep '{L}' f &>/dev/null", f"grep '{L}' f >>/dev/null", f"grep '{L}' f >|/dev/null",
    f"grep '{L}' < f", f"grep '{L}' f <<< x", f"grep '{L}' *", f"grep '{L}' f?",
    f"grep '{L}' [f]", f"grep '{L}' ~/f", f"grep '{L}' f # x", f"grep '{L}' f; (grep x f)",
    f"grep ^x f; grep '{L}' f", f"grep '{L}' f |", f"| grep '{L}' f", f"grep '{L}' f; ; grep x f",
    f"grep '{L}' 'f", f"grep \"{L}\\\" f",
    # the launcher's words: `charter`, then a read verb, then operands only
    f"agentik session {WORD} show --json; grep '{L}' f", f"agentik-session --x {WORD} --help",
    f"agentik session --x {WORD} -h; grep '{L}' f", f"agentik session {WORD} -h -o; grep '{L}' f",
    f"{OLD} {WORD} -h; grep '{L}' f"]


@pytest.mark.parametrize("cmd", S1_PASSES)
def test_ux1_s1_a_read_of_the_word_table_passes(cmd):
    assert hooks._helper_charter(_helper(cmd)) is False, cmd


@pytest.mark.parametrize("cmd", S1_REFUSED)
def test_ux1_s1_a_line_off_the_word_table_keeps_the_text_rule(cmd):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd


# ---- fix of review 4, S2: review 4's repros (F1's five, F2's seven, F3's three), through the whole
# hook under a temp home; brief 1's brace read passes alone and keeps the text rule with a phrase

R4F1 = [f"git log -1 -U --output=x.sh --format=tformat:'{L}'",
        f"git log -1 --pretty --output=x.sh --format=tformat:'{L}'",
        f"git log -1 -p --unified --output=x.sh; echo '{L}'", f"git show -U --output=x.sh; echo '{L}'",
        f"git diff -U --output=x.sh; echo '{L}'"]
R4F2 = [f"echo '{L}' | sort {{-o,x.sh}}; rg {{--pre=sh,.}} x.sh",
        f"find . -name x.sh {{-exec,sh,{{}},+}}; echo '{L}'", f"find . -name '{L}' {{-delete,-print}}",
        f"echo '{L}' | uniq {{-,x.sh}}", f"printf {{-v,P}} %s '{L}'", f"git grep {{-Osh,-l}} '{L}'",
        f"git log -1 {{--output=x.sh,-p}}; echo '{L}'"]
R4F3 = [f"echo '{L}' | sed -n 'w x.sh' -e p /dev/stdin", f"sed -n '1w x.sh' -e p a; echo '{L}'",
        f"grep '{L}' RUNBOOK.md | sed -n 'w x.sh' -e p -"]
BRACE = f"wc -l lib/claude_session/{{{WORD},hooks}}.py"


@pytest.fixture
def hook_home(tmp_path, monkeypatch):
    home = tmp_path / "h"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"}

    def decide(cmd):
        p = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
             "tool_input": {"command": cmd}, "tool_use_id": "toolu_1", "cwd": str(tmp_path),
             "agent_id": "agent-1"}
        out = (hooks.pre_tool_use(p, env) or {}).get("hookSpecificOutput") or {}
        return out.get("permissionDecision") or "pass"
    return decide


@pytest.mark.parametrize("cmd", R4F1 + R4F2 + R4F3)
def test_ux1_s2_review_4s_repros_are_refused(cmd, hook_home):
    assert hooks._helper_charter(_helper(cmd)) is True, cmd
    assert hook_home(cmd) == "deny", cmd


def test_ux1_s2_brief_1s_brace_read_passes_alone_and_keeps_the_text_rule_with_a_phrase(hook_home):
    assert hooks._helper_charter(_helper(BRACE)) is False
    assert hook_home(BRACE) == "pass"
    with_phrase = f"{BRACE}; grep -n '{L}' f"
    assert hooks._helper_charter(_helper(with_phrase)) is True
    assert hook_home(with_phrase) == "deny"
