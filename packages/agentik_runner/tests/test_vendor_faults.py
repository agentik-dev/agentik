"""scripts/vendor under faults: every filesystem call of a copy fails in turn, or the
process stops at it, and the consumer is left as before (or, after a crash, the next
run cleans up); strays, unreadable folders and a target that cannot be removed.

The script is loaded in this process from the scratch core and its `os` is swapped for
a proxy that counts each call and fails the chosen one, so no step is out of reach.
"""

import contextlib
import errno
import importlib.machinery
import importlib.util
import io
import os
import stat
import subprocess
import unittest
from unittest import mock

from test_vendor import BETA, FOLDER, INIT, LIST, VendorBase

PREFIX = ".agentik_runner."
OPS = {"mkdir", "rename", "replace", "link", "unlink", "remove", "rmdir", "chmod",
       "open", "read", "write", "close", "listdir", "lstat", "fsync"}
DELETES = {"unlink", "remove", "rmdir"}


class Crash(BaseException):
    """The process ending at a call: no handler of the script runs."""


class FaultyOS:
    """The os module, with each call in OPS counted and call number `at` failed."""

    def __init__(self, real, at=None, crash=False):
        self.real, self.at, self.crash = real, at, crash
        self.calls = []
        self.deleted_before_fault = False

    def __getattr__(self, name):
        attr = getattr(self.real, name)
        if name not in OPS:
            return attr

        def call(*args, **kwargs):
            self.calls.append(name)
            if len(self.calls) == self.at:
                if self.crash:
                    raise Crash(name)
                raise OSError(errno.EIO, "injected", args[0] if args and isinstance(args[0], str) else None)
            out = attr(*args, **kwargs)
            if name in DELETES:
                self.deleted_before_fault = True
            return out
        return call


class FaultTest(VendorBase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.vendor(self.consumer).returncode, 0)
        self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), INIT.replace("9.8.7", "9.9.9"))
        self.write(os.path.join(self.core, "agentik_runner", "beta.py"), BETA)
        self.write(os.path.join(self.core, "agentik_runner", "sub", "deep.py"), "deep = 1\n")
        self.second = self.commit(self.core, "new version")
        self.mod = self.load()
        self.top = os.path.realpath(self.consumer)
        self.old = self.resolved(self.sha)
        self.new = self.resolved(self.second)

    def load(self):
        path = os.path.join(self.core, "scripts", "vendor")
        loader = importlib.machinery.SourceFileLoader("vendor_under_test", path)
        spec = importlib.util.spec_from_loader("vendor_under_test", loader)
        mod = importlib.util.module_from_spec(spec)
        with mock.patch("sys.dont_write_bytecode", True):
            loader.exec_module(mod)
        return mod

    def resolved(self, sha):
        with mock.patch.dict(os.environ, {"HOME": self.env["HOME"], "GIT_CONFIG_NOSYSTEM": "1"}):
            files = self.mod.read_commit(self.core, sha)
        version = self.mod.version_of(files["__init__.py"], sha)
        want, listing = self.mod.expected(files, version, sha)
        return (self.top, want, listing, version, sha)

    def run_copy(self, args, proxy=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.mod, "os", proxy or os), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.mod.copy(*args)
        return rc, out.getvalue(), err.getvalue()

    def findings(self, args):
        return self.mod.findings(*args[:3])

    def snapshot(self, top):
        out = super().snapshot(top)
        for rel, entry in list(out.items()):
            if entry == ("dir",):
                out[rel] = ("dir", os.lstat(os.path.join(top, rel)).st_mode & 0o7777)
        return out

    def strays(self):
        return [n for d in (("plugin", "lib"), ("scripts",)) for n in os.listdir(self.path(*d))
                if n.startswith(PREFIX)]

    def restore(self):
        rc, out, err = self.run_copy(self.old)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.findings(self.old), [])
        self.assertEqual(self.strays(), [])

    def calls_of_a_copy(self):
        proxy = FaultyOS(os)
        rc, out, err = self.run_copy(self.new, proxy)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.findings(self.new), [])
        self.assertEqual(self.strays(), [])
        self.restore()
        return proxy.calls

    # -- F1, F2, F5: a failure at any call

    def test_a_failure_at_any_call_leaves_the_consumer_as_before(self):
        before = self.snapshot(self.consumer)
        calls = self.calls_of_a_copy()
        self.assertGreater(len(calls), 40)
        self.assertEqual(self.snapshot(self.consumer), before)
        seen = set()
        for k in range(1, len(calls) + 1):
            with self.subTest(call=k, op=calls[k - 1]):
                proxy = FaultyOS(os, at=k)
                rc, out, err = self.run_copy(self.new, proxy)
                self.assertNotIn("Traceback", err)
                if rc == 0:
                    # a read that failed while comparing: the copy went on and completed
                    self.assertEqual(self.findings(self.new), [])
                    self.assertEqual(self.strays(), [])
                    self.restore()
                    continue
                self.assertEqual(rc, 1, out + err)
                self.assertEqual(len(err.splitlines()), 1, err)
                step = err.split(":")[1].strip()
                seen.add(step)
                if self.snapshot(self.consumer) == before:
                    self.assertEqual(self.strays(), [], err)
                    continue
                # only a removal of the old copy that already deleted something goes forward
                self.assertEqual(step, "remove old", err)
                self.assertTrue(proxy.deleted_before_fault, err)
                self.assertIn("the new copy is in place", err)
                self.assertEqual([l for l in self.findings(self.new) if not l.startswith("stray ")], [])
                self.assertTrue(self.strays())
                self.restore()
                self.assertEqual(self.snapshot(self.consumer), before)
        for step in ("clean", "stage", "read back", "pin", "list", "list aside", "folder aside",
                     "swap", "list in", "remove old"):
            self.assertIn(step, seen)

    def test_a_failure_in_the_rollback_is_one_line(self):
        calls = self.calls_of_a_copy()
        n = [i for i, c in enumerate(calls, 1) if c == "rename"][-1]   # the swap

        class Double(FaultyOS):
            """Fails the swap, then every rename after it: the rollback's too."""

            def __getattr__(inner, name):
                attr = getattr(inner.real, name)
                if name not in OPS:
                    return attr

                def call(*args, **kwargs):
                    inner.calls.append(name)
                    k = len(inner.calls)
                    if k == n or (k > n and name in ("rename", "replace")):
                        raise OSError(errno.EIO, "injected", args[0])
                    return attr(*args, **kwargs)
                return call
        rc, out, err = self.run_copy(self.new, Double(os))
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        self.assertIn("swap", err)
        self.assertIn("rollback failed", err)
        self.assertIn(PREFIX + "old-", err)

    # -- F3: a crash at any call, then the next run

    def test_a_crash_at_any_call_is_cleaned_by_the_next_run(self):
        calls = self.calls_of_a_copy()
        for k in range(1, len(calls) + 1):
            with self.subTest(call=k, op=calls[k - 1]):
                with self.assertRaises(Crash):
                    self.run_copy(self.new, FaultyOS(os, at=k, crash=True))
                strays = self.strays()
                lines = self.findings(self.new)
                for name in strays:
                    folder = "plugin/lib/" if os.path.lexists(self.path("plugin", "lib", name)) else "scripts/"
                    self.assertIn("stray " + folder + name, lines)
                rc, out, err = self.run_copy(self.new)
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.strays(), [])
                self.assertEqual(self.findings(self.new), [])
                self.restore()

    def test_check_reports_strays_and_copy_removes_them(self):
        os.mkdir(self.path("plugin", "lib", PREFIX + "stage-abc"))
        self.write(self.path("plugin", "lib", PREFIX + "stage-abc", "x.py"), "x = 1\n")
        self.write(self.path("scripts", PREFIX + "list-abc"), "list\n")
        r = self.check("--rev", self.sha)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.splitlines(), ["stray plugin/lib/" + PREFIX + "stage-abc",
                                                 "stray scripts/" + PREFIX + "list-abc"])
        r = self.vendor("--rev", self.sha, self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.strays(), [])
        self.assertEqual(self.check("--rev", self.sha).returncode, 0)

    def check(self, *args):
        before = self.snapshot(self.consumer)
        r = self.vendor("--check", *(list(args) + [self.consumer]))
        self.assertEqual(self.snapshot(self.consumer), before, "--check wrote")
        return r

    # -- F4, F5: unreadable and unremovable folders

    @unittest.skipIf(os.geteuid() == 0, "root lists a mode-000 folder")
    def test_an_unreadable_stray_folder(self):
        self.write(self.path(FOLDER, "stray", "x.py"), "import yaml\n")
        for mode in (0, 0o644):
            with self.subTest(mode=oct(mode)):
                os.chmod(self.path(FOLDER, "stray"), mode)
                self.addCleanup(os.chmod, self.path(FOLDER, "stray"), 0o755)
                r = self.check("--rev", self.sha)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("unreadable plugin/lib/agentik_runner/stray", r.stdout.splitlines())
                self.assertNotIn("Traceback", r.stderr)
                before = self.snapshot(self.consumer)
                r = self.vendor("--rev", self.sha, self.consumer)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(r.stdout, "")
                self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
                self.assertIn("plugin/lib/agentik_runner/stray", r.stderr)
                self.assertEqual(self.snapshot(self.consumer), before)
                os.chmod(self.path(FOLDER, "stray"), 0o755)

    def test_a_stray_folder_is_extra_and_removed(self):
        os.makedirs(self.path(FOLDER, "empty"))
        self.write(self.path(FOLDER, "stray", "x.py"), "x = 1\n")
        r = self.check("--rev", self.sha)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["extra plugin/lib/agentik_runner/empty",
                                                 "extra plugin/lib/agentik_runner/stray",
                                                 "extra plugin/lib/agentik_runner/stray/x.py"])
        r = self.vendor("--rev", self.sha, self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.check("--rev", self.sha).returncode, 0)
        self.assertEqual(self.strays(), [])

    def test_a_copy_that_exits_0_leaves_no_staging_name(self):
        r = self.vendor(self.consumer)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.strays(), [])
        s = subprocess.run(["shasum", "-a", "256", "-c", LIST], cwd=self.consumer, stdout=subprocess.PIPE)
        self.assertEqual(s.returncode, 0)
        self.assertEqual(stat.S_IMODE(os.lstat(self.path(FOLDER, "sub")).st_mode), 0o755)


if __name__ == "__main__":
    unittest.main()
