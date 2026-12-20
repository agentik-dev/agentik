"""Row s1-codex-owner-confirm: a Codex session is never taken for the owner.

R1: wherever the suite asks whether a caller is an agent, so that an owner's confirmation is
refused to it, Codex is an agent: a variable of the prefix `CODEX_` and a process named `codex`,
case folded, beside the others. R2: the three copies of the lists (this plugin's gatesconfirm,
the decisions plugin's batchaccept, the harness plugin's inbox) cross a package boundary, so a
test holds them equal; this one runs in each of the three plugins' suites."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from claude_session import gatesconfirm
from test_eg2_gates_write import (CHECKOUT, FakeTty, _no_ask, _try, fake_host,  # noqa: F401
                                  lw)
from test_eg5_confirm import DEV, REMOVAL

PERSON = ["zsh", "login", "launchd"]


# ---- R1, check 1: the variable and the ancestor ------------------------------------------------

@pytest.mark.parametrize("var", ["CODEX_THREAD_ID", "CODEX_HOME", "CODEX_SANDBOX"])
def test_a_codex_variable_is_an_agents_session(var):
    why = gatesconfirm.in_session({"HOME": "/h", var: "x"}, lambda: PERSON)
    assert why == f"the environment holds {var}"


@pytest.mark.parametrize("name", ["codex", "Codex", "/opt/x/bin/codex", "-codex"])
def test_a_codex_ancestor_is_an_agents_session(name):
    why = gatesconfirm.in_session({"HOME": "/h"}, lambda: ["zsh", name, "launchd"])
    assert why == "an ancestor process is `codex`"


def test_a_person_with_no_agents_mark_passes():
    env = {"HOME": "/h", "MYCODEX_X": "1", "CODEXX": "1"}
    assert gatesconfirm.in_session(env, lambda: PERSON + ["codexbar"]) is None


def test_gates_write_refuses_a_codex_variable_before_the_terminal_opens(lw):
    rc, _, err = _try(lw, lw.clist, REMOVAL, env=dict(lw.env, CODEX_THREAD_ID="x"), tty=_no_ask)
    assert rc == 1 and "CODEX_THREAD_ID" in err and "terminal of your own" in err, err
    assert lw.clist.read_text() == CHECKOUT


@pytest.mark.parametrize("name", ["codex", "Codex"])
def test_gates_write_refuses_a_codex_ancestor_before_the_terminal_opens(lw, name):
    rc, _, err = _try(lw, lw.clist, REMOVAL, ancestors=lambda: ["zsh", name, "launchd"],
                      tty=_no_ask)
    assert rc == 1 and "`codex`" in err and "terminal of your own" in err, err
    assert lw.clist.read_text() == CHECKOUT


# ---- R1, check 2: a codex process attached to the terminal -------------------------------------

@pytest.mark.parametrize("cmd", ["codex", "/opt/x/bin/codex", "Codex", "node /opt/x/bin/codex"])
def test_a_codex_process_on_the_device_refuses(lw, cmd):
    table = fake_host()["procs"]() + [(300, 1, DEV, cmd)]
    tty = FakeTty()
    rc, _, err = _try(lw, lw.clist, REMOVAL, tty=tty, host=fake_host(procs=table))
    assert rc == 1 and "`codex`" in err and DEV in err, err


# ---- R2: the copies are equal ------------------------------------------------------------------

# each copy's file below the repository's top, and its names for the four lists
COPIES = {
    "plugins/session/plugin/lib/claude_session/gatesconfirm.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/decisions/plugin/lib/decisions/batchaccept.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/harness/plugin/lib/agentik_suite/inbox.py":
        ("MARKERS", "FAMILIES", "OWNER_NAMES", "AGENTS"),
}


def _top() -> Path:
    for d in Path(__file__).resolve().parents:
        if (d / "components.tsv").is_file() and (d / "plugins").is_dir():
            return d
    raise AssertionError("no repository top above this test")


def _lists(path: Path, names) -> tuple:
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names:
            found[node.targets[0].id] = ast.literal_eval(node.value)
    assert set(found) == set(names), (path, sorted(found))
    return tuple(found[n] for n in names)


def test_r2_the_three_copies_of_the_lists_are_equal():
    top = _top()
    seen = {rel: _lists(top / rel, names) for rel, names in COPIES.items()}
    assert len(set(seen.values())) == 1, seen
    families, agents = next(iter(seen.values()))[1], next(iter(seen.values()))[3]
    assert "CODEX_" in families and "codex" in agents
