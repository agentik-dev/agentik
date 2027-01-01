"""Rig lifecycle with a fake model server and no network."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parents[1] / "plugin" / "lib"


sys.path.insert(0, str(LIB))
import rig_process  # noqa: E402
from _timing import scaled  # noqa: E402


class OwnershipTest(unittest.TestCase):
    def test_identity_change_refuses_a_signal_and_keeps_the_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "unsloth.group"
            pid = os.getpgrp() + 123
            record.write_text(json.dumps({"pid": pid, "started": "old"}))
            with mock.patch.object(os, "killpg") as send, \
                    mock.patch.object(rig_process.proc, "alive", return_value=False):
                with self.assertRaises(SystemExit):
                    rig_process.stop(record)
                send.assert_called_once_with(pid, 0)
            self.assertTrue(record.exists())

    def test_no_escalation_if_leader_exits_and_the_group_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "unsloth.group"
            pid = os.getpgrp() + 123
            record.write_text(json.dumps({"pid": pid, "started": "old"}))
            with mock.patch.object(os, "killpg") as send, \
                    mock.patch.object(os, "getpgid", side_effect=[pid, ProcessLookupError()]), \
                    mock.patch.object(rig_process, "wait_group", return_value=False), \
                    mock.patch.object(rig_process.proc, "alive", return_value=True):
                with self.assertRaises(SystemExit):
                    rig_process.stop(record)
                send.assert_called_once_with(pid, signal.SIGTERM)
            self.assertTrue(record.exists())


class RigProcess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.state = self.home / "state"
        self.env = dict(HOME=str(self.home), PATH=str(self.home) + ":/usr/bin:/bin",
                        AGENTIK_PYTHON=sys.executable, AGENTROUTE_STATE_DIR=str(self.state),
                        LOCALRIG_UNSLOTH_KEY='made-up"key\\test', LOCALRIG_UNSLOTH_MODEL="fixture")
        self.stub("curl", """
import os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
if not (home / "child").exists():
    sys.exit(1)
if "--header" in sys.argv:
    (home / "header").write_bytes(sys.stdin.buffer.read())
    print('{"data":[{"id":"fixture"}]}')
else:
    print(200)
""")

    def stub(self, name, program):
        path = self.home / name
        path.write_text("#!/usr/bin/python3\n" + program)
        path.chmod(0o700)

    def rig(self, *args):
        return subprocess.run([str(LIB / "localrig"), *args], env=self.env, capture_output=True,
                              text=True, timeout=scaled(25))

    def test_down_stops_the_child_too(self):
        self.stub("unsloth", """
import os, subprocess, time
from pathlib import Path
home = Path(os.environ["HOME"])
(home / "parent").write_text(str(os.getpid()))
subprocess.Popen([str(home / "llama-server")])
time.sleep(45)
""")
        self.stub("llama-server", """
import os, signal, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
def stop(*args):
    (home / "stopped").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
(home / "child").write_text(str(os.getpid()))
time.sleep(45)
""")
        try:
            up = self.rig("up", "unsloth")
            self.assertEqual(up.returncode, 0, up.stderr)
            self.assertNotIn(self.env["LOCALRIG_UNSLOTH_KEY"], up.stdout + up.stderr)
            self.assertEqual((self.home / "header").read_text(),
                             "Authorization: Bearer " + self.env["LOCALRIG_UNSLOTH_KEY"] + "\n")
            record = self.state / "unsloth.group"
            pid = json.loads(record.read_text())["pid"]
            self.assertEqual(pid, int((self.home / "parent").read_text()))
            self.assertEqual(os.getpgid(int((self.home / "child").read_text())), pid)
            down = self.rig("down", "unsloth")
            self.assertEqual(down.returncode, 0, down.stderr)
            self.assertTrue((self.home / "stopped").exists())
            self.assertFalse(record.exists())
        finally:
            self.stop_stub("parent", "unsloth")
            self.stop_stub("child", "llama-server")

    def stop_stub(self, marker, name):
        path = self.home / marker
        if path.exists():
            pid = int(path.read_text())
            got = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                                 capture_output=True, text=True)
            if str(self.home / name) in got.stdout:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


if __name__ == "__main__":
    unittest.main()
