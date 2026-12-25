"""Collaboration styles are explicit, local and stable for a running chain."""
import io
import os
import stat
import sys

import pytest

from claude_session import resolver, styles


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "work"
    repo.mkdir()
    (repo / ".git").mkdir()
    env = {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    return repo, env, repo / ".agentik/styles/design.md"


def terminal(monkeypatch, *answers):
    stream = io.StringIO("".join(a + "\n" for a in answers))
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)


@pytest.mark.parametrize("name", ["design", "execution"])
def test_default_is_standalone_and_read_only(project, name):
    repo, env, path = project
    repo.joinpath(".git").rmdir()
    result = styles.resolve(name, repo, env)
    assert result.name == name and result.sources == ("shipped",)
    assert len(result.version) == 64 and int(result.version, 16)
    assert ("question" if name == "design" else "evidence") in result.text
    assert not path.parent.parent.exists() and not resolver.state_dir(env).exists()


@pytest.mark.parametrize("name", ["", "../design", "Design", "critique"])
def test_name_is_closed(project, name):
    repo, env, _ = project
    with pytest.raises(styles.StyleError, match="design.*execution"):
        styles.resolve(name, repo, env, pin=True)
    assert not resolver.state_dir(env).exists()


def test_draft_preview_edit_and_confirm(project, monkeypatch, capsys):
    repo, env, path = project
    terminal(monkeypatch, "d", "timing", "routine status", "e", "clarity", "routine tests", "y")
    result = styles.resolve("design", repo, env, offer=True)
    preview = capsys.readouterr().out
    assert str(path) in preview and "timing" in preview and "clarity" in preview
    assert "timing" not in path.read_text()
    assert "clarity" in path.read_text() and "routine tests" in path.read_text()
    assert path.read_text().count("clarity") == result.text.count("clarity") == 1
    assert result.sources == ("shipped", "project")
    assert styles.resolve("design", repo, env) == result
    assert styles.resolve("execution", repo, env).sources == ("shipped",)


def test_decline_draft_and_keep_defaults(project, monkeypatch, capsys):
    repo, env, path = project
    terminal(monkeypatch, "d", "goals", "noise", "n")
    assert styles.resolve("design", repo, env, offer=True).sources == ("shipped",)
    assert not path.parent.parent.exists()
    terminal(monkeypatch, "")
    styles.resolve("design", repo, env, offer=True)
    assert not resolver.state_dir(env).exists()
    terminal(monkeypatch, "k")
    styles.resolve("design", repo, env, offer=True)
    capsys.readouterr()
    terminal(monkeypatch, "d")
    styles.resolve("design", repo, env, offer=True)
    assert not capsys.readouterr().out
    terminal(monkeypatch, "goals", "noise", "y")
    styles.init("design", repo, env)
    assert "goals" in path.read_text()


def test_no_bootstrap_without_terminal(project, monkeypatch):
    repo, env, path = project
    monkeypatch.setattr(sys, "stdin", io.StringIO("d\ngoals\nnoise\ny\n"))
    assert styles.resolve("design", repo, env, offer=True).sources == ("shipped",)
    with pytest.raises(styles.StyleError, match="terminal"):
        styles.init("design", repo, env)
    assert not path.parent.parent.exists() and not resolver.state_dir(env).exists()


def test_existing_file_requires_preview_and_exact_local_approval(project, monkeypatch, capsys):
    repo, env, path = project
    path.parent.mkdir(parents=True)
    focus = "Question the choice. Keep $HOME and $(nothing) literal.\n"
    path.write_text(focus)
    with pytest.raises(styles.StyleError, match="style init design") as err:
        styles.resolve("design", repo, env, offer=True)
    assert focus not in str(err.value)
    terminal(monkeypatch, "n")
    styles.init("design", repo, env)
    assert focus in capsys.readouterr().out
    with pytest.raises(styles.StyleError):
        styles.resolve("design", repo, env)
    terminal(monkeypatch, "y")
    styles.init("design", repo, env)
    assert path.read_text() == focus
    nested = repo / "nested"
    nested.mkdir()
    old = styles.resolve("design", nested, env, pin=True)
    assert old.text.count(focus) == 1
    path.write_text(focus + "A second choice.\n")
    with pytest.raises(styles.StyleError, match="style init design"):
        styles.resolve("design", repo, env)
    assert styles.pinned("design", old.version, nested, env) == old
    terminal(monkeypatch, "y")
    styles.init("design", repo, env)
    assert styles.resolve("design", repo, env).version != old.version
    assert styles.pinned("design", old.version, repo, env) == old
    second = repo.parent / "other"
    other = second / ".agentik/styles/design.md"
    other.parent.mkdir(parents=True)
    other.write_bytes(path.read_bytes())
    with pytest.raises(styles.StyleError):
        styles.resolve("design", second, env)
    with pytest.raises(styles.StyleError):
        styles.pinned("design", old.version, second, env)


def test_pin_is_private_and_verified(project):
    repo, env, _ = project
    result = styles.resolve("design", repo, env, pin=True)
    assert styles.pinned("design", result.version, repo, env) == result
    assert styles.resolve("design", repo, env, pin=True) == result
    for name, version in (("execution", result.version), ("design", "../bad")):
        with pytest.raises(styles.StyleError):
            styles.pinned(name, version, repo, env)
    snapshot, = [p for p in resolver.state_dir(env).rglob("*") if p.is_file()]
    assert stat.S_IMODE(snapshot.stat().st_mode) == 0o600
    assert stat.S_IMODE(snapshot.parent.stat().st_mode) == 0o700
    snapshot.write_text("altered")
    with pytest.raises(styles.StyleError):
        styles.pinned("design", result.version, repo, env)
    snapshot.unlink()
    with pytest.raises(styles.StyleError):
        styles.pinned("design", result.version, repo, env)


@pytest.mark.parametrize("content", [b"", b"  ", b"\xff", b"\x1b[0m", b"\0", b"x" * 8193])
def test_invalid_focus_never_previewed(project, monkeypatch, content):
    repo, env, path = project
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    terminal(monkeypatch, "y")
    with pytest.raises(styles.StyleError):
        styles.init("design", repo, env)
    with pytest.raises(styles.StyleError):
        styles.resolve("design", repo, env)
    assert not resolver.state_dir(env).exists()


@pytest.mark.parametrize("kind", ["parent", "directory", "leaf", "fifo", "hardlink"])
def test_do_not_follow_focus_paths(project, monkeypatch, kind):
    repo, env, path = project
    outside = repo.parent / "outside"
    outside.mkdir()
    if kind == "parent":
        path.parent.parent.symlink_to(outside)
    elif kind == "directory":
        path.parent.parent.mkdir()
        path.parent.symlink_to(outside)
    else:
        path.parent.mkdir(parents=True)
        if kind == "fifo":
            os.mkfifo(path)
        elif kind == "leaf":
            path.symlink_to(outside / "missing")
        else:
            (outside / "file").write_text("secret")
            os.link(outside / "file", path)
    terminal(monkeypatch, "goals", "noise", "y")
    with pytest.raises(styles.StyleError):
        styles.resolve("design", repo, env, offer=True)
    with pytest.raises(styles.StyleError):
        styles.init("design", repo, env)
    assert not (outside / "design.md").exists() and not (outside / "styles").exists()
    assert not resolver.state_dir(env).exists()


@pytest.mark.parametrize("marks", [{"AGENTIK_ROLE": "worker"}, {"RELAY_ROW": "sample"},
                                     {"AGENTIK_HANDOFF": "prior"}, {"AGENTIK_CHAIN_GEN": "2"}])
def test_no_onboarding_in_a_worker_or_successor(project, monkeypatch, capsys, marks):
    repo, env, path = project
    terminal(monkeypatch, "d", "goals", "noise", "y")
    assert styles.resolve("design", repo, dict(env, **marks), offer=True).sources == ("shipped",)
    assert not capsys.readouterr().out
    assert not path.parent.parent.exists() and not resolver.state_dir(env).exists()


@pytest.mark.parametrize("existing", [False, True])
def test_focus_changed_during_preview_is_neither_replaced_nor_approved(project, monkeypatch, existing):
    repo, env, path = project
    path.parent.mkdir(parents=True)
    if existing:
        path.write_text("Original")
    terminal(monkeypatch)
    answers = iter(["goals", "noise"])

    def race(prompt):
        if "trust" in prompt.lower():
            path.write_text("Newer")
            return "y"
        return next(answers)

    monkeypatch.setattr(styles, "_ask", race)
    with pytest.raises(styles.StyleError):
        styles.init("design", repo, env)
    assert path.read_text() == "Newer"
    with pytest.raises(styles.StyleError, match="style init design"):
        styles.resolve("design", repo, env)


def test_cannot_redirect_private_state(project):
    repo, env, _ = project
    state = resolver.state_dir(env)
    state.mkdir(parents=True)
    outside = repo.parent / "outside"
    outside.mkdir(mode=0o700)
    (state / "styles").symlink_to(outside)
    with pytest.raises(styles.StyleError):
        styles.resolve("design", repo, env, pin=True)
    assert not list(outside.iterdir())


def test_shipped_prompts_are_part_of_the_frozen_library():
    from claude_session import install
    library, _, _ = install._source()
    files = install._walk(library)
    for name in styles.NAMES:
        assert f"claude_session/styles/{name}.md" in files


@pytest.mark.parametrize("marker,value", [
    ("CLAUDE_SESSION_HELPER", "1"), ("CLAUDE_SESSION_DEPTH", "1"),
    ("CLAUDE_SESSION_DEPTH", "broken"), ("RELAY_ROW", "build"),
    ("AGENTIK_ROLE", "worker"), ("CLAUDE_SESSION_PROFILE", "builder"),
    ("CLAUDE_SESSION_PROFILE", "service"), ("CLAUDE_SESSION_CONFIG", "worker"),
    ("AGENTIK_SESSION_MODE", " Unattended "), ("AGENTIK_SESSION_MODE", "print"),
    ("AGENTIK_SUPERVISOR_PID", "25"), ("AGENTIK_LAUNCH_ID", "launch"),
    ("AGENTIK_HANDOFF", "handoff"), ("AGENTIK_CHAIN_GEN", "2"),
    ("AGENTIK_CHAIN", "chain"), ("AGENTIK_CODEX_CHAIN", "chain"),
    ("CLAUDE_SESSION_CHAIN", "chain"), ("AGENTIK_SESSION_ID", "id"),
    ("AGENTIK_INTERACTIVE_WRAPPER", "1"), ("AGENTIK_AUGGIE_LAUNCH", "launch"),
    ("CODEX_THREAD_ID", "thread"), ("CLAUDECODE", "1"),
    ("ANTIGRAVITY_CONVERSATION_ID", "id"), ("AUGGIE_SESSION_ID", "id"),
    ("AUGMENT_SESSION_ID", "id"),
])
def test_marked_terminal_cannot_offer_create_or_approve(project, monkeypatch, capsys, marker, value):
    repo, env, focus = project
    env[marker] = value
    for answer in ("k", "d"):
        terminal(monkeypatch, answer, "a goal", "noise", "y")
        assert styles.resolve("design", repo, env, offer=True).sources == ("shipped",)
        assert sys.stdin.tell() == 0
    for exists in (False, True):
        if exists:
            focus.parent.mkdir(parents=True)
            focus.write_text("Unapproved project focus")
        terminal(monkeypatch, *(("y",) if exists else ("a goal", "noise", "y")))
        with pytest.raises(styles.StyleError, match="terminal"):
            styles.init("design", repo, env)
        assert sys.stdin.tell() == 0
        assert focus.exists() == exists
    assert not capsys.readouterr().out and not resolver.state_dir(env).exists()


def test_fresh_driver_can_draft_then_a_running_host_can_read(project, monkeypatch):
    repo, env, focus = project
    env.update(AGENTIK_ROLE="driver", AGENTIK_SESSION_MODE="interactive",
               CLAUDE_SESSION_DEPTH="0", CLAUDE_SESSION_PROFILE="frontier")
    terminal(monkeypatch, "d", "a goal", "noise", "y")
    chosen = styles.resolve("design", repo, env, offer=True, pin=True)
    assert chosen.sources == ("shipped", "project") and "a goal" in focus.read_text()
    env.update(AGENTIK_ROLE="worker", AGENTIK_LAUNCH_ID="launch")
    assert styles.resolve("design", repo, env) == chosen
    focus.write_text("Changed while the worker ran")
    assert styles.pinned("design", chosen.version, repo, env) == chosen
