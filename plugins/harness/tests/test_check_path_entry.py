"""s3-suite-check-path-entry: `status --check` starts no program found through an empty or a
relative PATH entry, nor under a plugin root that is no absolute path.

The session's start hook runs the check in whatever folder a session opens in, so a file of that
folder must never run by it. Each test runs the command in its own process, in a temp working
folder that holds the planted stubs, under a temp HOME and temp XDG folders. A planted stub
writes a marker file, and so does each good one, under another name.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests._timing import scaled

LIB = str(Path(__file__).resolve().parents[1] / "plugin" / "lib")
SYSTEM_PATH = "/usr/bin:/bin"
RUN = ("import sys; sys.path.insert(0, sys.argv[1]); "
       "from agentik_harness.cli import main; sys.exit(main(sys.argv[2:]))")
# the same, on a machine with no /bin/ps, so the listing's program is looked up on PATH
RUN_NO_PS = ("import sys; sys.path.insert(0, sys.argv[1]); "
             "from agentik_suite import status; status.PS = '/nonexistent/ps'; "
             "from agentik_harness.cli import main; sys.exit(main(sys.argv[2:]))")
ANSWER = json.dumps({"schema": "agentik.spec.status-check/1", "ok": True, "tool": "spec",
                     "waiting": [], "unreadable": []})
BAD = (("empty at the start", ":" + SYSTEM_PATH), ("empty in the middle", "/usr/bin::/bin"),
       ("empty at the end", SYSTEM_PATH + ":"), ("the working folder", ".:" + SYSTEM_PATH),
       ("a relative folder", "bin:" + SYSTEM_PATH), ("the whole of it empty", ""), ("unset", None))


class CheckPathEntryTest(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="check-path-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home, self.work, self.good, self.config = (
            os.path.join(self.tmp, n) for n in ("home", "work", "good", "config"))
        for d in (self.home, os.path.join(self.work, "bin"), self.good, self.config):
            os.makedirs(d)

    def stub(self, folder, mark, name="agentik-spec", more=""):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n: > '%s'\n%s\necho '%s'\n" % (os.path.join(self.tmp, mark), more, ANSWER))
        os.chmod(path, 0o755)

    def plant(self, name="agentik-spec"):
        for folder in (self.work, os.path.join(self.work, "bin")):
            self.stub(folder, "planted", name)

    def plugin(self, root):
        """The spec plugin installed for the user, at `root`."""
        folder = os.path.join(self.home, ".claude", "plugins")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "installed_plugins.json"), "w", encoding="utf-8") as fh:
            json.dump({"version": 2, "plugins": {"spec@agentik": [
                {"scope": "user", "installPath": root, "version": "0.1.0"}]}}, fh)

    def watcher(self):
        folder = os.path.join(self.config, "agentik", "suite")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "config.yaml"), "w", encoding="utf-8") as fh:
            fh.write("watchers:\n  demo:\n    match: demo-proc\n    start: demo-start\n")

    def run_cmd(self, path, *args, run=RUN):
        env = {"HOME": self.home, "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
               "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
               "XDG_CONFIG_HOME": self.config, "NO_COLOR": "1"}
        if path is not None:
            env["PATH"] = path
        proc = subprocess.run([sys.executable, "-c", run, LIB] + list(args), cwd=self.work, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def ran(self, mark):
        """Whether a stub of `mark` ran since the last call."""
        path = os.path.join(self.tmp, mark)
        found = os.path.exists(path)
        if found:
            os.remove(path)
        return found

    def assert_none_planted(self, *args, run=RUN):
        for what, path in BAD:
            with self.subTest(entry=what):
                rc, out, err = self.run_cmd(path, "status", "--check", *args, run=run)
                self.assertFalse(self.ran("planted"), "the working folder's file ran")
                self.assertNotIn("Traceback", err)

    # ---- A1: no planted file runs ---------------------------------------------------------

    def test_a1_tool_on_path_alone(self):
        self.plant()
        self.assert_none_planted()
        self.assert_none_planted("--json")

    def test_a1_tool_installed_as_a_plugin(self):
        # the finder reads PATH before the plugin's root: another road than a tool on PATH alone
        self.plant()
        self.plugin(os.path.join(self.tmp, "plugin-with-no-bin"))
        self.assert_none_planted()

    # ---- A2: what the check still runs ----------------------------------------------------

    def test_a2_absolute_entry_after_the_bad_one(self):
        self.plant()
        self.stub(self.good, "good-ran")
        for installed in (False, True):
            if installed:
                self.plugin(os.path.join(self.tmp, "plugin-with-no-bin"))
            for bad in ("", ".", "bin"):
                with self.subTest(entry=bad, installed=installed):
                    rc, out, err = self.run_cmd(bad + ":" + self.good + ":" + SYSTEM_PATH,
                                                "status", "--check", "--json")
                    self.assertEqual((self.ran("planted"), self.ran("good-ran")), (False, True), err)
                    self.assertEqual(json.loads(out)["revisions"]["state"], "ok")

    def test_a2_plugin_root(self):
        self.plant()
        root = os.path.join(self.tmp, "plugin")
        self.stub(os.path.join(root, "bin"), "good-ran")
        self.plugin(root)
        for what, path in BAD:
            with self.subTest(entry=what):
                rc, out, err = self.run_cmd(path, "status", "--check", "--json")
                self.assertEqual((self.ran("planted"), self.ran("good-ran")), (False, True), err)
                self.assertEqual(json.loads(out)["revisions"]["state"], "ok")

    # ---- A3: another verb reads the entries as before -------------------------------------

    def test_a3_the_full_read_keeps_the_entry(self):
        self.plant()
        for installed in (False, True):
            if installed:
                self.plugin(os.path.join(self.tmp, "plugin-with-no-bin"))
            for bad in ("", ".", "bin"):
                with self.subTest(entry=bad, installed=installed):
                    self.run_cmd(bad + ":" + SYSTEM_PATH, "status", "--json")
                    self.assertTrue(self.ran("planted"))

    # ---- A4: the check's other roads to a program -----------------------------------------

    def test_a4_ps_looked_up_on_path(self):
        self.plant("ps")
        self.watcher()
        self.assert_none_planted(run=RUN_NO_PS)
        self.stub(self.good, "good-ran")  # with a file for spec, ps starts beside it
        for bad in ("", ".", "bin"):
            with self.subTest(beside="spec", entry=bad):
                self.run_cmd(bad + ":" + self.good, "status", "--check", run=RUN_NO_PS)
                self.assertEqual((self.ran("planted"), self.ran("good-ran")), (False, True))

    def test_a4_what_the_tool_itself_looks_up(self):
        self.plant("helper-program")
        self.stub(self.good, "good-ran", more="helper-program")
        for bad in ("", ".", "bin"):
            with self.subTest(entry=bad):
                self.run_cmd(bad + ":" + self.good + ":" + SYSTEM_PATH, "status", "--check")
                self.assertEqual((self.ran("planted"), self.ran("good-ran")), (False, True))

    def test_a4_relative_plugin_root(self):
        self.stub(os.path.join(self.work, "plug", "bin"), "planted")
        self.plugin("plug")
        rc, out, err = self.run_cmd(SYSTEM_PATH, "status", "--check")
        self.assertFalse(self.ran("planted"))
        self.assertEqual((rc, out, err), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
