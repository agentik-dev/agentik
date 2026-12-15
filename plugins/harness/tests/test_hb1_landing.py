"""Row hb1-banner-usage, its landing (L2 to L5): `sync` rewrites a settings file only when it
must, and then keeps its mode and its link under a lock; the status line ties a band figure to
this session's login and to a reading newer than its own."""

import fcntl
import json
import os
import stat
import threading

from tests.test_harness import HarnessBase


class SyncWriteTest(HarnessBase):
    """L2: a synced `settings.json` is left alone; a rewrite keeps 0600, a link and the lock."""

    def setUp(self):
        super().setUp()
        self.cset = os.path.join(self.tmp, "claude-settings.json")
        self.sync_env = dict(os.environ, AGENTIK_CLAUDE_SETTINGS=self.cset)
        launcher = os.path.join(os.path.abspath(self.home), ".local", "bin", "agentik-harness")
        self.cmd = "%s statusline --host claude" % launcher
        # The statusLine the base's sync left: type and command, no refreshInterval.
        self.base_synced = {"env": {"A": "1"}, "statusLine": {"type": "command", "command": self.cmd}}

    def sync(self, path=None):
        from agentik_harness.sync import sync_targets
        env = self.sync_env if path is None else dict(self.sync_env, AGENTIK_CLAUDE_SETTINGS=path)
        res = sync_targets(host="claude", repos=[self.repo], env=env)
        self.assertTrue(res["ok"])
        return res["actions"][0]["status"]

    def load(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_a_synced_file_is_not_rewritten(self):
        doc = dict(self.base_synced)
        doc["statusLine"] = dict(doc["statusLine"], refreshInterval=60)
        # Not the bytes sync would write (one line, no indent): a rewrite would show.
        self.write(self.cset, json.dumps(doc))
        before = os.stat(self.cset)
        with open(self.cset, "rb") as fh:
            raw = fh.read()
        self.assertEqual(self.sync(), "fresh")
        after = os.stat(self.cset)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        with open(self.cset, "rb") as fh:
            self.assertEqual(fh.read(), raw)
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(["home", "config", "state", "workspace",
                                                                "claude-settings.json"]))

    def test_a_rewrite_keeps_the_files_mode(self):
        # Review B5, probe c01: a 0600 file the base's sync left came back 0644.
        self.write(self.cset, json.dumps(self.base_synced))
        os.chmod(self.cset, 0o600)
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(stat.S_IMODE(os.stat(self.cset).st_mode), 0o600)
        self.assertEqual(self.load(self.cset)["statusLine"]["refreshInterval"], 60)
        self.assertEqual(self.load(self.cset)["env"], {"A": "1"})
        self.assertEqual(self.sync(), "fresh")

    def test_a_rewrite_keeps_a_symbolic_link_a_link(self):
        # Review B5, probe c02: the link became a regular file and its target kept the old text.
        real_dir = os.path.join(self.tmp, "dotfiles")
        target = os.path.join(real_dir, "settings.json")
        self.write(target, json.dumps(self.base_synced))
        os.chmod(target, 0o600)
        os.symlink(target, self.cset)
        self.assertEqual(self.sync(), "wrote")
        self.assertTrue(os.path.islink(self.cset))
        self.assertEqual(os.readlink(self.cset), target)
        self.assertEqual(self.load(target)["statusLine"]["refreshInterval"], 60)
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
        self.assertEqual(os.listdir(real_dir), ["settings.json"])
        self.assertEqual(self.sync(), "fresh")

    def test_a_rewrite_holds_the_advisory_lock(self):
        # Another sync holds the lock on the folder the file is replaced in: this one waits.
        self.write(self.cset, json.dumps(self.base_synced))
        fd = os.open(self.tmp, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        got = []
        worker = threading.Thread(target=lambda: got.append(self.sync()))
        worker.start()
        worker.join(0.5)
        try:
            self.assertTrue(worker.is_alive(), "sync wrote while another held the lock")
            self.assertNotIn("refreshInterval", self.load(self.cset)["statusLine"])
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            worker.join(10)
        self.assertEqual(got, ["wrote"])
        self.assertEqual(self.load(self.cset)["statusLine"]["refreshInterval"], 60)
