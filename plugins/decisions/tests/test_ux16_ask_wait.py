"""ux16-ask-wait: `ask` says on stderr how many questions it renders and for how long
before the render starts (R1), and sends no block to a render whose render was kept and
whose text is unchanged since (R2). A stub renderer only, never `claude -p`."""

import io
import json
import os
import shutil
import tempfile
from unittest import mock

import decisions
from decisions import answer, questions, selector
from tests.test_ask import REWORDS, STUB
from tests.test_new import PARTS, Base

LINE = "rendering %d questions, up to 10 min\n"
ONE = "rendering 1 question, up to 10 min\n"
# The stub, which also copies its --source to $STUB_SOURCE when that is set.
SOURCED = STUB.replace('--contract) C="$2"; shift 2 ;;',
                       '--contract) C="$2"; shift 2 ;; --source) S="$2"; shift 2 ;;').replace(
    'cp "$STUB_TEXT" "$O"', '[ -n "$STUB_SOURCE" ] && cp "$S" "$STUB_SOURCE"\ncp "$STUB_TEXT" "$O"')


class AskWait(Base):

    def setUp(self):
        super().setUp()
        side = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, side)
        self.stub = os.path.join(side, "respeak")
        os.makedirs(os.path.join(self.stub, "scripts"))
        self.write(os.path.join(self.stub, "scripts", "respeak-render.sh"), SOURCED)
        self.log, self.text = os.path.join(side, "log"), os.path.join(side, "text")
        self.env = {"RESPEAK_ROOT": self.stub, "STUB_LOG": self.log, "STUB_TEXT": self.text}
        for title in ("Q one", "Q two", "Q three"):
            argv = list(PARTS)
            argv[argv.index("--title") + 1] = title
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 0, err)

    def rendered(self, reword=()):
        """The stub's text: every open block, reworded where named."""
        blocks = []
        for block in questions.parse(self.read(self.questions)).blocks:
            text = block.text
            if block.number in reword:
                for old, new in REWORDS:
                    text = text.replace(old, new)
            blocks.append(text)
        self.write(self.text, "\n\n".join(blocks) + "\n")

    def ask(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env if env is None else env):
            code = decisions.main(["ask"] + list(argv) + ["--ledger", self.ledger],
                                  out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def runs(self):
        if not os.path.exists(self.log):
            return 0
        with open(self.log, encoding="utf-8") as handle:
            return sum(1 for line in handle if line.startswith("--mode"))

    def payload_now(self):
        return selector.payload(questions.parse(self.read(self.questions)).blocks)

    # R1

    def test_r1_the_line_before_the_render(self):
        self.rendered(reword=(10,))
        code, out, err = self.ask()
        self.assertEqual((code, err), (0, LINE % 3))
        self.assertEqual(json.loads(out), self.payload_now())
        self.assertEqual(self.runs(), 1)

    def test_r1_the_line_comes_before_a_failed_render(self):
        self.rendered()
        code, out, err = self.ask(env=dict(self.env, STUB_EXIT="3", STUB_ERR="boom\n"))
        self.assertEqual(code, 0)
        lines = err.splitlines()
        self.assertEqual(lines[0] + "\n", LINE % 3)
        self.assertTrue(lines[1].startswith("ask: the render exited 3: boom"), err)
        self.assertEqual(json.loads(out), self.payload_now())

    def test_r1_the_line_counts_the_asked_blocks(self):
        self.rendered()
        code, _, err = self.ask("10")
        self.assertEqual((code, err), (0, ONE))

    def test_r1_no_line_without_a_render(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        code, out, err = self.ask(env=dict(self.env, RESPEAK_ROOT=empty))
        self.assertEqual(code, 0)
        self.assertNotIn("rendering", err)
        self.assertIn("no respeak", err)
        self.assertEqual(json.loads(out), self.payload_now())

    def test_r1_no_line_for_a_refused_render(self):
        self.rendered()
        code, _, err = self.ask(env=dict(self.env, RESPEAK_DEPTH="1"))
        self.assertEqual(code, 0)
        self.assertEqual(err, "ask: RESPEAK_DEPTH is set (a render inside a render); "
                         "the questions stay as written\n")
        self.assertEqual(self.runs(), 0)

    # R2

    def test_r2_a_repeated_ask_renders_nothing(self):
        self.rendered(reword=(9,))
        code, first, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 1))
        before = self.read(self.questions), self.read(self.ledger)
        code, again, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 1))
        self.assertEqual((self.read(self.questions), self.read(self.ledger)), before)
        self.assertEqual(again, first)

    def test_r2_an_unchanged_text_from_the_render_counts_as_rendered(self):
        self.rendered()
        code, first, err = self.ask()
        self.assertEqual((code, err), (0, LINE % 3))
        self.assertEqual(self.ask(), (0, first, ""))
        self.assertEqual(self.runs(), 1)

    def test_r2_a_changed_block_renders_alone(self):
        self.rendered(reword=(9, 10, 11))
        self.assertEqual(self.ask()[0], 0)
        text = self.read(self.questions)
        block = next(b for b in questions.parse(text).blocks if b.number == 10)
        edited = block.text.replace("Keeps one interpreter.", "Keeps a single interpreter.")
        self.assertNotEqual(edited, block.text)
        self.write(self.questions, questions.replace_block(text, block,
                                                          questions.stamped(edited)))
        self.rendered()
        source = os.path.join(os.path.dirname(self.log), "source")
        code, _, err = self.ask(env=dict(self.env, STUB_SOURCE=source))
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))
        self.assertEqual([b.number for b in questions.parse(self.read(source)).blocks], [10])
        self.assertIn("Keeps a single interpreter.", self.read(source))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 2))

    def test_r2_a_lost_render_is_rendered_again(self):
        self.rendered()
        text = self.read(self.text).replace(" (Recommended)", "", 1)
        self.write(self.text, text)
        code, _, err = self.ask()
        self.assertEqual(code, 0)
        self.assertIn("ask: the render lost part of question 9", err)
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))

    def test_r2_the_mark_holds_no_line(self):
        self.rendered()
        self.assertEqual(self.ask()[0], 0)
        tag = selector.render_tag(os.path.dirname(self.questions),  # s4e R1, r1 N4: its mark
                                  selector.renderer_version({"root": self.stub}))
        for block in questions.parse(self.read(self.questions)).blocks:
            self.assertTrue(questions.is_rendered(block, tag))
            self.assertEqual(answer.since(block), [])
