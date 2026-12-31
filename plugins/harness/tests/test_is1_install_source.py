"""Row is1-install-source-root-marketplace, R8(c): in-process tests for setup step 2,
sources.mirror(), and Remove.market() against a temp CLAUDE_CONFIG_DIR."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from agentik_suite import cli, plan, remove, sources

LIB = str(Path(__file__).resolve().parents[1] / "plugin" / "lib")
CANONICAL = "agentik-dev/agentik"
FORMER = "agentik-dev/agentik-commons"


class InstallSourceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home = os.path.join(self.tmp, "home")
        self.config = os.path.join(self.tmp, "claude-config")
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.home)
        os.makedirs(os.path.join(self.config, "plugins"))
        os.makedirs(self.stubs)
        for name in ("claude", "git"):
            path = os.path.join(self.stubs, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, 0o755)
        self.env = {
            "HOME": self.home,
            "CLAUDE_CONFIG_DIR": self.config,
            "PATH": self.stubs + os.pathsep + "/usr/bin:/bin",
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "xdg-config"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "xdg-state"),
            "XDG_CACHE_HOME": os.path.join(self.tmp, "xdg-cache"),
        }

    def write_known(self, payload):
        path = os.path.join(self.config, "plugins", "known_marketplaces.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

    def remove_market_step(self, source_obj):
        self.write_known({plan.MARKETPLACE: {"source": source_obj}})
        cmd = cli.Command(
            ["remove", "--all", "--dry-run", "--host", "claude"],
            dict(self.env),
            io.StringIO(),
            io.StringIO(),
        )
        rem = remove.Remove(cmd, [])
        steps, _ = rem.build()
        market_steps = [s for s in steps if s["id"] == "market"]
        self.assertEqual(len(market_steps), 1, steps)
        return rem.market(), market_steps[0]

    def test_plan_step2_adds_root_marketplace(self):
        self.assertEqual(plan.MARKETPLACE, "agentik")
        self.assertEqual(plan.SOURCE, CANONICAL)
        steps = plan.build(
            (),
            dict(self.env),
            LIB,
            "agentik-harness",
            "0.0.0",
            cwd=self.tmp,
            hosts=("claude",),
        )
        mkt = [s for s in steps if s["id"] == "marketplace"]
        self.assertEqual(len(mkt), 1, steps)
        self.assertEqual(mkt[0]["n"], 2)
        self.assertEqual(mkt[0]["state"], "todo")
        self.assertEqual(mkt[0]["subject"], "agentik")
        self.assertEqual(mkt[0]["command"], "claude plugin marketplace add " + CANONICAL)

    def test_mirror_recognizes_root_source_and_marks_former_as_mirror(self):
        not_mirrors = (
            {"source": "github", "repo": CANONICAL},
            {"source": "github", "repo": "Agentik-Dev/AGENTIK"},
            {"source": "git", "url": "https://github.com/" + CANONICAL},
            {"source": "git", "url": "https://github.com/" + CANONICAL + ".git"},
            {"source": "git", "url": "https://github.com/" + CANONICAL + "/"},
            {"source": "git", "url": "https://github.com/" + CANONICAL + ".git/"},
        )
        for src in not_mirrors:
            with self.subTest(not_mirror=src):
                self.write_known({plan.MARKETPLACE: {"source": src}})
                self.assertFalse(sources.mirror(self.env))

        mirrors = (
            {"source": "github", "repo": FORMER},
            {"source": "github", "repo": "example-org/agentik"},
            {"source": "directory", "path": os.path.join(self.tmp, "local")},
        )
        for src in mirrors:
            with self.subTest(mirror=src):
                self.write_known({plan.MARKETPLACE: {"source": src}})
                self.assertTrue(sources.mirror(self.env))

    def test_remove_journals_writes_in_the_selected_plugin_directory(self):
        selected = Path(self.tmp, "custom plugins")
        selected.mkdir()
        (selected / "unchanged").write_text("before", encoding="utf-8")
        changed = selected / "changed"
        changed.write_text("before", encoding="utf-8")
        env = dict(self.env, AGENTIK_AGY_PLUGIN_DIR=str(selected))
        Path(self.stubs, "claude").write_text(
            '#!/bin/sh\nprintf "replacement" > "$AGENTIK_AGY_PLUGIN_DIR/changed"\n',
            encoding="utf-8",
        )
        cmd = cli.Command(["remove", "--all", "--host", "claude", "--yes", "--json"],
                          env, io.StringIO(), io.StringIO())
        rem = remove.Remove(cmd, [])
        ran, wrote = [], []
        self.assertIsNone(rem.execute("claude plugin marketplace remove agentik", 4, ran, wrote))
        self.assertEqual(changed.read_text(encoding="utf-8"), "replacement")
        journal = Path(self.tmp, "journal")
        rem.journal(str(journal), ran, wrote, 0)
        entry = json.loads(journal.read_text(encoding="utf-8"))
        self.assertEqual(entry["wrote"], [str(changed), str(journal)])

    def test_remove_plans_remove_market_for_canonical_source(self):
        found, step = self.remove_market_step({"source": "github", "repo": CANONICAL})
        self.assertEqual(found, (True, CANONICAL))
        self.assertEqual(step["state"], "todo")
        self.assertEqual(step["mid"], "remove.market")
        self.assertEqual(step["command"], "claude plugin marketplace remove agentik")

    def test_remove_plans_remove_market_for_former_source(self):
        found, step = self.remove_market_step({"source": "github", "repo": FORMER})
        self.assertEqual(found, (True, FORMER))
        self.assertEqual(step["state"], "todo")
        self.assertEqual(step["mid"], "remove.market")
        self.assertEqual(step["command"], "claude plugin marketplace remove agentik")

    def test_remove_keeps_other_marketplace(self):
        found, step = self.remove_market_step({"source": "github", "repo": "example-org/agentik"})
        self.assertEqual(found, (False, "example-org/agentik"))
        self.assertEqual(step["state"], "ok")
        self.assertEqual(step["mid"], "remove.kept.market")
        self.assertEqual(step["line"], "later")

    def test_former_sources_constant(self):
        self.assertEqual(plan.FORMER_SOURCES, (FORMER,))


if __name__ == "__main__":
    unittest.main()
