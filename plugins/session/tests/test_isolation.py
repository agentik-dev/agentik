"""What reaches a test from outside it: the sitting the suite is run from, and the test before.

The suite is run from inside sittings: a README-started orchestrator exports its role,
`agentik session start` its configuration, a relay child its depth, turn cap and model. None of
it may reach a test (round 2 F2); conftest clears them for every test.

Nor may a signal's disposition (row s2aa-gate-checkout, P4-25): a check's job leaves SIGTERM
ignored, as its process ends there, and a child inherits that. Where a test runs one in its own
process, each later test of that worker would start its children so."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITTING = {"CLAUDE_SESSION_PROFILE": "orchestrator", "CLAUDE_SESSION_CONFIG": "review",
           "CLAUDE_SESSION_HELPER": "1", "CLAUDE_SESSION_DEPTH": "1",
           "CLAUDE_SESSION_MAX_TURNS": "80", "CLAUDE_SESSION_MODEL": "claude-opus-5-5[1m]",
           "RELAY_ROW": "7",
           "ANTHROPIC_MODEL": "claude-opus-5-5"}


def test_conftest_clears_every_sitting_variable():
    from conftest import INHERITED
    assert set(SITTING) <= set(INHERITED)
    assert not set(INHERITED) & set(os.environ)


def test_a_suite_run_inside_an_orchestrator_sitting_passes():
    # the tests that read a role, a cap or the gate from the environment (review r2 F2)
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_hook_meter.py", "tests/test_hooks.py", "tests/test_models.py",
         "-k", "not a_suite_run_inside"],
        cwd=ROOT, env={**os.environ, **SITTING}, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:]


# Three tests that each leave SIGTERM as they did not find it, and after each one a test that
# looks. It sets its own start, so the process this runs in does not matter, whatever a test
# before this one left there.
LEAVES = """
import signal

import pytest

signal.signal(signal.SIGTERM, signal.SIG_DFL)


def found():
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL


def test_1_leaves_it_ignored():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def test_2_finds_it():
    found()


def test_3_leaves_a_handler():
    signal.signal(signal.SIGTERM, lambda *_: None)


def test_4_finds_it():
    found()


@pytest.fixture
def leaves_it_at_its_end(monkeypatch):
    yield
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def test_5_has_a_fixture_that_leaves_it_ignored(leaves_it_at_its_end):
    pass


def test_6_finds_it():
    found()
"""


# The same where what a test finds is a handler: it is put back, and not the default.
FINDS_A_HANDLER = """
import signal


def handler(*_):
    pass


signal.signal(signal.SIGTERM, handler)


def test_1_leaves_it_ignored():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def test_2_finds_the_handler():
    assert signal.getsignal(signal.SIGTERM) is handler


def test_3_leaves_the_default():
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


def test_4_finds_the_handler():
    assert signal.getsignal(signal.SIGTERM) is handler
"""

# A handler that was not set from Python reads as None, which `signal.signal` refuses. The read
# is stood in for here, before the conftest's fixture of each test; `real` still tells the truth.
FINDS_NONE = """
import signal

import pytest

real = signal.getsignal


def handler(*_):
    pass


@pytest.fixture(scope="module", autouse=True)
def reads_none():
    signal.getsignal = lambda _: None
    yield
    signal.getsignal = real


def test_1_reads_none_and_leaves_a_handler():
    assert signal.getsignal(signal.SIGTERM) is None
    signal.signal(signal.SIGTERM, handler)


def test_2_finds_nothing_was_set_back():
    assert real(signal.SIGTERM) is handler
"""


def under_this_conftest(tmp_path, text):
    """`text` as a test file, under this suite's conftest, in one process of its own and in the
    file's order."""
    (tmp_path / "test_leaves.py").write_text(text)
    path = os.pathsep.join([str(ROOT / "tests"), os.environ["PYTHONPATH"]])
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "conftest",
         "--rootdir", str(tmp_path), "test_leaves.py"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": path}, capture_output=True, text=True,
        timeout=120)


def test_a_test_that_leaves_sigterm_changed_changes_no_later_test(tmp_path):
    r = under_this_conftest(tmp_path, LEAVES)
    assert r.returncode == 0 and "6 passed" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_a_test_that_finds_a_sigterm_handler_leaves_that_handler(tmp_path):
    r = under_this_conftest(tmp_path, FINDS_A_HANDLER)
    assert r.returncode == 0 and "4 passed" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


def test_a_sigterm_handler_that_reads_as_none_is_no_error(tmp_path):
    r = under_this_conftest(tmp_path, FINDS_NONE)
    assert r.returncode == 0 and "2 passed" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
