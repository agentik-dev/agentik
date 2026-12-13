"""Brief M5f of r1-runner-core, session's rulings, each red at the commit before its fix.

M5f-R7 (F5, second half): `deliver` reads the eight names a landing drops from where M5 left
`DROPPED`, the core's `land`, through session's re-export; no written-out copy.
M5f-R8 (M4-N3): the seam's `kept` takes a keyword `main=True`; session's passes it on to
`kept_check`, and both classes' `kept` have one signature.
"""

import inspect
import sys

import pytest

from agentik_runner import land as core_land
from claude_session import deliver, land


def test_m5f_r7_deliver_reads_dropped():
    assert deliver.DROP is core_land.DROPPED
    assert land.DROPPED is core_land.DROPPED
    assert len(core_land.DROPPED) == 8


def test_m5f_r8_the_keyword_reaches_kept_check(monkeypatch):
    calls = []
    monkeypatch.setattr(land, "kept_check", lambda *a, **k: calls.append((a, k)) or ("id", ""))
    args = ("root", "repo", "tree", "b", "given", "head", "ours")
    assert land.SessionChecks().kept(*args, main=False) == ("id", "")
    assert land.SessionChecks().kept(*args) == ("id", "")
    assert calls == [(args, {"main": False}), (args, {})]     # True: kept_check's default


def test_m5f_r8_one_signature():
    assert inspect.signature(land.SessionChecks.kept) == \
        inspect.signature(core_land.PlainChecks.kept)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
