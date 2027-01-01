"""Row s1-codex-owner-confirm: a Codex session is never taken for the owner.

R1: `inbox answer --yes` refuses inside an agent's session, and Codex is an agent: a variable of
the prefix `CODEX_` and a process named `codex` above this one, case folded. A person's terminal
with no agent's mark still passes. R2: the lists are copied from the decisions plugin's session
test, since no plugin imports another's module; this test holds the three copies equal, and runs
in each plugin's suite."""
import ast
import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from agentik_suite import inbox
from tests.test_s2_inbox_answer_yes import Base
from tests._timing import scaled

COPIES = {
    "plugins/session/plugin/lib/claude_session/gatesconfirm.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/decisions/plugin/lib/decisions/batchaccept.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/harness/plugin/lib/agentik_suite/inbox.py":
        ("MARKERS", "FAMILIES", "OWNER_NAMES", "AGENTS"),
}


def _top():
    d = os.path.dirname(os.path.realpath(__file__))
    while d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "components.tsv")) \
                and os.path.isdir(os.path.join(d, "plugins")):
            return d
        d = os.path.dirname(d)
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


# R4: a child that runs one check under a real fixture parent.
CHILD = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from agentik_suite import inbox, send

# Both checks walk from the child. Keep its real ps row and its fixture
# parent's, so an enclosing test runner cannot supply the agent name.
ancestry = inbox.ancestry
def fixture_ancestry(listing, pid):
    assert pid == os.getpid()
    parent = os.getppid()
    rows = []
    for wanted in (pid, parent):
        found = [line for line in listing.splitlines() if line.split(None, 1)[:1] == [str(wanted)]]
        assert len(found) == 1 and len(found[0].split(None, 3)) == 4
        rows.append(found[0])
    assert rows[0].split()[1] == str(parent)
    return ancestry("\n".join(rows), pid)

inbox.ancestry = fixture_ancestry
env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}
env.update(kv.split("=", 1) for kv in sys.argv[3:])
if sys.argv[2] == "inbox":
    class Refusal(Exception):
        def __init__(self, *args, **kw):
            super().__init__(*args)
            self.kw = kw
    class Cmd:
        pass
    cmd = Cmd()
    cmd.env, cmd.Refusal = env, Refusal
    inbox.HOST["tty"] = lambda: open(os.devnull, "r+b", buffering=0)
    try:
        inbox._at_terminal(cmd)
        print("passed")
    except Refusal as exc:
        print(exc.kw["why"])
else:
    real = os.open
    send.os.open = lambda p, f, *r: real(os.devnull if p == "/dev/tty" else p, f, *r)
    send._screen = lambda *args: "screened"
    try:
        print(send.approve(b"A title\n\nThe body.\n", "example/repo", "someone", [], env, None))
    except send.Refusal as exc:
        print(exc.mid)
"""


def under_parent(test, which, shown=None, *pairs):
    """The line the check `which` (inbox or send) prints in a child whose parent `ps` shows as
    `shown`: a name for argv[0] (`codex exec`), `node <dir>/codex` for an interpreter's script,
    or None for no stub parent. `pairs` are the child's extra variables, NAME=value."""
    tmp = tempfile.mkdtemp(prefix="s1-ps-")
    test.addCleanup(shutil.rmtree, tmp, True)
    child = os.path.join(tmp, "child.py")
    with open(child, "w", encoding="utf-8") as fh:
        fh.write(CHILD)
    lib = os.path.dirname(os.path.dirname(os.path.realpath(inbox.__file__)))
    run = shlex.join([sys.executable, "-I", child, lib, which] + list(pairs)) + "; true"
    if shown is None:
        argv = ["/bin/bash", "-c", run]
    elif "<dir with space>/" in shown:     # R6: a real interpreter, its script's folder spaced
        interpreter = interpreters().get(shown.split()[0])
        if interpreter is None:
            test.skipTest("no %s on this host" % shown.split()[0])
        argv = spaced_script(tmp, interpreter, os.path.basename(shown),
                             [sys.executable, "-I", child, lib, which] + list(pairs))
    elif shown == "node <dir>/codex":
        script = os.path.join(tmp, "codex")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(run + "\ntrue\n")
        argv = ["/bin/bash", "-c", "exec -a node /bin/bash %s" % shlex.quote(script)]
    else:
        argv = ["/bin/bash", "-c", "exec -a %s /bin/bash -c %s" % (shlex.quote(shown),
                                                                   shlex.quote(run))]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=scaled(60),
                          stdin=subprocess.DEVNULL)
    test.assertEqual(done.returncode, 0, done.stderr)
    return done.stdout.strip().splitlines()[-1]


def _lists(path, names):
    with open(path, encoding="utf-8") as fh:
        body = ast.parse(fh.read()).body
    found = {}
    for node in body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names:
            found[node.targets[0].id] = ast.literal_eval(node.value)
    if set(found) != set(names):
        raise AssertionError("%s holds %s" % (path, sorted(found)))
    return tuple(found[n] for n in names)


class CodexAnswerYes(Base):

    def test_answer_yes_refused_with_a_codex_variable(self):
        for name in ("CODEX_THREAD_ID", "CODEX_SANDBOX"):
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", **{name: "1"})
                self.assertIn(name, err)
        self.assertEqual(self.tty_log, [])

    def test_answer_yes_refused_under_a_codex_ancestor(self):
        for agent in ("codex", "Codex", "/opt/x/bin/codex", "-codex"):
            with self.subTest(agent=agent):
                self.host(["zsh", agent, "login"])
                err = self.refused("--pick", "North gate", "--yes")
                self.assertIn("`codex`", err)
        self.assertEqual(self.tty_log, [])

    def test_a_person_with_no_agents_mark_passes_on(self):
        self.host(["zsh", "codexbar", "login"])
        rc, out, err = self.answer("--say", "north", "--yes", MYCODEX_X="1", CODEXX="1")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started, [[self.exe, inbox.WRITER, "3", "--say=north", "--yes"]])


class OwnersTmpdir(Base):
    """Row s2-session-owner-tmpdir: the owner's login shell exports `CLAUDE_CODE_TMPDIR`."""

    def test_the_owners_tmpdir_alone_passes_on(self):
        rc, out, err = self.answer("--say", "north", "--yes", CLAUDE_CODE_TMPDIR="/x")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started, [[self.exe, inbox.WRITER, "3", "--say=north", "--yes"]])

    def test_the_owners_tmpdir_still_reads_the_ancestors(self):
        self.host(["zsh", "claude", "login"])
        err = self.refused("--say", "north", "--yes", CLAUDE_CODE_TMPDIR="/x")
        self.assertIn("`claude`", err)
        self.assertEqual(self.tty_log, [])

    def test_the_owners_tmpdir_beside_an_agents_name_is_refused(self):
        for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
                     "AGENTIK_ROLE"):
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", CLAUDE_CODE_TMPDIR="/x",
                                   **{name: "1"})
                self.assertIn("the environment holds %s" % name, err)
        self.assertEqual(self.tty_log, [])

    def test_a_name_near_the_owners_tmpdir_is_refused(self):
        for name in ("CLAUDE_CODE_TMPDIR_X", "CLAUDE_CODE_TMPDIRS", "CLAUDE_CODE_TMP"):
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", **{name: "/x"})
                self.assertIn("the environment holds %s" % name, err)
        self.assertEqual(self.tty_log, [])


class RealPs(unittest.TestCase):
    """R4 (review 1 F1): the real `ps` shows a Codex parent with its arguments, or as an
    interpreter's script; `inbox answer --yes` refuses both, as the session's check does."""

    def test_a_codex_parent_with_arguments_or_under_an_interpreter_refuses(self):
        for shown in ("codex exec", "node <dir>/codex", "codex", "Codex"):
            with self.subTest(shown=shown):
                self.assertEqual(under_parent(self, "inbox", shown),
                                 "an ancestor process is `codex`")

    def test_a_person_passes(self):
        self.assertEqual(under_parent(self, "inbox"), "passed")
        self.assertEqual(under_parent(self, "inbox", "codexbar"), "passed")

    def test_r5_a_persons_codex_home_passes(self):
        """R5: `CODEX_HOME` is set in a person's shell as `CLAUDE_CONFIG_DIR` is."""
        self.assertEqual(under_parent(self, "inbox", None, "CODEX_HOME=/x"), "passed")
        self.assertEqual(under_parent(self, "inbox", None, "CODEX_HOME=/x", "CODEX_THREAD_ID=t"),
                         "the environment holds CODEX_THREAD_ID")


class CopiesAreEqual(unittest.TestCase):

    def test_r4_the_three_copies_of_the_interpreter_rule_are_one(self):
        top = _top()
        seen = {rel: _rule(os.path.join(top, rel)) for rel in COPIES}
        self.assertEqual(len(set(seen.values())), 1, seen)


    def test_r2_the_three_copies_of_the_lists_are_equal(self):
        top = _top()
        seen = {rel: _lists(os.path.join(top, rel), names) for rel, names in COPIES.items()}
        self.assertEqual(len(set(seen.values())), 1, seen)
        lists = next(iter(seen.values()))
        self.assertIn("CODEX_", lists[1])
        self.assertIn("codex", lists[3])
        self.assertEqual(lists[2], ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_TMPDIR", "CODEX_HOME"))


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



class SpacedInterpreter(unittest.TestCase):
    """R6 (review 2 F2): `inbox answer --yes` reads an interpreter's argv as the kernel holds it."""

    def test_r6_an_interpreters_codex_in_a_folder_with_a_space_refuses(self):
        for which in ("python3", "node"):
            with self.subTest(which=which):
                self.assertEqual(under_parent(self, "inbox", which + " <dir with space>/codex"),
                                 "an ancestor process is `codex`")

    def test_r6_a_persons_script_in_a_folder_with_a_space_passes(self):
        for which in ("python3", "node"):
            with self.subTest(which=which):
                self.assertEqual(under_parent(self, "inbox", which + " <dir with space>/tool"),
                                 "passed")

    def test_r6_the_reader_keeps_each_word_whole(self):
        got, argv = argv_read(inbox.argv_of)
        self.assertIsNotNone(got)
        self.assertEqual(got[1:], argv[1:])

    def test_r6_an_interpreter_whose_argv_cannot_be_read_refuses(self):
        listing = "%d 1 node node /x/my tools/s/tool.js\n    1 0 launchd /sbin/launchd\n" \
            % os.getpid()
        with mock.patch.object(inbox, "argv_of", lambda pid: None):
            self.assertIsNone(inbox.ancestry(listing, os.getpid()))
        with mock.patch.object(inbox, "argv_of", lambda pid: ["node", "/x/my tools/s/codex"]):
            self.assertEqual(inbox.ancestry(listing, os.getpid()), ["codex", "node", "launchd"])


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


MOD = inbox


class EmptyArgv0(unittest.TestCase):
    """Build 4 (review 3 F1): an empty argv[0] shifts the kernel's words; the row fails closed."""

    def test_b4_an_empty_argv0_before_a_spaced_codex_refuses(self):
        _, own = own_of(MOD, EMPTY_ARGV0, "node /x/my tools/codex")
        self.assertIsNone(own)

    def test_b4_a_persons_node_tool_with_a_codex_word_passes(self):
        argv, own = own_of(MOD, PERSON_TOOL, "node /x/tool.js codex")
        self.assertEqual(argv, ["node", "/x/tool.js", "codex"])
        self.assertEqual(own, {"node"})


if __name__ == "__main__":
    unittest.main()
