"""The hooks read the settings of the environment they were given, and the shared small
JSON reader reads a stamp to its end."""

import dataclasses
import json
import os

from claude_session import hooks, policystore, store


def test_state_reads_the_reserve_policy_of_the_given_environment(tmp_path, monkeypatch):
    homes = {}
    for name, pct in (("process", 5.0), ("given", 3.0)):
        home = tmp_path / name
        home.mkdir()
        env = {"PATH": os.defpath, "HOME": str(home)}
        policystore.save_policy(
            dataclasses.replace(policystore.load_policy(env), reserve_pct=pct), env)
        homes[name] = env
    for key in list(os.environ):
        monkeypatch.delenv(key)
    for key, value in homes["process"].items():
        monkeypatch.setenv(key, value)
    seen = []
    real = policystore.load_policy

    def spy(env=None):
        value = real(env)
        seen.append(value.reserve_pct)
        return value

    monkeypatch.setattr(policystore, "load_policy", spy)
    hooks.state(None, homes["given"])
    assert seen and set(seen) == {3.0}, seen


def test_small_json_reads_a_stamp_past_one_short_read(tmp_path, monkeypatch):
    path = tmp_path / "activity.json"
    value = {"helper": "x" * 200}
    path.write_text(json.dumps(value), encoding="utf-8")
    real = os.read
    monkeypatch.setattr(store.os, "read", lambda fd, n: real(fd, min(n, 16)))
    assert store.small_json(path) == value
    assert hooks._small_json(path) == value
