"""Row s2-config-key-older-launcher, the finding: a successor whose own code refuses the
user's file (a broken YAML). Its SessionStart hook resolves nothing; the probe reads what
it says and whether the edit gate and the helper push check still deny, in a checkout whose
CLAUDE.md arms the push rule (review 1)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from claude_session import hooks
from test_g2b_gates import _bash, _decision, _payload

SID = "s2k-probe-0001"
ARMED = ("# A checkout\n\n5. **Pushes.** The session pushes.\n"
         "36. **Commits.** Commit by explicit path.\n")


def _git(folder, *words):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *words], env=env, check=True,
                   capture_output=True)


def _probe(name, text, tmp_path, monkeypatch, capsys):
    home = Path(os.environ["HOME"])
    (home / ".claude" / "agentik").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "agentik" / "profiles.yaml").write_text(text)
    tmp_path.mkdir(parents=True, exist_ok=True)
    repo = tmp_path / "member"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "edit-gates").write_text("CLAUDE.md\n")
    (repo / "CLAUDE.md").write_text(ARMED)
    _git(repo, "add", ".claude/edit-gates", "CLAUDE.md")
    _git(repo, "commit", "-q", "-m", "the list")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    start = {"session_id": SID, "transcript_path": "/t.jsonl", "cwd": str(repo),
             "hook_event_name": "SessionStart", "source": "startup"}
    out = hooks.session_start(start, dict(os.environ))
    err = capsys.readouterr().err
    context = (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""
    edit = _decision(hooks.pre_tool_use(_payload("Edit", repo / "CLAUDE.md", sid=SID, cwd=repo)))
    monkeypatch.setenv("CLAUDE_SESSION_HELPER", "1")
    push = _decision(hooks.pre_tool_use(_bash("git push origin main", repo, sid=SID, agent_id="a1")))
    hedit = _decision(hooks.pre_tool_use(_payload("Edit", repo / "CLAUDE.md", sid=SID, cwd=repo)))
    capsys.readouterr()
    with capsys.disabled():
        print(f"\nFINDING {name}: stderr={err.strip()[:150]!r} context={context[:60]!r} "
              f"edit={edit[0]} helper_push={push[0]} helper_edit={hedit[0]}")
    return edit, push, hedit, err, context


def test_the_guards_deny_as_on_a_good_file_and_the_error_goes_to_stderr_alone(
        tmp_path, monkeypatch, capsys):
    good = _probe("control", "# nothing set\n", tmp_path / "a", monkeypatch, capsys)
    bad = _probe("broken", "helpers: {wait: on\n", tmp_path / "b", monkeypatch, capsys)
    assert [d[0] for d in bad[:3]] == [d[0] for d in good[:3]], (good[:3], bad[:3])
    assert bad[0][0] == "deny" and bad[1][0] == "deny" and bad[2][0] == "deny"
    assert "SessionStart resolved nothing" in bad[3] and "helpers" not in bad[4]
