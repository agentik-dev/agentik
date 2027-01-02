"""The introduction is read-only. Compatibility launch forms remain separate."""
import json

import pytest

from claude_session import cli
from test_ux15_cli_term import _run

SETUP = "./plugins/harness/setup --host claude --dry-run"
PREVIEW = "agentik session run --harness claude --preview"
INSPECT = "agentik session resume --inspect"


@pytest.mark.parametrize("args", [(), ("help",), ("--help",), ("--plain", "help"),
                                  ("--accessible", "help"), ("help", "all")])
def test_first_read_is_consistent_and_launch_free(args, monkeypatch, tmp_path):
    def forbidden(*a, **kw):
        raise AssertionError("help must not launch or inspect a project")

    monkeypatch.setenv("COLUMNS", "52")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "cmd_run", forbidden)
    monkeypatch.setattr(cli, "cmd_start", forbidden)
    monkeypatch.setattr(cli, "cmd_resume", forbidden)
    code, out, err = _run(*args)
    assert code == (0 if args else 2)
    assert not (err if args else out)
    text = out or err
    assert text.index(SETUP) < text.index(PREVIEW) < text.index(INSPECT) < text.index("help advanced")
    assert "start " not in text.split(SETUP)[0]
    assert "\x1b" not in text
    assert not list(tmp_path.iterdir())


def test_advanced_help_cannot_be_a_launch_or_change_the_verb_inventory():
    rc, out, err = _run("help", "advanced")
    assert rc == 0 and not err
    for phrase in ("start", "akt", "--dry-run", "--host", "unattended", "driver"):
        assert phrase in out
    rc, raw, err = _run("describe", "--json")
    assert rc == 0 and not err
    verbs = [v["name"] for v in json.loads(raw)["verbs"]]
    assert verbs[:3] == ["start", "config", "doctor"]
    assert "advanced" not in verbs
    assert _run("advanced")[0] == 2
