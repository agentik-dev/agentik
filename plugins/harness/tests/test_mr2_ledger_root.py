"""A ledger in a folder below the git top (row mr2-harness, rulings R1 and R2a).

In a repository that holds several components, each with its own ledger, the decisions
bridge takes the component's folder where the top's marketplace file registers the
component's plugin and the folder holds `DECISIONS.md` and `decisions` (the bounded lookup),
else the git top. The edit gates stay at the git top, where the session guard reads them.
"""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from agentik_harness.band import _count_open_questions
from agentik_harness.cli import main as cli_main
from agentik_harness.decisions_bridge import is_gated_path, sync_agents_md
from agentik_harness.sync import sync_targets
from agentik_harness.yaml_lite import find_ledger_top

CLAUDE_BLOCK = (
    "# Contract\n\n<!-- BEGIN GENERATED: decisions -->\n"
    "Generated from `DECISIONS.md` by `agentik decisions render`; edit the ledger and rerun it, never this block.\n\n"
    "- 1 Test rule (Build)\n"
    "<!-- END GENERATED: decisions -->\n"
)

DECISIONS_STUB = r'''#!/usr/bin/python3
import os, sys
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\n")
sys.exit(0)
'''


class LedgerRootTest(unittest.TestCase):

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentik-harness-mr2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.bindir = os.path.join(self.tmp, "bin")
        os.makedirs(self.home)
        os.makedirs(self.bindir)
        self.log = os.path.join(self.tmp, "decisions-calls.log")
        env = {
            "HOME": self.home,
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "AGENTIK_AGY_PLUGIN_DIR": os.path.join(self.tmp, "agy-plugin"),
            "PATH": self.bindir + ":/usr/bin:/bin",
            "STUB_LOG": self.log,
        }
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.top = os.path.join(self.tmp, "mono")
        os.makedirs(self.top)
        git_env = {k: v for k, v in env.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", self.top, "init", "-q"], env=git_env, check=True)
        self.comp = os.path.join(self.top, "plugins", "tool")
        self.write(os.path.join(self.comp, "DECISIONS.md"), "# Decisions\n\n## In force\n")
        os.makedirs(os.path.join(self.comp, "decisions"))
        self.write(
            os.path.join(self.top, ".claude-plugin", "marketplace.json"),
            json.dumps({"name": "m", "plugins": [{"name": "tool", "source": "./plugins/tool/plugin"}]}),
        )
        self.write(os.path.join(self.comp, "CLAUDE.md"), CLAUDE_BLOCK)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_in(self, folder, argv, out, err):
        """The CLI with no --repo, started in `folder`: what it finds there is the subject."""
        here = os.getcwd()
        os.chdir(folder)
        try:
            return cli_main(argv, out=out, err=err)
        finally:
            os.chdir(here)

    def stub_decisions(self):
        path = os.path.join(self.bindir, "agentik-decisions")
        self.write(path, DECISIONS_STUB)
        os.chmod(path, 0o755)

    def calls(self):
        if not os.path.isfile(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_a_ledger_one_folder_down_is_found(self):
        self.assertEqual(find_ledger_top(self.comp), self.comp)
        self.assertEqual(find_ledger_top(os.path.join(self.comp, "DECISIONS.md")), self.comp)
        deeper = os.path.join(self.comp, "plugin", "lib")
        os.makedirs(deeper)
        self.assertEqual(find_ledger_top(deeper), self.comp)

    def test_no_ledger_below_falls_back_to_the_git_top(self):
        other = os.path.join(self.top, "packages", "bare")
        os.makedirs(other)
        self.assertEqual(find_ledger_top(other), self.top)
        self.assertEqual(find_ledger_top(self.top), self.top)

    def test_the_search_stops_at_the_git_top(self):
        outer = os.path.join(self.tmp, "outer")
        inner = os.path.join(outer, "repo")
        os.makedirs(inner)
        self.write(os.path.join(outer, "DECISIONS.md"), "# Decisions\n")
        subprocess.run(["git", "-C", inner, "init", "-q"], check=True)
        self.assertEqual(find_ledger_top(inner), inner)
        self.assertIsNone(find_ledger_top(os.path.join(self.tmp, "no-git-here")))

    def test_sync_agents_md_writes_beside_the_component_ledger_and_gates_at_the_top(self):
        self.write(os.path.join(self.comp, ".hygiene-allow"), "CLAUDE.md: sibling\n")
        res = sync_agents_md(os.path.join(self.comp, "plugin"))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["path"], os.path.join(self.comp, "AGENTS.md"))
        self.assertTrue(os.path.isfile(os.path.join(self.comp, "AGENTS.md")))
        self.assertFalse(os.path.exists(os.path.join(self.top, "AGENTS.md")))
        self.assertTrue(res["hygiene_allow_added"])
        with open(os.path.join(self.top, ".claude", "edit-gates"), encoding="utf-8") as fh:
            gates = fh.read().splitlines()
        self.assertIn("plugins/tool/AGENTS.md", gates)
        self.assertFalse(os.path.exists(os.path.join(self.comp, ".claude", "edit-gates")))
        gated, gates_file = is_gated_path(os.path.join(self.comp, "AGENTS.md"))
        self.assertTrue(gated)
        self.assertEqual(gates_file, os.path.join(self.top, ".claude", "edit-gates"))
        self.assertTrue(sync_agents_md(self.comp, check_only=True)["ok"])

    def test_render_check_lints_the_component_ledger(self):
        self.stub_decisions()
        sync_agents_md(self.comp)
        out, err = io.StringIO(), io.StringIO()
        rc = self.run_in(self.comp, ["render", "--check"], out, err)
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertEqual(
            self.calls(),
            ["render --ledger %s --check" % os.path.join(self.comp, "DECISIONS.md")],
        )
        self.assertIn("render: %s is fresh" % os.path.join(self.comp, "AGENTS.md"), out.getvalue())

    def test_render_check_is_red_on_a_stale_component_agents_md(self):
        self.stub_decisions()
        self.write(os.path.join(self.comp, "AGENTS.md"), "# Contract\n")
        out, err = io.StringIO(), io.StringIO()
        rc = self.run_in(self.comp, ["render", "--check"], out, err)
        self.assertEqual(rc, 1)
        self.assertIn("render: %s is stale" % os.path.join(self.comp, "AGENTS.md"), out.getvalue())

    def test_render_check_names_the_ledger_it_found(self):
        """The Makefile's ledger step, with no flag: its log line names the file it read."""
        self.stub_decisions()
        sync_agents_md(self.comp)
        out, err = io.StringIO(), io.StringIO()
        rc = self.run_in(self.comp, ["render", "--check"], out, err)
        ledger = os.path.join(self.comp, "DECISIONS.md")
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertEqual(self.calls(), ["render --ledger %s --check" % ledger])
        self.assertIn("render: read %s (agentik-decisions exit 0)" % ledger, out.getvalue())
        self.assertIn("render: %s is fresh" % os.path.join(self.comp, "AGENTS.md"), out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.top, "AGENTS.md")))

    def test_render_takes_no_ledger_flag(self):
        """hq ruling R11: `render` finds its ledger by the lookup alone."""
        self.stub_decisions()
        out, err = io.StringIO(), io.StringIO()
        rc = self.run_in(self.comp, ["render", "--check", "--ledger", "DECISIONS.md"], out, err)
        self.assertNotEqual(rc, 0)
        self.assertIn("--ledger", out.getvalue() + err.getvalue())
        self.assertEqual(self.calls(), [])

    def test_the_makefile_ledger_step_runs_with_no_flag(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "Makefile"), encoding="utf-8") as fh:
            text = fh.read()
        step = text.split("\ndecisions:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("render --check", step)
        self.assertNotIn("--ledger", step)
        self.assertNotIn("--repo", step)

    def test_ask_reads_the_component_questions(self):
        self.write(
            os.path.join(self.comp, "OPEN-QUESTIONS.md"),
            "# Decisions for the owner\n\n"
            "## 4. Choose cache ttl\n\n"
            "**Where things stand.** Usage polling runs locally.\n\n"
            "**The choice.** Poll every 180 seconds?\n\n"
            "**What each answer sets in motion.**\n\n"
            "- **Keep 180s (Recommended).** Fast hook reads.\n"
            "- **Use 60s.** Fresher window numbers.\n\n"
            "**Recommendation.** Keep 180 seconds.\n",
        )
        out, err = io.StringIO(), io.StringIO()
        rc = self.run_in(self.comp, ["ask", "--format", "agy"], out, err)
        self.assertEqual(rc, 0, err.getvalue())
        calls = json.loads(out.getvalue())
        self.assertEqual(len(calls[0]["questions"]), 1)
        self.assertIn("Choose cache ttl", calls[0]["questions"][0]["question"])

    def test_the_band_counts_the_component_questions(self):
        """Review 3, F7: the status bar reads the questions file that `ask` reads."""
        self.write(os.path.join(self.comp, "OPEN-QUESTIONS.md"),
                   "# Decisions for the owner\n\n## 1. Keep the limit?\n\n## 2. Keep the cap?\n")
        deeper = os.path.join(self.comp, "plugin", "lib")
        os.makedirs(deeper)
        self.assertEqual(_count_open_questions(self.comp), 2)
        self.assertEqual(_count_open_questions(deeper), 2)
        other = os.path.join(self.top, "packages", "bare")
        os.makedirs(other)
        self.assertEqual(_count_open_questions(other), 0)

    def test_sync_writes_agents_md_beside_the_component_ledger(self):
        sync_targets(host="agy", repos=[self.comp], env=dict(os.environ))
        self.assertTrue(os.path.isfile(os.path.join(self.comp, "AGENTS.md")))
        self.assertFalse(os.path.exists(os.path.join(self.top, "AGENTS.md")))


if __name__ == "__main__":
    unittest.main()
