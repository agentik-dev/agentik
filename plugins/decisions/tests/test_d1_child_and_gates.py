"""D1 of the quality sweep, its two S2 faults as behaviour.

A child's bound holds when a grandchild that left the child's process group keeps the
output pipe open: `bounded_err` returns at the bound, never at the grandchild's exit.
Two writers that list 100 files each in one edit-gates list at once keep every line, since each
write holds the list folder's lock. Every folder is made under a temp dir, with a
temp HOME."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

from decisions import common

LIB = os.path.dirname(os.path.abspath(common.__file__))


class ChildBound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="d1-child-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pidfile = os.path.join(self.tmp, "grandchild.pid")
        self.addCleanup(self.reap)

    def reap(self):
        try:
            with open(self.pidfile, encoding="utf-8") as handle:
                os.kill(int(handle.read().strip()), signal.SIGKILL)
        except (OSError, ValueError):
            pass

    def test_a_grandchild_outside_the_group_never_holds_the_bound(self):
        grandchild = textwrap.dedent("""\
            import os, sys, time
            os.setsid()
            with open(sys.argv[1], "w") as handle:
                handle.write(str(os.getpid()))
            time.sleep(8)
            """)
        script = '"$0" -c "$1" "$2" & sleep 8'
        argv = ["/bin/sh", "-c", script, sys.executable, grandchild, self.pidfile]
        began = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            common.bounded_err(argv, 1.0)
        self.assertLess(time.monotonic() - began, 4.0)


LINES = 100
WRITER = textwrap.dedent("""\
    import os, sys, time
    sys.path.insert(0, sys.argv[1])
    from decisions import render
    top, writer, go = sys.argv[2], sys.argv[3], sys.argv[4]
    open(go + writer, "w").close()
    while not os.path.exists(go):
        time.sleep(0.005)
    for index in range(LINES):
        render.list_gate(os.path.join(top, "w%s-%02d.md" % (writer, index)))
    """).replace("LINES", str(LINES))


class TwoGateWriters(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="d1-gates-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.top = os.path.join(self.tmp, "spoold")
        os.makedirs(self.top)
        env = dict(os.environ, HOME=self.tmp, GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_CONFIG_NOSYSTEM="1")
        for name in ("GIT_DIR", "GIT_WORK_TREE", "XDG_CONFIG_HOME"):
            env.pop(name, None)
        self.env = env
        subprocess.run(["git", "init", "-q", self.top], check=True, env=env, timeout=30)

    def test_two_writers_keep_every_line(self):
        go = os.path.join(self.tmp, "go")
        writers = [subprocess.Popen([sys.executable, "-c", WRITER, os.path.dirname(LIB),
                                     self.top, str(n), go], env=self.env, cwd=self.tmp,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                   for n in (1, 2)]
        deadline = time.monotonic() + 60
        while not all(os.path.exists(go + str(n)) for n in (1, 2)):
            self.assertLess(time.monotonic(), deadline, "a writer never started")
            time.sleep(0.01)
        open(go, "w").close()
        for writer in writers:
            out, _ = writer.communicate(timeout=90)
            self.assertEqual(writer.returncode, 0, out)
        gates = os.path.join(self.top, ".claude", "edit-gates")
        with open(gates, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle
                     if line.strip() and not line.startswith("#")]
        expected = sorted("w%d-%02d.md" % (n, i) for n in (1, 2) for i in range(LINES))
        self.assertEqual(sorted(lines), expected)


if __name__ == "__main__":
    unittest.main()
