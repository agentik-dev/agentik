"""Row s3-decisions-raw-pty-refusal: spec 19.1 on a real pseudo-terminal. `python -m decisions
accept` runs as it ships, every lookup of `terminal.HOST` and `batchaccept.HOST` its own and no
wrapper around it, on a terminal a Python process opened with `pty.fork()`. eg5's check 3
refuses it: the session leader is the tool itself, and its parent is that Python process, no
`login`, `sshd` or terminal application.

Checks 1 and 2 come first, so the run gives them nothing to refuse, and a refusal by either
fails this test. The child's environment is made here and holds no variable of an agent's
session, and the driver leaves its parent before it opens the terminal, so an agent that runs
this suite is no ancestor of the tool. The suite's own terminal, or the lack of one, reaches
neither: the driver starts its own session.

The driver reads no byte of the terminal and writes none. It asks how many bytes wait there;
where any do, the tool has prompted, and the driver records that alone and ends the child. The
child ends in every case: the driver kills it at its deadline, and an alarm that outlives `exec`
ends it where the driver is gone."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import decisions
from tests.test_d48_format2_writes import PROSE_ADR3

try:
    import pty
except ImportError:
    pty = None

LIB = os.path.dirname(os.path.dirname(os.path.abspath(decisions.__file__)))
CHILD_WALL = 40
WALL = CHILD_WALL + 20

DRIVER = r'''import fcntl, json, os, pty, select, signal, struct, sys, termios, time
with open(sys.argv[1]) as handle:
    spec = json.load(handle)
if os.fork():
    os._exit(0)
os.setsid()
middle = os.getpid()
if os.fork():
    os._exit(0)
signal.alarm(spec["wall"] + 10)
while os.getppid() == middle:
    time.sleep(0.01)
pid, fd = pty.fork()
if pid == 0:
    try:
        signal.alarm(spec["wall"] + 5)
        os.chdir(spec["cwd"])
        for number, name in ((1, "stdout"), (2, "stderr")):
            os.dup2(os.open(spec[name], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), number)
        os.execve(spec["argv"][0], spec["argv"], spec["env"])
    finally:
        os._exit(127)


def waiting():
    """How many bytes the terminal holds for its reader, none of them read: macOS counts them
    as the terminal's unsent output, Linux as the driver's unread input."""
    most = 0
    for count in (termios.TIOCOUTQ, termios.FIONREAD):
        try:
            most = max(most, struct.unpack("i", fcntl.ioctl(fd, count, b"\0" * 4))[0])
        except OSError:
            pass
    return most


end, prompted, done = time.time() + spec["wall"], False, 0
while not done and not prompted and time.time() < end:
    ready, _, _ = select.select([fd], [], [], 0.05)
    prompted = bool(ready) and waiting() > 0
    done, status = os.waitpid(pid, os.WNOHANG)
    if ready and not done:
        time.sleep(0.02)  # a terminal its child has closed stays readable
if not done:
    os.kill(pid, signal.SIGKILL)
    os.close(fd)  # drops what the terminal holds, so the killed child is not kept by it
    _done, status = os.waitpid(pid, 0)
code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status)
with open(spec["result"] + ".part", "w") as handle:
    json.dump({"exit": code, "prompted": prompted}, handle)
os.rename(spec["result"] + ".part", spec["result"])
'''


def held(top):
    """{path: its bytes} of each file under `top`, git's own folder left out."""
    found = {}
    for folder, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, top)] = handle.read()
    return found


@unittest.skipIf(pty is None, "this platform has no pty module")
class RawPty(unittest.TestCase):

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="qa4-raw-pty-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": LIB, "PYTHONDONTWRITEBYTECODE": "1",
                    "LANG": "en_US.UTF-8", "TERM": "dumb", "GIT_CONFIG_NOSYSTEM": "1",
                    "AGENTIK_STATE_DB": self.path("state", "agentik", "state.db")}
        for key, name in (("HOME", "home"), ("XDG_STATE_HOME", "state"),
                          ("XDG_CONFIG_HOME", "config"), ("TMPDIR", "tmp")):
            self.env[key] = self.path(name)
            os.mkdir(self.env[key])
        self.repo = self.path("north")
        os.mkdir(self.repo)
        self.call("git", "init", "-q", "-b", "main")
        self.call(sys.executable, "-m", "decisions", "init", "--format", "2")
        with open(self.path("north", "decisions", "proposed", "0003-draft.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(PROSE_ADR3)

    def path(self, *parts):
        return os.path.join(self.top, *parts)

    def call(self, *argv):
        done = subprocess.run(argv, cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=WALL)
        self.assertEqual(done.returncode, 0, (argv, done.stdout))

    def on_a_raw_pty(self, *argv):
        """`python -m decisions argv` on a pseudo-terminal `DRIVER` opens: its exit, whether it
        prompted, and its standard output and error."""
        driver, spec = self.path("driver.py"), self.path("spec.json")
        names = {name: self.path(name) for name in ("stdout", "stderr", "result")}
        with open(driver, "w") as handle:
            handle.write(DRIVER)
        with open(spec, "w") as handle:
            json.dump(dict(names, argv=[sys.executable, "-m", "decisions"] + list(argv),
                           cwd=self.repo, env=self.env, wall=CHILD_WALL), handle)
        subprocess.run([sys.executable, driver, spec], cwd=self.top, env=self.env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=WALL)
        deadline = time.time() + WALL
        while not os.path.exists(names["result"]):
            self.assertLess(time.time(), deadline, "the terminal's driver wrote no result")
            time.sleep(0.05)
        with open(names["result"]) as handle:
            found = json.load(handle)
        for name in ("stdout", "stderr"):
            with open(names[name], encoding="utf-8") as handle:
                found[name] = handle.read()
        return found

    def test_19_1_accept_on_a_terminal_python_opened_is_refused_by_check_3(self):
        before = held(self.repo)
        self.assertIn("DECISIONS.md", before)
        found = self.on_a_raw_pty("accept", "DECISIONS.md:3")
        said = " ".join(found["stderr"].split())
        self.assertIn("eg5 check 3 refuses this terminal", said, found)
        self.assertRegex(said, re.compile(r"its session leader's parent is `python[0-9.]*`,",
                                          re.I))
        self.assertIn("nothing written", said)
        self.assertFalse(found["prompted"], "a prompt was shown before the refusal")
        self.assertEqual(found["exit"], 2, found)
        self.assertRegex(found["stdout"], r"(?m)^batch: sha256 [0-9a-f]{64}$")
        self.assertEqual(held(self.repo), before)


if __name__ == "__main__":
    unittest.main()
