"""Row s2-pretool-cold-cache: the harness's PreToolUse hook writes no bytecode, and every other
event does.

Writing a cold cache took most of the hook's deadline, and a hook past it denies the call. Each
case runs a copy of the plugin's own files through its launcher, as agy's and Auggie's rendered
settings do, with an empty cache folder, under a temporary home and state folder. No case asserts a
time: the copy's timeout is one no load reaches, and the cases read the answer and the cache folder.

The interpreter caches its own startup modules before the runner's first line, which no runner can
stop, so "nothing written" is: nothing but what the same interpreter writes for `pass`.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOOR = "/usr/bin/python3"
WALL = 600  # seconds: the copy's timeout, far past any run here
GATED = "GATED.md"
# The copy's runner logs, as JSON lines: each `.pyc` opened to be written, each process started,
# and each import with the process it is in. The forked guard inherits the hook.
TRACE = '''import os, sys
def _trace(event, args):
    row = None
    if event == "open" and isinstance(args[0], str) and ".pyc" in args[0] and (args[2] or 0) & os.O_CREAT:
        row = ["wrote", os.getpid(), args[0]]
    elif event in ("subprocess.Popen", "os.exec", "os.posix_spawn"):
        row = ["started", os.getpid(), [os.fsdecode(a) for a in args[1]]]
    elif event == "os.system":
        row = ["started", os.getpid(), ["sh", str(args[0])]]
    elif event == "import":
        row = ["import", os.getpid(), args[0]]
    if row:
        os.write(_log, (json.dumps(row) + "\\n").encode())
if "FIXTURE_LOG" in os.environ:
    import json
    _log = os.open(os.environ["FIXTURE_LOG"], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    sys.addaudithook(_trace)
'''
# One guard of the copy starts a Python process on request: what the trace must be able to see.
CHILD = '''

if os.environ.get("FIXTURE_CHILD"):
    def _check_command_guards(*a, **k):
        import subprocess
        subprocess.run([sys.executable, "-I", "-c", "pass"], stdin=subprocess.DEVNULL)
'''
HOSTS = {"agy": ["hook", "PreToolUse"], "auggie": ["hook", "--host", "auggie", "PreToolUse"]}


def of_the_plugin(names):
    return [n for n in names if "agentik_harness" in n.split(os.sep)]


def pythons(started):
    """The Python processes among `started` that may write bytecode."""
    return [argv for _, argv in started
            if os.path.basename(argv[0]).lower().startswith(("python", "agentik")) and "-B" not in argv]


@unittest.skipUnless(os.access(FLOOR, os.X_OK), "no %s here" % FLOOR)
class ColdCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.plugin = Path(os.path.realpath(tmp.name)) / "plugin"
        shutil.copytree(ROOT / "plugin", cls.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        lib = cls.plugin / "lib"
        for path, change in (
                (lib / "agentik-harness", lambda s: TRACE + s),
                (lib / "agentik_harness" / "hooks.py", lambda s: s + CHILD),
                (lib / "agentik_harness" / "drivers.py", lambda s: s.replace(
                    "\nPRE_TOOL_TIMEOUT_SEC = 8\n", "\nPRE_TOOL_TIMEOUT_SEC = %d\n" % WALL))):
            was = path.read_text(encoding="utf-8")
            assert change(was) != was, path
            path.write_text(change(was), encoding="utf-8")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(os.path.realpath(tmp.name))
        self.cache, self.log, self.repo = self.t / "cache", self.t / "log", self.t / "repo"
        (self.t / "home").mkdir()
        (self.repo / ".claude").mkdir(parents=True)
        (self.repo / ".claude" / "edit-gates").write_text(GATED + "\n")
        (self.repo / GATED).write_text("x\n")
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env(), check=True)

    def env(self, cache=None, **extra):
        return dict({"HOME": str(self.t / "home"), "PATH": "/usr/bin:/bin",
                     "XDG_CACHE_HOME": str(cache or self.cache),
                     "XDG_STATE_HOME": str(self.t / "state"),
                     "XDG_CONFIG_HOME": str(self.t / "config"), "GIT_CONFIG_NOSYSTEM": "1"}, **extra)

    def launch(self, argv, payload=None, **extra):
        return subprocess.run([str(self.plugin / "bin" / "agentik-harness")] + argv, text=True,
                              input=json.dumps(payload or {}), capture_output=True, cwd=self.repo,
                              env=self.env(**extra), timeout=WALL)

    def call(self, host, kind, **extra):
        """One tool call's hook: `read`, an `edit` of a gated file, or a `shell` command."""
        path = str(self.repo / (GATED if kind == "edit" else "a.txt"))
        if host == "agy":
            name, args = {"read": ("view_file", {"AbsolutePath": path}),
                          "edit": ("edit_file", {"TargetFile": path}),
                          "shell": ("run_command", {"CommandLine": "git push origin main"})}[kind]
            payload = {"conversationId": "c-made-up", "workspacePaths": [str(self.repo)],
                       "toolCall": {"name": name, "args": args}}
        else:
            name, args = {"read": ("view", {"path": path}),
                          "edit": ("str-replace-editor", {"path": path}),
                          "shell": ("launch-process", {"command": "git push origin main"})}[kind]
            payload = {"hook_event_name": "PreToolUse", "cwd": str(self.repo), "tool_name": name,
                       "tool_input": args}
        return self.launch(HOSTS[host], payload, **extra)

    def cached(self, cache=None):
        """{path under the cache folder: (bytes, mtime)} of every file there."""
        top = cache or self.cache
        return {str(p.relative_to(top)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in top.rglob("*") if p.is_file()}

    def startup(self, py):
        """What `py` caches before a script's first line, asked of it with the launcher's flags."""
        cache = self.t / "startup"
        subprocess.run([py, "-I", "-X", "pycache_prefix=%s/agentik/pycache" % cache, "-c", "pass"],
                       env=self.env(cache), check=True)
        return set(self.cached(cache))

    def traced(self):
        rows = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        self.log.unlink()
        return {kind: [r[1:] for r in rows if r[0] == kind] for kind in ("wrote", "started", "import")}

    def test_a1_a_cold_pretooluse_gives_the_guards_answer_and_writes_no_bytecode(self):
        for py in sorted({FLOOR, sys.executable}):
            for host in sorted(HOSTS):
                for kind in ("read", "edit"):
                    with self.subTest(py=py, host=host, kind=kind):
                        shutil.rmtree(self.cache, ignore_errors=True)
                        r = self.call(host, kind, AGENTIK_PYTHON=py)
                        said = json.loads(r.stdout)
                        self.assertNotIn("deadline", r.stdout + r.stderr)
                        self.assertEqual((r.returncode, r.stderr), (0, ""))
                        if kind == "read":
                            self.assertEqual(said, {"decision": "allow"} if host == "agy"
                                             else {"continue": True})
                        else:
                            self.assertIn("is protected by",
                                          said["reason" if host == "agy" else "stopReason"])
                        self.assertEqual(set(self.cached()) - self.startup(py), set())

    def test_a2_another_event_warms_the_cache_and_a_pretooluse_leaves_it_as_it_is(self):
        for host, argv in (("agy", ["hook", "SessionStart"]),
                           ("auggie", ["hook", "--host", "auggie", "SessionStart"])):
            with self.subTest(host=host):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.launch(argv, {"cwd": str(self.repo)})
                warm = self.cached()
                self.assertTrue(of_the_plugin(warm))
                self.assertEqual(self.call(host, "shell").returncode, 0)
                self.assertEqual(self.cached(), warm)

    def test_a2_a_verb_still_writes_the_cache(self):
        self.launch(["--version"])
        self.assertTrue(of_the_plugin(self.cached()))

    def test_a3_no_python_process_of_a_pretooluse_writes_bytecode(self):
        """The runner's process and the forked guard write none; and no other Python process is
        started for these calls, unless it is told `-B`."""
        for host in sorted(HOSTS):
            for kind in ("read", "edit", "shell"):
                with self.subTest(host=host, kind=kind):
                    shutil.rmtree(self.cache, ignore_errors=True)
                    self.call(host, kind, FIXTURE_LOG=str(self.log))
                    got = self.traced()
                    self.assertEqual(len({pid for pid, _ in got["import"]}), 2,
                                     "the runner's process and its guard")
                    self.assertEqual(got["wrote"], [])
                    self.assertEqual(pythons(got["started"]), [])

    def test_a3_the_trace_sees_a_write_and_a_python_child(self):
        """The control of the case above."""
        self.launch(["hook", "SessionStart"], {"cwd": str(self.repo)}, FIXTURE_LOG=str(self.log))
        self.assertTrue(of_the_plugin(p for _, p in self.traced()["wrote"]))
        self.call("agy", "shell", FIXTURE_LOG=str(self.log), FIXTURE_CHILD="1")
        self.assertEqual(len(pythons(self.traced()["started"])), 1)


if __name__ == "__main__":
    unittest.main()
