"""Tests for project vocabulary scanning in scripts/respeak-measure.py."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
MEASURE_PATH = os.path.join(HERE, "..", "plugin", "scripts", "respeak-measure.py")

_spec = importlib.util.spec_from_file_location("respeak_measure_vocab", MEASURE_PATH)
assert _spec is not None and _spec.loader is not None
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def run_measure(args, env=None):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, MEASURE_PATH] + args,
        capture_output=True, text=True, env=merged,
    )


class TestVocabulary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.vocab_path = os.path.join(self.tmp, "vocabulary.yaml")
        with open(self.vocab_path, "w", encoding="utf-8") as fh:
            fh.write(
                "version: 1\n"
                "domain: Single-node systems software\n"
                "rules:\n"
                "  no_coined_metaphors: true\n"
                "  no_bare_row_codes_to_owner: true\n"
                "  remarks_are_not_rules: true\n"
                "preferred:\n"
                "  - term: workflow instance\n"
                "    instead_of: [walk]\n"
                "    severity: error\n"
                "    exceptions:\n"
                "      - '\\binstall walk\\b'\n"
                "  - term: workflow run\n"
                "    instead_of: [run]\n"
                "    severity: warn\n"
                "retired:\n"
                "  - pattern: '\\bwindow\\b'\n"
                "    severity: error\n"
                "    fix: use workflow service or API surface\n"
                "    exceptions:\n"
                "      - '\\b(5-hour|five-hour|5h|weekly|context|stop|usage)\\s+windows?\\b'\n"
                "  - phrase: source\n"
                "    scopes: ['*chores*']\n"
                "    severity: error\n"
                "    fix: use ChoresReader or NeedsReader\n"
            )

    def _doc(self, rel, text):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_retired_term_flags_and_exception_passes(self):
        bad = self._doc("design.md", "The workflow window exposes four methods.\n")
        r = run_measure([bad, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("[project_vocabulary]", r.stdout)
        self.assertIn("use workflow service or API surface", r.stdout)

        ok_doc = self._doc("quota.md", "The 5-hour window and the context window stay under the cap.\n")
        r2 = run_measure([ok_doc, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_preferred_term_and_self_containing_term(self):
        bad = self._doc("a.md", "Each walk records its step in the journal.\n")
        r = run_measure([bad, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("use 'workflow instance'", r.stdout)

        exc = self._doc("b.md", "The install walk passed on the test host.\n")
        r2 = run_measure([exc, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

        # 'workflow run' contains 'run', so using the preferred phrase itself must not flag
        self_ok = self._doc("c.md", "Each workflow run finishes inside ten seconds.\n")
        r3 = run_measure([self_ok, "--vocabulary", self.vocab_path, "--fail-on", "warn"])
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)

    def test_scoped_retired_rule_applies_only_to_matching_paths(self):
        chores = self._doc("docs/chores-plan.md", "Each source answers with its open items.\n")
        other = self._doc("docs/gateway-plan.md", "Each source answers with its open items.\n")
        r1 = run_measure([chores, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        r2 = run_measure([other, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r1.returncode, 1)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_bare_row_codes_flagged_while_backticks_and_metrics_pass(self):
        bare = self._doc("q1.md", "Should p8c and nm13 wait until r7-d lands?\n")
        r = run_measure([bare, "--vocabulary", self.vocab_path, "--fail-on", "error", "--json"])
        self.assertEqual(r.returncode, 1)
        data = json.loads(r.stdout)[0]
        rules = {h["rule"]: h["count"] for h in data["detail"]["error"]}
        self.assertEqual(rules.get("bare-row-code"), 3)

        quoted = self._doc(
            "q2.md",
            "Should the watch-row update (`p8c`) and the certificate notes (`nm13`) "
            "wait at p95 latency in r1 on k8s v2?\n",
        )
        r2 = run_measure([quoted, "--vocabulary", self.vocab_path, "--fail-on", "error"])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

    def test_auto_discovery_stops_at_git_root(self):
        outer = os.path.join(self.tmp, "outer")
        repo = os.path.join(outer, "repo")
        os.makedirs(os.path.join(outer, ".agentik"))
        os.makedirs(os.path.join(repo, ".git"))
        shutil.copy(self.vocab_path, os.path.join(outer, ".agentik", "vocabulary.yaml"))
        doc = os.path.join(repo, "notes.md")
        with open(doc, "w", encoding="utf-8") as fh:
            fh.write("The workflow window is open.\n")
        # Outer vocabulary past .git is NOT auto-loaded
        r1 = run_measure([doc, "--fail-on", "error"])
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        # Inside repo's .agentik/vocabulary.yaml IS auto-loaded
        os.makedirs(os.path.join(repo, ".agentik"))
        shutil.copy(self.vocab_path, os.path.join(repo, ".agentik", "vocabulary.yaml"))
        r2 = run_measure([doc, "--fail-on", "error"])
        self.assertEqual(r2.returncode, 1)

    def test_bad_vocabulary_file_exits_two(self):
        bad_vocab = self._doc("bad.yaml", "unknown_key: 1\n")
        doc = self._doc("ok.md", "Clean sentence here.\n")
        r = run_measure([doc, "--vocabulary", bad_vocab, "--fail-on", "error"])
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
