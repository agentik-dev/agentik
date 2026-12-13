"""ux8: `questions` reads a typed answer as `typed, not entered`; `reply`'s done line says
what reply did, that it sends no sitting a line, and names `agentik inbox answer`, which does; `answer` takes `--dry-run` beside
`--preview`, and `reply` `-y` beside `--yes`."""

import hashlib
import json
import os

import decisions
from decisions.plug import _subparsers
from decisions.reply import DONE as REPLY_DONE
from tests.test_in5a_reply import ANSWER, Reply

HEAD = "== pear  3 open, 0 answered, 0 decided without asking"
# review 1 F1: `agentik inbox answer` runs reply with its stdout on the screen and tells the
# sitting after, so the line says what reply did, never that no sitting was told
DONE = ("question %d: your answer is on its line; reply sends no sitting a line (agentik inbox "
        "answer sends one); the sitting enters it with agentik decisions answer %d\n")


def tree(folder):
    got = {}
    for top, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(top, name)
            with open(path, "rb") as handle:
                got[path] = hashlib.sha256(handle.read()).hexdigest()
    return got


class Words(Reply):

    def questions(self):
        code, out, err = self.run_tool("questions", self.pear)
        self.assertEqual(code, 0, out + err)
        return out.splitlines()

    def row(self, lines, number):
        return next(line for line in lines if line.startswith("%d  " % number))

    def state(self, number):
        seen = self.typed(number)
        return seen["state"], seen["why"]

    def test_r1_typed_on_the_line(self):
        self.assertEqual(self.reply(self.n, "--pick", "north gate", "--yes")[0], 0)
        lines = self.questions()
        self.assertEqual(lines[0], HEAD)
        self.assertTrue(self.row(lines, self.n).startswith(
            "%d  typed, not entered  Which gate stays red" % self.n), lines)
        self.assertTrue(self.row(lines, self.n).endswith("; typed on the answer line"), lines)
        self.assertTrue(self.row(lines, self.numbers[0]).startswith(
            "%d  open  " % self.numbers[0]), lines)
        self.assertEqual(self.state(self.n), ("answered", "typed on the answer line"))

    def test_r1_typed_above_the_line(self):
        self.fill(self.n, "Ask the neighbour first.\n\n" + ANSWER)
        lines = self.questions()
        self.assertEqual(lines[0], HEAD)
        self.assertTrue(self.row(lines, self.n).startswith(
            "%d  typed, not entered  " % self.n), lines)
        self.assertTrue(self.row(lines, self.n).endswith("; typed above the answer line"),
                        lines)
        self.assertEqual(self.state(self.n), ("answered", "typed above the answer line"))
        code, out, _err = self.run_tool("questions", self.pear, "--json")
        self.assertEqual(json.loads(out)["repos"][0]["answered"], 0)

    def test_r2_done_names_inbox_answer(self):
        code, out, err = self.reply(self.n, "--pick", "north gate", "--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, DONE % (self.n, self.n))
        self.assertIn("agentik inbox answer", out)

    def test_f1_done_true_under_inbox_answer(self):
        code, out, err = self.reply(self.n, "--pick", "north gate", "--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("was told", out)
        self.assertNotIn("tells it", out)
        self.assertIn("reply sends no sitting a line", out)
        self.assertIn("agentik inbox answer", out)
        self.assertEqual(out, REPLY_DONE % (self.n, self.n))

    def test_r3_reply_y(self):
        q = self.read(self.file)
        code, out, err = self.reply(self.n, "--pick", "north gate", "-y")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, DONE % (self.n, self.n))
        self.assertEqual(self.changed(q, self.read(self.file)),
                         [(ANSWER, ANSWER + " North gate")])

    def test_r3_answer_dry_run(self):
        argv = ["answer", str(self.n), "--pick", "North gate", "--source", "chat",
                "--area", "Gates", "--text", "The north gate stays red.",
                "--ledger", self.ledger]
        before = tree(self.home)
        code, preview, err = self.run_tool(*argv + ["--preview"])
        self.assertEqual(code, 0, preview + err)
        self.assertEqual(tree(self.home), before)
        code, dry, err = self.run_tool(*argv + ["--dry-run"])
        self.assertEqual(code, 0, dry + err)
        self.assertEqual(tree(self.home), before)
        self.assertEqual(dry, preview)
        self.assertIn("nothing written", dry)

    def test_r3_help_names_both(self):
        verbs = _subparsers(decisions.cli.build_parser()).choices
        self.assertIn("--preview, --dry-run", verbs["answer"].format_help())
        self.assertIn("-y, --yes", verbs["reply"].format_help())
        # ux13 R2: the usage lines moved from the module's docstring to each verb's help
        self.assertIn("[--preview | --dry-run]", decisions.cli.DETAIL["answer"])
        self.assertIn("[--dry-run] [-y | --yes]", decisions.cli.DETAIL["reply"])
