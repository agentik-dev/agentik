"""e5-guard-and-leftovers: rows n281 and n283, and e1's leftover. R1 (n283, N2): the write
guard also refuses a flow mapping over two lines, an explicit `? format` key, a merge key or
an alias beside a `format` key, and a `format` value a YAML 1.1 reader takes as the integer
2. R2 (n283, N4): in a records repo, `new`'s refusal of a question heading's number names the
questions file where it is. R3 (n281): a legacy ledger line's number is measured before it is
converted; on format 2, `render` and `init` refuse a CLAUDE.md that is a link to nothing and
name its target. R4 (e1's leftover): `init --format 2` on a format-2 ledger refuses as 0.46.1
did. Temp homes and temp repos only; the fixture is the made-up spool daemon `spoold`."""

import os
import shutil

from decisions import ask, ledger
from decisions.common import Refusal
from decisions.ledger import LEGACY
from tests.test_c2_block_and_tree import Base as C2Base
from tests.test_d45_format_guard import EMPTY, NEW, QUESTIONS
from tests.test_d45_format_guard import Base as D45Base
from tests.test_dc1_init import snapshot
from tests.test_rr4_records import Records, read, write
from tests.test_new import PARTS

LONG = "8" * 5000
WRITE = ("a YAML reader takes `%s` as format 2, and this tool reads the ledger as format 1; "
         "write one lower-case `format:` key at the start of its line, inside a front matter "
         "closed by `---`; nothing written")
ANCHOR = ("a YAML reader may take `%s` as format 2: this tool does not follow an alias or a "
          "merge key, and it reads the ledger as format 1; write the front matter with no "
          "alias or merge key; nothing written")
TOO_LONG = ("%s number has 5000 digits, more than the 4299 a number of the ledger can hold; "
            "nothing written")
LINK = ("%s: CLAUDE.md is a link to %s, which is not there; remove the link or create its "
        "target; nothing written")


def said(out, err):
    return " ".join((out + err).split())


class R1Guard(D45Base):
    """R1 (n283, N2): each form a YAML 1.1 reader takes as format 2: `new` refuses, naming
    the file and the line, and writes nothing; at the pin it writes."""

    def refused(self, head, line, quoted, form=WRITE):
        repo = self.repo("spoold", head + EMPTY)
        self.assertEqual(ledger.format_of(head + EMPTY), "1")
        before = snapshot(repo)
        code, out, err = self.run_cli(*NEW)
        self.assertEqual(code, 2, out + err)
        self.assertIn("DECISIONS.md:%d: " % line + form % quoted, said(out, err))
        self.assertEqual(snapshot(repo), before)
        path = os.path.join(repo, "DECISIONS.md")
        self.assertEqual(ledger.format_guard(path, repo), path)  # the read guard passes

    def test_r1_a_flow_mapping_over_two_lines(self):
        self.refused("---\n{status: current,\n format: 2}\n---\n", 2,
                     "{status: current, format: 2}")

    def test_r1_an_explicit_key(self):
        self.refused("---\nformat: 1\n? format\n: 2\n---\n", 3, "? format : 2")

    def test_r1_a_merge_key(self):
        self.refused("---\nbase: &b {format: 2}\n<<: *b\n---\n", 3, "<<: *b", ANCHOR)

    def test_r1_an_alias(self):
        self.refused("---\nbase: &b 2\nformat: 1\nformat: *b\n---\n", 4, "format: *b", ANCHOR)

    def test_r1_an_integer_02(self):
        self.refused("---\nformat: 1\nformat: 02\n---\n", 3, "format: 02")

    def test_r1_an_integer_plus_2(self):
        self.refused("---\nformat: 1\nformat: +2\n---\n", 3, "format: +2")

    def test_r1_an_integer_0x2(self):
        self.refused("---\nformat: 1\nformat: 0x2\n---\n", 3, "format: 0x2")

    def test_r1_an_integer_0o2(self):
        self.refused("---\nformat: 1\nformat: 0o2\n---\n", 3, "format: 0o2")

    def test_r1_an_integer_0b10(self):
        self.refused("---\nformat: 1\nformat: 0b10\n---\n", 3, "format: 0b10")

    def test_r1_no_form_is_unchanged(self):
        heads = ["---\nformat: 1\nformat: '02'\n---\n", "---\n{status: current,\n kind: 2}\n---\n",
                 "---\n? status\n: 2\n---\n", "---\ntags: &t [a]\nmore: *t\n---\n",
                 "---\nformat: 1\nformat: 0x3\n---\n", "---\nformat: 1\nformat: 2.5\n---\n",
                 "---\nformat: 1\nnote: '*b'\n---\n", "---\n{status: current,\n format: 1}\n---\n",
                 "---\nformat: 1\nnote: see *spool* and a << b # *c\n---\n",
                 "---\nformat: 1\n? format\n: 1\n---\n", "---\nformat: 1\nformat: 2_0\n---\n"]
        for k, head in enumerate(heads):
            repo = self.repo("spoold-%d" % k, head + EMPTY)
            path = os.path.join(repo, "DECISIONS.md")
            with self.subTest(head=head):
                self.assertEqual(ledger.format_guard(path, repo, write=True), path)
                code, out, err = self.run_cli(*NEW)
                self.assertEqual(code, 0, out + err)


class R1FixB1(D45Base):
    """Review 1 B1: a flow mapping over two lines whose `format` key or value is quoted is
    read from its raw lines, comments cut, as the one-line form is; `new` refuses."""

    refused = R1Guard.refused

    def test_r1_b1_a_quoted_value_over_two_lines(self):
        self.refused("---\n{status: current,\n format: '2'}\n---\n", 2,
                     "{status: current, format: '2'}")

    def test_r1_b1_a_quoted_key_over_two_lines(self):
        self.refused("---\n{status: current,\n \"format\": 2}\n---\n", 2,
                     "{status: current, \"format\": 2}")

    def test_r1_b1_a_comment_is_cut(self):
        self.refused("---\n{status: '#1', # a note: } ,\n format: 2} # format: 1\n---\n", 2,
                     "{status: '#1', format: 2}")


class R1FixB2(D45Base):
    """Review 1 B2: a `-` or `?` starts a node only after a line's indentation, and a `,` or
    `[` only inside a flow collection; a `*` after one inside a plain scalar is text, and a
    `format: 1` front matter that holds one writes, as at 25e0314."""

    refused = R1Guard.refused

    def writes(self, head):
        repo = self.repo("spoold", head + EMPTY)
        path = os.path.join(repo, "DECISIONS.md")
        self.assertEqual(ledger.format_guard(path, repo, write=True), path)
        code, out, err = self.run_cli(*NEW)
        self.assertEqual(code, 0, out + err)

    def test_r1_b2_a_comma_then_a_star(self):
        self.writes("---\nformat: 1\nnote: one, *two* three\n---\n")

    def test_r1_b2_a_dash_then_a_star(self):
        self.writes("---\nformat: 1\ntitle: rules - *not* final\n---\n")

    def test_r1_b2_a_question_mark_then_a_star(self):
        self.writes("---\nformat: 1\nnote: why ? *x\n---\n")

    def test_r1_b2_a_bracket_then_a_star(self):
        self.writes("---\nformat: 1\nnote: a [*b] c\n---\n")

    def test_r1_b2_a_node_start_is_still_found(self):
        cases = [("tags: &t [a]\nlist: [a, *t]", 4, "list: [a, *t]"),
                 ("tags: &t [a]\nlist: [*t]", 4, "list: [*t]"),
                 ("tags: &t [a]\nmap: {a: 1, b: *t}", 4, "map: {a: 1, b: *t}"),
                 ("tags: &t [a]\nlist:\n  - *t", 5, "- *t"),
                 ("tags: &t [a]\nlist:\n  - - *t", 5, "- - *t"),
                 ("tags: &t [a]\n? *t\n: 1", 4, "? *t"),
                 ("tags: &t [a]\nlist: [a,\n  b, *t]", 5, "b, *t]"),
                 ("tags: &t {a: 1}\nmap:\n  <<: *t", 5, "<<: *t")]
        for body, line, quoted in cases:
            with self.subTest(body=body):
                self.refused("---\nformat: 1\n%s\n---\n" % body, line, quoted, ANCHOR)
                os.chdir(self.tmp)
                shutil.rmtree(os.path.join(self.tmp, "spoold"))


class R1FixN3(D45Base):
    """Review 1 N3: the alias check turns on for a `format` key only; a front matter whose
    only `format` is inside a word, a value or a comment writes, as at 25e0314."""

    refused, writes = R1Guard.refused, R1FixB2.writes

    def test_r1_n3_a_format_substring_with_an_alias(self):
        self.writes("---\nnote: information\ntags: &t [a]\nmore: *t\n---\n")

    def test_r1_n3_a_format_value_or_comment_with_an_alias(self):
        for head in ["---\nnote: format\ntags: &t [a]\nmore: *t\n---\n",
                     "---\ntags: &t [a] # format: 2\nmore: *t\n---\n",
                     "---\nlayout: preformatted text\ntags: &t [a]\nmore: *t\n---\n"]:
            with self.subTest(head=head):
                self.writes(head)
                os.chdir(self.tmp)
                shutil.rmtree(os.path.join(self.tmp, "spoold"))

    def test_r1_n3_a_format_key_turns_the_check_on(self):
        for body, line, quoted in [("\"format\": 1\nmore: *t", 4, "more: *t"),
                                   ("Format: 1\nmore: *t", 4, "more: *t"),
                                   ("base: {format: 1}\nmore: *t", 4, "more: *t"),
                                   ("? format\n: *t", 4, ": *t")]:
            with self.subTest(body=body):
                self.refused("---\ntags: &t [a]\n%s\n---\n" % body, line, quoted, ANCHOR)
                os.chdir(self.tmp)
                shutil.rmtree(os.path.join(self.tmp, "spoold"))


class R2Records(Records):
    """R2 (n283, N4): in a records repo, the refusal of a question heading's number names
    the questions file in the records folder, as the refusal of a sixth question does."""

    def test_r2_new_names_the_records_file(self):
        self.out()
        self.ledger()
        questions = os.path.join(self.records, "OPEN-QUESTIONS.md")
        write(questions, QUESTIONS.replace("## 8.", "## %s." % LONG, 1))
        before = read(questions)
        code, out, err = self.run_cli("new", *PARTS)
        self.assertEqual(code, 2, out + err)
        shown = ledger.display(questions, self.repo)
        self.assertNotEqual(shown, "OPEN-QUESTIONS.md")
        self.assertIn("new: %s:3: " % shown + TOO_LONG % "a question heading's", said(out, err))
        self.assertEqual(read(questions), before)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "OPEN-QUESTIONS.md")))


class R3Legacy(D45Base):
    """R3 (n281): a legacy line's number longer than `migrate.MAX_DIGITS` is refused, as
    `next_number` refuses a heading's, before it is converted."""

    def test_r3_legacy_numbers_refuses_a_long_number(self):
        text = EMPTY + "\n" + LEGACY + "\n\n7. An old entry.\n%s. A long one.\n" % LONG
        with self.assertRaises(Refusal) as caught:
            ask.legacy_numbers(text)
        self.assertEqual(str(caught.exception), "new: DECISIONS.md:12: " + TOO_LONG
                         % "a legacy ledger line's")
        self.assertEqual(ask.legacy_numbers(text.replace(LONG, "8" * 4299)),
                         [7, int("8" * 4299)])

    def test_r3_new_refuses_a_long_legacy_line(self):
        text = EMPTY + "\n" + LEGACY + "\n\n%s. A long one.\n" % LONG
        repo = self.repo("spoold", text)
        before = snapshot(repo)
        code, out, err = self.run_cli(*NEW)
        self.assertEqual(code, 2, out + err)
        self.assertIn("new: DECISIONS.md:11: " + TOO_LONG % "a legacy ledger line's",
                      said(out, err))
        self.assertEqual(snapshot(repo), before)


class R3Link(C2Base):
    """R3 (n281): on a format-2 ledger, a CLAUDE.md that is a link to nothing: `render` and
    `init` refuse alike, naming the link and its missing target, and neither names the
    other; nothing is written."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def linked(self, name="gone.md"):
        repo = self.repo()
        claude = os.path.join(repo, "CLAUDE.md")
        os.remove(claude)
        os.symlink(name, claude)
        return repo

    def refused(self, repo, argv, verb, shown="gone.md"):
        before = snapshot(self.tmp)
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        self.assertIn(LINK % (verb, shown), said(out, err))
        self.assertNotIn("agentik decisions init", err)  # the refusal and its card
        self.assertNotIn("agentik decisions render", err)
        self.assertEqual(snapshot(self.tmp), before)

    def test_r3_render_refuses_a_link_to_nothing(self):
        repo = self.linked()
        self.refused(repo, ["render"], "render")
        self.refused(repo, ["render", "--check"], "render")

    def test_r3_init_refuses_a_link_to_nothing(self):
        repo = self.linked()
        self.refused(repo, ["init"], "init")
        self.refused(repo, ["init", "--format", "2"], "init")

    def test_r3_a_link_to_a_link_to_nothing(self):
        repo = self.linked("mid.md")
        os.symlink(os.path.join(self.tmp, "away", "gone.md"), os.path.join(repo, "mid.md"))
        shown = ledger.display(os.path.join(self.tmp, "away", "gone.md"), repo)
        self.refused(repo, ["render"], "render", shown)
        self.refused(repo, ["init"], "init", shown)

    def test_r3_format_one_unchanged(self):
        one = self.home("work", "one")
        self.format_one(one)
        os.symlink("gone.md", os.path.join(one, "CLAUDE.md"))
        os.chdir(one)
        code, out, err = self.run_cli("render", "--ledger", os.path.join(one, "DECISIONS.md"))
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("which is not there", out + err)


class R4InitFormat2(C2Base):
    """R4 (e1's leftover): `init --format 2` on a format-2 ledger refuses as 0.46.1 (82dff41)
    did, though `cmd_init` now calls `where()` before the `--format 2` branch."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def refused(self, argv, text):
        before = snapshot(self.tmp)
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(text, said("", err))
        self.assertEqual(snapshot(self.tmp), before)

    def test_r4_with_its_block(self):
        repo = self.repo()
        self.refused(["init", "--format", "2"], "init: a ledger is already at %s; nothing "
                     "written; `agentik decisions render` writes its block"
                     % os.path.join(repo, "DECISIONS.md"))

    def test_r4_with_no_claude_md(self):
        repo = self.repo()
        os.remove(os.path.join(repo, "CLAUDE.md"))
        self.refused(["init", "--format", "2"], "init: a ledger is already at %s; nothing "
                     "written; `agentik decisions render` writes its block"
                     % os.path.join(repo, "DECISIONS.md"))

    def test_r4_a_ledger_named(self):
        repo = self.repo()
        os.chdir(self.tmp)
        path = os.path.join(repo, "DECISIONS.md")
        self.refused(["init", "--format", "2", "--ledger", path], "init: a ledger is already "
                     "at %s; nothing written; `agentik decisions render --ledger %s` writes "
                     "its block" % (path, path))

    def test_r4_no_adr_folder(self):
        repo = self.repo()
        shutil.rmtree(os.path.join(repo, "decisions"))
        self.refused(["init", "--format", "2"], "init: a ledger is already at %s; nothing "
                     "written; `agentik decisions render` writes its block"
                     % os.path.join(repo, "DECISIONS.md"))

    def test_r4_a_claude_md_folder(self):
        repo = self.repo()
        os.remove(os.path.join(repo, "CLAUDE.md"))
        claude = os.path.join(repo, "CLAUDE.md")
        os.mkdir(claude)
        self.refused(["init", "--format", "2"], "%s: unreadable: [Errno 21] Is a directory: "
                     "'%s'" % (claude, claude))

    def test_r4_outside_a_work_tree(self):
        self.repo()
        away = os.path.join(self.tmp, "away")
        os.mkdir(away)
        os.chdir(away)
        self.refused(["init", "--format", "2"], "no ledger: %s is outside a git work tree; "
                     "name one with --ledger" % away)
