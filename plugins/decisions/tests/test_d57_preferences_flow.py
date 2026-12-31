"""d57 (design/packets/d57-preferences-flow.md): the fifth log kind `confirm`, the question
`ask` puts after two departures from a preference, and the preference steps of the three
skills. The fixture is d56's: the made-up print daemon `spoold` with `P1` and `P2`, the
accepted ADRs 3 and 9 drawn from `P1`, and the files above it; then two accepted ADRs that
carry `departs-from: P1`, dated after `P1`'s last log line. Rows r1 to r5 are the packet's."""

import hashlib
import json
import os
import subprocess
from unittest import mock

from decisions import preferences, questions
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import in_prose, make, prose
from tests.test_d48_format2_writes import ADR5, PROSE_ADR5, TODAY
from tests.test_d50_preferences_log import P1_TEXT, STATE
from tests.test_d53_format2_questions import new_argv
from tests.test_d54_format2_batch import FRONT, skill
from tests.test_d55_preferences_verbs import P1_TITLE
from tests.test_d56_preferences_hierarchy import Fixture as D56, keyed

LATER = "2099-01-05"
CONFIRMED = "2099-01-10"


def departing(number, title, idents="P1", in_prose_form=False):
    """c2 R1: in prose where `in_prose_form`."""
    keys = dict(status="proposed", area="Queue", title=title)
    text = prose(number, "`spoold` may keep `history.db` in SQLite.", **keys) \
        if in_prose_form else \
        make(number, ["- %d.1 `spoold` MAY keep `history.db` in SQLite." % number], **keys)
    return keyed(text, "departs-from: %s" % idents)


class Fixture(D56):

    def departed(self, numbers=(12, 13), idents="P1"):
        """d56's repo, then the drafts `numbers` departing from `idents`, accepted on LATER."""
        repo = self.made()
        self.repo_dir = repo
        self.log_path = os.path.join(repo, "preferences", "log.jsonl")
        self.target = os.path.join(repo, "PREFERENCES.md")
        for number in numbers:
            self.draft(number, departing(number, "History in SQLite %d" % number, idents,
                                         in_prose(self)))
        with mock.patch("decisions.common.today_iso", return_value=LATER):
            self.ok("accept", *[str(n) for n in numbers] + ["--source", "q"])
        return repo

    def confirm(self, *argv, date=CONFIRMED):
        with mock.patch("decisions.common.today_iso", return_value=date):
            return self.run_cli("prefer", "confirm", *argv)

    def lines(self):
        return self.read(self.log_path).splitlines()


class R1(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_confirm_preview_prints_no_checklist",)

    def test_r1_confirm_preview_prints_no_checklist(self):
        repo = self.departed()
        before = snapshot(repo)
        code, out, err = self.confirm("P1", "--source", "q", "--preview")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("A preference holds:", out)
        self.assertIn('"kind":"confirm"', out)
        self.assertIn("+revised: %s" % CONFIRMED, out)
        self.assertEqual(snapshot(repo), before)

    def test_r1_log_without_confirm_renders_the_pins_bytes(self):
        events = [{"event": "prefer", "id": "P1", "kind": "add", "date": "2026-11-01",
                   "section": STATE, "title": P1_TITLE, "text": P1_TEXT, "source": "s"}]
        text = preferences.render(events)
        self.assertEqual(text, "---\nrevised: 2026-11-01\n---\n# Preferences\n\n%s\n\n## %s\n\n"
                         "**P1. %s.** %s\n" % (preferences.PREAMBLE, STATE, P1_TITLE, P1_TEXT))
        confirmed = events + [{"event": "prefer", "id": "P1", "kind": "confirm",
                               "date": "2026-12-01", "source": "s"}]
        self.assertEqual(preferences.render(confirmed),
                         text.replace("2026-11-01", "2026-12-01", 1))
        self.assertEqual(preferences.lint(preferences.render(confirmed), confirmed), [])


class R1Atomic(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_atomic",)

    def failing_at(self, step):
        real, calls = os.replace, []

        def replace(src, dst):
            calls.append(dst)
            if len(calls) == step:
                raise OSError(28, "No space left on device")
            return real(src, dst)
        return replace

    def test_r1_atomic(self):
        repo = self.departed()
        for step in (1, 2):
            with self.subTest(step=step):
                before = snapshot(repo)
                with mock.patch("os.replace", side_effect=self.failing_at(step)):
                    code, out, err = self.confirm("P1", "--source", "q")
                self.assertEqual(code, 2, out + err)
                self.assertIn("unwritable", out + err)
                self.assertEqual(snapshot(repo), before)


def question(dates=(LATER, LATER), numbers=(12, 13), since=TODAY):
    """R2's question on P1 of the fixture, written out from the packet."""
    body = ("P1 %s (%s)\n%s\n" % (P1_TITLE, STATE, P1_TEXT)
            + "".join("ADR %d: History in SQLite %d (%s)\n" % (n, n, d)
                      for n, d in zip(numbers, dates))
            + "%d ADRs depart from P1 since %s. Does P1 hold as worded?" % (len(numbers), since))
    return {"header": "Preference", "question": body, "options": [
        {"label": "Add the exceptions (Recommended)",
         "description": "P1 gains these cases as where it yields. The session drafts the "
                        "rewording as a question for the next batch."},
        {"label": "Keep P1", "description": "P1 stands as worded."},
        {"label": "Reverse P1", "description": "The other side now holds. The session drafts "
                                               "the reversal as a question for the next batch."}],
        "multiSelect": False}


class R2(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_agy",
             "test_r2_files",
             "test_r2_five_give_four_and_one_line",
             "test_r2_no_date_is_named_and_left",
             "test_r2_one_departure_none",
             "test_r2_order_header_text_options",)

    def asked(self, *argv):
        code, out, err = self.run_cli("ask", *argv)
        self.assertEqual(code, 0, out + err)
        return [q for call in json.loads(out) for q in call["questions"]], err

    def full(self):
        """The fixture with one open question and draft ADR 5 ready to accept."""
        repo = self.departed()
        self.ok(*new_argv())
        self.draft(5, PROSE_ADR5 if in_prose(self) else ADR5)
        return repo

    def test_r2_order_header_text_options(self):
        self.full()
        asked, err = self.asked()
        self.assertEqual([q["header"] for q in asked], [asked[0]["header"], "Preference",
                                                         "Accept"], err)
        self.assertTrue(asked[0]["header"].startswith("Decision "), asked[0])
        self.assertEqual(asked[1], question())

    def test_r2_agy(self):
        self.full()
        asked, _err = self.asked("--format", "agy")
        found = asked[1]
        want = question()
        self.assertEqual(found, {
            "question": "[Preference] " + want["question"],
            "options": ["(Recommended) Add the exceptions: " + want["options"][0]["description"],
                        "Keep P1: P1 stands as worded.",
                        "Reverse P1: " + want["options"][2]["description"]],
            "is_multi_select": False})
        self.assertTrue(asked[2]["question"].startswith("[Accept] "))

    def test_r2_one_departure_none(self):
        self.departed(numbers=(12,))
        self.ok(*new_argv())
        asked, _err = self.asked()
        self.assertEqual([q["header"] for q in asked], [asked[0]["header"]])
        self.assertNotIn("Preference", [q.get("header") for q in asked])

    def test_r2_five_give_four_and_one_line(self):
        repo = self.made()
        for n in (3, 4, 5):
            self.ok("prefer", "add", "--section", STATE, "--title", "Third %d" % n, "--text",
                    "a even over b %d" % n, "--source", "s")
        for number in (12, 13):
            self.draft(number, departing(number, "History in SQLite %d" % number,
                                         "P1, P2, P3, P4, P5", in_prose(self)))
        with mock.patch("decisions.common.today_iso", return_value=LATER):
            self.ok("accept", "12", "13", "--source", "q")
        asked, err = self.asked()
        self.assertEqual([q["question"].split(" ", 1)[0] for q in asked],
                         ["P1", "P2", "P3", "P4"])
        self.assertEqual(err.count("enters the next batch"), 1, err)
        self.assertIn("ask: preference P5 is not asked: at most 4 preference questions are "
                      "asked in a batch; it enters the next batch\n", err)
        self.assertTrue(os.path.isdir(repo))

    def test_r2_no_date_is_named_and_left(self):
        repo = self.departed()
        lines = self.lines()
        hand = json.loads(lines[0])
        del hand["date"]
        self.write(self.log_path, "\n".join([json.dumps(hand)] + lines[1:]) + "\n")
        self.ok(*new_argv())
        asked, err = self.asked()
        self.assertNotIn("Preference", [q.get("header") for q in asked])
        self.assertIn("ask: preference P1 is not asked: the last line of", err)
        self.assertIn("holds no date YYYY-MM-DD", err)
        self.assertIn("holds no date", self.refused(repo, "ask", "P1"))

    def test_r2_files(self):
        repo = self.full()
        before = snapshot(repo)
        asked, _err = self.asked()
        self.assertIn("Preference", [q.get("header") for q in asked])
        after = snapshot(repo)
        changed = {os.path.relpath(p, repo) for p in set(before) | set(after)
                   if before.get(p) != after.get(p)}
        self.assertLessEqual(changed, {"OPEN-QUESTIONS.md"})
        for name in ("DECISIONS.md", os.path.join("preferences", "log.jsonl"),
                     "PREFERENCES.md"):
            path = os.path.join(repo, name)
            self.assertEqual(after[path], before[path], name)

    def test_r2_format1_refuses_p(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(repo)
        self.ok("init")
        self.assertIn("only a format-2 ledger holds", self.refused(repo, "ask", "P1"))


PREFIXES = ("agentik-decisions ", "agentik decisions ")
REWORDED = "`spoold` keeps its state in plain files, even over a database. It yields for a cache."
# R3 to R5: each command line a skill names, as written, and the argv it runs as against
# the fixture, its placeholders filled in
COMMANDS = {
    "ask": [
        ("agentik-decisions prefer confirm P<n> --source S",
         ["prefer", "confirm", "P1", "--source", "question 20"]),
        ("agentik-decisions prefs --drawn P<n>", ["prefs", "--drawn", "P1"]),
        ("agentik-decisions answer N --pick L --source S --no-entry",
         ["answer", "{N}", "--pick", "Admin socket", "--source", "the owner's word",
          "--no-entry"]),
        ('agentik-decisions prefer add --section S --title T --text X --source "question N"',
         ["prefer", "add", "--section", STATE, "--title", "Logs as lines", "--text",
          "a log is lines, even over a database", "--source", "question {N}"]),
        ('prefer reword P<n> --text X --source "question N"',
         ["prefer", "reword", "P1", "--text", REWORDED, "--source", "question {N}"]),
        ('prefer reverse P<n> --title T --text X --source "question N"',
         ["prefer", "reverse", "P2", "--title", "A file before flags", "--text",
          "a file, even over flags", "--source", "question {N}"]),
    ],
    "instruct": [
        ("agentik decisions prefs", ["prefs"]),
        ("agentik decisions prefs --drawn P<n>", ["prefs", "--drawn", "P1"]),
        ("agentik decisions propose --title T --area A --departs-from P<n>",
         ["propose", "--title", "History in SQLite here", "--area", "Queue",
          "--departs-from", "P1"]),
    ],
    "decisions": [
        ("agentik-decisions prefs", ["prefs"]),
        ("agentik-decisions propose --title T --area A --drawn-from P<n>",
         ["propose", "--title", "Queue files", "--area", "Queue", "--drawn-from", "P1"]),
        ("agentik-decisions propose --title T --area A --departs-from P<n>",
         ["propose", "--title", "History in SQLite here", "--area", "Queue",
          "--departs-from", "P1"]),
    ],
}


class Skills(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_ask_commands_run",
             "test_r4_instruct_commands_run",
             "test_r5_decisions_commands_run",
             "test_r6_candidates_read_by_no_verb",)

    def flat(self, name):
        return " ".join(skill(name).split())

    def runs(self, name):
        """Each command line of `name`'s COMMANDS is in the skill as written and exits 0
        against the fixture with one open question, N."""
        self.departed()
        self.ok(*new_argv())
        number = max(b.number for b in questions.parse(
            self.read(os.path.join(self.repo_dir, "OPEN-QUESTIONS.md"))).blocks)
        text = self.flat(name)
        for written, argv in COMMANDS[name]:
            with self.subTest(command=written):
                self.assertIn("`%s`" % written, text)
                self.assertTrue(written.startswith(PREFIXES) or written.split()[0] in
                                ("prefer", "prefs", "propose"), written)
                self.ok(*[part.replace("{N}", str(number)) for part in argv])

    def test_r3_ask_skill(self):
        text = self.flat("ask")
        for needed in ("`agentik-decisions prefer confirm P<n> --source S`", "--no-entry`. "
                       "Then", '--source "question N"', "`Preference` question",
                       "State to the owner the `prefer:` line it prints"):
            self.assertIn(needed, text, needed)

    def test_r3_ask_commands_run(self):
        self.runs("ask")

    def test_r3_front_matter_unchanged(self):
        for name, digest in FRONT.items():
            text = skill(name)
            front = text[:text.index("\n---\n", 4) + 5]
            with self.subTest(skill=name):
                self.assertEqual(hashlib.sha256(front.encode()).hexdigest()[:16], digest)

    def test_r4_instruct_skill(self):
        text = self.flat("instruct")
        for needed in ("`preferences/candidates.md`", "`agentik decisions prefs --drawn P<n>`",
                       "--departs-from P<n>`", "**Make it precise.**",
                       "**It agrees with a preference.**", "**It refines one.**",
                       "**It is new.**", "**It contradicts one.**"):
            self.assertIn(needed, text, needed)
        self.assertNotIn("note it in the session handoff and say so in one line, since no "
                         "verb keeps a preference yet", text)
        self.assertNotIn("is a soft remark: note it in the session handoff", text)
        steps = [text.index(s) for s in ("Make it precise", "It agrees", "It refines",
                                         "**It is new.**", "It contradicts")]
        self.assertEqual(steps, sorted(steps))
        self.assertLess(steps[-1], text.index("1. **One session"))

    def test_r4_instruct_commands_run(self):
        self.runs("instruct")

    def test_r5_decisions_skill(self):
        text = self.flat("decisions")
        for needed in ("## 6. Preferences", "`agentik-decisions prefs` once when a design "
                       "starts, never on every turn", "`drawn-from`", "`departs-from`",
                       "a review cites the ADR, `ADR N`, never the preference",
                       "bind nothing", "put the choice to the owner in the batch"):
            self.assertIn(needed, text, needed)

    def test_r5_decisions_commands_run(self):
        self.runs("decisions")

    def test_r6_candidates_read_by_no_verb(self):
        repo = self.departed()
        self.write(os.path.join(repo, "preferences", "candidates.md"), "not a log line\n")
        self.assertEqual(self.run_cli("prefs", "--lint")[0], 0)
        self.assertIn("Preference", self.ok("ask", "P1"))
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "design", "readme", "source.md"), encoding="utf-8") as handle:
            readme = " ".join(handle.read().split())
        self.assertIn("no verb reads or writes it, and `prefs --lint` does not look at it",
                      readme)
        self.assertIn("`prefer confirm P<n>`", readme)


class ReviewOne(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_b1_confirm_on_the_departures_day_clears_them",
             "test_r1_b1_reword_on_the_departures_day_still_counts",
             "test_r1_n3_confirm_prints_no_paragraph_warning",)

    def test_r1_b1_confirm_on_the_departures_day_clears_them(self):
        # review r1 B1: after a confirm, a departure counts only when dated after it
        repo = self.departed()
        code, out, err = self.confirm("P1", "--source", "question 20", date=LATER)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.ok("prefs", "--departs", "P1"),
                         "prefs: 0 since P1's last change on %s\n" % LATER)
        self.ok(*new_argv())
        self.assertNotIn("Preference", self.ok("ask"))
        self.assertIn("P1 has 0 departures since", self.refused(repo, "ask", "P1"))
        self.draft(14, departing(14, "History in SQLite 14", in_prose_form=in_prose(self)))
        with mock.patch("decisions.common.today_iso", return_value="2099-01-06"):
            self.ok("accept", "14", "--source", "q")
        self.assertEqual(self.ok("prefs", "--departs", "P1"),
                         "ADR 14: History in SQLite 14 (2099-01-06)\n"
                         "prefs: 1 since P1's last change on %s\n" % LATER)

    def test_r1_b1_reword_on_the_departures_day_still_counts(self):
        # d56's rule, on or after, for a last line of any other kind
        self.departed()
        with mock.patch("decisions.common.today_iso", return_value=LATER):
            self.ok("prefer", "reword", "P1", "--text", REWORDED, "--source", "q")
        self.assertEqual(self.ok("prefs", "--departs", "P1"),
                         "ADR 12: History in SQLite 12 (%s)\nADR 13: History in SQLite 13 (%s)\n"
                         "prefs: 2 since P1's last change on %s\n" % (LATER, LATER, LATER))
        self.assertIn("Preference", self.ok("ask", "P1"))

    def test_r1_n3_confirm_prints_no_paragraph_warning(self):
        # review r1 N3: a confirm drafts no wording, so no paragraph warning
        self.departed()
        self.ok("prefer", "add", "--section", STATE, "--title", "Short", "--text",
                "Keep it short.", "--source", "s")
        for extra in ([], ["--preview"]):
            with self.subTest(extra=extra):
                code, out, err = self.confirm("P3", "--source", "s", *extra)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("even over", out + err)
                self.assertNotIn("warning", out + err)

    def test_r1_n4_texts_name_the_fifth_kind(self):
        # review r1 N4: the parser's help, DETAIL and the README source on confirm
        from decisions import cli
        import argparse
        verbs = next(a for a in cli.build_parser()._actions
                     if isinstance(a, argparse._SubParsersAction))
        helps = dict((c.dest, c.help) for c in verbs._choices_actions)
        self.assertIn("added, reworded, reversed, retired or confirmed", helps["prefer"])
        code, out, err = self.run_cli("prefer", "--help")
        flat = " ".join((out + err).split())
        self.assertIn("checklist but for retire and confirm", flat)
        self.assertIn("checklist but for retire and confirm", " ".join(
            cli.DETAIL["prefer"].split()))
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "design", "readme", "source.md"), encoding="utf-8") as handle:
            self.assertIn("the checklist but for `retire` and `confirm`", handle.read())

    def test_r1_n5_wording(self):
        # review r1 N5: a remark against a preference always takes the last step, and two
        # preferences that conflict in a design go to the owner
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        instruct, decided = " ".join(skill("instruct").split()), " ".join(
            skill("decisions").split())
        self.assertNotIn("stop at the first that applies", instruct)
        self.assertIn("A remark that goes against a preference in force always takes the last "
                      "step, and **It is new** covers only a remark that agrees with, refines "
                      "and contradicts no preference", instruct)
        self.assertNotIn("pull a design", decided)
        self.assertIn("When two preferences conflict in a design", decided)
        with open(os.path.join(root, "design", "d44-decision-records.md"),
                  encoding="utf-8") as handle:
            design = handle.read()
        self.assertNotIn("pull a design in different directions", design)
        self.assertIn("Where two preferences conflict in a design, whichever files", design)
