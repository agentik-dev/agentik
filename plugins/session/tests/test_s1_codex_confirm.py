"""Row s1-codex-owner-confirm: a Codex session is never taken for the owner.

R1: wherever the suite asks whether a caller is an agent, so that an owner's confirmation is
refused to it, Codex is an agent: a variable of the prefix `CODEX_` and a process named `codex`,
case folded, beside the others. R2: the three copies of the lists (this plugin's gatesconfirm,
the decisions plugin's batchaccept, the harness plugin's inbox) cross a package boundary, so a
test holds them equal; this one runs in each of the three plugins' suites."""
from __future__ import annotations

import ast
import json
import os
import select
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from claude_session import gatesconfirm
from test_eg2_gates_write import (CHECKOUT, FakeTty, _no_ask, _try, fake_host,  # noqa: F401
                                  lw)
from test_eg5_confirm import DEV, REMOVAL

PERSON = ["zsh", "login", "launchd"]


# ---- R1, check 1: the variable and the ancestor ------------------------------------------------

@pytest.mark.parametrize("var", ["CODEX_THREAD_ID", "CODEX_SANDBOX"])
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


def test_r5_a_persons_codex_home_passes():
    """R5: `CODEX_HOME` is Codex's own config folder, set in a person's shell as
    `CLAUDE_CONFIG_DIR` is; a Codex session is known by its other marks and its ancestor."""
    assert gatesconfirm.in_session({"HOME": "/h", "CODEX_HOME": "/x"}, lambda: PERSON) is None
    why = gatesconfirm.in_session({"CODEX_HOME": "/x", "CODEX_THREAD_ID": "t"}, lambda: PERSON)
    assert why == "the environment holds CODEX_THREAD_ID"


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


# R4: the rule for an interpreter's script, one rule in the three copies
RULE = ("_base", "_interpreter", "_scripts", "hosted", "argv_of", "_own")  # R6: the reader and a row's names


def _rule(path):
    """Each of RULE's functions in path, its docstring and annotations dropped and its own names
    renamed in the order they first appear, dumped: equal dumps are one rule."""
    with open(path, encoding="utf-8") as fh:
        body = ast.parse(fh.read()).body
    found = {}
    for node in body:
        if isinstance(node, ast.FunctionDef) and node.name in RULE:
            if ast.get_docstring(node) is not None:
                node.body = node.body[1:]
            node.returns, own = None, {}
            for sub in ast.walk(node):
                if isinstance(sub, ast.arg):
                    sub.annotation = None
                    own.setdefault(sub.arg, "v%d" % len(own))
                elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    own.setdefault(sub.id, "v%d" % len(own))
            for sub in ast.walk(node):
                if isinstance(sub, ast.arg):
                    sub.arg = own[sub.arg]
                elif isinstance(sub, ast.Name) and sub.id in own:
                    sub.id = own[sub.id]
            found[node.name] = ast.dump(node)
    if set(found) != set(RULE):
        raise AssertionError("%s holds %s" % (path, sorted(found)))
    return tuple(found[n] for n in RULE)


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


def test_r4_the_three_copies_of_the_interpreter_rule_are_one():
    top = _top()
    seen = {rel: _rule(top / rel) for rel in COPIES}
    assert len(set(seen.values())) == 1, seen


# R6 (review 2 F2): a script named `codex` in a folder with a space, run by a real interpreter
# whose child is the check; `ps` joins argv with spaces, the kernel keeps each word whole
def interpreters():
    """The interpreters on this host by name: python3 always, node where one is found."""
    found = {"python3": "/usr/bin/python3" if os.path.exists("/usr/bin/python3")
             else shutil.which("python3")}
    node = shutil.which("node", path=os.environ.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin")
    if node:
        found["node"] = node
    return found


def spaced_script(tmp, interpreter, name, argv):
    """The argv that runs `interpreter` on a script `name` in `<tmp>/my tools/s/`, the script
    running `argv` as its child and passing on its output and exit code."""
    folder = os.path.join(tmp, "my tools", "s")
    os.makedirs(folder, exist_ok=True)
    script = os.path.join(folder, name)
    if os.path.basename(interpreter).startswith("node"):
        text = ("const a = %s;\nconst r = require('child_process').spawnSync(a[0], a.slice(1), "
                "{stdio: 'inherit'});\nprocess.exit(r.status === null ? 1 : r.status);\n"
                % json.dumps(argv))
    else:
        text = "import subprocess, sys\nsys.exit(subprocess.run(%r).returncode)\n" % (argv,)
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(text)
    return [interpreter, script]


WHOLE = ["-c", "import sys; print('up', flush=True); sys.stdin.read()",
         "/x/my tools/s/codex", "two  spaces", ""]
UP_WALL = 30     # seconds for the child to say `up`


def argv_read(reader):
    """What `reader` gives for a child whose argv holds words with spaces, and that argv. The read
    waits for the child's own `up`: macOS's python3 launcher execs the real interpreter after
    `Popen` returns, and the kernel gives no argv while that exec runs."""
    argv = [sys.executable] + WHOLE
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        try:
            ready = select.select([p.stdout], [], [], UP_WALL)[0]
            said = p.stdout.readline() if ready else None
            if said != b"up\n":
                p.kill()
                raise AssertionError("the child never said `up` (wall %s s), its output %r: "
                                     "no argv was read" % (UP_WALL, said))
            return reader(p.pid), argv
        finally:
            p.stdin.close()


SESSION_CHILD = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from claude_session import gatesconfirm

# The interpreter is the fixture. Keep its real ps row and kernel argv, and
# leave the test runner's own ancestors out of both sides of the comparison.
run = gatesconfirm.subprocess.run
def parent_ps(argv, **kwargs):
    assert argv[:2] == [gatesconfirm.PS, "-A"]
    pid = str(os.getppid())
    result = run(argv, **kwargs)
    if result.returncode == 0:
        rows = [line for line in result.stdout.splitlines() if line.split(None, 1)[:1] == [pid]]
        assert len(rows) == 1 and len(rows[0].split(None, 3)) == 4
        result.stdout = rows[0]
    return result

gatesconfirm.subprocess.run = parent_ps
print(gatesconfirm.in_session({"HOME": "/nonexistent"}, gatesconfirm.ancestor_names))
"""


def _under(tmp, which, name):
    interpreter = interpreters().get(which)
    if interpreter is None:
        pytest.skip(f"no {which} on this host")
    lib = str(Path(gatesconfirm.__file__).resolve().parents[1])
    argv = spaced_script(str(tmp), interpreter, name,
                         [sys.executable, "-I", "-c", SESSION_CHILD, lib])
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().splitlines()[-1]


@pytest.mark.parametrize("which", ["python3", "node"])
def test_r6_an_interpreters_codex_in_a_folder_with_a_space_refuses(tmp_path, which):
    assert _under(tmp_path, which, "codex") == "an ancestor process is `codex`"


@pytest.mark.parametrize("which", ["python3", "node"])
def test_r6_a_persons_script_in_a_folder_with_a_space_passes(tmp_path, which):
    assert _under(tmp_path, which, "tool") == "None"


def test_r6_the_reader_keeps_each_word_whole():
    got, argv = argv_read(gatesconfirm.argv_of)
    assert got is not None and got[1:] == argv[1:], got


def test_r6_an_interpreter_whose_argv_cannot_be_read_refuses(monkeypatch):
    listing = f"{os.getppid()} 1 node node /x/my tools/s/tool.js\n    1 0 launchd /sbin/launchd\n"
    monkeypatch.setattr(gatesconfirm.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=listing))
    monkeypatch.setattr(gatesconfirm, "argv_of", lambda pid: None)
    assert gatesconfirm.ancestor_names() is None
    why = gatesconfirm.in_session({"HOME": "/h"}, gatesconfirm.ancestor_names)
    assert why == "this process's ancestors cannot be read"
    monkeypatch.setattr(gatesconfirm, "argv_of", lambda pid: ["node", "/x/my tools/s/codex"])
    assert gatesconfirm.ancestor_names() == ["codex", "node", "launchd"]


# Build 4 (review 3 F1): a fake `sysctl` that hands `argv_of` a KERN_PROCARGS2 buffer of our own
def kbuf(argc, body):
    """A KERN_PROCARGS2 buffer: argc, then the exec path, its padding, argv and the environment."""
    return argc.to_bytes(4, sys.byteorder) + body


class FakeLibc:
    """`sysctl` as `argv_of` calls it: KERN_ARGMAX, then KERN_PROCARGS2 filled with `payload`."""

    def __init__(self, payload):
        self.payload = payload

    def sysctl(self, mib, n, out, sizep, newp, newlen):
        import ctypes
        if n.value == 2:
            out._obj.value = 4096
            return 0
        ctypes.memmove(out, self.payload, len(self.payload))
        sizep._obj.value = len(self.payload)
        return 0


EMPTY_ARGV0 = kbuf(2, b"/usr/local/bin/node\0\0\0\0/x/my tools/codex\0K=V\0")  # argv "" '<sp>/codex'
PERSON_TOOL = kbuf(3, b"/usr/local/bin/node\0\0\0node\0/x/tool.js\0codex\0K=V\0")      # node /x/tool.js codex


def own_of(module, payload, args):
    """`module._own` of a `node` row whose kernel argv is `payload`."""
    from unittest import mock as _mock
    with _mock.patch("ctypes.CDLL", lambda *a, **k: FakeLibc(payload)), \
            _mock.patch.object(sys, "platform", "darwin"):
        return module.argv_of(4242), module._own(4242, "node", args)


def test_b4_an_empty_argv0_before_a_spaced_codex_refuses():
    """Build 4 (review 3 F1): an empty argv[0] shifts the kernel's words; the row fails closed."""
    _, own = own_of(gatesconfirm, EMPTY_ARGV0, "node /x/my tools/codex")
    assert own is None


def test_b4_a_persons_node_tool_with_a_codex_word_passes():
    argv, own = own_of(gatesconfirm, PERSON_TOOL, "node /x/tool.js codex")
    assert argv == ["node", "/x/tool.js", "codex"]
    assert own == {"node"}
