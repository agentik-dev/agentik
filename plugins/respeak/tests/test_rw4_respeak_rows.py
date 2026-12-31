"""Wish-list rows of rw4-respeak-rows: a `--set` value nested past what the C composer survives
(n26), the agent page that opens with its reads (n25), and `lands` and `owed`, which take no
density budget at `--fail-on warn` (n18, obsolete). The config cases run in test_plug's temp
HOME and temp project folder.
Run: python3 -m unittest tests.test_rw4_respeak_rows -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_plug  # noqa: E402
import test_plug_rows  # noqa: E402
from _timing import scaled  # noqa: E402

Case = test_plug.Case
needs_yaml = test_plug_rows.needs_yaml


@needs_yaml
class DeepSet(Case):
    """n26: a `--set` value nested past MAX_DEPTH is refused with exit 2, never a crash."""

    def resolve(self, value):
        return subprocess.run(["bash", test_plug.WRAPPER, "resolve", "--set", "a=" + value],
                              cwd=self.box.proj, env=self.box.env(), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=scaled(60))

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


AGENT = os.path.join(test_plug.PLUGIN, "agents", "respeak.md")


def flat(text):
    return " ".join(text.split())


class AgentReadsFirst(unittest.TestCase):
    """n25: the agent page opens with the reads; a render with no corpus read says so."""

    @classmethod
    def setUpClass(cls):
        with open(AGENT, encoding="utf-8") as f:
            cls.page = f.read()
        cls.body = cls.page.split("\n---\n", 1)[1]

    def first_section(self):
        parts = self.body.split("\n## ")
        return parts[1].split("\n", 1)

    def test_n25_the_first_section_is_the_reads(self):
        title, text = self.first_section()
        self.assertEqual(title, "The reads come first")
        text = flat(text)
        self.assertIn("Your first tool calls, in every call", text)
        for name in ("banned-phrases.yaml", "suggestions.yaml", "replacements.yaml", "style/tone-mapping.md"):
            self.assertIn(name, text)

    def test_n25_a_render_with_no_corpus_read_says_so(self):
        title, text = self.first_section()
        self.assertIn("A render made with no corpus file read says so", flat(text))
        self.assertIn("`corpus: not read (<why>)`", flat(text))

    def test_n25_the_output_contract_names_the_corpus_line(self):
        contract = flat(self.body.split("## Output contract", 1)[1])
        self.assertIn("when no corpus file was read, the `corpus:` line", contract)
        self.assertIn("the `corpus:` line and any report go in your reply, never in the file", contract)


MEASURE = os.path.join(test_plug.PLUGIN, "scripts", "respeak-measure.py")


@needs_yaml
class LedgerIdiomsCostNoBudget(unittest.TestCase):
    """n18, obsolete since 19b55fb: `lands` and `owed` are suggest entries, listed and never
    counted, so a record full of them passes `--fail-on warn` with a density of 0.0."""

    def test_n18_ten_lands_and_ten_owed_pass_fail_on_warn(self):
        lines = []
        for i in range(10):
            lines.append("The patch for step %d lands after the freeze.\n" % i)
            lines.append("A second review of step %d is owed on the ticket.\n" % i)
        lines.append("The build writes one file per run and reads the list from the project folder.\n" * 40)
        with tempfile.TemporaryDirectory() as box:
            doc = os.path.join(box, "record.md")
            with open(doc, "w", encoding="utf-8") as f:
                f.write("# Record\n\n" + "".join(lines))
            p = subprocess.run([sys.executable, MEASURE, doc, "--fail-on", "warn", "--json"],
                               cwd=box, env=dict(os.environ, HOME=box), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=scaled(60))
        self.assertEqual(p.returncode, 0, p.stdout[-400:] + p.stderr[-400:])
        d = json.loads(p.stdout)[0]
        self.assertEqual((d["warn_hits"], d["density_hits"]), (0, 0))
        self.assertEqual(d["density_per_1000_words"], 0.0)
        self.assertEqual(d["suggest_hits"], 20)
        self.assertEqual({h["rule"] for h in d["detail"]["suggest"]},
                         {r"\b(lands|landed)\b", r"\b(owes|owed)\b"})


if __name__ == "__main__":
    unittest.main()
