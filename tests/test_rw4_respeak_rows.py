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


READMES = (os.path.join(test_plug.REPO, "design", "readme", "source.md"), os.path.join(test_plug.REPO, "README.md"))


class GatingLine(unittest.TestCase):
    """n18: the README's gating lines say what `lands` and `owed` take of the density budget."""

    def test_n18_the_source_and_its_render_name_the_share(self):
        for path in READMES:
            with open(path, encoding="utf-8") as f:
                text = flat(f.read())
            for words in ("`--fail-on warn`", "`lands` and `owed`", "about 30% of the density budget",
                          "`warn_phrases_per_1000_words: 5`", "`gate.allow`"):
                self.assertIn(words, text, path)


if __name__ == "__main__":
    unittest.main()
