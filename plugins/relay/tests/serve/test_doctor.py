"""rl3 R4: `agentik-relay-serve doctor [--json]`, the suite's doctor read (GUIDE §11.2, §11.5).

Every test calls `main` under a temporary HOME and XDG_STATE_HOME and a PATH of its own; no test
starts `claude` or reads the live home. Each status of each check, the exit, the object's keys, and
nothing written. Standard library only; Python 3.9."""

import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "plugin", "lib"))
sys.path.insert(1, os.path.join(ROOT, "plugin", "lib", "_vendor"))

import agentik_install  # noqa: E402
from _timing import scaled  # noqa: E402
from relay_serve import cli  # noqa: E402

NAMES = ("python", "claude", "state", "launcher")
STATUSES = ("ok", "note", "warn", "fail")


def tree(root):
    """Every path under root with its kind, size and mtime: what a read must leave as it was."""
    seen = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            seen[p] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns)
    return seen


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.path = os.path.join(self.tmp, "path")
        for d in (self.home, self.state, self.path):
            os.mkdir(d)
        self.env = {"HOME": self.home, "XDG_STATE_HOME": self.state, "PATH": self.path}

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        before = tree(self.tmp)
        start = time.time()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv), env=self.env, program=os.path.join(self.tmp, "no-such-claude"))
        self.assertLess(time.time() - start, scaled(20))
        self.assertEqual(tree(self.tmp), before, "the doctor read wrote under HOME or XDG_STATE_HOME")
        return rc, out.getvalue(), err.getvalue()

    def answer(self):
        rc, out, err = self.main("doctor", "--json")
        obj = json.loads(out)
        self.assertEqual(obj["schema"], "agentik.doctor/1")
        self.assertIs(obj["ok"], True)
        self.assertEqual(obj["tool"], "relay-serve")
        self.assertEqual([c["name"] for c in obj["checks"]], list(NAMES))
        for c in obj["checks"]:
            self.assertEqual(set(c), {"name", "status", "detail", "remedy"})
            self.assertIn(c["status"], STATUSES)
            self.assertIsInstance(c["detail"], str)
            self.assertNotIn("\n", c["detail"])
            self.assertTrue(c["remedy"] is None or isinstance(c["remedy"], str))
        self.assertEqual(obj["failed"], sum(c["status"] == "fail" for c in obj["checks"]))
        self.assertEqual(obj["warned"], sum(c["status"] == "warn" for c in obj["checks"]))
        return rc, {c["name"]: c for c in obj["checks"]}

    def claude_on_path(self):
        p = os.path.join(self.path, "claude")
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
        return p

    def launcher(self, version):
        conf = agentik_install.names()
        p = agentik_install.launcher_path(self.env, conf)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\nVERSION=%s\nTREE=/x/share/tree\n" % version)
        return p

    def test_bare_machine(self):
        """No claude, no state folder, no launcher: warn, note, note; exit 0."""
        rc, c = self.answer()
        self.assertEqual(rc, 0)
        self.assertEqual(c["python"]["status"], "ok")
        self.assertIn(sys.executable, c["python"]["detail"])
        self.assertIn("%d.%d" % sys.version_info[:2], c["python"]["detail"])
        self.assertEqual(c["claude"]["status"], "warn")
        self.assertEqual(c["state"]["status"], "note")
        self.assertIn(cli.state_root(self.env), c["state"]["detail"])
        self.assertEqual(c["launcher"]["status"], "note")
        self.assertIsNone(c["launcher"]["remedy"])

    def test_all_ok(self):
        p = self.claude_on_path()
        os.makedirs(cli.state_root(self.env))
        self.launcher(agentik_install.version())
        rc, c = self.answer()
        self.assertEqual(rc, 0)
        self.assertEqual({n: c[n]["status"] for n in NAMES}, dict.fromkeys(NAMES, "ok"))
        self.assertIn(p, c["claude"]["detail"])

    def test_launcher_behind(self):
        self.launcher("0.0.1")
        rc, c = self.answer()
        self.assertEqual(rc, 0)
        self.assertEqual(c["launcher"]["status"], "warn")
        self.assertEqual(c["launcher"]["remedy"], "/relay:install-cli")
        self.assertIn("0.0.1", c["launcher"]["detail"])

    def test_launcher_without_version(self):
        self.launcher("")
        rc, c = self.answer()
        self.assertEqual(c["launcher"]["status"], "warn")
        self.assertEqual(c["launcher"]["remedy"], "/relay:install-cli")

    def test_launcher_ahead(self):
        self.launcher("999.0.0")
        rc, c = self.answer()
        self.assertEqual(rc, 0)
        self.assertEqual(c["launcher"]["status"], "note")

    def test_state_not_a_folder_fails(self):
        root = cli.state_root(self.env)
        os.makedirs(os.path.dirname(root))
        with open(root, "w") as fh:
            fh.write("x")
        rc, c = self.answer()
        self.assertEqual(rc, 1)
        self.assertEqual(c["state"]["status"], "fail")

    def test_python_under_floor_fails(self):
        from relay_serve import doctor
        checks = doctor.checks(self.env, version_info=(3, 8, 10), executable="/x/python3")
        py = next(c for c in checks if c["name"] == "python")
        self.assertEqual(py["status"], "fail")
        self.assertIn("3.8.10", py["detail"])
        self.assertIn("/x/python3", py["detail"])

    def test_plain_one_line_a_check(self):
        rc, out, err = self.main("doctor")
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), len(NAMES))
        for name, line in zip(NAMES, lines):
            self.assertIn(name, line)
        self.assertEqual(err, "")

    def test_plain_exit_1_on_fail(self):
        root = cli.state_root(self.env)
        os.makedirs(os.path.dirname(root))
        os.symlink(os.path.join(self.tmp, "nowhere"), root)
        rc, out, _ = self.main("doctor")
        self.assertEqual(rc, 1)
        self.assertTrue(any(line.startswith("fail") and "state" in line for line in out.splitlines()), out)

    def test_usage(self):
        for argv in (("doctor", "--yaml"), ("doctor", "--json", "x")):
            rc, out, err = self.main(*argv)
            self.assertEqual(rc, 2)
            self.assertEqual(out, "")
            self.assertIn("usage:", err)

    def test_usage_names_doctor(self):
        self.assertIn("doctor [--json]", cli.USAGE)
        rc, out, _ = self.main("--help")
        self.assertEqual(rc, 0)
        self.assertIn("doctor [--json]", out)


if __name__ == "__main__":
    unittest.main()
