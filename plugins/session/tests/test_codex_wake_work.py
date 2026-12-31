"""design/71 section 5, stages 2 and 3: `agentik session run --harness codex --wake-work`.

Every sender is a double, over a temporary state folder, checkout and charter; no Codex runs."""
import json

import pytest

from claude_session import codex_chain, codex_wake
from test_codex_chain import Fx as ChainFx, _run, box as _box
from test_codex_wake_setting import OFF, on

box = _box


# ---- the flag -------------------------------------------------------------------------------

def _supervised(box, plan, **kw):
    """The launch records of one chain run over the stub, each as its child found it."""
    fx = ChainFx({**box["env"], "STUB_PLAN": plan, "STUB_WAIT": "4"})
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=2, kill_grace=2, record_wait=5, **kw)
    docs, spawn = [], fx.spawn

    def seen(argv, env):
        docs.append(json.loads((c.home / "launch.json").read_text()))
        return spawn(argv, env)

    fx.spawn = seen
    assert c.run() == 0
    return docs, fx.said


def test_the_chain_keeps_the_flag_over_its_generations(box):
    on(box)
    docs, _ = _supervised(box, "respawn,quit", wake_work=True)
    assert [(d["gen"], d["wake"], d["wake_work"]) for d in docs] == [(1, True, True),
                                                                     (2, True, True)]


def test_without_the_flag_the_launch_record_is_as_before(box):
    on(box)
    docs, _ = _supervised(box, "quit")
    assert list(docs[0]) == ["gen", "cwd", "base", "incoming", "charter_dir", "started", "wake",
                             "launched"]


def test_the_setting_off_leaves_a_launch_without_wakes_and_says_so(box):
    docs, said = _supervised(box, "quit", wake_work=True)
    assert "wake" not in docs[0] and "wake_work" not in docs[0]
    assert [s for s in said if "--wake-work" in s and "wake.codex" in s]


def test_the_command_refuses_the_flag_where_the_setting_is_off(box):
    line = ("run", "--harness", "codex", "--wake-work", "-n")
    rc, out, err = _run(box, *line)
    assert rc == 2 and "--wake-work needs wake.codex: on" in err and not out
    on(box)
    rc, out, err = _run(box, *line)
    assert rc == 0 and "AGENTIK_CODEX_CHAIN" in out, err


@pytest.mark.parametrize("host", ["claude", "agy", "auggie"])
def test_the_flag_is_for_codex_alone(box, host):
    rc, _, err = _run(box, "run", "--harness", host, "--wake-work", "-n")
    assert rc == 2 and "--wake-work requires --harness codex" in err


def test_a_preview_takes_no_flag(box):
    rc, _, err = _run(box, "run", "--harness", "codex", "--wake-work", "--preview")
    assert rc == 2 and "--preview" in err
