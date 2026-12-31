"""op3a-asks-listed: `rows` lists a tree's open asks, from the `sessions` folder beside the
rows folder, and a row an open ask holds shows it. Every repo, row and ask is made up, under
the test's temp folder."""

import json
import os
import shutil
import unittest

import decisions
from decisions import rows as rows_module
from decisions.rows import KEYS
from tests.test_rw2_rows import Rows

ASK = """# Ask: {title}

| item | value |
|---|---|
| kind | {kind} |
| level | {level} |
| row | {row} |
| answer | {answer} |

Two sentences of a made-up question.

Waits: a made-up row's next act.
"""


class Asks(Rows):
    """Asks under the temp `orchard-hq`'s `history/sessions`."""

    def setUp(self):
        super().setUp()
        self.sessions = os.path.join(self.hq, "history", "sessions")

    def ask(self, name, kind="rule", level="S2", row="", answer="", text=None):
        path = os.path.join(self.sessions, name)
        self.put(path, text if text is not None else ASK.format(
            title=name, kind=kind, level=level, row=row, answer=answer))
        return os.path.realpath(path)

    def got(self, *argv, repos=()):
        code, out, err = self.rows("--json", *argv, repos=repos)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def text(self, *argv, repos=()):
        code, out, err = self.rows(*argv, repos=repos)
        self.assertEqual(code, 0, out + err)
        return out


class Listed(Asks):

    def test_a3_one_open_ask_on_an_open_row(self):
        self.row("p3-basket")
        path = self.ask("DESK-2026-11-28-basket-flag.md", row="p3-basket")
        got = self.got()
        self.assertEqual(got["asks"], [{"kind": "rule", "level": "S2", "row": "p3-basket",
                                        "file": path}])
        self.assertEqual(list(got["asks"][0]), ["kind", "level", "row", "file"])
        self.assertEqual(list(got)[-1], "asks")
        self.assertEqual(got["rows"][0]["asks"], [path])
        brief = os.path.join(os.path.realpath(self.root), "p3-basket", "brief.md")
        self.assertEqual(self.text().splitlines(), [
            "p3-basket  S3 pear  briefed  asks 1  next: %s" % brief,
            "asks: 1 open",
            "ask  S2  rule  p3-basket  %s" % path])

    def test_a2_not_open_each_alone(self):
        self.row("p3-basket")
        second = ("# Ask\n\n| item | value |\n|---|---|\n| kind | rule |\n| level | S2 |\n\n"
                  "Prose.\n\n| item | value |\n|---|---|\n| answer | |\n")
        cases = [("DESK-2026-11-28-said.md", dict(answer="B2 is a NICE row.")),
                 ("DESK-2026-11-28-bare.md", dict(text="# Ask\n\n| item | value |\n|---|---|\n"
                                                       "| kind | rule |\n| level | S2 |\n")),
                 ("ASK-2026-11-28-other.md", {}),
                 (os.path.join("old", "DESK-2026-11-28-deep.md"), {}),
                 (os.path.join("DESK-2026-11-28-dir.md", "DESK-2026-11-28-in.md"), {}),
                 ("DESK-2026-11-28-old.md.bak", {}),
                 ("DESK-2026-11-28-second.md", dict(text=second))]
        for name, cells in cases:
            with self.subTest(name=name):
                shutil.rmtree(self.sessions, ignore_errors=True)
                self.ask(name, row="p3-basket", **cells)
                got = self.got()
                self.assertEqual(got["asks"], [])
                self.assertEqual(got["rows"][0]["asks"], [])
                # review 1 Q4: a directory is no ask, and none of these is skipped
                self.assertEqual(got["skipped"], [])
                self.assertNotIn("asks", self.text())

    def test_a3_order_by_level_then_name(self):
        self.row("p3-basket")
        s3 = self.ask("DESK-2026-11-20-crate.md", level="S3")
        s1 = self.ask("DESK-2026-11-25-apple.md", level="S1", kind="design", row="p3-basket")
        bare = self.ask("DESK-2026-11-01-zest.md", level="", kind="owner")
        s5 = self.ask("DESK-2026-11-02-yolk.md", level="S5", kind="owner")
        late = self.ask("DESK-2026-11-27-berry.md", level="S2")
        early = self.ask("DESK-2026-11-21-date.md", level="S2", kind="refute", row="p3-basket")
        whole = self.got()
        got = whole["asks"]
        self.assertEqual([a["file"] for a in got], [s1, early, late, s3, bare, s5])
        # review 1 Q4: a level cell outside S1 to S4 is no level
        self.assertEqual([a["level"] for a in got], ["S1", "S2", "S2", "S3", None, None])
        # review 1 Q4: two asks on one row, in A3's order
        self.assertEqual(whole["rows"][0]["asks"], [s1, early])
        lines = [line for line in self.text().splitlines() if line.startswith("ask")]
        self.assertEqual(lines, ["asks: 6 open", "ask  S1  design  p3-basket  %s" % s1,
                                 "ask  S2  refute  p3-basket  %s" % early,
                                 "ask  S2  rule  %s" % late, "ask  S3  rule  %s" % s3,
                                 "ask  owner  %s" % bare, "ask  owner  %s" % s5])

    def test_a4_no_row_shows_an_ask_without_an_open_row(self):
        self.row("p3-basket")
        self.row("p9-shut", done="2026-11-20 abc1234 landed")
        empty = self.ask("DESK-2026-11-26-empty.md", row="")
        none = self.ask("DESK-2026-11-27-none.md", row="none")
        shut = self.ask("DESK-2026-11-28-shut.md", row="p9-shut")
        upper = self.ask("DESK-2026-11-28-upper.md", row="None")
        bad = self.ask("DESK-2026-11-28-zbad.md", row="-bad")
        got = self.got()
        # review 1 Q4: `None` in another case, and a cell NAME refuses, are no row
        self.assertEqual([(a["row"], a["file"]) for a in got["asks"]],
                         [(None, empty), (None, none), ("p9-shut", shut), (None, upper),
                          (None, bad)])
        self.assertEqual([r["asks"] for r in got["rows"]], [[]])

    def test_a5_none_open_prints_as_before(self):
        self.row("p3-basket")
        before = self.text()
        bare = self.got()
        self.assertEqual((bare["asks"], bare["rows"][0]["asks"]), ([], []))
        self.ask("DESK-2026-11-28-said.md", row="p3-basket", answer="a NICE row")
        self.assertEqual(self.text(), before)
        self.assertEqual(self.got()["asks"], [])
        brief = os.path.join(os.path.realpath(self.root), "p3-basket", "brief.md")
        self.assertEqual(before, "p3-basket  S3 pear  briefed  next: %s\n" % brief)
        shutil.rmtree(self.root)
        os.makedirs(self.root)
        self.assertEqual(self.text(), "no open rows under %s\n" % os.path.realpath(self.root))

    def test_a1_check_reads_no_ask(self):
        self.row("p3-basket")
        before = self.rows("check")
        self.ask("DESK-2026-11-28-basket-flag.md", row="p3-basket")
        self.assertEqual(self.rows("check"), before)
        self.assertNotIn("ask", before[1])
        code, out, _ = self.rows("--json", "check")
        got = json.loads(out)
        self.assertNotIn("asks", got)
        self.assertEqual(got["rows"][0]["asks"], [])

    def test_a2_unreadable_ask_is_skipped_and_the_read_goes_on(self):
        self.row("p3-basket")
        os.makedirs(self.sessions)
        with open(os.path.join(self.sessions, "DESK-2026-11-27-bad.md"), "wb") as f:
            f.write(b"| item | value |\n|---|---|\n| answer | \xff\xfe |\n")
        good = self.ask("DESK-2026-11-28-good.md")
        got = self.got()
        self.assertEqual([a["file"] for a in got["asks"]], [good])
        self.assertIn({"repo": None, "why": "unreadable ask",
                       "rows": ["DESK-2026-11-27-bad.md"]}, got["skipped"])
        lines = self.text().splitlines()
        self.assertEqual(lines[-1], "skipped (unreadable ask): DESK-2026-11-27-bad.md")
        self.assertIn("ask  S2  rule  %s" % good, lines)

    def test_a6_repo_words_do_not_filter_asks(self):
        self.row("p3-basket")
        self.row("q1-plum", repo="plum")
        plum = self.ask("DESK-2026-11-27-plum.md", row="q1-plum")
        loose = self.ask("DESK-2026-11-28-loose.md")
        got = self.got(repos=(self.pear,))
        self.assertEqual([a["file"] for a in got["asks"]], [plum, loose])
        self.assertIn("asks: 2 open", self.text(repos=(self.pear,)))

    def test_a5_clean_text_line(self):
        self.ask("DESK-2026-11-28-loud.md", kind="ru\x1b[31mle\x07")
        line = [line for line in self.text().splitlines() if line.startswith("ask  ")][0]
        self.assertNotIn("\x1b", line)
        self.assertNotIn("\x07", line)
        self.assertTrue(line.startswith("ask  S2  rule  "), line)


class Fixed(Asks):
    """Review 1's rulings Q1 to Q4."""

    def test_q1_an_unreadable_ask_is_no_row_name(self):
        self.row("p3-basket", depends="DESK-2026-11-27-bad.md")
        brief = os.path.join(os.path.realpath(self.root), "p3-basket", "brief.md")
        before = self.got()["rows"][0]
        os.makedirs(self.sessions)
        with open(os.path.join(self.sessions, "DESK-2026-11-27-bad.md"), "wb") as f:
            f.write(b"| item | value |\n|---|---|\n| answer | \xff |\n")
        row = self.got()["rows"][0]
        self.assertEqual((row["state"], row["waits"], row["next"]),
                         ("briefed", [], {"text": brief, "command": None}))
        self.assertEqual((row["state"], row["waits"], row["next"]),
                         (before["state"], before["waits"], before["next"]))
        self.assertEqual(self.text().splitlines(), [
            "p3-basket  S3 pear  briefed  next: %s" % brief,
            "skipped (unreadable ask): DESK-2026-11-27-bad.md"])

    def test_q2_a_desk_link_is_not_read_through(self):
        outside = os.path.join(self.tmp, "elsewhere", "loose.md")
        self.put(outside, ASK.format(title="loose", kind="rule", level="S2", row="",
                                     answer=""))
        os.makedirs(self.sessions)
        os.symlink(outside, os.path.join(self.sessions, "DESK-2026-11-27-link.md"))
        os.symlink(os.path.join(self.tmp, "gone.md"),
                   os.path.join(self.sessions, "DESK-2026-11-28-dangling.md"))
        got = self.got()
        self.assertEqual(got["asks"], [])
        self.assertEqual(got["skipped"], [{"repo": None, "why": "unreadable ask", "rows": [
            "DESK-2026-11-27-link.md", "DESK-2026-11-28-dangling.md"]}])

    def test_q3_a_byte_order_mark_hides_no_ask(self):
        bom = self.ask("DESK-2026-11-27-bom.md", text="\ufeff" + ASK.format(
            title="bom", kind="rule", level="S2", row="", answer="").split("\n\n", 1)[1])
        self.ask("DESK-2026-11-28-bare.md", text="# Ask: no table at all\n\nProse.\n")
        got = self.got()
        self.assertEqual([a["file"] for a in got["asks"]], [bom])
        self.assertEqual(got["skipped"], [{"repo": None, "why": "unreadable ask",
                                           "rows": ["DESK-2026-11-28-bare.md"]}])

    def test_q4_the_file_is_the_real_path(self):
        real = os.path.join(self.tmp, "kept-sessions")
        os.makedirs(real)
        os.makedirs(os.path.dirname(self.sessions), exist_ok=True)
        os.symlink(real, self.sessions)
        self.ask("DESK-2026-11-28-far.md")
        got = self.got()["asks"]
        self.assertEqual([a["file"] for a in got],
                         [os.path.join(os.path.realpath(real), "DESK-2026-11-28-far.md")])


class Keys(Asks):

    def test_keys_hold_asks_last(self):
        self.assertEqual(len(KEYS), 22)
        self.assertEqual(KEYS[-2], "asks")
        self.row("p3-basket")
        self.assertEqual(tuple(self.got()["rows"][0]), KEYS)

    def test_words_name_the_asks_within_100_characters(self):
        # ux13 R2: rows' detail moved from the module's docstring to its help
        for text in (decisions.cli.DETAIL["rows"], rows_module.__doc__):
            self.assertIn("open ask", " ".join(text.split()))
            self.assertTrue(all(len(line) <= 100 for line in text.splitlines()), text)


if __name__ == "__main__":
    unittest.main()
