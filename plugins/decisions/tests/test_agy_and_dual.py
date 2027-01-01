"""Tests for `ask --format agy`, dual `CLAUDE.md` + `AGENTS.md` rendering, and
`.agentik/vocabulary.yaml` checks in `new` (design/44 section 5.2)."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import decisions
from decisions import answer as answer_mod
from decisions import common as common_mod
from decisions import render as render_mod
from decisions.render import BEGIN, END
from tests.hermetic import Hermetic


VOCAB_YAML = """\
version: 1
rules:
  no_bare_row_codes_to_owner: true
preferred:
  - term: "release slice"
    instead_of: ["dropzone"]
    severity: error
retired:
  - phrase: "window"
    severity: error
    fix: "retired metaphor; name the concrete phase or state"
"""


class DualBase(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="decisions-agy-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", self.repo, "init", "-q"], env=env, check=True)
        self.ledger = os.path.join(self.repo, "DECISIONS.md")
        self.claude_md = os.path.join(self.repo, "CLAUDE.md")
        self.agents_md = os.path.join(self.repo, "AGENTS.md")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(list(argv) + ["--ledger", self.ledger], out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


class AgyAskFormatTest(DualBase):

    def _add_question(self, idx):
        code, out, err = self.cli(
            "new",
            "--title", "Pick transport %d" % idx,
            "--stands", "Service %d uses plain HTTP today." % idx,
            "--choice", "Require mTLS for service %d?" % idx,
            "--option", "Require mTLS: Enforces mutual certificates",
            "--option", "Keep HTTP: Keeps local setup unchanged",
            "--recommend", "Require mTLS on every daemon.",
        )
        self.assertEqual(code, 0, err)

    def test_ask_format_agy_batches_and_prefixes_recommended(self):
        code, _out, err = self.cli("init")
        self.assertEqual(code, 0, err)
        for idx in range(1, 6):
            self._add_question(idx)

        code, out, err = self.cli("ask", "--format", "agy")
        self.assertEqual(code, 0, err)
        self.assertNotIn("\u2014", out)
        calls = json.loads(out)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls[0]["questions"]), 4)
        self.assertEqual(len(calls[1]["questions"]), 1)

        first = calls[0]["questions"][0]
        self.assertTrue(first["question"].startswith("[Decision 1: Pick transport 1] "))
        self.assertIs(first["is_multi_select"], False)
        self.assertTrue(first["options"][0].startswith(
            "(Recommended) Require mTLS: Enforces mutual certificates. "
            "Require mTLS on every daemon."
        ))
        self.assertEqual(first["options"][1], "Keep HTTP: Keeps local setup unchanged")

        # Default format remains Claude AskUserQuestion shape.
        code_c, out_c, err_c = self.cli("ask")
        self.assertEqual(code_c, 0, err_c)
        claude_calls = json.loads(out_c)
        q0 = claude_calls[0]["questions"][0]
        self.assertEqual(q0["header"], "Decision 1")
        self.assertIs(q0["multiSelect"], False)
        self.assertIsInstance(q0["options"][0], dict)


class DualAgentsRenderTest(DualBase):

    def test_init_agents_md_fresh_repo_and_answer_sync(self):
        self.write(self.claude_md, "# Repo contract\n\nKeep commits explicit.\n")
        code, out, err = self.cli("init", "--agents-md")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isfile(self.ledger))
        self.assertTrue(os.path.isfile(self.claude_md))
        self.assertTrue(os.path.isfile(self.agents_md))
        self.assertTrue(self.read(self.agents_md).startswith(
            "# Repo contract\n\nKeep commits explicit.\n"))
        self.assertIn("render --into AGENTS.md", self.read(self.agents_md))
        gates = self.read(os.path.join(self.repo, ".claude", "edit-gates")).splitlines()
        self.assertIn("CLAUDE.md", gates)
        self.assertIn("AGENTS.md", gates)

        code, _out, err = self.cli(
            "new",
            "--title", "Pin interpreter",
            "--stands", "Python 3.12 runs the checks.",
            "--choice", "Pin Python 3.12?",
            "--option", "Pin 3.12: Keeps one interpreter.",
            "--option", "Track latest: Moves with upstream.",
            "--recommend", "Pin 3.12 across checks.",
        )
        self.assertEqual(code, 0, err)

        # Preview includes both CLAUDE.md and AGENTS.md.
        code, prev_out, err = self.cli(
            "answer", "1",
            "--pick", "Pin 3.12",
            "--source", "sitting",
            "--text", "Checks run on Python 3.12.",
            "--area", "Build",
            "--preview",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("CLAUDE.md", prev_out)
        self.assertIn("AGENTS.md", prev_out)

        # Real answer updates both files and render --check passes on both.
        code, ans_out, err = self.cli(
            "answer", "1",
            "--pick", "Pin 3.12",
            "--source", "sitting",
            "--text", "Checks run on Python 3.12.",
            "--area", "Build",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("- 1 Pin interpreter (Build)", self.read(self.claude_md))
        self.assertIn("- 1 Pin interpreter (Build)", self.read(self.agents_md))

        code, chk_out, err = self.cli("render", "--check")
        self.assertEqual(code, 0, err)

        # Tampering with AGENTS.md makes render --check exit 1, and render restores it.
        stale = self.read(self.agents_md).replace("- 1 Pin interpreter (Build)\n", "")
        self.write(self.agents_md, stale)
        code, _chk_out, _err = self.cli("render", "--check")
        self.assertEqual(code, 1)

        code, _ren_out, err = self.cli("render")
        self.assertEqual(code, 0, err)
        code, _chk_out2, err = self.cli("render", "--check")
        self.assertEqual(code, 0, err)

    def test_init_agents_md_seeds_existing_claude_repo(self):
        self.write(self.claude_md, "# Existing header\n\n- Keep explicit paths.\n")
        code, _out, err = self.cli("init")
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.agents_md))

        code, out, err = self.cli("init", "--agents-md")
        self.assertEqual(code, 0, err)
        agents_text = self.read(self.agents_md)
        self.assertTrue(agents_text.startswith("# Existing header\n\n- Keep explicit paths.\n"))
        self.assertIn(BEGIN, agents_text)
        self.assertIn(END, agents_text)

    def test_render_commits_claude_and_agents_atomically(self):
        self.write(self.claude_md, "# Header\n")
        code, _out, err = self.cli("init", "--agents-md")
        self.assertEqual(code, 0, err)
        code, _out, err = self.cli(
            "new",
            "--title", "Use strict mode",
            "--stands", "Strict mode is off.",
            "--choice", "Turn strict mode on?",
            "--option", "Turn on: Fails fast.",
            "--option", "Keep off: Stays lenient.",
            "--recommend", "Turn on.",
        )
        self.assertEqual(code, 0, err)
        code, _out, err = self.cli(
            "answer", "1", "--pick", "Turn on", "--source", "sitting",
            "--text", "Strict mode stays on.", "--area", "Build",
        )
        self.assertEqual(code, 0, err)

        # Make both files stale and verify render writes them in one commit_texts call.
        stale_c = self.read(self.claude_md).replace("- 1 Use strict mode (Build)\n", "")
        stale_a = self.read(self.agents_md).replace("- 1 Use strict mode (Build)\n", "")
        self.write(self.claude_md, stale_c)
        self.write(self.agents_md, stale_a)

        calls = []
        real_commit = common_mod.commit_texts

        def spy_commit(texts, as_read=False):
            calls.append([p for p, _t in texts])
            return real_commit(texts, as_read=as_read)

        with mock.patch.object(render_mod, "commit_texts", side_effect=spy_commit):
            code, _out, err = self.cli("render")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            [os.path.realpath(p) for p in calls[0]],
            [os.path.realpath(self.claude_md), os.path.realpath(self.agents_md)],
        )

        # If replacing AGENTS.md fails mid-transaction, CLAUDE.md is rolled back too.
        self.write(self.claude_md, stale_c)
        self.write(self.agents_md, stale_a)
        real_replace = os.replace

        def fail_on_agents(src, dst):
            if os.path.realpath(dst) == os.path.realpath(self.agents_md):
                raise OSError("simulated disk error")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=fail_on_agents):
            code, _out, err = self.cli("render")
        self.assertEqual(code, 2)
        self.assertEqual(self.read(self.claude_md), stale_c)
        self.assertEqual(self.read(self.agents_md), stale_a)

    def test_answer_commits_claude_and_agents_atomically(self):
        self.write(self.claude_md, "# Header\n")
        code, _out, err = self.cli("init", "--agents-md")
        self.assertEqual(code, 0, err)
        code, _out, err = self.cli(
            "new",
            "--title", "Use atomic writes",
            "--stands", "Writes can cut between files.",
            "--choice", "Write both blocks in one transaction?",
            "--option", "Atomic: Keeps both files in sync.",
            "--option", "Separate: Leaves second file stale on cut.",
            "--recommend", "Atomic.",
        )
        self.assertEqual(code, 0, err)

        calls = []
        real_commit = common_mod.commit_texts

        def spy_commit(texts, as_read=False):
            calls.append([os.path.realpath(p) for p, _t in texts])
            return real_commit(texts, as_read=as_read)

        with mock.patch.object(answer_mod, "commit_texts", side_effect=spy_commit):
            code, _out, err = self.cli(
                "answer", "1", "--pick", "Atomic", "--source", "sitting",
                "--text", "Both blocks commit together.", "--area", "Build",
            )
        self.assertEqual(code, 0, err)
        block_calls = [c for c in calls if os.path.realpath(self.claude_md) in c]
        self.assertEqual(len(block_calls), 1)
        self.assertEqual(
            block_calls[0],
            [os.path.realpath(self.claude_md), os.path.realpath(self.agents_md)],
        )

        # Simulate a cut during block commit on a second answer: both blocks roll back.
        code, _out, err = self.cli(
            "new",
            "--title", "Verify rollback",
            "--stands", "A cut mid-replace could split the blocks.",
            "--choice", "Roll back CLAUDE.md when AGENTS.md fails?",
            "--option", "Roll back: Both stay matched.",
            "--option", "Keep partial: Leaves mismatch.",
            "--recommend", "Roll back.",
        )
        self.assertEqual(code, 0, err)
        before_c = self.read(self.claude_md)
        before_a = self.read(self.agents_md)
        real_replace = os.replace

        def fail_on_agents(src, dst):
            if os.path.realpath(dst) == os.path.realpath(self.agents_md):
                raise OSError("simulated cut")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=fail_on_agents):
            code, _out, err = self.cli(
                "answer", "2", "--pick", "Roll back", "--source", "sitting",
                "--text", "Failed dual write rolls back.", "--area", "Build",
            )
        self.assertEqual(code, 0, err)
        self.assertIn("answer: warning:", err)
        self.assertEqual(self.read(self.claude_md), before_c)
        self.assertEqual(self.read(self.agents_md), before_a)

    def test_a_block_written_in_part_is_not_said_unwritten(self):
        """Row 283 fix 1 R4: where the blocks' rollback fails part-way, so CLAUDE.md holds the
        new block, answer's warning says so and never that the block is not written."""
        self.write(self.claude_md, "# Header\n")
        code, _out, err = self.cli("init", "--agents-md")
        self.assertEqual(code, 0, err)
        code, _out, err = self.cli(
            "new",
            "--title", "Say a part-way block",
            "--stands", "A second failure can stop a rollback.",
            "--choice", "Say which file holds the new block?",
            "--option", "Say it: The words stay true.",
            "--option", "Stay silent: The words lie.",
            "--recommend", "Say it.",
        )
        self.assertEqual(code, 0, err)
        before_c = self.read(self.claude_md)
        real_replace, seen = os.replace, []

        def fail_on_agents(src, dst):
            if os.path.realpath(dst) == os.path.realpath(self.agents_md):
                raise OSError(28, "No space left on device")
            if os.path.realpath(dst) == os.path.realpath(self.claude_md):
                seen.append(src)
                if len(seen) == 2:
                    raise OSError(28, "No space left on device")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=fail_on_agents):
            code, _out, err = self.cli(
                "answer", "1", "--pick", "Say it", "--source", "sitting",
                "--text", "A part-way block is said.", "--area", "Build",
            )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(seen), 2, err)
        self.assertNotEqual(self.read(self.claude_md), before_c)
        said = " ".join(err.split())
        self.assertIn("answer: warning: the answer is written", said)
        self.assertIn("failed part-way", said)
        self.assertIn("%s holds the new text" % os.path.realpath(self.claude_md), said)
        self.assertNotIn(" is not: ", said)

    def test_render_agents_md_respects_refuse_another(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", other, "init", "-q"], env=env, check=True)
        other_ledger = os.path.join(other, "DECISIONS.md")
        out, err = io.StringIO(), io.StringIO()
        rc = decisions.main(["init", "--ledger", other_ledger], out=out, err=err)
        self.assertEqual(rc, 0, err.getvalue())

        self.write(self.claude_md, "# Main repo\n")
        code, _out, err_s = self.cli("init")
        self.assertEqual(code, 0, err_s)

        # Place an AGENTS.md carrying a block generated from the other ledger.
        foreign = (
            "# Foreign\n\n%s\n"
            "Generated from `%s` by `agentik decisions render --ledger %s --into AGENTS.md`; "
            "edit the ledger and rerun it, never this block.\n%s\n"
            % (BEGIN, other_ledger, other_ledger, END)
        )
        self.write(self.agents_md, foreign)
        # Also make CLAUDE.md stale so we prove neither file is touched on refusal.
        stale_c = self.read(self.claude_md).replace("edit the ledger", "stale")
        self.write(self.claude_md, stale_c)

        code, _out, err_s = self.cli("render", "--agents-md")
        self.assertEqual(code, 2)
        self.assertIn("never writes over another ledger's block", err_s)
        self.assertEqual(self.read(self.claude_md), stale_c)
        self.assertEqual(self.read(self.agents_md), foreign)

        # Removing the foreign block and leaving a hand-written unmarked AGENTS.md lets
        # render --agents-md seed it cleanly.
        self.write(self.agents_md, "# Hand-written AGENTS\n")
        code, _out, err_s = self.cli("render", "--agents-md")
        self.assertEqual(code, 0, err_s)
        self.assertTrue(self.read(self.agents_md).startswith("# Hand-written AGENTS\n"))
        self.assertIn(BEGIN, self.read(self.agents_md))


class VocabularyCheckTest(DualBase):

    def setUp(self):
        super().setUp()
        code, _out, err = self.cli("init")
        self.assertEqual(code, 0, err)
        self.write(os.path.join(self.repo, ".agentik", "vocabulary.yaml"), VOCAB_YAML)

    def test_refuses_retired_word_and_bare_row_code(self):
        code, _out, err = self.cli(
            "new",
            "--title", "Hold the drain window",
            "--stands", "Daemons restart together.",
            "--choice", "Keep one drain phase?",
            "--option", "Yes: Keeps one phase.",
            "--option", "No: Splits phases.",
            "--recommend", "Keep one phase.",
        )
        self.assertEqual(code, 2)
        self.assertIn("retired metaphor", err)

        code2, _out2, err2 = self.cli(
            "new",
            "--title", "Settle transport choice",
            "--stands", "Row p8c found an mTLS mismatch.",
            "--choice", "Rotate leaf certs daily?",
            "--option", "Daily: Short lifetime.",
            "--option", "Weekly: Fewer renewals.",
            "--recommend", "Rotate daily.",
        )
        self.assertEqual(code2, 2)
        self.assertIn("p8c", err2)

    def test_allows_backticked_row_code_and_k8s(self):
        code, _out, err = self.cli(
            "new",
            "--title", "Settle k8s ingress",
            "--stands", "Packet `p8c` verified p2p mTLS.",
            "--choice", "Enable strict mTLS on k8s ingress?",
            "--option", "Enable: Enforces client certs.",
            "--option", "Defer: Leaves current config.",
            "--recommend", "Enable strict mTLS.",
        )
        self.assertEqual(code, 0, err)

    def test_agentik_and_respeak_no_auto_vocab_env(self):
        args = (
            "new",
            "--title", "Hold the drain window",
            "--stands", "Daemons restart together.",
            "--choice", "Keep one drain phase?",
            "--option", "Yes: Keeps one phase.",
            "--option", "No: Splits phases.",
            "--recommend", "Keep one phase.",
        )
        base_env = {k: v for k, v in os.environ.items()
                    if k not in ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB")}
        for var in ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB"):
            with self.subTest(var=var):
                # Setting var=0 keeps auto-discovery active.
                with mock.patch.dict(os.environ, dict(base_env, **{var: "0"}), clear=True):
                    code_zero, _out, err_zero = self.cli(*args)
                self.assertEqual(code_zero, 2, err_zero)

                # Setting var=1 disables auto-discovery.
                with mock.patch.dict(os.environ, dict(base_env, **{var: "1"}), clear=True):
                    code_one, _out, err_one = self.cli(*args)
                self.assertEqual(code_one, 0, err_one)

    def test_quoted_text_exempt_and_sentence_scoped_exceptions(self):
        vocab_exc = (
            "version: 1\n"
            "retired:\n"
            "  - phrase: \"window\"\n"
            "    severity: error\n"
            "    fix: \"name the concrete phase\"\n"
            "    exceptions:\n"
            "      - '\\b5-hour\\s+window\\b'\n"
        )
        self.write(os.path.join(self.repo, ".agentik", "vocabulary.yaml"), vocab_exc)

        # Quoted text is exempt.
        code_q, _out, err_q = self.cli(
            "new",
            "--title", "Rename config key",
            "--stands", 'Old docs called it "window" before the rename.',
            "--choice", "Drop the legacy alias?",
            "--option", "Drop: Removes the alias.",
            "--option", "Keep: Retains compatibility.",
            "--recommend", "Drop the legacy alias.",
        )
        self.assertEqual(code_q, 0, err_q)

        # Exception in sentence 1 must not waive a retired word in sentence 2.
        code_s, _out, err_s = self.cli(
            "new",
            "--title", "Check quota phases",
            "--stands", "The 5-hour window is metered. The workflow window fails here.",
            "--choice", "Rename the workflow phase?",
            "--option", "Rename: Uses concrete phase.",
            "--option", "Keep: Leaves old wording.",
            "--recommend", "Rename the phase.",
        )
        self.assertEqual(code_s, 2)
        self.assertIn("name the concrete phase", err_s)


if __name__ == "__main__":
    unittest.main()
