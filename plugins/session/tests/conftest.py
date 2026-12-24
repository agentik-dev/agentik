"""The suite never reads or writes the user's state (ADV6-6, ADV6's test 3).

At import, before any test module imports `claude_session`, `HOME` and `XDG_STATE_HOME`
point at a sentinel root holding a poisoned `meter.json` for every session id the suite
uses: code that escapes the per-test roots below lands there, reads a sitting past its
ceilings, and the session teardown finds the sentinel changed. Each test then gets its
own temp `HOME` and `XDG_STATE_HOME` (and `config.STATE_DIR` to match). The sentinel
root is removed at interpreter exit, after the session's poison check (ADV10-11 a): no
pytest process, the collection child included, leaves a temp root behind.

The suite is run from inside sittings, so what a sitting exports never reaches a test
(round 2 F2): `INHERITED` is cleared at import and again for every test. A test that
needs a role, a configuration, a helper mark, a depth or a turn cap sets its own.

The commands tests start keep their bytecode in one folder for the whole pytest process
(CACHE), so only the first start compiles the package; `forget_made_code` drops, before each
test, what an earlier test's own code compiled to. A test that means a cold start, or asks
where the cache goes, names an `XDG_CACHE_HOME` of its own.
"""
import atexit
import contextlib
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

import pytest

# The package lives in the plugin (sc2): every child the suite starts finds it the same way.
_LIB = str(Path(__file__).resolve().parents[1] / "plugin" / "lib")
sys.path.insert(0, _LIB)
_VENDOR = os.path.join(_LIB, "_vendor")  # the vendored bundle (make build-plugins)
sys.path.insert(1, _VENDOR)

# Every session id a test uses, and the fixture transcripts' own.
SENTINEL_SIDS = ("test-session", "cli-sess-0000-1111-2222", "sess-1", "meter-sess-1", "t",
                 "test-sess-0000-1111-2222", "g", "cfg-sess-0000-1111-2222",
                 "a-different-session-9999")
POISON = (b'{"poisoned": "the suite read the sentinel root, not its temp state",'
          b' "pct_context": 100.0, "pct_turns": 100.0, "turns": 400, "context": 180000}\n')

_SENTINEL = Path(tempfile.mkdtemp(prefix="agentik-session-sentinel-"))
atexit.register(shutil.rmtree, _SENTINEL, ignore_errors=True)
_ENV = pytest.MonkeyPatch()
_ENV.setenv("PYTHONPATH", _LIB + os.pathsep + _VENDOR)
_ENV.setenv("HOME", str(_SENTINEL))
_ENV.setenv("XDG_STATE_HOME", str(_SENTINEL / ".local" / "state"))
# The launcher's bytecode cache is `$XDG_CACHE_HOME/agentik/pycache`, else under HOME, which is
# new for each test. This one folder serves the process, a worker its own, and an exported
# XDG_CACHE_HOME, the live cache, is never used. Removed at exit, as the sentinel is.
CACHE = Path(os.path.realpath(tempfile.mkdtemp(prefix="agentik-session-cache-")))
atexit.register(shutil.rmtree, CACHE, ignore_errors=True)
_ENV.setenv("XDG_CACHE_HOME", str(CACHE))
# The configured model (ANTHROPIC_MODEL); the role the README's start steps export
# (CLAUDE_SESSION_PROFILE) and the configuration `agentik session start` sets
# (CLAUDE_SESSION_CONFIG); the helper mark, the depth and the turn cap a sitting's
# helpers and relay children carry; the model a relay child's launcher names (S28); the
# relay's row; a respawn launcher's chain.
INHERITED = ("ANTHROPIC_MODEL", "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CONFIG",
             "CLAUDE_SESSION_HELPER", "CLAUDE_SESSION_DEPTH", "CLAUDE_SESSION_MAX_TURNS",
             "CLAUDE_SESSION_MODEL",
             "RELAY_ROW", "CLAUDE_SESSION_CHAIN",
             # the mark of the gate job the suite runs in (packet FW4c)
             "CLAUDE_SESSION_GATE_JOB",
             # the marks of the Claude Code session the suite runs in, which `run`
             # refuses (S20 ruling 10)
             "CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
             "AGENTIK_HOST", "AGENTIK_CHAIN", "AGENTIK_CHAIN_GEN", "AGENTIK_CODEX_CHAIN",
             "AGENTIK_HANDOFF", "CODEX_THREAD_ID",
             # the marks of an engine `security-review` started, which the pin rule reads
             # (packet sr1b G1; review 1 F8)
             "AGENTIK_SECURITY_RUN", "CLAUDE_CODE_SUBAGENT_MODEL",
             "CLAUDE_CODE_SUBAGENT_MODEL_FORCE",
             # the prompt cache's lifetime and the provider, which `rules.lifetime` reads (S30)
             "FORCE_PROMPT_CACHING_5M", "CLAUDE_CODE_PROMPT_CACHE_TTL", "ENABLE_PROMPT_CACHING_1H",
             "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
             "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_MANTLE", "CLAUDE_PROJECT_DIR",
             "DISABLE_PROMPT_CACHING", "DISABLE_PROMPT_CACHING_HAIKU",
             "DISABLE_PROMPT_CACHING_SONNET", "DISABLE_PROMPT_CACHING_OPUS",
             "DISABLE_PROMPT_CACHING_FABLE", "CLAUDE_CONFIG_DIR",
             "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL")
for _k in INHERITED:
    _ENV.delenv(_k, raising=False)
from claude_session.config import APP  # noqa: E402  (after the env: STATE_DIR is read at import)

_PLANTED = []
for _sid in SENTINEL_SIDS:
    _p = _SENTINEL / ".local" / "state" / APP / "sessions" / _sid / "meter.json"
    _p.parent.mkdir(parents=True)
    _p.write_bytes(POISON)
    _PLANTED.append(_p)


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


_BEFORE = _tree(_SENTINEL)


@pytest.fixture(scope="session", autouse=True)
def sentinel_state_root():
    """ADV6's test 3: after the whole run, the sentinel root is byte-for-byte as planted."""
    yield _SENTINEL
    try:
        assert _tree(_SENTINEL) == _BEFORE, "a test wrote under the sentinel HOME"
        assert all(p.read_bytes() == POISON for p in _PLANTED)
    finally:
        _ENV.undo()


_TEMP = {tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir())}


def forget_made_code(*roots) -> None:
    """Leave in CACHE only what the plugin under test and Python's own library compiled to.
    Python takes a cached file by its source's path, size and whole second, so code a test
    wrote could otherwise run for a later test's at the same path. All such code is under the
    temporary folder or `roots`; the cache repeats a source's whole path below its prefix."""
    prefix = CACHE / "agentik" / "pycache"
    for at in _TEMP.union(*({str(r), os.path.realpath(r)} for r in roots)):
        shutil.rmtree(prefix / at.lstrip("/"), ignore_errors=True)
    for folder, ours in ((CACHE, "agentik"), (CACHE / "agentik", "pycache")):
        for p in (folder.iterdir() if folder.is_dir() else ()):
            if p.name != ours:              # one may go as we look: a job outlives its test
                shutil.rmtree(p, ignore_errors=True)
                with contextlib.suppress(OSError):
                    p.unlink()


@pytest.fixture(autouse=True)
def sigterm_as_found():
    """Per test: SIGTERM's disposition is put back as the test found it, whichever function set
    it (row s2aa-gate-checkout, P4-25). `land.check_commit`, `land.check_main` and
    `publish.check_job` set it for a job's process, which ends there; a test that runs one in
    this process would else leave it so for every later test here and the children it starts.
    A handler that was not set from Python reads as None and cannot be set back: it is left."""
    was = signal.getsignal(signal.SIGTERM)
    yield
    if was is not None:
        signal.signal(signal.SIGTERM, was)


@pytest.fixture(autouse=True)
def temp_state_roots(sigterm_as_found, tmp_path_factory, monkeypatch):  # the restore comes last
    """Per test: `HOME` and `XDG_STATE_HOME` at fresh temp roots, `config.STATE_DIR` on
    the same root. A test that needs a narrower root still sets its own."""
    from claude_session import config
    forget_made_code(tmp_path_factory.getbasetemp())
    home = tmp_path_factory.mktemp("home")
    xdg = home / ".local" / "state"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg))
    for k in INHERITED:                  # a test before this one may have set one bare
        monkeypatch.delenv(k, raising=False)
    # git reads its identity from HOME; the temp HOME has none.
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "test")
    monkeypatch.setattr(config, "STATE_DIR", config.state_dir({"XDG_STATE_HOME": str(xdg)}))
    # Packet b1 R7: the ledger's effort reads the nearest `claude` ancestor's argv through
    # `harness._ps`; the suite runs inside sittings, so no test reads the live process tree.
    from claude_session import harness
    monkeypatch.setattr(harness, "_ps", lambda pid: None, raising=False)
    # Packet hw6-budget: every runner a test drives meets a calm machine, so no test leans on
    # this machine's load, memory or disk; a test that means a machine passes its own Fx.
    from claude_session import gate
    monkeypatch.setattr(gate, "_load_avg", lambda: 0.0)
    monkeypatch.setattr(gate, "_snapshot", lambda paths: calm_snapshot())
    monkeypatch.setattr(gate, "_sample", lambda pgids: {})
    # sq5-test-load: a runner a test starts in a child process reads this machine, which the
    # patches above never reach; the temp HOME's user file quiets its three guards.
    quiet_gate(home)
    return home


# sq5-test-load T1: a load ceiling no machine reaches, a disk floor of 0, and the budget under
# `observe`, where the memory pressure, the disk and the grant hold nothing (hw6 B7). One file,
# which `scripts/bare-proof` also writes into the HOME it makes (build 2, T5).
QUIET_GATE = (Path(__file__).resolve().parent / "fixtures" / "quiet-gate.yaml").read_text()


def quiet_gate(home) -> Path:
    """The user file under `home` with QUIET_GATE, so no runner a test starts with that HOME
    holds a job for this machine's load, memory or disk. A file that has a `gate:` section
    keeps it: a test that sets its own gate figures is not loosened (T3)."""
    f = Path(home) / ".claude" / "agentik" / "profiles.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    text = f.read_text() if f.is_file() else ""
    if not any(ln.startswith("gate:") for ln in text.splitlines()):
        f.write_text(text + ("\n" if text and not text.endswith("\n") else "") + QUIET_GATE)
    return f


def calm_snapshot(**over) -> dict:
    """A machine with room for any test's queue: 64 cores, 256 GB, pressure normal, the job's
    volume 500 GB free; `over` replaces a part."""
    snap = {"cores": {"total": 64}, "load": [0.0, 0.0, 0.0],
            "memory": {"total_mb": 262144, "free_mb": 200000, "pressure": "normal"},
            "disks": [{"mount": "/", "total_gb": 1000.0, "free_gb": 500.0, "holds": ["job"]}],
            "faults": []}
    snap.update(over)
    return snap


FRONTIER_USER = "defaults:\n  profile: frontier\n"


@pytest.fixture
def frontier_home(temp_state_roots):
    """Packet st1-starter: the temp HOME's user file names `frontier` under
    `defaults.profile`, for a module whose cases assert what frontier, the fallback before
    st1, says and resolves (its charter, priority and pacing) with nothing else naming one."""
    d = temp_state_roots / ".claude" / "agentik"
    d.mkdir(parents=True, exist_ok=True)
    (d / "profiles.yaml").write_text(FRONTIER_USER + QUIET_GATE)
    return temp_state_roots


# sw1 W2: 180k on both windows too, so the window, guessed with no engine reading, decides no
# ceiling and the checkpoint these modules assert is not held.
BARE_OPUS = ("profiles:\n"
             "  starter:\n    model: opus\n    ceilings_1m: {context: 180000, turns: 400}\n"
             "  frontier:\n    model: opus\n    ceilings_1m: {context: 180000, turns: 400}\n")


@pytest.fixture
def bare_opus(request, temp_state_roots):
    """Packet sd1-opus-default: the temp HOME's user file names a bare `opus` for the two
    profiles a session falls to, the model they shipped before it. With no engine reading it
    is metered at 180k, the ceiling a module's figures are shares of, on either window (sw1
    W2); the shipped `opus[1m]` is metered at 400k (tests/test_sd1_opus_default.py)."""
    if "frontier_home" in request.fixturenames:
        request.getfixturevalue("frontier_home")          # it writes the file whole
    f = quiet_gate(temp_state_roots)
    f.write_text(f.read_text() + BARE_OPUS)
