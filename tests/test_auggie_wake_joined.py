"""The two halves of Auggie's wake joined (batch 0102-1, item 3): the Harness's `ask_wake` against
Session's own `agentik-session line wake take` and `return`, from this checkout, where the
Harness's tests speak to a stand-in. It compares two components, so it stands with the root's
proofs. Each case has a temporary HOME and state root and a made-up checkout; the supervisor is
this test's own process, as in the Harness. Python 3.9 floor.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

TOP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOP / "plugins" / "harness" / "plugin" / "lib"))

from agentik_harness import auggie_session  # noqa: E402

SESSION = str(TOP / "plugins" / "session" / "plugin" / "bin" / "agentik-session")
CONV = str(uuid.UUID("0b6f6a7e-1c2d-4e5f-8a9b-0c1d2e3f4a50"))


def began(pid):
    """The process's start in whole seconds, as Session's `ps -o lstart=` reads it."""
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], stdout=subprocess.PIPE,
                         env={"PATH": "/bin:/usr/bin", "LC_ALL": "C"}, check=True)
    return str(int(time.mktime(time.strptime(out.stdout.decode().strip(),
                                             "%a %b %d %H:%M:%S %Y"))))


class Joined(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One bytecode cache for the class, so a cold start is paid once; never the live one.
        cls.cache = tempfile.mkdtemp(prefix="auggie-joined-cache-")
        cls.began = began(os.getpid())

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.cache, ignore_errors=True)

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="auggie-joined-")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.alpha = self.tmp / "code" / "alpha"
        (self.alpha / ".git").mkdir(parents=True)
        self.sub = self.alpha / "src" / "deeper"
        self.sub.mkdir(parents=True)
        self.state = self.tmp / "home" / ".local" / "state"
        self.env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.tmp / "home"),
                    "XDG_STATE_HOME": str(self.state), "XDG_CACHE_HOME": self.cache,
                    "XDG_CONFIG_HOME": str(self.tmp / "home" / ".config"),
                    "AGENTIK_PYTHON": sys.executable}
        (self.tmp / "home").mkdir()
        # A cold start of Session can pass the Harness's five seconds on a loaded machine; the
        # answers are the proof here, not the bound.
        limit = mock.patch.object(auggie_session, "WAKE_LIMIT", 60)
        limit.start()
        self.addCleanup(limit.stop)

    def switch(self, value):
        d = self.alpha / ".claude" / "agentik"
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.yaml").write_text("session:\n  wake: {auggie: %s}\n" % value)

    def send(self, waited=True):
        """A line for alpha; `waited` makes it two minutes old, past Session's sixty seconds."""
        got = subprocess.run([SESSION, "line", "send", str(self.alpha), "--text",
                              "a made-up line"], env=self.env, cwd=str(self.tmp),
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr.decode())
        lid = got.stdout.decode().split()[0]
        if waited:
            then = time.time() - 120
            found = [p for p in self.state.rglob(lid + "*.json")]
            self.assertTrue(found)
            for p in found:
                doc = json.loads(p.read_text())
                if isinstance(doc, dict) and "sent" in doc:
                    doc["sent"] = then
                    p.write_text(json.dumps(doc))
                os.utime(str(p), (then, then))
        return lid

    def take(self, d, wake):
        return auggie_session.ask_wake(SESSION, [
            "take", "--host", "auggie", "--dir", str(d), "--conversation", CONV,
            "--supervisor", str(os.getpid()), "--began", self.began, "--wake", wake], self.env)

    def give_back(self, d, wake):
        return auggie_session.ask_wake(SESSION, ["return", "--dir", str(d), "--wake", wake], self.env)

    def test_off_not_due_due_and_a_returned_wake_due_again(self):
        for where in ("top", "subfolder"):
            with self.subTest(dir=where):
                self.setUp()
                d = self.alpha if where == "top" else self.sub
                lid = self.send()
                kind, answer = self.take(d, str(uuid.uuid4()))
                self.assertEqual((kind, answer.get("why")), ("no", "off"), "wake.auggie is off by default")
                self.switch("on")
                first = str(uuid.uuid4())
                kind, answer = self.take(d, first)
                self.assertEqual((kind, answer["ids"]), ("yes", [lid]))
                self.assertIn(lid, answer["text"])
                kind, answer = self.take(d, str(uuid.uuid4()))
                self.assertEqual((kind, answer.get("why")), ("no", "none"),
                                 "a line this supervisor was woken for is not due again")
                self.assertEqual(self.give_back(d, first), ("yes", {"form": answer["form"],
                                                                     "returned": [lid]}))
                self.assertEqual(self.give_back(d, first)[1]["returned"], [], "given back once")
                self.assertEqual(self.give_back(d, str(uuid.uuid4()))[1]["returned"], [],
                                 "an unknown ID does nothing")
                kind, answer = self.take(d, str(uuid.uuid4()))
                self.assertEqual((kind, answer["ids"]), ("yes", [lid]), "a returned wake is due again")
                self.switch("off")
                self.assertEqual(self.take(d, str(uuid.uuid4()))[1].get("why"), "off")

    def test_a_line_that_has_not_waited_is_not_due(self):
        self.switch("on")
        for d in (self.alpha, self.sub):
            with self.subTest(dir=d.name):
                kind, answer = self.take(d, str(uuid.uuid4()))
                self.assertEqual((kind, answer.get("why")), ("no", "none"), "no line at all")
        self.send(waited=False)
        for d in (self.alpha, self.sub):
            with self.subTest(dir=d.name, line="new"):
                kind, answer = self.take(d, str(uuid.uuid4()))
                self.assertEqual((kind, answer.get("why")), ("no", "none"))


if __name__ == "__main__":
    unittest.main()
