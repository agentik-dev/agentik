"""hr1-spec-revisions: the spec tool's waiting revisions in `status` and `status --check`.

Each test runs the command in its own process, in a temp working folder, under a temp HOME with
no plugin registry and temp XDG folders; `agentik-spec` is a stub on a temp PATH, never the real
one. The stub answers from `spec.json` beside it and logs each argv it is started with.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests._timing import scaled

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = str(REPO_ROOT / "plugin" / "lib")
SYSTEM_PATH = "/usr/bin:/bin"
RUN = ("import sys; sys.path.insert(0, sys.argv[1]); "
       "from agentik_harness.cli import main; sys.exit(main(sys.argv[2:]))")
CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")  # every control character but a newline

STUB = r'''#!%s
import json, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "spec.json"), encoding="utf-8") as fh:
    cfg = json.load(fh)
with open(cfg["log"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1:2] == ["describe"]:
    sys.stdout.write(json.dumps(cfg["describe"]) + "\n")
    sys.exit(0)
if cfg.get("sleep"):
    child = subprocess.Popen(["sleep", str(cfg["sleep"])])
    with open(cfg["pids"], "w", encoding="utf-8") as fh:
        fh.write("%%d %%d\n" %% (os.getpid(), child.pid))
    time.sleep(cfg["sleep"])
sys.stdout.write(cfg["answer"])
sys.exit(cfg.get("exit", 0))
''' % sys.executable

READ = {"kind": "status", "name": "revisions", "argv": ["status", "--check", "--json"]}


def describe(reads=(READ,)):
    return {"schema": "agentik.describe/1", "ok": True, "tool": "spec", "version": "0.10.1",
            "summary": "Requirements files.", "repo": "agentik-dev/agentik-spec",
            "plugin": "spec@agentik", "needs": [], "verbs": [], "reads": list(reads)}


def answer(waiting=(), unreadable=()):
    return json.dumps({"schema": "agentik.spec.status-check/1", "ok": True, "tool": "spec",
                       "waiting": list(waiting), "unreadable": list(unreadable)}) + "\n"


def entry(key, revision, path, last=None):
    return {"key": key, "revision": revision, "last": last, "path": path}


class SpecRevisionsBase(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hr1-spec-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        self.work = os.path.join(self.tmp, "work")
        self.config = os.path.join(self.tmp, "config")
        for d in (self.home, self.stubs, self.work, self.config):
            os.makedirs(d)
        self.log = os.path.join(self.tmp, "argv.log")
        self.pids = os.path.join(self.tmp, "pids")

    def env(self):
        return {"HOME": self.home, "PATH": self.stubs + ":" + SYSTEM_PATH,
                "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
                "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
                "XDG_CONFIG_HOME": self.config, "NO_COLOR": "1"}

    def spec(self, answer_text="", code=0, sleep=None, reads=(READ,)):
        """The stub `agentik-spec` on the temp PATH, answering `answer_text` with `code`."""
        with open(os.path.join(self.stubs, "spec.json"), "w", encoding="utf-8") as fh:
            json.dump({"log": self.log, "pids": self.pids, "describe": describe(reads),
                       "answer": answer_text, "exit": code, "sleep": sleep}, fh)
        path = os.path.join(self.stubs, "agentik-spec")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(STUB)
        os.chmod(path, 0o755)

    def watcher(self, name="demo"):
        folder = os.path.join(self.config, "agentik", "suite")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "config.yaml"), "w", encoding="utf-8") as fh:
            fh.write("watchers:\n  %s:\n    match: %s-proc\n    start: %s-start\n" % (name, name, name))
        ps = os.path.join(self.tmp, "ps.txt")
        with open(ps, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID   UID ELAPSED COMMAND\n%5d     1 %5d   00:05 python3 status\n"
                     % (os.getpid(), os.getuid()))
        return ps

    def run_cmd(self, *args):
        proc = subprocess.run([sys.executable, "-c", RUN, LIB] + list(args), cwd=self.work,
                              env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=scaled(60))
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def check(self, *extra):
        return self.run_cmd("status", "--check", *extra)

    def check_json(self, *extra):
        rc, out, err = self.run_cmd("status", "--check", "--json", *extra)
        return rc, json.loads(out), out

    def full(self):
        rc, out, err = self.run_cmd("status", "--json")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    @staticmethod
    def source(obj, name):
        return next((s for s in obj["sources"] if s["name"] == name), None)


class FullReadTest(SpecRevisionsBase):

    def test_a2_two_waiting_one_unreadable(self):
        self.spec(answer([entry("auth", 3, "/w/req/auth.md", 2), entry("billing", 1, "/w/req/bill ing.md")],
                         ["/w/req/broken.md"]))
        obj = self.full()
        self.assertEqual(obj["owner"]["revisions"], 2)
        self.assertEqual(self.source(obj, "revisions")["state"], "ok")
        owner = [h for h in obj["hand"] if h["part"] == "owner"]
        self.assertEqual(owner, [
            {"part": "owner", "kind": "revision_waiting", "name": "auth",
             "remedy": "agentik spec intake /w/req/auth.md"},
            {"part": "owner", "kind": "revision_waiting", "name": "billing",
             "remedy": "agentik spec intake '/w/req/bill ing.md'"},
            {"part": "owner", "kind": "revision_unreadable", "name": "/w/req/broken.md",
             "remedy": "agentik spec status --check"},
        ])


    def owner_screen(self, obj):
        """The owner part as the screen draws it, for this object."""
        from agentik_suite import status_screen
        from agentik_term import term
        out = io.StringIO()
        t = term.Term(plain=True, env=self.env(), out=out, err=io.StringIO())
        status_screen.part(t, obj, "owner", {"status": "agentik status"}, every=True)
        return out.getvalue()

    def test_a3_describe_without_the_read(self):
        self.spec(answer([entry("auth", 3, "/w/req/auth.md")]), reads=())
        obj = self.full()
        self.assertIsNone(obj["owner"]["revisions"])
        self.assertIsNone(self.source(obj, "revisions"))
        self.assertEqual([h for h in obj["hand"] if h["part"] == "owner"], [])
        before = dict(obj, owner={k: v for k, v in obj["owner"].items() if k != "revisions"})
        self.assertEqual(self.owner_screen(obj), self.owner_screen(before))
        self.assertNotIn("requirements", self.owner_screen(obj))

    def test_a4_waiting_no_list(self):
        self.spec(json.dumps({"schema": "agentik.spec.status-check/1", "ok": True, "tool": "spec",
                              "waiting": "auth", "unreadable": []}) + "\n")
        obj = self.full()
        self.assertEqual(self.source(obj, "revisions")["state"], "changed")
        self.assertEqual(self.source(obj, "revisions")["fields"], ["waiting"])
        self.assertIsNone(obj["owner"]["revisions"])
        self.assertIn("requirements revisions not counted", self.owner_screen(obj))
        rc, out, err = self.run_cmd("status")
        self.assertEqual(rc, 0, err)
        self.assertIn("requirements revisions not counted", out)

    def test_a5_no_file_for_spec(self):
        obj = self.full()
        self.assertEqual(self.source(obj, "revisions")["state"], "not installed")
        self.assertIsNone(obj["owner"]["revisions"])
        self.assertNotIn("requirements", self.owner_screen(obj))

    def test_a11_full_read_remedy(self):
        self.spec(answer([entry("\x1b[31mauth\nx", 3, "/w/\x1b[31m\nreq.md")], ["/w/\x1b[31m\nbad.md"]))
        rc, out, err = self.run_cmd("status", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(CONTROL.search(out.rstrip("\n")), repr(out))
        owner = [h for h in json.loads(out)["hand"] if h["part"] == "owner"]
        self.assertEqual([h["remedy"] for h in owner], ["agentik spec status --check"] * 2)
        self.assertIsNone(CONTROL.search(owner[0]["name"] + owner[1]["name"]))


class CheckFormTest(SpecRevisionsBase):

    def test_a7_slow_read_returns_inside_the_wall(self):
        # ft1: the bound is the interpreter's start, its imports and the 1 s wall, which took
        # 2.4 s under a loaded check (gate job 7898): it is 15 s, and the read's stall 30 s, each
        # through the shared factor, so a check that waited for the read still fails it
        ps = self.watcher()
        self.spec(answer([entry("auth", 3, "/w/req/auth.md")]), sleep=scaled(30))
        t0 = time.monotonic()
        rc, out, err = self.check("--ps", ps)
        self.assertLess(time.monotonic() - t0, scaled(15.0))
        self.assertEqual(rc, 1, err)
        self.assertEqual(out.splitlines(), ["✗  demo  demo: not running; start it: demo-start"])
        with open(self.pids, encoding="utf-8") as fh:
            pids = [int(p) for p in fh.read().split()]
        self.assertEqual(len(pids), 2)
        until = time.monotonic() + scaled(1.0)
        while self.alive(pids) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(self.alive(pids), [])

    @staticmethod
    def alive(pids):
        """The pids a listing still shows, a zombie left out."""
        out = subprocess.run(["ps", "-o", "pid=,stat=", "-p", ",".join(map(str, pids))],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
        return [line for line in out.splitlines() if line.split()[1:2] and not line.split()[1].startswith("Z")]

    def test_a8_a_failed_read_says_nothing(self):
        one = answer([entry("auth", 3, "/w/req/auth.md")])
        for text, code, state in ((one, 2, "unreadable"), ("no json here\n", 0, "unreadable"),
                                  ('{"waiting": "auth", "unreadable": []}\n', 0, "changed")):
            with self.subTest(state=state, code=code):
                self.spec(text, code=code)
                rc, out, err = self.check()
                self.assertEqual((rc, out), (0, ""), err)
                rc, obj, _ = self.check_json()
                self.assertEqual(rc, 0)
                self.assertEqual(obj["revisions"]["state"], state)
                self.assertEqual((obj["revisions"]["waiting"], obj["revisions"]["unreadable"]), ([], []))
        ps = self.watcher()
        rc, out, err = self.check("--ps", ps)
        self.assertEqual(rc, 1, err)
        self.assertEqual(len(out.splitlines()), 1, out)

    def test_a9_argv_fixed(self):
        self.spec(answer())
        rc, out, err = self.check()
        self.assertEqual((rc, out), (0, ""), err)
        with open(self.log, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), '["status", "--check", "--json"]\n')

    def test_a10_no_file_for_spec_is_the_pin(self):
        # measured at main 6efe13f in the same layout
        self.assertEqual(self.check(), (0, "", ""))
        rc, obj, out = self.check_json()
        self.assertEqual((rc, out), (0, '{"schema": "agentik.status/1", "ok": true, "check": true, "watchers": []}\n'))
        # with a watcher the pin raised (UnboundLocalError on `rows`); the line is su1's
        ps = self.watcher()
        rc, out, err = self.check("--ps", ps)
        self.assertEqual((rc, out), (1, "✗  demo  demo: not running; start it: demo-start\n"), err)
        rc, obj, _ = self.check_json("--ps", ps)
        self.assertEqual(rc, 1)
        self.assertEqual(list(obj), ["schema", "ok", "check", "watchers"])

    def test_a11_control_characters(self):
        self.spec(answer([entry("\x1b[31mauth\nx", 3, "/w/\x1b[31m\nreq.md")], ["/w/\x1b[31m\nbad.md"]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertIsNone(CONTROL.search(out), repr(out))
        lines = out.splitlines()
        self.assertEqual(len(lines), 2, out)
        for line in lines:
            self.assertIn("agentik spec status --check", line)
            self.assertNotIn("spec intake", line)
        self.assertIn("auth x", lines[0])  # qa2-harness-sanitization R1: the whole escape goes
        rc, obj, raw = self.check_json()
        self.assertEqual(rc, 1)
        self.assertIsNone(CONTROL.search(raw), repr(raw))
        self.assertEqual(obj["revisions"]["waiting"][0]["key"], "auth x")

    def test_a12_eight_lines_then_the_rest(self):
        self.spec(answer([entry("k%02d" % i, i + 1, "/w/req/k%02d.md" % i) for i in range(11)]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 9, out)
        for i, line in enumerate(lines[:8]):
            self.assertIn("agentik spec intake /w/req/k%02d.md" % i, line)
        self.assertIn("3 more requirements lines", lines[8])
        self.assertIn("agentik spec status --check", lines[8])

    def test_quoted_path_and_unreadable_line(self):
        self.spec(answer([entry("billing", 2.0, "/w/req/bill ing.md")], ["/w/req/broken.md"]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        lines = out.splitlines()
        self.assertIn("revision 2 waits", lines[0])
        self.assertIn("agentik spec intake '/w/req/bill ing.md'", lines[0])
        self.assertIn("/w/req/broken.md cannot be read", lines[1])

    def test_a6_one_waiting_no_watcher(self):
        self.spec(answer([entry("auth", 3, "/w/req/auth.md")]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, out + err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("auth", lines[0])
        self.assertIn("agentik spec intake /w/req/auth.md", lines[0])
        rc, obj, _ = self.check_json()
        self.assertEqual(rc, 1)
        self.assertEqual(obj["revisions"]["state"], "ok")
        self.assertEqual(obj["revisions"]["waiting"],
                         [{"key": "auth", "revision": 3, "path": "/w/req/auth.md"}])
        self.assertEqual(obj["revisions"]["unreadable"], [])


if __name__ == "__main__":
    unittest.main()
