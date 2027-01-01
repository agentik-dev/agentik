"""A schema 3 store that no activation made: what an explicit install takes over, and what it holds.

The published code itself runs, from its commit, beside this tree's installers. Every run has a
temporary HOME."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMMONS = ROOT / "packages/commons"
sys.path[:0] = [str(COMMONS / "tests/fixtures"), str(COMMONS / "lib")]
import state_db_schema2 as two  # noqa: E402
from agentik_core import state_db as db  # noqa: E402

PUBLISHED = "e5fefd36f"
TOOLS = ("harness", "session")


class Home(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "home"
        self.repo = self.home / "repo"
        self.repo.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        self.store = self.home / ".local/state/agentik/state.db"
        self.journal = self.home / ".local/state/agentik-activation/journal.json"
        self.index = self.home / ".claude/plugins/installed_plugins.json"

    def record(self):
        return json.loads(self.journal.read_text())


class Histories(Home):
    """Both histories from the published code, through the installers a person runs."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.published = Path(folder.name)
        data = subprocess.run(["git", "-C", str(ROOT), "archive", PUBLISHED, "plugins/harness/plugin",
                               "plugins/session/plugin"], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", folder.name], input=data, check=True)

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=self.env)

    def run_tool(self, *argv):
        got = subprocess.run([str(a) for a in argv], cwd=self.repo, env=self.env, capture_output=True,
                             text=True, timeout=60)
        return got.returncode, got.stdout + got.stderr

    def install(self, root, tool):
        return self.run_tool(root / "plugins" / tool / "plugin/bin" / ("agentik-" + tool), "install-cli")

    def both(self, root):
        for tool in TOOLS:
            rc, text = self.install(root, tool)
            self.assertEqual(rc, 0, text)

    def rows(self):
        rc, text = self.run_tool(self.home / ".local/bin/agentik", "work", "import-rows")
        self.assertEqual(rc, 0, text)

    def taken(self):
        before = self.store.read_bytes()
        self.assertEqual(db.version(self.store), 3)
        self.assertFalse(self.journal.exists())
        self.both(ROOT)
        self.assertEqual(self.store.read_bytes(), before)
        rec = self.record()
        self.assertEqual((rec["status"], rec["previous"], rec["schema"], rec["db"]),
                         ("closed", 3, 3, str(self.store)))
        first = self.journal.stat().st_ino
        self.both(ROOT)
        self.assertEqual(self.journal.stat().st_ino, first)

    def test_store_made_before_any_install_of_this_version(self):
        self.both(self.published)
        self.rows()
        self.taken()
        # The published plugin runs on beside the new one: a schema 3 store is its own too.
        old = self.published / "plugins/harness/plugin/bin/agentik-harness"
        rc, text = self.run_tool(old, "work", "import-rows")
        self.assertEqual(rc, 0, text)
        self.both(ROOT)
        self.rows()

    def test_store_made_after_an_install_with_none(self):
        self.both(ROOT)
        self.rows()
        self.taken()

    def test_schema_two_beside_a_published_client_names_the_way_that_works(self):
        self.both(self.published)
        self.store.parent.mkdir(parents=True)
        two.open(self.store).close()
        for tool in TOOLS:
            rc, text = self.install(ROOT, tool)
            self.assertEqual(rc, 1, text)
            self.assertIn("agentik work import-rows", " ".join(text.split()))
        self.assertEqual(db.version(self.store), 2)
        self.rows()
        self.taken()


if __name__ == "__main__":
    unittest.main()
