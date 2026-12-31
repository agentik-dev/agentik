"""Row cw1b-suite-in-harness: the shared wish-list rows built in `plugin/lib/agentik_suite/`."""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agentik_suite import init as suite_init
from agentik_suite.cli import main as suite_main
from tests._timing import scaled

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = str(REPO_ROOT / "plugin" / "lib")
SYSTEM_PATH = "/usr/bin:/bin"
RUN_SUITE = "import sys; from agentik_suite.cli import main; sys.exit(main(sys.argv[1:]))"


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="cw1b-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        self.work = os.path.join(self.tmp, "work")
        for d in (self.home, self.stubs, self.work):
            os.makedirs(d)

    def env(self, path=None):
        return {
            "HOME": self.home,
            "PATH": path or ":".join([self.stubs, SYSTEM_PATH]),
            "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "AGENTIK_SKIP_SOURCE_PULL": "1",
        }

    def stub(self, name, body, folder=None):
        path = os.path.join(folder or self.stubs, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(path, 0o755)
        return path

    def inproc(self, *args, env=None):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(self.work)
        try:
            rc = suite_main(list(args), env=env or self.env(), out=out, err=err)
        finally:
            os.chdir(old)
        return rc, out.getvalue(), err.getvalue()


class InitInterruptedTest(Base):
    """n212: a SIGTERM while `git init` runs, or a KeyboardInterrupt in the move, leaves DIR as
    it was and no stage beside it (held since ci1-init-undo)."""

    def test_sigterm_during_git_init_leaves_nothing(self):
        mark = os.path.join(self.tmp, "git-started")
        self.stub("git", "#!/bin/sh\n: > %s\nexec sleep 30\n" % mark)
        env = dict(self.env(), PYTHONPATH=LIB)
        dest = os.path.join(self.work, "hq")
        p = subprocess.Popen([sys.executable, "-B", "-c", RUN_SUITE, "init", "--kind", "hq", dest, "--yes"],
                             cwd=self.work, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + scaled(30)
            while not os.path.exists(mark) and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(mark), "git never started")
            p.send_signal(signal.SIGTERM)
            p.communicate(timeout=scaled(30))
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate()
        self.assertEqual(p.returncode, 143)
        self.assertEqual(os.listdir(self.work), [])

    def test_keyboard_interrupt_in_the_move_undoes_the_scaffold(self):
        dest = os.path.join(self.work, "hq")
        os.makedirs(dest)
        real, calls = os.rename, []

        def rename(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(a, b)

        with mock.patch.object(suite_init.os, "rename", side_effect=rename):
            with self.assertRaises(KeyboardInterrupt):
                self.inproc("init", "--kind", "hq", dest, "--yes")
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.listdir(dest), [])
        self.assertEqual(os.listdir(self.work), ["hq"])


class ConfigMendTest(Base):
    """n154: a mended `config` line is offered only where config would take its first name."""

    def remedy(self, *args):
        rc, out, err = self.inproc(*(args + ("--json",)))
        self.assertEqual(rc, 2, err)
        return json.loads(out)["error"]["remedy"]

    def test_no_tool_name_is_not_mended_into_config(self):
        self.assertTrue(self.remedy("confg", "x").endswith(" help config"))
        self.assertTrue(self.remedy("confg", "x.kind").endswith(" help config"))

    def test_a_tool_name_is_still_mended(self):
        self.assertTrue(self.remedy("confg", "harness").endswith(" config harness"))
        self.assertTrue(self.remedy("confg", "suite").endswith(" config suite"))
        self.assertTrue(self.remedy("confg").endswith(" config"))


DECISIONS_TOOL = (
    "#!/bin/sh\n"
    "if [ \"$1\" = describe ]; then\n"
    "  printf '{\"schema\":\"agentik.describe/1\",\"ok\":true,\"tool\":\"decisions\","
    "\"version\":\"0.25.0\",\"summary\":\"Decision ledger.\",\"repo\":\"agentik-dev/agentik-decisions\","
    "\"plugin\":\"decisions@agentik\",\"needs\":[],\"verbs\":[],"
    "\"reads\":[{\"kind\":\"status\",\"name\":\"backlog\",\"argv\":[\"backlog\",\"--json\"]}]}\\n'\n"
    "  exit 0\n"
    "fi\n"
    "if [ \"$1\" = backlog ]; then\n"
    "  printf '{\"schema\":\"agentik.decisions.backlog/1\",\"ok\":true,\"repos\":[{\"handoff\":\"HANDOFF.md\","
    "\"steps\":[{\"n\":1,\"line\":5,\"title\":\"A step\",\"done\":false,\"state\":{\"word\":\"open\"}}],"
    "\"items\":[]}],\"skipped\":[]}\\n'\n"
    "  exit 0\n"
    "fi\n"
    "exit 0\n"
)


class PluginOnlyToolTest(Base):
    """n204: a tool installed as a plugin alone, with no `agentik-<tool>` on PATH, is read by
    `status` and `inbox` through the finder, as `config` and `doctor` read it."""

    def setUp(self):
        super().setUp()
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", self.work, "init", "-q"], env=git_env, check=True)
        root = os.path.join(self.home, ".claude", "plugins", "cache", "agentik", "decisions", "1.0.0")
        self.exe = self.stub("agentik-decisions", DECISIONS_TOOL, folder=os.path.join(root, "bin"))
        with open(os.path.join(self.home, ".claude", "plugins", "installed_plugins.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"version": 2, "plugins": {"decisions@agentik": [
                {"scope": "user", "version": "1.0.0", "installPath": root}]}}, fh)
        self.ps = os.path.join(self.tmp, "ps.txt")
        with open(self.ps, "w", encoding="utf-8") as fh:
            fh.write("  PID  PPID   UID ELAPSED COMMAND\n%5d     1 %5d   00:05 python3 status\n"
                     % (os.getpid(), os.getuid()))

    def test_status_reads_a_plugin_only_tool(self):
        rc, out, err = self.inproc("status", "--ps", self.ps, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["backlog"]["open"], 1, out)

    def test_inbox_asks_a_plugin_only_tool(self):
        from agentik_suite import inbox
        from agentik_suite.cli import Command
        old = os.getcwd()
        os.chdir(self.work)
        try:
            cmd = Command(["inbox"], self.env(), io.StringIO(), io.StringIO())
            reads = inbox._reads(cmd)
        finally:
            os.chdir(old)
        self.assertEqual(reads.get("backlog", {}).get("exe"), self.exe, reads)


class LoneVersionVTest(unittest.TestCase):
    """n313: a named version behind a lone `v` that follows a `-` or `_` is scrubbed; a `v` that
    follows a letter or a `.` is no lone `v`, so the text stays."""

    def test_v_after_dash_or_underscore(self):
        from agentik_suite import scrub
        m = scrub.build({}, versions=["0.12.6-acme.1"])
        for text, want in (("zipkit-v0.12.6-acme.1.tgz", "zipkit-v<source-1>.tgz"),
                           ("x_v0.12.6-acme.1", "x_v<source-1>"),
                           ("x v0.12.6-acme.1", "x v<source-1>")):
            self.assertEqual(scrub.scrub(text, m)[0], want)
        for text in ("xv0.12.6-acme.1", "x.v0.12.6-acme.1"):
            self.assertEqual(scrub.scrub(text, m)[0], text)


if __name__ == "__main__":
    unittest.main()
