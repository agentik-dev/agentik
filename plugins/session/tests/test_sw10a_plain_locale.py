"""Wish-list row n512, the plain forms (sw10a): `guard`, `gates` and `charter show` print a path
that stdout cannot hold under `LC_ALL=en_US.ISO8859-1` (a folder named U+65E5) without a
traceback, that character escaped and every other one kept; under UTF-8 the text is as it was.
A temp HOME under the folder, no session id, nothing of the live state read.
"""
import io
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = str(ROOT / "plugin" / "bin" / "agentik-session")
sys.path.insert(0, str(ROOT / "plugin" / "lib"))

from claude_session import plug  # noqa: E402

LATIN = "en_US.ISO8859-1"
UTF8 = "en_US.UTF-8"


def _tree(tmp_path):
    """`日` is no git repo (so `charter show` names the cwd as the OS gives it); `日/repo` is a
    checkout whose CLAUDE.md arms the push rule, so `guard` names that file's path."""
    top = tmp_path / "日"
    repo = top / "repo"
    (top / "home").mkdir(parents=True, exist_ok=True)
    repo.mkdir(exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "CLAUDE.md").write_text(
        "# demo\n\n5. **Pushes.** A helper never pushes; the session that started it does. "
        "(2026-01-01)\n", encoding="utf-8")
    return top, repo


def _run(tmp_path, cwd, locale, *words):
    home = tmp_path / "日" / "home"
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE", "AGENTIK", "RELAY", "XDG_", "LC_", "PYTHON", "GIT_"))
           and k not in ("LANG", "HOME")}
    env.update(HOME=str(home), XDG_STATE_HOME=str(home / "state"),
               XDG_CONFIG_HOME=str(home / "config"), LC_ALL=locale, PYTHONUTF8="0",
               PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([LAUNCHER, *words], cwd=str(cwd), env=env, capture_output=True,
                          timeout=60)


def _latin(out):
    err = out.stderr.decode("latin-1")
    assert out.returncode == 0, err
    assert "Traceback" not in err, err
    text = out.stdout.decode("latin-1")
    assert "\\u65e5" in text, text
    return text


def _utf8(out):
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    text = out.stdout.decode("utf-8")
    assert "日" in text and "\\u65e5" not in text, text
    return text


def test_guard_latin1(tmp_path):
    _, repo = _tree(tmp_path)
    text = _latin(_run(tmp_path, repo, LATIN, "guard"))
    assert "push: armed, entry 5 of " in text and "CLAUDE.md, line 3" in text


def test_gates_latin1(tmp_path):
    _, repo = _tree(tmp_path)
    text = _latin(_run(tmp_path, repo, LATIN, "gates"))
    assert "edit-gates (this checkout's list" in text


def test_charter_show_latin1(tmp_path):
    top, _ = _tree(tmp_path)
    text = _latin(_run(tmp_path, top, LATIN, "charter", "show"))
    assert text == "skipped (no charter): \\u65e5\n"


def test_utf8_keeps(tmp_path):
    top, repo = _tree(tmp_path)
    _utf8(_run(tmp_path, repo, UTF8, "guard"))
    _utf8(_run(tmp_path, repo, UTF8, "gates"))
    assert _utf8(_run(tmp_path, top, UTF8, "charter", "show")) == "skipped (no charter): 日\n"


def _gated(repo):
    """sw10a review 1 B1: the checkout's CLAUDE.md is gated, and an ungated draft beside it."""
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "edit-gates").write_text("CLAUDE.md\n", encoding="utf-8")
    draft = repo / "draft.md"
    draft.write_text((repo / "CLAUDE.md").read_text(encoding="utf-8") + "\nmore\n",
                     encoding="utf-8")
    return draft


def _hash(out):
    return out.stdout.split(b"--expect ")[-1].split()[0].decode()


def test_gates_write_preview_latin1(tmp_path):
    _, repo = _tree(tmp_path)
    _gated(repo)
    before = (repo / "CLAUDE.md").read_bytes()
    text = _latin(_run(tmp_path, repo, LATIN, "gates", "write", "CLAUDE.md", "--from",
                       "draft.md"))
    assert "+more\n" in text and "bytes: " in text and "hash: " in text, text
    assert "--from " in text and "--expect " in text, text
    assert (repo / "CLAUDE.md").read_bytes() == before


def _list_draft(repo):
    """eg5 R7: a gated file that is no list is written only on the owner's code at a terminal,
    so the write's path is shown by an add-only draft of the checkout's list, which the hash
    alone writes and which opens no terminal."""
    _gated(repo)
    draft = repo / "list-draft.txt"
    draft.write_text("CLAUDE.md\nmore.md\n", encoding="utf-8")
    return draft


def test_gates_write_expect_latin1(tmp_path):
    _, repo = _tree(tmp_path)
    draft = _list_draft(repo)
    h = _hash(_run(tmp_path, repo, UTF8, "gates", "write", ".claude/edit-gates", "--from",
                   "list-draft.txt"))
    text = _latin(_run(tmp_path, repo, LATIN, "gates", "write", ".claude/edit-gates", "--from",
                       "list-draft.txt", "--expect", h))
    assert text.startswith("gates: wrote ") and "edit-gates: " in text, text
    assert (repo / ".claude" / "edit-gates").read_bytes() == draft.read_bytes()


def test_gates_write_utf8_keeps(tmp_path):
    _, repo = _tree(tmp_path)
    draft = _list_draft(repo)
    pre = _run(tmp_path, repo, UTF8, "gates", "write", ".claude/edit-gates", "--from",
               "list-draft.txt")
    text = _utf8(pre)
    assert text.splitlines()[-2].endswith(f"--expect {_hash(pre)}"), text
    assert text.endswith("\nasks: nothing; the draft only adds to the list\n"), text   # R2
    text = _utf8(_run(tmp_path, repo, UTF8, "gates", "write", ".claude/edit-gates", "--from",
                      "list-draft.txt", "--expect", _hash(pre)))
    assert text.startswith(f"gates: wrote {repo / '.claude' / 'edit-gates'}: "), text
    assert (repo / ".claude" / "edit-gates").read_bytes() == draft.read_bytes()


class _Out(io.StringIO):
    def __init__(self, encoding):
        super().__init__()
        self._enc = encoding

    @property
    def encoding(self):
        return self._enc


def test_plain_escapes_only_what_stdout_cannot_hold(monkeypatch):
    text = "café 日 \x1b[0m end\n"
    monkeypatch.setattr(sys, "stdout", _Out("utf-8"))
    assert plug.plain(text) is text
    monkeypatch.setattr(sys, "stdout", _Out("iso8859-1"))
    assert plug.plain(text) == "café \\u65e5 \x1b[0m end\n"
    monkeypatch.setattr(sys, "stdout", _Out(None))
    assert plug.plain(text) is text
    monkeypatch.setattr(sys, "stdout", _Out("no-such-codec"))
    assert plug.plain(text) == "caf\\xe9 \\u65e5 \x1b[0m end\n"


def test_plain_out_reads_its_own_stream(monkeypatch):
    monkeypatch.setattr(sys, "stdout", _Out("utf-8"))
    latin, utf8 = _Out("iso8859-1"), _Out("utf-8")
    plug.PlainOut(latin).writelines(["日 é\n", "end\n"])
    plug.PlainOut(utf8).write("日 é\n")
    assert latin.getvalue() == "\\u65e5 é\nend\n" and utf8.getvalue() == "日 é\n"
