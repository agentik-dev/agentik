"""Exercise style selection at session run and the actual Codex child boundary."""
import io
import json
import os
import re
import sys
from unittest.mock import Mock

import pytest

from claude_session import chain, cli, codex_chain
from test_codex_chain import Fx, _starts, box  # noqa: F401 (the fixture)


@pytest.fixture
def launch(box, monkeypatch):
    env = dict(box["env"], STUB_PLAN="respawn,quit", STUB_WAIT="12")
    (box["crate"] / "history/sittings").mkdir(parents=True)
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(chain, "run_guards", lambda *args: {"floor": 0, "settle": 0})
    fx = Fx(env)
    monkeypatch.setattr(codex_chain, "Effects", lambda: fx)
    return fx


def refuse(*args):
    with pytest.raises(SystemExit) as exc:
        cli.main(list(args))
    assert exc.value.code == 2


def test_cli_style_show_and_help(launch, capsys):
    assert cli.main(["style", "show", "design"]) == 0
    design = capsys.readouterr().out
    assert "owner" in design.lower()
    assert cli.main(["style", "show", "execution"]) == 0
    execution = capsys.readouterr().out
    assert "assignment" in execution.lower() and execution != design
    for verb in ("run", "style"):
        with pytest.raises(SystemExit) as done:
            cli.main([verb, "--help"])
        assert done.value.code == 0
        out = capsys.readouterr().out.lower()
        assert "design" in out and "execution" in out
        if verb == "run":
            assert "--style" in out and "agy" in out and "codex" in out
    refuse("style", "show", "desgin")
    err = capsys.readouterr().err
    assert "design" in err and "execution" in err


@pytest.mark.parametrize("host,options,mode,role", [
    ("codex", ["--profile", "builder"], "interactive", "builder"),
    ("agy", ["--", "-p", "Test this design"], "print", "driver"),
    ("agy", [], "interactive", "driver"),
])
def test_styled_dry_run_is_read_only(box, launch, capsys, host, options, mode, role):
    before = set(box["tmp"].rglob("*"))
    assert cli.main(["run", "--style", "design", "--host", host, "-n", *options]) == 0
    out = capsys.readouterr().out
    for word in (host, "shipped", mode, role, "design"):
        assert word in out
    assert re.search(r"[a-f0-9]{64}", out)
    assert "Test this design" not in out and "Read the newest charter" not in out
    assert before == set(box["tmp"].rglob("*"))


def test_cli_style_init(launch, monkeypatch, capsys):
    from claude_session import styles
    invite = Mock()
    monkeypatch.setattr(styles, "init", invite)
    refuse("style", "init", "design", "--no-input")
    invite.assert_not_called()
    assert cli.main(["style", "init", "execution"]) == 0
    invite.assert_called_once_with("execution", os.getcwd(), os.environ)
    assert not capsys.readouterr().out


@pytest.mark.parametrize("args", [
    [], ["--host", "auggie"], ["--host", "claude"],
    ["--host", "codex", "--unattended"], ["--host", "codex", "--diagnose"],
    ["--host", "codex", "--", "--model", "m", "resume"],
    ["--host", "codex", "--", "--cd", "other"],
    ["--host", "agy", "--", "-r", "abc"],
    ["--host", "agy", "--", "-m", "-p"],
    ["--host", "codex", "--", "-m", "-C"],
    ["--host", "agy", "--", "--model", "m", "-p", "first", "-i", "second"],
    ["--host", "agy", "--", "-p"], ["--host", "agy", "--", "-p= "],
    ["--host", "agy", "--", "--", "one", "two"],
])
def test_no_offer_or_pin_for_unsupported_combination(box, launch, monkeypatch, args):
    from claude_session import styles
    resolve = Mock(side_effect=AssertionError("unexpected style resolution"))
    monkeypatch.setattr(styles, "resolve", resolve)
    refuse("run", "--style", "execution", "-n", *args)
    assert not box["log"].exists()


def test_untrusted_focus_and_prelaunch_guards(box, launch, monkeypatch, capsys):
    from claude_session import styles
    focus = box["crate"] / ".agentik/styles/design.md"
    focus.parent.mkdir(parents=True)
    focus.write_text("PRIVATE_FOCUS")
    args = ["run", "--style", "design", "--host", "codex"]
    refuse(*args, "--dry-run")
    out = capsys.readouterr()
    assert "PRIVATE_FOCUS" not in out.err + out.out
    monkeypatch.setattr(styles, "resolve", Mock(side_effect=AssertionError("unexpected offer")))
    monkeypatch.setattr(chain, "on_tty", lambda: False)
    refuse(*args)
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setenv("AGENTIK_CODEX_CHAIN", "nested")
    refuse(*args)
    assert not box["log"].exists()


@pytest.mark.parametrize("options,offer", [
    ([], True), (["--profile", "builder"], False), (["--no-input"], False),
])
def test_bootstrap_only_for_interactive_driver(box, launch, monkeypatch, options, offer):
    from claude_session import styles
    spy = Mock(side_effect=styles.StyleError("no launch"))
    monkeypatch.setattr(styles, "resolve", spy)
    with pytest.raises(SystemExit) as exc:
        rc = cli.main(["run", "--host", "codex", "--style", "design", *options])
        raise SystemExit(rc)
    assert exc.value.code == 2
    assert spy.call_args.kwargs["offer"] is offer
    assert not box["log"].exists()


@pytest.mark.parametrize("native,offer", [
    ([], True), (["--model", "m", "-i", "Question?"], True),
    (["-p", "Read WORKER.md"], False), (["--print=commission"], False),
    (["--", "commission"], False),
])
def test_agy_reference_precedes_host_boundary(box, launch, monkeypatch, native, offer):
    from claude_session import styles
    for name in ("agentik-harness", "agy"):
        (box["stubs"] / name).touch(mode=0o755)
    spy = Mock(wraps=styles.resolve)
    monkeypatch.setattr(styles, "resolve", spy)
    execute = Mock(side_effect=SystemExit(17))
    monkeypatch.setattr(os, "execve", execute)
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "--host", "agy", "--style", "execution", "--", *native])
    assert exc.value.code == 17
    argv = execute.call_args.args[1]
    assert argv[1:5] == ["session", "--driver", "agy", "--auto-rotate"]
    assert re.fullmatch(r"--session-style=execution:[a-f0-9]{64}", argv[5])
    assert argv[6:] == ["--", *native]
    assert spy.call_args.kwargs["offer"] is offer


def test_styled_prompt_includes_guidance_and_tag_in_size_limit(box, launch, monkeypatch):
    from claude_session import styles
    monkeypatch.setattr(styles, "resolve", Mock(side_effect=AssertionError("unexpected offer")))
    monkeypatch.setattr(codex_chain, "PROMPT_MAX", len(codex_chain.METER) + 200)
    refuse("run", "--host", "codex", "--style", "design")
    assert not box["log"].exists()


def test_style_survives_handoff_without_replaying_the_request(box, launch, monkeypatch, capsys):
    from claude_session import styles
    focus = box["crate"] / ".agentik/styles/design.md"
    focus.parent.mkdir(parents=True)
    focus.write_text("Keep the diagram still")
    with monkeypatch.context() as term:
        stream = io.StringIO("yes\n")
        term.setattr(stream, "isatty", lambda: True)
        term.setattr(sys, "stdin", stream)
        term.setattr(sys.stdout, "isatty", lambda: True)
        assert cli.main(["style", "init", "design"]) == 0
    assert "Keep the diagram still" in capsys.readouterr().out
    assert cli.main(["run", "--host", "codex", "--style", "design", "-n"]) == 0
    preview = capsys.readouterr().out
    assert "shipped,project" in preview and "Keep the diagram still" not in preview
    stub = box["stubs"] / "codex"
    # Have the stub actually read the pin, then change the project file before restart.
    check = r'''
import re, subprocess
m = re.search(r"agentik session style show design --pinned ([a-f0-9]{64})", sys.argv[-1])
result = subprocess.run([sys.executable, "-m", "claude_session", "style", "show", "design",
                         "--pinned", m[1]], capture_output=True, timeout=10, check=True)
log.with_suffix(".style%d" % n).write_bytes(result.stdout)
if n == 1:
    focus = pathlib.Path(".agentik/styles/design.md")
    focus.parent.mkdir(parents=True, exist_ok=True)
    focus.write_text("PRIVATE_FOCUS")
'''
    stub.write_text(stub.read_text().replace("plan = os.environ", check + "plan = os.environ"))
    spy = Mock(wraps=styles.resolve)
    monkeypatch.setattr(styles, "resolve", spy)
    assert cli.main(["run", "--host", "codex", "--style", "design", "--profile", "frontier",
                     "--", "-m", "made-up"]) == 0
    spy.assert_called_once()
    log = box["log"]
    assert log.with_suffix(".style1").read_bytes() == log.with_suffix(".style2").read_bytes()
    assert b"PRIVATE_FOCUS" not in log.with_suffix(".style2").read_bytes()
    assert log.with_suffix(".style2").read_bytes().count(b"Keep the diagram still") == 1
    assert "Keep the diagram still" not in log.read_text()
    starts = [json.loads(row.split(" ", 2)[2]) for row in _starts(log.read_text().splitlines())]
    assert len(starts) == 2
    for argv in starts:
        assert argv[:-1] == list(codex_chain.AUTO_REVIEW) + ["-m", "made-up", "--"]
        prompt = argv[-1]
        assert prompt.count("agentik session style show design --pinned") == 1
        assert codex_chain.METER in prompt and "PRIVATE_FOCUS" not in prompt
        assert len(prompt) <= codex_chain.PROMPT_MAX
        assert re.search(r"\[agentik chain .+ [a-f0-9]{16}\]$", prompt)
    assert "Read the newest charter" in starts[0][-1]
    assert "Read the newest charter" not in starts[1][-1]
    assert "$AGENTIK_HANDOFF" in starts[1][-1] and "resume --inspect" in starts[1][-1]


def test_changed_pin_stops_before_restart(box, launch, monkeypatch):
    from claude_session import styles
    original = styles.pinned

    def lose_pin(*args):
        if box["log"].exists():
            raise styles.StyleError("missing style snapshot")
        return original(*args)

    monkeypatch.setattr(styles, "pinned", lose_pin)
    assert cli.main(["run", "--host", "codex", "--style", "execution", "--no-input"]) == 2
    assert len(_starts(box["log"].read_text().splitlines())) == 1
    assert any("missing style snapshot" in line for line in launch.said)


@pytest.mark.parametrize("host", ["codex", "agy"])
@pytest.mark.parametrize("marker,value", [
    ("CLAUDE_SESSION_HELPER", "1"), ("AGENTIK_SESSION_MODE", "unattended"),
    ("CLAUDE_SESSION_PROFILE", "builder"),
])
def test_marked_launch_uses_default_without_reading_the_terminal(
        box, launch, monkeypatch, capsys, host, marker, value):
    monkeypatch.setenv(marker, value)
    answers = io.StringIO("d\nattention\nnoise\ny\n")
    monkeypatch.setattr(answers, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", answers)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    args = ["run", "--host", host, "--style", "execution"]
    if host == "agy":
        for name in ("agentik-harness", "agy"):
            (box["stubs"] / name).touch(mode=0o755)
        execute = Mock(side_effect=SystemExit(17))
        monkeypatch.setattr(os, "execve", execute)
        with pytest.raises(SystemExit) as exc:
            cli.main(args)
        assert exc.value.code == 17
        version = execute.call_args.args[1][5].split(":")[-1]
    else:
        monkeypatch.setenv("STUB_PLAN", "quit")
        assert cli.main(args) == 0
        start, = _starts(box["log"].read_text().splitlines())
        version = re.search(r"--pinned ([a-f0-9]{64})", start)[1]
    assert answers.tell() == 0 and not capsys.readouterr().out
    refuse("style", "init", "execution")
    assert answers.tell() == 0 and "terminal" in capsys.readouterr().err
    assert not (box["crate"] / ".agentik").exists()
    assert not list(box["state"].rglob("*.approved"))
    assert not list(box["state"].rglob("*.defaults"))
    assert cli.main(["style", "show", "execution", "--pinned", version]) == 0
    assert "evidence" in capsys.readouterr().out


@pytest.mark.parametrize("style", [None, "design"])
def test_first_prompt_bound_counts_separator_and_tag_once(box, launch, monkeypatch, style):
    from claude_session import style_args
    name = "sample"
    base = ["run", "--host", "codex", "--chain", name, "-n"]
    reserve = 1 + len(codex_chain.tag(name))
    if style:
        base.extend(["--style", style])
        reserve += len(style_args.guidance(style, "0" * 64))
    section = {"profile": "frontier", "run": {"prompt": "task"}}
    monkeypatch.setattr(cli, "_codex_session", lambda *a: section)
    monkeypatch.setattr(codex_chain, "PROMPT_MAX", len(codex_chain.prompt("task")) + reserve)
    assert cli.main(base) == 0
    section["run"]["prompt"] += "!"
    refuse(*base)


def test_successor_bound_includes_tag_before_spawn(box, launch, monkeypatch):
    # Allow the first prompt but not the longer handoff instruction plus tag.
    name = "sample"
    monkeypatch.setattr(codex_chain, "PROMPT_MAX",
                        len(codex_chain.prompt("task")) + 1 + len(codex_chain.tag(name)))
    monkeypatch.setattr(cli, "_codex_session",
                        lambda *a: {"profile": "frontier", "run": {"prompt": "task"}})
    assert cli.main(["run", "--host", "codex", "--chain", name]) == 2
    assert len(_starts(box["log"].read_text().splitlines())) == 1
    assert any("character limit" in line for line in launch.said)
