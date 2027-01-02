"""design/73 section 4 item 3: `line send`, `show`, `inbox` and `close` name an Auggie sender by
`AUGMENT_CONVERSATION_ID`; a Claude or Codex name, where present, wins as before. Made-up
checkouts under `tmp_path`, in the per-test temp HOME and state root (conftest)."""

import pytest

from claude_session import lines

from test_in3_line import state, two  # noqa: F401
from test_lr3_standing import verb

CONV, CLAUDE, THREAD = "auggie-conv-1", "claude-sess-1", "codex-thread-1"


def sent_by(capsys, alpha, beta):
    f = beta / "note.md"
    f.write_text("a note\n")
    rc, out, _ = verb(capsys, "send", str(alpha), "--file", str(f))
    assert rc == 0
    return lines._load(lines.box(state(), str(alpha.resolve())) / f"{out.split()[0]}.json")


@pytest.mark.parametrize("names, by", [
    ({"AUGMENT_CONVERSATION_ID": CONV}, CONV),
    ({"AUGMENT_CONVERSATION_ID": CONV, "CLAUDE_CODE_SESSION_ID": CLAUDE}, CLAUDE),
    ({"AUGMENT_CONVERSATION_ID": CONV, "CODEX_THREAD_ID": THREAD}, THREAD),
    ({}, None)])
def test_the_sender_s_name(two, monkeypatch, capsys, names, by):
    alpha, beta = two
    for name in ("AUGMENT_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    for name, value in names.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    monkeypatch.chdir(beta)                 # Codex reads the shell's folder
    assert sent_by(capsys, alpha, beta).get("by") == by
