"""Wish-list rows of rw4-respeak-rows: a `--set` value nested past what the C composer survives
(n26), the agent page that opens with its reads (n25), and the README's gating line on the
density the bookkeeping verbs take (n18). The config cases run in test_plug's temp HOME and temp
project folder.
Run: python3 -m unittest tests.test_rw4_respeak_rows -v
"""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plug  # noqa: E402
import test_plug_rows  # noqa: E402

Case = test_plug.Case
needs_yaml = test_plug_rows.needs_yaml


@needs_yaml
class DeepSet(Case):
    """n26: a `--set` value nested past MAX_DEPTH is refused with exit 2, never a crash."""

    def resolve(self, value):
        return subprocess.run(["bash", test_plug.WRAPPER, "resolve", "--set", "a=" + value],
                              cwd=self.box.proj, env=self.box.env(), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=60)

    def refused(self, value):
        p = self.resolve(value)
        self.assertEqual(p.returncode, 2, p.stderr[-400:])
        self.assertIn(b"nests more than 2000 levels deep", p.stderr)

    def test_n26_fifty_thousand_flow_levels_are_refused(self):
        self.refused("[" * 50000 + "]" * 50000)

    def test_n26_fifty_thousand_flow_mappings_are_refused(self):
        self.refused("{k: " * 50000 + "1" + "}" * 50000)

    def test_n26_a_shallow_value_still_resolves(self):
        p = self.resolve("[[1, 2], [3]]")
        self.assertEqual(p.returncode, 0, p.stderr[-400:])

    def test_n26_a_bare_glob_is_still_taken_literally(self):
        p = self.resolve("**/*.md")
        self.assertEqual(p.returncode, 0, p.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
