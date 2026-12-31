"""Replay supervised preview decisions without host, checkout or private inputs."""
from dataclasses import replace

import pytest

from claude_session import preview


CODEX = preview.LaunchFacts(
    host="codex", profile="frontier", executable="/tools/codex", driver=None,
    nested=False, starter=False, directory_configured=True, prompt_problem=None,
    restart_enabled=True, charter=preview.CharterFacts(selected="note.md"),
    private=False, brief_problem=None, hooks="present", policy="present")


def test_replay_uses_only_saved_observations(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("decision collected new observations")

    monkeypatch.setattr(preview.shutil, "which", unexpected)
    monkeypatch.setattr(preview, "_nested", unexpected)
    monkeypatch.setattr(preview, "_file_state", unexpected)
    monkeypatch.setattr(preview, "_charter_facts", unexpected)
    monkeypatch.setattr(preview, "_restart_hold", unexpected)
    report = preview.decide(CODEX)
    assert report["readiness"] == "unknown"
    assert report["charter"] == "note.md" and report["rotation"] == "checkpoint"
    assert report["protections"] == dict(hooks="present", policy="present",
                                         trust="unknown", observed="unknown")
    for hold, hint in (("ledger", "ledger"), ("cap", "restart cap")):
        held = preview.decide(replace(CODEX, restart_hold=hold))
        assert held.keys() == report.keys()
        assert hint in held["next"] and held["readiness"] == "blocked"
        assert held["rotation"] == "disabled" and held["charter"] == report["charter"]
    report["blockers"].append("changed")
    report["protections"]["trust"] = "changed"
    again = preview.decide(CODEX)
    assert again["blockers"] == [] and again["protections"]["trust"] == "unknown"


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_driver_precedes_missing_binary_and_does_not_select_a_charter(host):
    facts = replace(CODEX, host=host, executable=None)
    report = preview.decide(facts)
    assert report["next"] == report["blockers"][0] == "Install agentik-harness or check PATH."
    assert report["blockers"][1] == f"Check the {host} executable and PATH."
    assert report["rotation"] == "delegated" and report["charter"] is None
    assert report["driver_version"] == "unknown"


def test_independent_blockers_keep_their_order_and_checkpoint_limit():
    facts = replace(CODEX, nested=True, prompt_problem="prompt refused", restart_enabled=None,
                    charter=preview.CharterFacts("note.md", "closed", outside_root=True))
    report = preview.decide(facts)
    assert report["next"] == report["blockers"][0]
    assert report["blockers"] == [
        "Inside an agent session. Start from a plain terminal.",
        "prompt refused", "Check the Session restart settings for this profile.",
        "closed", "Start Codex at the repository root to enable checkpointing."]
    assert report["rotation"] == "disabled" and report["readiness"] == "blocked"


@pytest.mark.parametrize("problem", [None, "unreadable"])
def test_private_preview_never_falls_back_to_a_task(problem):
    report = preview.decide(replace(CODEX, host="claude", private=True, brief_problem=problem))
    assert report["input_valid"] is (problem is None)
    assert report["next"] == (problem or "Private launches are disabled. No queue task will be selected.")
    assert report["readiness"] == "blocked" and report["rotation"] == "disabled"
    assert report["source"] == "brief" and report["charter"] is None
    assert not report["launch_supported"]
