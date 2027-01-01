"""s4e-questions-and-guards: the S4 rows of `ask`, `answer`, `reply`, the format guard and
`render --into`. R1: a render mark folds in the block's text byte for byte, the contract,
the repo's respeak config and the renderer, and `ask --again` renders each asked block once
more. R2: `since` counts a typed copy of the mark line as typed. R4: `--title`'s edges.
R6: `reply` beside a ledger it cannot read, and `render --into` a format-2 DECISIONS.md.
R7: `init` over a format-2 ledger. A stub renderer only; temp homes and temp repos."""

import io
import json
import os
import shutil
import tempfile
from unittest import mock

import decisions
from decisions import answer, batchaccept, cli, questions, selector, speak
from tests.hermetic import SAMPLE
from tests import test_answer
from tests import test_d45_format_guard as d45
from tests import test_d54_format2_batch as d54
from tests.test_answer_head import Repo
from tests.test_in5a_reply import PERSON
from tests.test_ask import REWORDS
from tests.test_new import PARTS, SAMPLE_QUESTIONS, Base, sha
from tests.test_ux16_ask_wait import LINE, ONE, SOURCED

LEGACY = "<!-- decisions: rendered -->"


class Asking(Base):
    """Three open questions, 9 to 11, and a stub renderer at RESPEAK_ROOT."""

    def setUp(self):
        super().setUp()
        side = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, side)
        self.side = side
        self.stub = self.renderer("respeak")
        self.log, self.text = os.path.join(side, "log"), os.path.join(side, "text")
        self.env = {"RESPEAK_ROOT": self.stub, "STUB_LOG": self.log, "STUB_TEXT": self.text}
        for title in ("Q one", "Q two", "Q three"):
            argv = list(PARTS)
            argv[argv.index("--title") + 1] = title
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 0, err)

    def renderer(self, name):
        root = os.path.join(self.side, name)
        os.makedirs(os.path.join(root, "scripts"))
        self.write(os.path.join(root, "scripts", "respeak-render.sh"), SOURCED)
        return root

    def rendered(self, reword=()):
        """The stub's text: every open block as it stands, reworded where named."""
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

    def marked(self):
        """The first ask: every block rendered once and marked; nothing renders after it."""
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 1))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 1))

    def edit(self, old, new, number=10):
        """Block `number`'s text with `old` once replaced by `new`, its base line kept."""
        text = self.read(self.questions)
        block = next(b for b in questions.parse(text).blocks if b.number == number)
        lines = text.splitlines(keepends=True)
        body = "".join(lines[block.start:block.stop])
        self.assertIn(old, body)
        self.write(self.questions, "".join(lines[:block.start]) + body.replace(old, new, 1)
                   + "".join(lines[block.stop:]))


class R1RenderMark(Asking):

    def test_r1_a_whitespace_only_edit_renders_again(self):
        self.marked()
        self.edit("Keeps one interpreter.", "Keeps   one  interpreter.")
        self.rendered()
        code, out, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))
        self.assertEqual(len(json.loads(out)[0]["questions"]), 3)
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 2))

    def test_r1_a_removed_blank_line_renders_again(self):
        self.marked()
        self.edit("\n\n**The choice.**", "\n**The choice.**")
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))

    def test_r1_trailing_blanks_on_a_line_render_again(self):
        """r1 B2: the review's test_p1; trailing blanks are a Markdown line break."""
        self.marked()
        self.edit("Keeps one interpreter.", "Keeps one interpreter.   ")
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 2))

    def test_r1_a_blank_line_removed_after_the_base_line_renders_again(self):
        """r1 B2: the review's test_p1b; the base line alone is left out of the mark."""
        self.marked()
        text = self.read(self.questions)
        block = next(b for b in questions.parse(text).blocks if b.number == 10)
        lines = text.splitlines(keepends=True)
        base = next(i for i in range(block.start, block.stop)
                    if lines[i].startswith("<!-- decisions: base"))
        self.assertEqual(lines[base + 1], "\n")
        self.write(self.questions, "".join(lines[:base + 1] + lines[base + 2:]))
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, ONE, 2))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 2))

    def test_r1_the_mark_is_the_source_bytes_but_the_base_line(self):
        """r1 B2: the mark reads the block as written, its base line alone left out."""
        text = "## 10. Q\n\n<!-- decisions: base 1a2b3c4d -->\n\nOne.  \n\n**Your answer:**\n"
        self.assertEqual(questions.source(text), "## 10. Q\n\n\nOne.  \n\n**Your answer:**")
        self.assertNotEqual(questions.mark_of(text, "t"),
                            questions.mark_of(text.replace("One.  ", "One."), "t"))

    def test_r1_a_repo_config_change_renders_again(self):
        config = os.path.join(self.tmp, ".claude", "respeak")
        os.makedirs(config)
        self.write(os.path.join(config, "config.yaml"), "version: 3\n")
        self.marked()
        self.write(os.path.join(config, "config.yaml"), "version: 4\n")
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 2))
        self.write(os.path.join(config, "glossary.md"), "spool: the print queue\n")
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 3))

    def test_r1_a_contract_change_renders_again(self):
        self.marked()
        with mock.patch.object(speak, "CONTRACT", speak.CONTRACT + "Keep each date.\n"):
            code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 2))

    def manifest(self, version, root=None):
        """The renderer's plugin manifest at `root` (the stub's by default), its version."""
        folder = os.path.join(root or self.stub, ".claude-plugin")
        os.makedirs(folder, exist_ok=True)
        self.write(os.path.join(folder, "plugin.json"),
                   json.dumps({"name": "respeak", "version": version}) + "\n")

    def test_r1_the_same_renderer_at_another_path_renders_no_more(self):
        """r1 B1: the mark names no path; the review's test_p5_root_path_moves."""
        self.manifest("1.4.0")
        self.marked()
        moved = os.path.join(self.side, "elsewhere")
        shutil.copytree(self.stub, moved)
        code, _, err = self.ask(env=dict(self.env, RESPEAK_ROOT=moved))
        self.assertEqual((code, err, self.runs()), (0, "", 1))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 1))

    def test_r1_a_renderer_version_change_renders_once(self):
        """r1 B1: the renderer's version, from its plugin manifest, is in the mark."""
        self.manifest("1.4.0")
        self.marked()
        self.manifest("1.5.0")
        self.rendered()
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 2))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 2))

    def test_r1_the_version_the_source_gives_comes_before_the_manifest(self):
        """r1 B1: `describe sources`' version when it gives one, else the manifest's."""
        self.manifest("1.4.0")
        self.assertEqual(selector.renderer_version({"root": self.stub, "version": "2.0.0"}),
                         "2.0.0")
        self.assertEqual(selector.renderer_version({"root": self.stub, "version": None}),
                         "1.4.0")
        self.assertEqual(selector.renderer_version({"root": None, "version": "2.0.0"}), None)
        where = os.path.dirname(self.questions)
        self.assertNotEqual(selector.render_tag(where, "1.4.0"),
                            selector.render_tag(where, "1.5.0"))
        self.assertNotIn(self.stub, repr(selector.render_tag(where, "1.4.0")))

    def test_r1_again_renders_every_marked_block_once_more(self):
        self.marked()
        before = self.read(self.questions)
        code, out, err = self.ask("--again")
        self.assertEqual((code, err, self.runs()), (0, LINE % 3, 2))
        self.assertEqual(self.read(self.questions), before)
        self.assertEqual(len(json.loads(out)[0]["questions"]), 3)
        code, _, err = self.ask("--again", "10")
        self.assertEqual((code, err, self.runs()), (0, ONE, 3))
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 3))

    def test_r1_no_renderer_cannot_match_a_mark(self):
        self.marked()
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        code, out, err = self.ask(env=dict(self.env, RESPEAK_ROOT=empty))
        self.assertEqual((code, self.runs()), (0, 1))
        self.assertEqual(err, "ask: no respeak (RESPEAK_ROOT or an installed plugin); the "
                         "questions stay as written\n")
        self.assertEqual(len(json.loads(out)[0]["questions"]), 3)


    def test_r1_no_renderer_leaves_the_file_and_its_marks(self):
        """r1 N2: the review's test_p4; with no renderer the marked file is not written."""
        self.marked()
        before = self.read(self.questions)
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        code, out, err = self.ask(env=dict(self.env, RESPEAK_ROOT=empty))
        self.assertEqual((code, self.runs()), (0, 1))
        self.assertEqual(err, "ask: no respeak (RESPEAK_ROOT or an installed plugin); the "
                         "questions stay as written\n")
        self.assertEqual(self.read(self.questions), before)
        code, _, err = self.ask()
        self.assertEqual((code, err, self.runs()), (0, "", 1))

    def test_r1_no_renderer_still_stamps_a_base_line_of_no_mark_shape(self):
        """r1 N2: a base line that is no mark's shape, a deleted line's D at its head, is
        stamped again with no renderer (d41 ruling 6), and a failed stamp warns."""
        text = self.read(self.questions)
        block = next(b for b in questions.parse(text).blocks if b.number == 9)
        self.write(self.questions, text.replace(
            "<!-- decisions: base %s" % block.base[0],
            "<!-- decisions: base deadbeef %s" % block.base[0], 1))
        before = self.read(self.questions)
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        env = dict(self.env, RESPEAK_ROOT=empty)
        with mock.patch("os.replace", side_effect=PermissionError(1, "Operation not permitted")):
            code, _, err = self.ask("9", env=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(err.count("the questions stay as written"), 2, err)
        self.assertEqual(self.read(self.questions), before)
        code, _, err = self.ask("9", env=env)
        self.assertEqual(code, 0, err)
        now = next(b for b in questions.parse(self.read(self.questions)).blocks if b.number == 9)
        self.assertEqual(now.base, questions.digests(now.text))

class R2TypedMark(Asking):

    def legacy(self, number=10):
        """Block `number` marked as ux16 left it: its digests then MARK."""
        text = self.read(self.questions)
        block = next(b for b in questions.parse(text).blocks if b.number == number)
        stamped = questions.stamped(block.text)
        stamped = stamped.replace(" -->", " %s -->" % questions.MARK, 1)
        self.write(self.questions, questions.replace_block(text, block, stamped))
        block = next(b for b in questions.parse(self.read(self.questions)).blocks
                     if b.number == number)
        self.assertEqual(block.base, questions.digests(block.text) + (questions.MARK,))

    def typed(self, number=10):
        self.edit("\n\n**Your answer:**", "\n\n%s\n\n**Your answer:**" % LEGACY, number)
        return next(b for b in questions.parse(self.read(self.questions)).blocks
                    if b.number == number)

    def test_r2_a_typed_mark_line_is_typed_under_the_old_mark(self):
        self.legacy()
        self.assertEqual(answer.since(self.typed()), [LEGACY])

    def test_r2_a_typed_mark_line_is_typed_under_a_new_mark(self):
        self.marked()
        self.assertEqual(answer.since(self.typed()), [LEGACY])

    def test_r2_ask_skips_the_block_and_renders_none_of_it(self):
        self.legacy()
        self.typed()
        self.rendered()
        code, out, err = self.ask("10")
        self.assertEqual((code, self.runs(), json.loads(out)), (0, 0, []))
        self.assertEqual(err, "ask: question 10 holds lines typed since it was written; run "
                         "agentik decisions answer 10 --other for it first; not asked\n")


class R4Title(Repo, Base):
    """`answer --amends 3 --title T` on the sample ledger, whose entry 3 is titled
    `One interpreter.`; Answer's helpers, borrowed so its tests run once."""

    new, answer = test_answer.Answer.new, test_answer.Answer.answer
    NEW1 = test_answer.Answer.NEW1

    def setUp(self):
        super().setUp()
        shutil.copy(SAMPLE_QUESTIONS, self.questions)
        self.new("Pin the interpreter")

    def files(self):
        return sha(self.ledger), sha(self.questions)

    def titled(self, title, *more):
        return self.answer("9", "--pick", "pin", "--source", "s", "--amends", "3", "--add",
                           self.NEW1, "--title=" + title, *more)

    def test_r4_each_answer_help_line_is_at_most_91_characters(self):
        self.assertLessEqual(max(len(line) for line in cli.DETAIL["answer"].splitlines()), 91)

    def test_r4_a_title_of_punctuation_alone_is_refused(self):
        before = self.files()
        for title in (".", "?", "!", " ?! ", "...", "-.", "`!`"):
            with self.subTest(title=title):
                code, out, err = self.titled(title)
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("answer: --title holds no letter or digit, only punctuation; "
                              "name the title in words; nothing written", err)
                self.assertEqual(self.files(), before)

    def test_r4_retitled_prints_only_when_the_title_changes(self):
        for more in (("--preview",), ()):
            with self.subTest(more=more):
                code, out, err = self.titled("  One  interpreter ", *more)
                self.assertEqual(code, 0, err)
                self.assertNotIn("retitled:", out)
        self.assertIn("\n3. **One interpreter.** ", self.read(self.ledger))
        with open(SAMPLE, encoding="utf-8") as handle:
            self.assertIn("\n3. **One interpreter.** ", handle.read())

    def test_r4_retitled_still_prints_for_a_new_title(self):
        code, out, err = self.titled("One pinned interpreter")
        self.assertEqual(code, 0, err)
        self.assertIn("\nretitled: One interpreter.\n", out)


class R6Guards(d45.Base):
    """`reply` beside a format-2 ledger it cannot open or decode, and `render --into` a
    format-2 ledger, each from a temp repo made by `git init`."""

    LEDGER = d45.ledger.NAME
    # format 1, its Proposed line for question 8 in place
    ONE = d45.EMPTY.replace("## Proposed\n", "## Proposed\n\n8. **A night ferry.** The ferry "
                            "also runs at night. (proposed 2026-12-02; OPEN-QUESTIONS.md)\n")
    # a generated block that names no ledger, so no other check refuses the target
    BARE = "<!-- BEGIN GENERATED: decisions -->\n<!-- END GENERATED: decisions -->\n"

    def repo(self, name, ledger_text, folder=None):
        """d45's repo, its question block stamped with a base line as `new` writes it."""
        repo = super().repo(name, ledger_text, folder)
        path = os.path.join(repo, questions.NAME)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        block = questions.parse(text).blocks[0]
        self.write(path, questions.replace_block(text, block, questions.stamped(block.text)))
        return repo

    def test_r6_reply_refuses_beside_a_ledger_it_cannot_read(self):
        for how, cause in (("undecodable", "codec can't decode"),
                           ("closed", "Permission denied")):
            with self.subTest(how=how):
                repo = self.repo("spoold-" + how, d45.SHAPE_A)
                path = os.path.join(repo, self.LEDGER)
                if how == "undecodable":
                    with open(path, "ab") as handle:
                        handle.write(b"\xff\n")
                before = d45.snapshot(repo, os.environ["HOME"])
                if how == "closed":
                    os.chmod(path, 0)
                try:
                    code, out, err = self.run_cli("reply", "8", "--pick", "Both", "--yes")
                finally:
                    os.chmod(path, 0o644)
                said = " ".join((out + err).split())
                self.assertEqual(code, 2, said)
                self.assertIn("%s: unreadable: " % self.LEDGER, said)
                self.assertIn(cause, said)
                self.assertEqual(d45.snapshot(repo, os.environ["HOME"]), before)

    def test_r6_reply_still_writes_beside_a_readable_ledger(self):
        repo = self.repo("spoold", self.ONE)
        # s2-live-wiring-reply-tty R1, R2: --yes writes for a person at a terminal of their own
        with mock.patch.dict(batchaccept.HOST, PERSON):
            code, out, err = self.run_cli("reply", "8", "--pick", "Both", "--yes")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(repo, "OPEN-QUESTIONS.md"), encoding="utf-8") as handle:
            self.assertIn("**Your answer:** Both\n", handle.read())

    def test_r6_render_into_a_format_2_ledger_is_refused(self):
        one = self.repo("one", self.ONE)
        two = os.path.join(os.path.dirname(one), "two")
        os.makedirs(two)
        self.write(os.path.join(two, self.LEDGER), d45.SHAPE_A + "\n" + self.BARE)
        before = d45.snapshot(one, two, os.environ["HOME"])
        for into in ("../two/" + self.LEDGER, os.path.join(two, self.LEDGER)):
            with self.subTest(into=into):
                code, out, err = self.run_cli("render", "--into", into)
                said = " ".join((out + err).split())
                self.assertEqual(code, 2, said)
                self.assertIn("render: the target %s is a format-2 ledger; render writes no "
                              "block into a ledger; nothing written"
                              % os.path.join(two, self.LEDGER), said)
                self.assertEqual(d45.snapshot(one, two, os.environ["HOME"]), before)

    def test_r6_render_into_decides_by_the_content_not_the_name(self):
        """r1 B3: the review's C.test_case_folded_target, and a ledger by any name."""
        one = self.repo("one", self.ONE)
        two = os.path.join(os.path.dirname(one), "two")
        os.makedirs(two)
        three = "---\nformat: 3\n---\n" + d45.EMPTY + "\n" + self.BARE
        for name, text, value in ((self.LEDGER.lower(), d45.SHAPE_A + "\n" + self.BARE, "2"),
                                  ("ledger.md", d45.SHAPE_A + "\n" + self.BARE, "2"),
                                  ("ledger.md", three, "3")):
            with self.subTest(name=name, format=value):
                target = os.path.join(two, name)
                self.write(target, text)
                before = d45.snapshot(one, two, os.environ["HOME"])
                code, out, err = self.run_cli("render", "--into", "../two/" + name)
                said = " ".join((out + err).split())
                self.assertEqual(code, 2, said)
                self.assertIn("render: the target %s is a format-%s ledger; render writes no "
                              "block into a ledger; nothing written" % (target, value), said)
                self.assertEqual(d45.snapshot(one, two, os.environ["HOME"]), before)
                os.remove(target)

    def test_r6_render_into_another_file_of_that_repo_still_writes(self):
        one = self.repo("one", self.ONE)
        two = os.path.join(os.path.dirname(one), "two")
        os.makedirs(two)
        self.write(os.path.join(two, "NOTES.md"), "# Notes\n\n" + self.BARE)
        code, out, err = self.run_cli("render", "--into", "../two/NOTES.md")
        self.assertEqual(code, 0, out + err)


class R7FormatTwo(d45.Base):
    """`init` over a format-2 ledger with no block, and the README source's sentence on
    the verbs a format other than 1 stops."""

    SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "design", "readme", "source.md")

    def test_r7_init_over_a_format_2_ledger_keeps_r2s_sentence(self):
        for case, claude in (("no CLAUDE.md", None), ("no block", "# Spool\n")):
            with self.subTest(case=case):
                repo = self.repo("spoold-%d" % len(claude or ""), d45.SHAPE_B)
                path = os.path.join(repo, "CLAUDE.md")
                if claude is None:
                    os.remove(path)
                else:
                    self.write(path, claude)
                before = d45.snapshot(repo, os.environ["HOME"])
                code, out, err = self.run_cli("init")
                said = " ".join((out + err).split())
                self.assertEqual(code, 2, said)
                self.assertRegex(said, d45.SENTENCE)
                self.assertEqual(d45.snapshot(repo, os.environ["HOME"]), before)

    def test_r7_the_readme_source_names_the_verbs_that_write_nothing(self):
        with open(self.SOURCE, encoding="utf-8") as handle:
            line = next(line for line in handle if line.startswith("`format: 2` with `decisions/`"))
        said = line[line.index("Any other but `1`"):]
        self.assertIn("exit 2 and write nothing", said)
        for verb in ("show", "find", "new", "ask", "answer", "reply", "render", "init",
                     "migrate", "audit"):
            self.assertIn("`%s`" % verb, said)
        self.assertIn("cannot be opened or decoded makes `reply` exit 2 and write nothing",
                      said)

    # r1 N8: each verb of either list, its words enough to pass its own usage check
    VERB_ARGV = {
        "show": ["1"], "find": ["spool"], "new": PARTS, "ask": [],
        "answer": ["1", "--pick", "Pin", "--source", "chat", "--no-entry"],
        "render": [], "init": [], "reply": ["1", "--pick", "Pin"],
        "audit": [], "migrate": ["--plan"], "convert": ["1"], "log": ["1"],
        "propose": ["--title", "Spool", "--area", "Spool"],
        "accept": ["1", "--preview"], "reject": ["1", "--reason", "spoold keeps one queue"],
        "prefer": ["retire", "P1", "--source", "chat"], "prefs": []}

    def test_r7_the_readme_source_names_each_verb_a_format_3_ledger_stops(self):
        """r1 N8: every verb that exits 2 over a format-3 ledger, past its usage check, and
        writes nothing is named in the README source's list, and the list names no other."""
        with open(self.SOURCE, encoding="utf-8") as handle:
            line = next(line for line in handle if line.startswith("`format: 2` with `decisions/`"))
        said = line[line.index("Any other but `1`"):]
        named = said[said.index("(") + 1:said.index(")")]
        listed = {w.strip(" `") for w in named.split(",")}
        three = "---\nformat: 3\n---\n" + d45.EMPTY
        stopped = set()
        for verb in sorted(set(cli.VERBS) | set(cli.VERBS2)):
            if verb not in self.VERB_ARGV:
                continue
            with self.subTest(verb=verb):
                repo = self.repo("spoold-%s" % verb, three)
                before = d45.snapshot(repo, os.environ["HOME"])
                code, out, err = self.run_cli(verb, *self.VERB_ARGV[verb])
                said = " ".join((out + err).split())
                self.assertNotIn("usage", said)
                if code == 2 and d45.snapshot(repo, os.environ["HOME"]) == before:
                    stopped.add(verb)
        self.assertEqual(sorted(stopped), sorted(listed))

    def test_r7_describe_config_answers_a_key_the_ledger_does_not_set(self):
        """r1 R7: over a format-3 ledger, a key that does not depend on the ledger answers;
        `ledger`, `format` and the whole list stay refused."""
        repo = self.repo("spoold-config", "---\nformat: 3\n---\n" + d45.EMPTY)
        before = d45.snapshot(repo, os.environ["HOME"])
        for key in ("cap.in_force", "expire.days", "ceiling.repo", "rows.root",
                    "respeak.root"):
            with self.subTest(key=key):
                code, out, err = self.run_cli("describe", "config", "--json", key)
                self.assertEqual(code, 0, out + err)
                got = json.loads(out)
                self.assertTrue(got["ok"])
                self.assertEqual([s["key"] for s in got["settings"]], [key])
        for argv in (["ledger"], ["format"], []):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli("describe", "config", "--json", *argv)
                self.assertEqual(code, 2, out + err)
                got = json.loads(out)
                self.assertEqual((got["ok"], got["error"]["code"]), (False, "refused"))
                self.assertIn("format 3 is not read", got["error"]["message"])
        self.assertEqual(d45.snapshot(repo, os.environ["HOME"]), before)

    def test_r7_ask_help_names_no_format_for_again(self):
        """r1 R7: --again is on both formats, so its help names neither."""
        code, out, err = self.run_cli("ask", "--help")
        said = " ".join((out + err).split())
        self.assertIn("--again", said)
        self.assertNotIn("format 1", said)


class R7AgainFormatTwo(d54.Ask):
    """r1 R7: `ask --again` on a format-2 ledger renders a kept render once more."""

    def test_r7_again_reaches_the_render_on_format_2(self):
        self.made(drafts={}, accept=())
        old = self.block(1)
        reworded = old.text.replace("to any peer", "to every peer")
        with mock.patch.object(selector, "render",
                               return_value=(reworded + "\n", None)) as render:
            self.ask()
            self.assertEqual(render.call_count, 1)
            self.ask()
            self.assertEqual(render.call_count, 1)
            self.ask("--again")
            self.assertEqual(render.call_count, 2)


if __name__ == "__main__":
    import unittest
    unittest.main()
