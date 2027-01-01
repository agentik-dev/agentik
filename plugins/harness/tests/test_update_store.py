"""`agentik update --dry-run` says what the installs it plans would meet at the store: a takeover, a
hold, or nothing. Each run has a temporary home and a copy of plugin/ that is no git checkout."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from agentik_harness import VERSION
from tests.test_suite_plane import CLAUDE_STUB, SuitePlaneBase

from agentik_core import activation, state_db

NEWER = "9.9.9"
# After the stand-in's own work: where `newer` stands, an update of the harness brings a copy of plugin/.
BRINGS = r'''
import json, os, shutil, subprocess, sys
rc = subprocess.run([sys.executable, __file__ + "-stub", *sys.argv[1:]]).returncode
copy = os.path.join(os.environ["HOME"], "newer")
if rc == 0 and sys.argv[1:] == ["plugin", "update", "harness@agentik"] and os.path.isdir(copy):
    with open(os.path.join(os.environ["HOME"], ".claude/plugins/installed_plugins.json"), encoding="utf-8") as fh:
        entry, = json.load(fh)["plugins"]["harness@agentik"]
    shutil.rmtree(entry["installPath"])
    shutil.copytree(copy, entry["installPath"])
sys.exit(rc)
'''
FIXTURES = Path(__file__).resolve().parents[3] / "packages" / "commons" / "tests" / "fixtures"


def snapshot(*folders):
    """Every path of `folders` with its kind, inode, time and bytes. A -shm is the
    lock memory of whoever has the store open, a reader too: its name and inode count alone."""
    out = {}
    for path in [p for folder in folders for p in (Path(folder), *Path(folder).rglob("*"))]:
        info = path.lstat()
        out[str(path)] = (info.st_mode, info.st_ino) if path.name.endswith("-shm") else (
                          info.st_mode, info.st_ino, info.st_mtime_ns,
                          os.readlink(path) if path.is_symlink() else
                          path.read_bytes() if path.is_file() else None)
    return out


def moved(before, after):
    """The paths that differ: the two whole would make a diff of every byte."""
    return sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))


class UpdateStore(SuitePlaneBase):
    pulls = "1"  # no source checkout is read

    def setUp(self):
        super().setUp()
        self.make_stub("agy")
        self.make_stub("ps", "#!/bin/sh\necho \"1 ps AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n")
        self.command = self.plugin_copy()
        self.store = Path(self.state, "agentik", "state.db")
        self.journal = Path(self.state, "agentik-activation", "journal.json")
        self.placed = Path(self.bindir, "agentik-harness")

    def make_env(self, **extra):
        return super().make_env(**dict({"PYTHONDONTWRITEBYTECODE": "1", "AGENTIK_PYTHON": sys.executable,
                                        "AGENTIK_SKIP_SOURCE_PULL": self.pulls}, **extra))

    def place(self):
        """This version's harness command, placed while no store stands."""
        rc, out, _ = self.run_exec(self.command, "install-cli")
        self.assertEqual(rc, 0, out)

    def update(self, *args, host="agy"):
        return self.run_exec(self.command, "update", "--host", host, *args)

    def dry(self, *args, **kw):
        """The dry run's store line, the same in text and in --json, and its lines without it. No
        path, inode, time or byte moved in the home, the state, the configuration or the folder it
        runs in; the cache holds the runner's own bytecode, which every command writes."""
        folders = (self.home, self.state, self.config, self.work)
        before = snapshot(*folders)
        rc, text, err = self.update("--dry-run", *args, **kw)
        self.assertEqual(rc, 0, text + err)
        rc, out, err = self.update("--dry-run", "--json", *args, **kw)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(moved(before, snapshot(*folders)), [])
        obj = json.loads(out)
        self.assertIn("store", obj)
        lines = text.splitlines()
        said = [x for x in lines if x.startswith(("takeover: ", "held: ", "the store ", "if the update of "))]
        self.assertEqual(said, [obj["store"]] if obj["store"] else [], text)
        return obj["store"], [x for x in lines if x not in said]

    def schema3(self):
        self.store.parent.mkdir(parents=True)
        state_db.open(self.store, create=True).close()

    def schema2(self):
        self.store.parent.mkdir(parents=True)
        subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                        "import state_db_schema2 as two; two.open(sys.argv[2]).close()",
                        str(FIXTURES), str(self.store)], check=True, timeout=30)

    def plugins(self, *names):
        """A `claude` on PATH, with these plugins installed from the made-up marketplace."""
        claude = self.make_stub("claude", CLAUDE_STUB)
        for args in [("marketplace", "add", "agentik-dev/agentik")] + [("install", n + "@agentik") for n in names]:
            subprocess.run([claude, "plugin", *args], env=self.make_env(), check=True, timeout=30)

    def breaks(self, text):
        """The command's own copy of the activation code ends with `text`."""
        path, = Path(self.tmp, "plugin").rglob("agentik_core/activation.py")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text)

    # ---- the four states, and the run after the first two

    def test_schema_three_with_no_record(self):
        self.schema3()
        line, _ = self.dry()
        self.assertRegex(line, "^takeover: .*schema 3")
        self.assertEqual(line, activation.preview(self.make_env()))
        before = self.store.read_bytes()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(self.placed.is_file())
        record = json.loads(self.journal.read_text(encoding="utf-8"))
        self.assertEqual((record["status"], record["previous"], record["db"]),
                         ("closed", 3, str(self.store)))
        self.assertEqual(self.store.read_bytes(), before)
        self.placed.unlink()                                  # an install to come, and its record made
        self.assertIsNone(self.dry()[0])

    def test_schema_two(self):
        self.schema2()
        line, _ = self.dry()
        self.assertRegex(line, "^held: .*schema 3.*schema 2 or below")
        self.assertEqual(line, activation.preview(self.make_env()))
        before = snapshot(self.store.parent)
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 1, out + err)
        self.assertIn(line[len("held: "):], " ".join((out + err).split()))
        self.assertFalse(self.placed.exists())
        self.assertFalse(self.journal.exists())
        self.assertEqual(snapshot(self.store.parent), before)

    def test_an_open_record(self):
        self.schema3()
        self.journal.parent.mkdir()
        self.journal.write_text('{"status": "open"}', encoding="utf-8")
        self.assertEqual(self.dry()[0],
                         "held: activation is open, run scripts/activate-store --rollback")

    def test_no_store(self):
        self.assertIsNone(self.dry()[0])

    # ---- where no install of the run reads the store

    def test_nothing_to_install(self):
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.schema3()
        self.assertIsNone(self.dry()[0])
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(self.journal.exists())

    def test_the_tools_named(self):
        """Only the session's and the harness's installs read the store."""
        self.plugins("session", "decisions")
        self.schema3()
        self.assertRegex(self.dry("decisions", host="claude")[0], "^takeover: ")   # it places harness
        aside = self.store.parent.rename(self.store.parent.with_suffix(".aside"))
        self.place()
        aside.rename(self.store.parent)
        self.assertRegex(self.dry("session", host="claude")[0], "^takeover: ")     # its command is not placed
        self.assertIsNone(self.dry("decisions", host="claude")[0])                 # nor is this one's

        rc, out, err = self.update("--yes", "session", host="claude")
        self.assertEqual(rc, 0, out + err)                                         # the stand-in's: no record
        self.assertTrue((self.dry("session", host="claude")[0] or "").startswith(
            "if the update of session brings a newer version, its install meets this: takeover: "))
        self.assertIsNone(self.dry("decisions", host="claude")[0])

    def listed(self):
        """Claude lists the harness at this version, its command is placed, and no install is planned."""
        self.brings(VERSION)
        self.plugins("harness")
        listed = Path(self.home, ".claude/plugins/marketplaces/agentik/.claude-plugin/marketplace.json")
        listed.write_text(json.dumps({"name": "agentik", "plugins": [
            {"name": "harness", "description": "Made up.", "source": "./plugins/harness"}]}), encoding="utf-8")
        self.place()
        os.rename(os.path.join(self.stubs, "claude"), os.path.join(self.stubs, "claude-stub"))
        self.make_stub("claude", "#!%s\n%s" % (sys.executable, BRINGS))

    def brings(self, version):
        """What the next update of the harness brings."""
        Path(self.home, "versions.json").write_text(json.dumps({"harness@agentik": version}), encoding="utf-8")
        copy = Path(self.home, "newer")
        shutil.rmtree(copy, ignore_errors=True)
        if version != VERSION:
            shutil.copytree(Path(self.command).parents[1], copy)
            for name in ("lib/agentik_harness/__init__.py", ".claude-plugin/plugin.json"):
                text = (copy / name).read_text(encoding="utf-8")
                self.assertIn(VERSION, text)
                (copy / name).write_text(text.replace(VERSION, version), encoding="utf-8")

    def conditional(self, make):
        """The store's line where only the harness's update is planned: the preview's, with its condition."""
        make()
        line, lines = self.dry(host="claude")
        self.assertIn("claude plugin update harness@agentik", "\n".join(lines))
        self.assertNotIn("install-cli", "\n".join(lines))
        met = activation.preview(self.make_env())
        self.assertEqual(line, "if the update of harness brings a newer version, its install meets this: " + met)
        return met

    def test_an_update_that_brings_no_newer_version(self):
        self.listed()
        for make in (self.schema3, self.schema2):
            with self.subTest(make.__name__):
                self.conditional(make)
                before = snapshot(self.store.parent)
                _, out, err = self.update("--yes", host="claude")
                self.assertNotIn("activation", out + err)
                self.assertFalse(self.journal.exists())
                self.assertEqual(moved(before, snapshot(self.store.parent)), [])
                shutil.rmtree(self.store.parent)

    def test_an_update_that_brings_a_newer_version(self):
        self.listed()
        for make, said in ((self.schema2, "held: "), (self.schema3, "takeover: ")):
            with self.subTest(make.__name__):
                self.brings(VERSION)
                subprocess.run([os.path.join(self.stubs, "claude"), "plugin", "update", "harness@agentik"],
                               env=self.make_env(), check=True, timeout=30)
                self.brings(NEWER)
                met = self.conditional(make)
                self.assertTrue(met.startswith(said), met)
                before = self.store.read_bytes()
                rc, out, err = self.update("--yes", host="claude")
                self.assertEqual(self.store.read_bytes(), before)
                if make == self.schema2:
                    self.assertEqual(rc, 1, out + err)
                    self.assertIn(met[len(said):], " ".join((out + err).split()))
                    self.assertFalse(self.journal.exists())
                    self.assertEqual(self.dry(host="claude")[0], met)      # its install is planned now
                    shutil.rmtree(self.store.parent)
                else:
                    self.assertEqual(json.loads(self.journal.read_text(encoding="utf-8"))["previous"], 3, out + err)
                    self.assertIn(NEWER, self.placed.read_text(encoding="utf-8"))

    def checkout(self):
        """A source checkout of the harness with a remote, named in the configuration."""
        first, bare, top = (os.path.join(self.tmp, n) for n in ("first", "origin.git", "checkout"))
        shutil.copytree(os.path.dirname(os.path.dirname(self.command)), os.path.join(first, "plugin"))
        env = {"PATH": "/usr/bin:/bin", "HOME": self.tmp, "GIT_CONFIG_GLOBAL": "/dev/null",
               "GIT_CONFIG_NOSYSTEM": "1"}
        for args in (("init", "-q", "-b", "main", first), ("-C", first, "add", "-f", "--", "plugin"),
                     ("-C", first, "-c", "user.name=Test", "-c", "user.email=test" + "@example.invalid",
                      "commit", "-q", "-m", "a made-up start"),
                     ("clone", "-q", "--bare", first, bare), ("clone", "-q", bare, top)):
            subprocess.run(["git", "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args], env=env,
                           check=True, timeout=30)
        path = Path(self.config, "agentik", "config.yaml")
        path.parent.mkdir(parents=True)
        path.write_text("sources:\n  agentik-harness: %s\n" % top, encoding="utf-8")

    def test_a_source_checkout_of_the_harness_with_no_claude(self):
        """No name is typed and no plugin is listed, and the checkout's installer is planned."""
        self.place()
        self.checkout()
        self.pulls = ""
        for make, said in ((self.schema2, "held: "), (self.schema3, "takeover: ")):
            with self.subTest(make.__name__):
                make()
                line, lines = self.dry()
                self.assertTrue((line or "").startswith(said), line)
                self.assertEqual(len([x for x in lines if x.endswith("agentik-harness install-cli")]), 1, lines)
                _, out, err = self.update("--yes")
                self.assertEqual(self.journal.exists(), make == self.schema3, out + err)
                if make == self.schema2:
                    self.assertIn(line[len(said):][:60], " ".join((out + err).split()))
                    shutil.rmtree(self.store.parent)

    def test_a_blocked_run(self):
        """With no `claude` on PATH the run installs nothing, though it has a plugin to update."""
        self.plugins("session")
        os.unlink(os.path.join(self.stubs, "claude"))
        self.schema3()
        line, lines = self.dry(host="claude")
        self.assertIsNone(line)
        self.assertIn("claude", "\n".join(lines))
        self.assertEqual(self.update("--yes", host="claude")[0], 2)
        self.assertFalse(self.journal.exists())

    # ---- a preview that raises

    def test_a_preview_that_raises(self):
        self.schema3()
        _, lines = self.dry()
        for name, text in (("the call", "\n\ndef preview(env):\n    raise RuntimeError('made-up')\n"),
                           ("the import", "\n\nraise RuntimeError('made-up')\n")):
            with self.subTest(name):
                self.breaks(text)
                line, rest = self.dry()
                self.assertEqual(line, "the store could not be read (RuntimeError: made-up)")
                self.assertEqual(rest, lines)


if __name__ == "__main__":
    unittest.main()
