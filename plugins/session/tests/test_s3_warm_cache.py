"""Row s3-test-suite-audit: the commands that tests start share one bytecode cache for each
pytest process (conftest's CACHE), so only the first start compiles.

Python takes a cached file for a source by three things: the path (the cache repeats the
source's whole path), the interpreter's tag in the file's name (`cpython-39`), and the source's
size and modification time in whole seconds, which the cached file's header holds. The weakest
case is new code at the same path, of the same size, in the same second: Python runs the old
code. So the cache keeps nothing compiled from a temporary folder past the test that made it."""
import importlib.util
import marshal
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import conftest
import pytest

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "plugin" / "bin" / "agentik-session"
APPLE = "/usr/bin/python3"
WHEN = 1_700_000_000


def _pyc(folder):
    return sorted(p for p in Path(folder).rglob("*.pyc"))


def _started(env, **extra):
    return subprocess.run([str(S), "describe", "--json"], env={**env, **extra},
                          capture_output=True, text=True, timeout=60)


def _run_made(top, python=sys.executable):
    """What the code at `top` says, started as the launcher starts the tool."""
    prefix = os.path.join(os.environ["XDG_CACHE_HOME"], "agentik", "pycache")
    p = subprocess.run([python, "-I", "-X", "pycache_prefix=" + prefix, str(top / "main.py")],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _make(top, word, when=WHEN):
    top.mkdir(exist_ok=True)
    (top / "main.py").write_text("import os, sys\nsys.path.insert(0, os.path.dirname("
                                "os.path.abspath(__file__)))\nimport made\nprint(made.WORD)\n")
    (top / "made.py").write_text("WORD = %r\n" % word)
    os.utime(top / "made.py", (when, when))


def _child(tmp_path, body, **env):
    """A pytest process of its own on `body`, under this suite's conftest. Its TMPDIR is its
    own, so a folder it leaves behind is seen."""
    work, tmp = tmp_path / "child", tmp_path / "child-tmp"
    work.mkdir()
    tmp.mkdir()
    (work / "pytest.ini").write_text("[pytest]\n")
    (work / "test_child.py").write_text(body)
    path = os.pathsep.join([str(ROOT / "tests"), os.environ["PYTHONPATH"]])
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p",
                        "no:cacheprovider", "test_child.py"], cwd=str(work),
                       env={**os.environ, "PYTHONPATH": path, "TMPDIR": str(tmp), **env},
                       capture_output=True, text=True, timeout=100)
    return p, tmp


# ---- one cache for each process, in a temporary folder of its own --------------------------

def test_a_command_reads_and_writes_this_process_s_cache():
    cache = Path(os.environ["XDG_CACHE_HOME"])
    assert cache == conftest.CACHE and cache.is_dir()
    assert cache.parent == Path(os.path.realpath(tempfile.gettempdir()))
    assert _started(os.environ).returncode == 0
    made = {p: p.stat().st_mtime_ns for p in _pyc(cache) if "claude_session" in p.parts}
    assert made
    assert _started(os.environ).returncode == 0
    assert {p: p.stat().st_mtime_ns for p in made} == made              # read, not written again
    assert not (Path(os.environ["HOME"]) / ".cache").exists()


CHILD_STARTS = """
import os, subprocess
def test_a_start():
    p = subprocess.run([%r, "describe", "--json"], env=dict(os.environ), capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
def test_red():
    assert os.environ.get("CHILD") != "red"
""" % str(S)


@pytest.mark.parametrize("ends", ["green", "red"])
@pytest.mark.parametrize("named", ["home", "xdg"])
def test_the_live_cache_is_neither_read_nor_written(tmp_path, named, ends):
    """A made-up live cache, which HOME alone or XDG_CACHE_HOME names, holds code that stops
    any command that reads it. The suite passes under it, leaves it byte for byte, and its own
    folder is gone at the end, green or red."""
    live = tmp_path / "live"
    cache = live / ".cache" if named == "home" else tmp_path / "live-cache"
    live.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "XDG_CACHE_HOME"}
    # Apple's Python, as pytest itself, compiles into HOME's Library; the launcher's `-I` has a
    # command compile all the same.
    env.update(HOME=str(live), AGENTIK_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1")
    if named == "xdg":
        env["XDG_CACHE_HOME"] = str(cache)
    assert _started(env).returncode == 0
    stop = marshal.dumps(compile("raise SystemExit('the live cache was read')", "live", "exec"))
    ours = [p for p in _pyc(cache) if "claude_session" in p.parts]
    assert ours
    for p in ours:                 # flag 1: Python takes the file and never looks at the source
        p.write_bytes(importlib.util.MAGIC_NUMBER + (1).to_bytes(4, "little") + bytes(8) + stop)
    assert "the live cache was read" in _started(env).stderr            # the control
    before = conftest._tree(live), conftest._tree(cache)
    over = {k: env[k] for k in ("HOME", "AGENTIK_PYTHON", "PYTHONDONTWRITEBYTECODE",
                             "XDG_CACHE_HOME") if k in env}
    if named == "home":
        over["XDG_CACHE_HOME"] = ""                                     # as unset, to the launcher
    p, tmp = _child(tmp_path, CHILD_STARTS, CHILD=ends, **over)
    assert (p.returncode, "1 failed" in p.stdout) == ((0, False) if ends == "green" else (1, True)), p.stdout
    assert "%d passed" % (2 if ends == "green" else 1) in p.stdout, p.stdout
    assert (conftest._tree(live), conftest._tree(cache)) == before
    assert not list(tmp.glob("agentik-session-*")), "a folder of the suite's is left behind"


# ---- no test runs what an earlier test's code compiled to ----------------------------------

CHILD_SAME = """
import os
from pathlib import Path
import pytest
from test_s3_warm_cache import _make, _run_made
@pytest.mark.parametrize("word", ["one", "two"])
def test_same_path_size_and_second(tmp_path_factory, word):
    top = tmp_path_factory.getbasetemp() / "same"
    _make(top, word)
    assert _run_made(top) == word
"""


def test_the_same_path_size_and_second_in_two_tests(tmp_path):
    p, _ = _child(tmp_path, CHILD_SAME)
    assert p.returncode == 0 and "2 passed" in p.stdout, p.stdout


def test_what_python_tells_two_sources_apart_by(tmp_path):
    top = tmp_path / "made"
    _make(top, "one")
    assert _run_made(top) == "one"
    _make(top, "three")                                                 # another size
    assert _run_made(top) == "three"
    _make(top, "seven", WHEN + 1)                                       # another second
    assert _run_made(top) == "seven"
    _make(top, "eight", WHEN + 1)                                       # neither: the old code
    assert _run_made(top) == "seven"
    conftest.forget_made_code(tmp_path)                                 # as before each test
    assert _run_made(top) == "eight"
    _make(tmp_path / "other", "nine!", WHEN + 1)                        # another path
    assert _run_made(tmp_path / "other") == "nine!"


@pytest.mark.skipif(not os.access(APPLE, os.X_OK), reason="no %s here" % APPLE)
def test_each_python_reads_its_own_file(tmp_path):
    top = tmp_path / "made"
    _make(top, "one")
    assert _run_made(top) == _run_made(top, APPLE) == "one"
    tags = {p.name.split(".")[1] for p in _pyc(conftest.CACHE) if p.name.startswith("made.")}
    assert sys.implementation.cache_tag in tags
    assert len(tags) == (1 if sys.version_info[:2] == (3, 9) else 2), tags


def test_only_what_the_plugin_and_python_compiled_is_kept(tmp_path):
    assert _started(os.environ).returncode == 0
    kept = _pyc(conftest.CACHE)
    assert [p for p in kept if "claude_session" in p.parts]
    if Path(os.path.realpath(tempfile.gettempdir())) in ROOT.parents:
        # a checkout under the temporary folder: the plugin's own code goes too, by design
        kept = [p for p in kept if str(ROOT) not in str(p)]
    (conftest.CACHE / "other-tool").mkdir()
    (conftest.CACHE / "agentik" / "note").write_text("x")
    _make(tmp_path / "made", "one")
    _run_made(tmp_path / "made")
    assert set(_pyc(conftest.CACHE)) > set(kept)
    conftest.forget_made_code(tmp_path)
    after = _pyc(conftest.CACHE)
    assert set(after) >= set(kept) and not [p for p in after if p.name.startswith("made.")]
    assert os.listdir(conftest.CACHE) == ["agentik"]
    assert os.listdir(conftest.CACHE / "agentik") == ["pycache"]
