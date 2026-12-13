"""Row hw1-harness-wish: the wish list's small rows n4, n5, n8, n10, n11 and n14, and fix 1.

Each test runs under the temporary HOME of `HarnessBase`; nothing reads or writes the live home.
"""

import io
import json
import os
import subprocess
from unittest import mock

from agentik_harness import agy_assets
from agentik_harness import cli as harness_cli
from agentik_harness import exec_run
from tests.test_harness import HarnessBase


class SyncAgentsErrorTest(HarnessBase):
    """n5: an `AGENTS.md` action with status `error` fails `sync --check`."""

    def error_tree(self):
        self.write(os.path.join(self.repo, "DECISIONS.md"), "# Decisions\n")
        self.write(os.path.join(self.repo, "CLAUDE.md"), "# A contract with no generated block\n")

    def test_agents_error_fails_check(self):
        self.error_tree()
        self.run_cli("sync", "--host", "auggie", self.repo)
        rc, out, _ = self.run_cli("sync", "--host", "auggie", "--check", "--json", self.repo)
        states = {os.path.basename(a["target"]): a["status"] for a in json.loads(out)["actions"]}
        self.assertEqual(states["AGENTS.md"], "error", out)
        self.assertEqual(rc, 1, out)

    def test_json_exits_as_text(self):
        """Review 1 F2: `sync` and `sync --json` exit alike, with an `error` action and without."""
        self.error_tree()
        rc_text, _, _ = self.run_cli("sync", "--host", "auggie", self.repo)
        rc_json, out, _ = self.run_cli("sync", "--host", "auggie", "--json", self.repo)
        self.assertIn("error", [a["status"] for a in json.loads(out)["actions"]])
        self.assertEqual((rc_text, rc_json), (1, 1))
        os.remove(os.path.join(self.repo, "CLAUDE.md"))
        rc_text, _, _ = self.run_cli("sync", "--host", "auggie", self.repo)
        rc_json, _, _ = self.run_cli("sync", "--host", "auggie", "--json", self.repo)
        self.assertEqual((rc_text, rc_json), (0, 0))


class AuggieCommandBodiesTest(HarnessBase):
    """n4 and n10: the auggie command files are host-neutral and read only three skills."""

    def test_no_antigravity_lines(self):
        files = agy_assets.auggie_command_files({})
        decisions = files["agentik-decisions.md"]
        self.assertNotIn("Antigravity", decisions)
        self.assertNotIn("ask_question", decisions)
        self.assertIn("\n3. **Recording answers", decisions)
        self.assertNotIn("agy -r", files["agentik-session.md"])

    def test_agy_skills_keep_their_text(self):
        rendered = agy_assets.render_agy_plugin_files({})
        self.assertIn("ask_question", rendered["skills/decisions/SKILL.md"])
        self.assertIn("agy -r <successor_cid>", rendered["skills/session/SKILL.md"])
        cli_ux = agy_assets.auggie_command_files({})["agentik-cli-ux.md"]
        self.assertTrue(rendered["skills/cli-ux/SKILL.md"].rstrip().endswith(cli_ux.split("---", 2)[2].strip()))

    def test_renders_no_plugin_set(self):
        with mock.patch.object(agy_assets, "render_agy_plugin_files", side_effect=AssertionError("rendered")):
            files = agy_assets.auggie_command_files({})
        self.assertEqual(sorted(files), ["agentik-cli-ux.md", "agentik-decisions.md", "agentik-session.md"])


class ExecFixNewlineTest(HarnessBase):
    """n8: a refusal's `fix` line keeps the prompt's newline."""

    def test_fix_line_escapes_newline(self):
        rc, _, err = self.run_cli("exec", "--host", "auggie", "--lane", "local", "--", "a\nb")
        self.assertEqual(rc, 2, err)
        self.assertIn("-- $'a\\nb'", err)

    def test_shell_word_round_trips(self):
        prompts = ("a\nb", "it's\ta\\n", "plain words", "-x", "aéb", "a\x85b9", "a b",
                   "a b", "a​b", "a‮b", "a\x01b")
        for prompt in prompts:
            word = exec_run._shell_word(prompt)
            for ch in ("\n", "\x85", " ", " ", "​", "‮", "\x01"):
                self.assertNotIn(ch, word)
            got = subprocess.run(["/bin/bash", "-c", "printf %s " + word],
                                 stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")
            self.assertEqual(got, prompt)
        self.assertEqual(exec_run._shell_word("a b"), "'a b'")
        self.assertEqual(exec_run._shell_word("aéb"), "'aéb'")


class ExecFixSeparatorTest(HarnessBase):
    """Review 1 F1: U+0085, U+2028 and U+2029 reach the `fix` line and the JSON remedy escaped."""

    CASES = (("\x85", "\\xc2\\x85"), (" ", "\\xe2\\x80\\xa8"), (" ", "\\xe2\\x80\\xa9"))

    def run_case(self, ch, escaped, *extra):
        argv = ("exec", "--host", "auggie", "--lane", "local") + extra + ("--", "a%sb" % ch)
        rc, out, err = self.run_cli(*argv)
        self.assertEqual(rc, 2, err)
        return "-- $'a%sb'" % escaped, out, err

    def test_next_line_u0085(self):
        want, _, err = self.run_case(*self.CASES[0])
        self.assertIn(want, err)

    def test_line_separator_u2028(self):
        want, _, err = self.run_case(*self.CASES[1])
        self.assertIn(want, err)

    def test_paragraph_separator_u2029(self):
        want, _, err = self.run_case(*self.CASES[2])
        self.assertIn(want, err)

    def test_json_remedy_keeps_each(self):
        for ch, escaped in self.CASES:
            want, out, _ = self.run_case(ch, escaped, "--json")
            self.assertTrue(json.loads(out)["remedy"].endswith(want), out)


class AliasJsonRefusalTest(HarnessBase):
    """n11: the alias refusal under `--json` is an `agentik.usage/1` object on stdout."""

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": self.home, "NO_COLOR": "1", "PATH": "/usr/bin:/bin"}
        rc = harness_cli.main(list(argv), out=out, err=err, env=env)
        return rc, out.getvalue(), err.getvalue()

    def test_json_before_verb(self):
        rc, out, _ = self.run_main("--json", "tasks", "x")
        self.assertEqual(rc, 2)
        doc = json.loads(out)
        self.assertEqual(doc["schema"], "agentik.usage/1")
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["error"]["code"], "usage")
        self.assertEqual(doc["error"]["remedy"], "agentik harness tasks --json x")
        self.assertIn("--json goes after tasks", doc["error"]["message"])

    def test_text_refusal_unchanged(self):
        rc, out, err = self.run_main("--plain", "tasks", "x")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("--plain goes after tasks", err)


class AliasRefusalQuoteTest(HarnessBase):
    """n14: the alias refusal's message quotes the words before the verb."""

    def test_before_is_quoted(self):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": self.home, "NO_COLOR": "1", "PATH": "/usr/bin:/bin"}
        rc = harness_cli.main(["--repo=a b", "tasks", "x"], out=out, err=err, env=env)
        self.assertEqual(rc, 2)
        self.assertIn("'--repo=a b' goes after tasks", err.getvalue())
