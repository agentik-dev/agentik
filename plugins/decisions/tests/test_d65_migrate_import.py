"""d65 (design/packets/d65-migrate-import.md): `migrate --import`, a format-1 ledger made a
format-2 one in one write. Fixture L is d64's ledger with a question file whose block 7 is
whole; fixture M adds a CLAUDE.md block and a front matter `branch: trunk`. The project is
the made-up spool daemon `spoold`. Rows r1 to r8 are the packet's."""

import hashlib
import json
import os
import shutil
from unittest import mock

from decisions import adr, adrlog, migrate, questions, render
from decisions.common import Refusal
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import in_prose
from tests.test_d64_migrate_plan import (E1, E2, E3, E6, BULLET, LEDGER, Base as D64Base,
                                         QUESTIONS as BROKEN, git)

ANSWERED = ("- 8. Queue size: ten (2026-01-07; the owner)",
            "- Printer count: one (2026-01-08; the owner)")
BLOCK7 = "\n".join([
    "## 7. Retry count", "",
    "**Where things stand.** A failed job is retried once.", "",
    "**The choice.** How many times a failed job is retried.", "",
    "**What each answer sets in motion.**", "",
    "- **Once (Recommended).** The daemon retries a job once.",
    "- **Twice.** The daemon retries a job twice.", "",
    "**Recommendation.** Once, since a second retry rarely helps.", "",
    "**Your answer:**", ""])
HEAD = "# Decisions for the owner\n\n"
QUESTIONS = HEAD + BLOCK7 + "\n## Answered\n\n" + "\n".join(ANSWERED) + "\n"
DRAFT = ("---\nadr: 9\ntitle: Limits as set\nstatus: proposed\narea: Build\ndate: 2026-12-01\n"
         "---\n# ADR 9: Limits as set\n\n## Context\nThe limits move to a file.\n\n"
         "## Decision\n%s\n\n## Consequences\n")
REWORDS = "- 9.1 `spoold` MUST read its three limits from `spoold.conf`. (rewords 2.0)"


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def as_n0(folder):
    """The folder `migrate --import` wrote, rewritten as the import before a3 wrote it (a3 F1): each
    ADR imported in prose holds one statement `N.0`, `status: imported`, and its import line
    adds `N.0`. `render` then writes the views."""
    path = os.path.join(folder, adrlog.LOG)
    events = adrlog.read(path)
    for event in events:
        if event["event"] != "import":
            continue
        number = event["adr"]
        name = next(n for n in sorted(os.listdir(folder)) if n.startswith("%04d-" % number))
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            text = handle.read()
        parsed = adr.parse(text)
        if not parsed.prose:
            continue
        text = text.replace("\nstatus: accepted\n", "\nstatus: imported\n", 1).replace(
            "\n## Decision\n%s\n" % parsed.prose,
            "\n## Decision\n- %d.0 %s\n" % (number, parsed.prose), 1)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)
        event["digest"], event["adds"] = adr.digest(text), ["%d.0" % number]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("".join(adrlog.line(e) + "\n" for e in events))

class Base(D64Base):

    def build(self, text=LEDGER, questions=QUESTIONS, name="spoold", claude=False):
        """Fixture L; with `claude`, a CLAUDE.md beside it that holds the block's markers, so
        `render --check` has a block to check."""
        repo = super().build(text, questions, name)
        if claude:
            self.write("CLAUDE.md", "# spoold\n\n%s\n%s\n" % (render.BEGIN, render.END))
        return repo

    def path(self, *parts):
        return os.path.join(self.repo, *parts)

    def read(self, *parts):
        with open(self.path(*parts), "rb") as handle:
            return handle.read()

    def imported_prose(self, *argv):
        """`migrate --import` as it writes the folder: each entry in force an ADR in prose."""
        code, out, err = self.run_cli("migrate", "--import", *argv)
        self.assertEqual(code, 0, out + err)
        return out

    def imported(self, *argv):
        """a3 F1: the import as written before a3, each entry in force an ADR with one
        statement `N.0`, for the modules that read such an import; `render` then writes the
        views, as the import did."""
        out = self.imported_prose(*argv)
        if "--preview" not in argv:
            if not in_prose(self):         # c2 R1: a test in prose keeps the prose import
                as_n0(self.path("decisions"))
            into = list(argv[argv.index("--into"):][:2]) if "--into" in argv else []
            code, said, err = self.run_cli("render", *into)
            self.assertEqual(code, 0, said + err)
        return out

    # c2 R3: the operation form under its explicit name; `imported_prose` is the prose form,
    # and `imported` keeps the `N.0` form while a statement test reads it
    imported_n0 = imported

    def adr_file(self, number):
        folder = self.path("decisions")
        name = next(n for n in sorted(os.listdir(folder)) if n.startswith("%04d-" % number))
        return self.read("decisions", name).decode("utf-8")

    def log(self):
        return [json.loads(line) for line in self.read("decisions", "log.jsonl").splitlines()]

    def check(self, code=0):
        found, out, err = self.run_cli("render", "--check")
        self.assertEqual(found, code, out + err)
        return out.splitlines()


class Statements(Base):
    """R3: statement N.0."""

class Verb(Base):
    """R1: the verb, where it runs and what it refuses."""

    def test_r1_preview_writes_nothing(self):
        self.build()
        before = snapshot(self.repo)
        code, out, err = self.run_cli("migrate", "--import", "--preview")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out.splitlines()[0], "Imported 4 entries as ADRs 1, 2, 3, 4; 1 "
                         "superseded; archive DECISIONS.md, answered.md; next free number 9")
        self.assertEqual(snapshot(self.repo), before)
        self.assertFalse(os.path.exists(self.path("decisions")))

    def test_r1_main_tree_linked_worktree_and_outside_git(self):
        self.build()
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "other", linked)
        copy = os.path.join(self.tmp, "outside", "spoold")
        shutil.copytree(self.repo, copy, ignore=shutil.ignore_patterns(".git"))
        out = self.imported_prose()
        self.assertTrue(out.splitlines()[0].startswith("Imported 4 entries"))
        for where in (linked, copy):
            os.chdir(where)
            found, out, err = self.run_cli("--ledger", "DECISIONS.md", "migrate", "--import")
            self.assertEqual(found, 0, out + err)
            self.assertTrue(os.path.isfile(os.path.join(where, "decisions", "log.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(copy, ".gitattributes")))

    def test_r1_a_format_2_ledger_is_refused(self):
        self.build(questions=None)
        os.remove(self.path("DECISIONS.md"))
        self.assertEqual(self.run_cli("init", "--format", "2")[0], 0)
        self.assertIn("already format 2", self.refused("migrate", "--import"))

    def test_r1_a_number_given_twice_names_the_plan(self):
        self.build(LEDGER.replace(E3, E3 + "\n\n" + E1))
        said = self.refused("migrate", "--import")
        self.assertIn("migrate --plan", said)
        self.assertIn("repeats the number", said)

    def test_r1_a_question_file_with_problems_beside_the_ledger(self):
        self.build(questions=BROKEN)
        said = self.refused("migrate", "--import")
        self.assertIn("render --lint", said)
        self.assertIn("question 7", said)

    def test_r1_a_question_file_with_problems_in_a_records_folder(self):
        self.build(questions=None)
        records = os.path.join(self.tmp, "records", "spoold")
        os.makedirs(records)
        with open(os.path.join(records, "OPEN-QUESTIONS.md"), "w", encoding="utf-8") as handle:
            handle.write(BROKEN)
        git(self.repo, "config", "agentik.records", records)
        before = snapshot(records)
        said = self.refused("migrate", "--import")
        self.assertIn("render --lint", said)
        self.assertEqual(snapshot(records), before)

    def test_r1_a_decisions_folder_present(self):
        self.build()
        os.mkdir(self.path("decisions"))
        self.write(os.path.join("decisions", "x.md"), "x\n")
        self.assertIn("decisions/", self.refused("migrate", "--import"))
        self.assertEqual(os.listdir(self.path("decisions")), ["x.md"])

    def test_r1_a_tail_with_no_date(self):
        self.build(LEDGER.replace("(2026-01-04; the owner)", "(the owner)"))
        self.assertIn("date", self.refused("migrate", "--import"))

    def test_r1_both_plan_and_import(self):
        self.build()
        said = self.refused("migrate", "--plan", "--import")
        self.assertIn("not allowed with", said)


class Files(Base):
    """R2: an imported entry's file."""

    def test_r2_entry_2(self):
        self.build()
        self.imported_prose()
        text = self.adr_file(2)
        parsed = adr.parse(text)
        self.assertEqual((parsed.status, parsed.area, parsed.date, parsed.keys["source"]),
                         ("accepted", "Build", "2026-01-03", "the owner; amended 2026-02-01, "
                          "the review; amended 2026-03-01, the owner"))
        tail = E2[E2.rindex(" (") + 1:]
        self.assertEqual(parsed.sections["Context"], tail)
        paragraph = E2[len("2. **Three limits.** "):E2.rindex(" (")]
        self.assertEqual(parsed.prose, paragraph)
        self.assertIn("\n## Decision\n%s\n" % paragraph, text)
        self.assertTrue(os.path.isfile(self.path("decisions", "0002-three-limits.md")))

    def test_r2_a_paragraph_that_ends_in_replaces_and_one_that_holds_bold(self):
        odd = ("5. **Odd one.** The daemon keeps a **bold** word. (2026-01-09; the owner)",
               "9. **Odd two.** The daemon keeps this (replaces 3.1) (2026-01-10; the owner)")
        self.build(LEDGER.replace(E3, E3 + "\n\n" + odd[1]).replace(
            "\n" + E1 + "\n", "\n" + E1 + "\n\n" + odd[0].replace("5.", "10.", 1) + "\n"))
        self.imported_prose()
        self.assertEqual(adr.parse(self.adr_file(10)).prose,
                         "The daemon keeps a **bold** word.")
        nine = adr.parse(self.adr_file(9))
        self.assertEqual((nine.prose, nine.sections["Context"]),
                         ("The daemon keeps this (replaces 3.1)",
                          "(2026-01-10; the owner)"))

    def test_r2_an_empty_source_is_left_out(self):
        from decisions import ledger
        entry = ledger.parse("## In force\n\n### Build\n\n1. **One.** A rule. (2026-01-10)\n"
                             ).entries[0]
        parsed = adr.parse(migrate.entry_text(entry, "2026-12-09"))
        self.assertEqual((parsed.date, parsed.prose), ("2026-01-10", "A rule."))
        self.assertNotIn("source", parsed.keys)


class Superseded(Base):
    """R4: a numbered Superseded line's file, and the archive."""

    def test_r4_adr_6_and_what_has_no_file(self):
        self.build()
        self.imported_prose()
        six = adr.parse(self.adr_file(6))
        self.assertEqual((six.status, six.area, six.title, six.date,
                          six.sections["Context"], six.sections["Decision"]),
                         ("superseded", "Superseded", "Old queue", "2026-01-02", E6, ""))
        names = sorted(n for n in os.listdir(self.path("decisions")) if n.endswith(".md"))
        self.assertEqual([int(n[:4]) for n in names], [1, 2, 3, 4, 6])
        for name in names:
            self.assertNotIn(BULLET[2:], self.read("decisions", name).decode("utf-8"))
        self.assertEqual(self.read("decisions", "archive", "DECISIONS.md"),
                         LEDGER.encode("utf-8"))

    def test_r4_the_archive_keeps_crlf_and_a_byte_order_mark(self):
        for name, text in (("crlf", LEDGER.replace("\n", "\r\n")), ("bom", "﻿" + LEDGER)):
            self.build(text, name=name, claude=True)
            self.imported_prose()
            data = self.read("decisions", "archive", "DECISIONS.md")
            self.assertEqual(data, text.encode("utf-8"))
            self.assertEqual(self.log()[0]["archive"]["DECISIONS.md"], sha(data))
            self.check()


class Log(Base):
    """R5: the log and its lint."""

    def test_r5_the_log(self):
        self.build(claude=True)
        self.imported_prose()
        events = self.log()
        archive = {"DECISIONS.md": sha(LEDGER.encode("utf-8")),
                   "answered.md": sha(("\n".join(ANSWERED) + "\n").encode("utf-8"))}
        self.assertEqual(list(events[0]), ["event", "date", "archive", "next"])
        self.assertEqual((events[0]["event"], events[0]["archive"], events[0]["next"]),
                         ("migrate", archive, 9))
        self.assertEqual([(e["event"], e["adr"]) for e in events[1:]],
                         [("import", n) for n in (1, 2, 3, 4, 6)])
        for event in events[1:]:
            self.assertEqual(event["digest"], adr.digest(self.adr_file(event["adr"])))
            self.assertEqual(event["adds"], [])
            self.assertEqual(event["retires"], [])
        self.check()

    def test_r5_a_numbered_line_of_the_legacy_text(self):
        self.build(LEDGER + "\n90. **Old rule.** Kept below the marker.\n")
        self.imported_prose()
        self.assertEqual(self.log()[0]["next"], 91)
        code, out, err = self.run_cli(
            "new", "--title", "Purge age", "--stands", "Jobs stay.", "--choice", "How old?",
            "--option", "Day: one day", "--option", "Week: one week", "--recommend", "Day")
        self.assertEqual(code, 0, out + err)
        self.assertIn("## 91. Purge age", self.read("OPEN-QUESTIONS.md").decode("utf-8"))

    def test_r5_the_lint_after_each_hand_edit(self):
        edits = {
            "edited": lambda: self.append(("decisions", "archive", "DECISIONS.md"), "x\n"),
            "removed": lambda: os.remove(self.path("decisions", "archive", "answered.md")),
            "added": lambda: self.append(("decisions", "archive", "notes.md"), "x\n"),
            "second": lambda: self.append(("decisions", "log.jsonl"), adrlog.line(
                self.log()[0]) + "\n"),
            "status": lambda: self.replace(self.adr_file_name(2), "status: accepted",
                                           "status: superseded"),
        }
        for name, edit in edits.items():
            self.build(name=name, claude=True)
            self.imported_prose()
            self.check()
            edit()
            lines = self.check(1)
            self.assertEqual(len(lines), 1, (name, lines))

    def append(self, parts, text):
        with open(self.path(*parts), "a", encoding="utf-8") as handle:
            handle.write(text)

    def adr_file_name(self, number):
        folder = self.path("decisions")
        return ("decisions", next(n for n in os.listdir(folder) if n.startswith("%04d-" % number)))

    def replace(self, parts, old, new):
        text = self.read(*parts).decode("utf-8")
        with open(self.path(*parts), "w", encoding="utf-8") as handle:
            handle.write(text.replace(old, new, 1))


class Archive(Base):
    """R6: the answered lines, the live view, the block and `.gitattributes`."""

    def test_r6_the_answered_lines_move(self):
        self.build()
        out = self.imported_prose()
        self.assertEqual(self.read("decisions", "archive", "answered.md").decode("utf-8"),
                         "\n".join(ANSWERED) + "\n")
        left = self.read("OPEN-QUESTIONS.md").decode("utf-8")
        for line in ANSWERED:
            self.assertNotIn(line, left)
        self.assertTrue(left.startswith(HEAD + BLOCK7))
        self.assertIn("## Answered", left)
        self.assertEqual(questions.parse(left).problems, [])
        self.assertIn("OPEN-QUESTIONS.md", out)

    def test_r6_a_question_file_outside_the_checkout_is_not_touched(self):
        self.build(questions=None)
        records = os.path.join(self.tmp, "records", "spoold")
        os.makedirs(records)
        with open(os.path.join(records, "OPEN-QUESTIONS.md"), "w", encoding="utf-8") as handle:
            handle.write(QUESTIONS)
        git(self.repo, "config", "agentik.records", records)
        before = snapshot(records)
        out = self.imported_prose()
        self.assertEqual(snapshot(records), before)
        self.assertIn("not touched", out)
        self.assertFalse(os.path.exists(self.path("decisions", "archive", "answered.md")))
        self.assertEqual(list(self.log()[0]["archive"]), ["DECISIONS.md"])

    def test_r6_the_live_view(self):
        self.build(claude=True)
        self.imported_prose()
        view = self.read("DECISIONS.md").decode("utf-8")
        self.assertTrue(view.startswith("---\nformat: 2\n---\n# Decisions\n"))
        self.assertIn("## In force\n\n### Every session\n\n#### ADR 1: Queue first\n\n%s\n"
                      % E1[len("1. **Queue first.** "):E1.rindex(" (")], view)
        self.check()

    def test_r6_fixture_m(self):
        self.build("---\nbranch: trunk\n---\n" + LEDGER, claude=True)
        self.imported_prose()
        view = self.read("DECISIONS.md").decode("utf-8")
        self.assertTrue(view.startswith("---\nbranch: trunk\nformat: 2\n---\n"))
        claude = self.read("CLAUDE.md").decode("utf-8")
        self.assertIn(E1[len("1. **Queue first.** "):E1.rindex(" (")], claude)
        self.check()

    def test_r6_gitattributes_holds_the_union_line_once(self):
        from decisions import format2
        for name, before in (("fresh", None), ("there", format2.UNION + "\n")):
            self.build(name=name)
            if before is not None:
                self.write(".gitattributes", before)
            self.imported_prose()
            lines = self.read(".gitattributes").decode("utf-8").splitlines()
            self.assertEqual(lines.count(format2.UNION), 1, name)


class Check(Base):
    """R7: the check, then one write."""

    def test_unprepared_import_cannot_write(self):
        self.build()
        with mock.patch.object(migrate.ledger, "parse", side_effect=AssertionError):
            plan = migrate.Import(self.path("DECISIONS.md"), self.repo)
        with self.assertRaisesRegex(Refusal, "unverified import"):
            plan.write()

    def test_preview_and_write_both_refuse_failed_verification(self):
        self.build()
        before = snapshot(self.repo)
        for extra in (("--preview",), ()):
            with self.subTest(extra=extra), mock.patch.object(
                    migrate.Import, "lint", return_value=["invalid staged file"]):
                said = self.refused("migrate", "--import", *extra)
                self.assertIn("invalid staged file", said)
                self.assertEqual(snapshot(self.repo), before)

    def test_r7_a_failed_write_leaves_nothing(self):
        self.build()
        before = snapshot(self.repo)

        def fail(texts, as_read=False):
            raise Refusal("x: unwritable: no room")
        with mock.patch.object(migrate, "commit_texts", fail):
            code, out, err = self.run_cli("migrate", "--import")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(snapshot(self.repo), before)
        self.assertFalse(os.path.exists(self.path("decisions")))

    def test_r7_a_failed_check_names_the_entry(self):
        self.build()
        real = migrate.entry_text

        def dropped(entry, date):
            text = real(entry, date)
            return text.replace("printer per job", "printer perjob") if entry.number == 2 \
                else text
        with mock.patch.object(migrate, "entry_text", dropped):
            said = self.refused("migrate", "--import")
        self.assertIn("entry 2", said)
        self.assertFalse(os.path.exists(self.path("decisions")))


class After(Base):
    """R8: the verbs of format 2 on the result."""

    def test_r8_the_verbs_on_the_result(self):
        self.build()
        self.imported_prose()
        for argv in (("show", "2"), ("show", "--area", "Build"), ("log", "2"),
                     ("find", "principles")):  # c1 R1: `trace` and `milestone` leave
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 0, (argv, out, err))
            if argv == ("show", "2"):
                self.assertIn("ADR 2: Three limits (Build; accepted)", out)
                self.assertIn("three limits", out)
            if argv == ("log", "2"):
                self.assertTrue(out.endswith(" import ADR 2 Three limits\n"), out)
        code, out, err = self.run_cli(
            "new", "--title", "Purge age", "--stands", "Jobs stay.", "--choice", "How old?",
            "--option", "Day: one day", "--option", "Week: one week", "--recommend", "Day")
        self.assertEqual(code, 0, out + err)
        self.assertIn("## 9. Purge age", self.read("OPEN-QUESTIONS.md").decode("utf-8"))
        self.assertIn("already format 2", self.refused("migrate", "--plan"))
        self.assertIn("already format 2", self.refused("migrate", "--import"))


class Named(Base):
    """R9: the help, the exits table and the README source name `migrate --import`."""

    def test_r9_the_help_and_the_readme_source(self):
        from decisions import cli
        self.assertIn("--import [--into PATH] [--preview]", cli.DETAIL["migrate"])
        self.assertIn("migrate --import", " ".join(text for _c, text in cli.EXITS["migrate"]))
        code, out, err = self.run_cli("migrate", "--help")
        self.assertEqual(code, 0, err)
        self.assertIn("--import", out + err)
        source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "design", "readme", "source.md")
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        part = text[text.index("\n### Migration\n"):].split("\n", 2)[2].split("\n#", 1)[0]
        for name in ("`migrate --import`", "`N.0`", "`decisions/archive/`", "linked worktree",
                     "commits nothing", "refuses", "`convert`"):
            self.assertIn(name, part)


class Review1(Base):
    """Review 1's fix round: B1, B2 and N1 to N8 of its fix list."""

    def test_b1_a_ledger_that_is_not_utf8(self):
        self.build(questions=None)
        with open(self.path("DECISIONS.md"), "wb") as handle:
            handle.write(LEDGER.encode("utf-8").replace(b"spoold", b"spo\xffld", 1))
        code, out, err = self.run_cli("migrate", "--plan")
        self.assertEqual(code, 2, out + err)
        for argv in (("--import",), ("--import", "--preview")):
            self.assertEqual(self.refused("migrate", *argv), " ".join(err.split()))
        self.assertFalse(os.path.exists(self.path("decisions")))

    def test_b1_a_ledger_that_cannot_be_opened(self):
        self.build(questions=None)
        self.assertIn("NOSUCH.md", self.refused("--ledger", "NOSUCH.md", "migrate", "--import"))
        ledger = self.path("DECISIONS.md")

        def closed(name, *args, **kwargs):
            if os.path.abspath(name) == ledger:
                raise PermissionError(13, "Permission denied", name)
            return real(name, *args, **kwargs)
        real, before = open, snapshot(self.repo)
        for argv in (("--plan",), ("--import",), ("--import", "--preview")):
            with mock.patch("builtins.open", closed):
                code, out, err = self.run_cli("migrate", *argv)
            self.assertEqual((code, out), (2, ""), err)
            self.assertIn("DECISIONS.md: unreadable: ", err)
            self.assertIn("Permission denied", err)
        self.assertEqual(snapshot(self.repo), before)
        self.assertFalse(os.path.exists(self.path("decisions")))

    def test_b2_a_folder_that_cannot_be_made(self):
        for name, which in (("first", ("decisions",)), ("second", ("decisions", "archive"))):
            self.build(name=name)
            before, refused = snapshot(self.repo), self.path(*which)

            def made(place, *args, **kwargs):
                if os.path.abspath(place) == refused:
                    raise PermissionError(13, "Permission denied", place)
                return real(place, *args, **kwargs)
            real = os.mkdir
            with mock.patch.object(migrate.os, "mkdir", made):
                code, out, err = self.run_cli("migrate", "--import")
            self.assertEqual((code, out), (2, ""), err)
            self.assertIn("nothing written", err)
            self.assertIn("%s/ cannot be made" % "/".join(which), err)
            self.assertEqual(snapshot(self.repo), before)
            self.assertFalse(os.path.exists(self.path("decisions")))

    def test_n1_a_question_file_linked_to_a_file_outside(self):
        self.build(questions=None)
        away = os.path.join(self.tmp, "private")
        os.makedirs(away)
        target = os.path.join(away, "OPEN-QUESTIONS.md")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(QUESTIONS)
        os.symlink(target, self.path("OPEN-QUESTIONS.md"))
        before = snapshot(away)
        out = self.imported_prose()
        self.assertEqual(snapshot(away), before)
        self.assertFalse(os.path.exists(self.path("decisions", "archive", "answered.md")))
        self.assertIn("migrate: OPEN-QUESTIONS.md is a link to a file outside the ledger's "
                      "folder and is not touched; its Answered lines stay there",
                      out.splitlines())
        self.assertNotIn("OPEN-QUESTIONS.md", out.splitlines()[-1])
        self.assertEqual(list(self.log()[0]["archive"]), ["DECISIONS.md"])

    def test_n2_into_a_file_with_no_block(self):
        self.build(claude=True)
        self.write("NOTES.md", "# notes\n")
        for name, state in (("NOSUCH.md", "is absent"), ("NOTES.md", "holds no generated block")):
            for argv in ((), ("--preview",)):
                said = self.refused("migrate", "--import", "--into", name, *argv)
                self.assertIn("migrate: %s %s, and migrate only rewrites a block that is "
                              "there; nothing written; " % (name, state), said)
        self.assertFalse(os.path.exists(self.path("decisions")))
        self.write("NOTES.md", "# notes\n\n%s\n%s\n" % (render.BEGIN, render.END))
        out = self.imported_prose("--into", "NOTES.md")
        self.assertIn(E1[len("1. **Queue first.** "):E1.rindex(" (")],
                      self.read("NOTES.md").decode("utf-8"))
        self.assertIn("NOTES.md", out.splitlines()[-2])
        self.write("OTHER.md", "# other\n")
        for name in ("NOSUCH.md", "OTHER.md"):
            self.assertEqual(self.run_cli("render", "--into", name)[0], 2, name)

    def test_n4_the_last_line_names_every_path_written(self):
        import subprocess
        self.build("---\nbranch: trunk\n---\n" + LEDGER, claude=True)
        out = self.imported_prose()
        found = subprocess.run(["git", "-C", self.repo, "status", "--porcelain", "-uall"],
                               capture_output=True, text=True, check=True)
        changed = sorted(line[3:] for line in found.stdout.splitlines())
        self.assertIn(".claude/edit-gates", changed)
        last = out.splitlines()[-2]
        self.assertTrue(last.startswith("migrate: commits nothing; commit "), last)
        named = last[len("migrate: commits nothing; commit "):-len(" in one commit")].split(", ")
        self.assertEqual([p for p in changed if not any(
            p == n or (n.endswith("/") and p.startswith(n)) for n in named)], [])

    TREE_LINE = ("migrate: the import does not write the tree's file; `agentik decisions render "
                 "--scope tree` writes it")

    def test_n5_a_ledger_with_the_tree_area(self):
        self.build(name="plain")
        self.assertNotIn(self.TREE_LINE, self.imported_prose().splitlines())
        self.build("# D\n\n## In force\n\n### Every session\n\n1. **One.** A rule. (2026-01-09; "
                   "the owner)\n\n### Every session of the tree\n\n2. **Two.** B rule. "
                   "(2026-01-09; the owner)\n", questions=None, name="hq")
        lines = self.imported_prose().splitlines()
        self.assertEqual(lines[-3], self.TREE_LINE)
        self.assertEqual(lines.count(self.TREE_LINE), 1)

    def test_n6_an_import_line_with_no_migrate_line(self):
        self.build(claude=True)
        self.imported_prose()
        lines = self.read("decisions", "log.jsonl").decode("utf-8").splitlines(keepends=True)
        with open(self.path("decisions", "log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("".join(lines[1:]))
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1, out + err)
        said = "log.jsonl:1: an import line in a log with no migrate line"
        self.assertEqual((out + err).count(said), 1, out + err)
        self.assertEqual(adrlog.lint(self.path("decisions")), [said])

    def test_n7_a_dot_file_in_the_archive(self):
        self.build(claude=True)
        self.imported_prose()
        with open(self.path("decisions", "archive", ".DS_Store"), "wb") as handle:
            handle.write(b"\0")
        self.check()
        self.assertEqual(adrlog.lint(self.path("decisions")), [])
        with open(self.path("decisions", "archive", "notes.md"), "wb") as handle:
            handle.write(b"notes\n")
        self.assertEqual(adrlog.lint(self.path("decisions")), [
            "log.jsonl:1: archive/notes.md is a file the migrate line does not name"])

    def test_n8_refusals_that_name_the_entry_and_the_path(self):
        from decisions import ledger
        # (a) an ADR that does not parse names the entry and its line in the ledger
        text = LEDGER.replace("(2026-01-04; the owner)", "(2026-02-30; the owner)")
        entry = next(e for e in ledger.parse(text, "DECISIONS.md").entries
                     if "2026-02-30" in e.text)
        self.build(text, name="date")
        for argv in ((), ("--preview",)):
            said = self.refused("migrate", "--import", *argv)
            self.assertIn("migrate: DECISIONS.md:%d: entry %d: its ADR does not parse: "
                          % (entry.line, entry.number), said)
            self.assertIn("2026-02-30", said)
        # (b) an entry numbered 0
        self.build("# D\n\n## In force\n\n### Build\n\n0. **Zero.** A rule. (2026-01-09; the "
                   "owner)\n", questions=None, name="zero")
        self.assertIn("migrate: DECISIONS.md:7: entry 0: an ADR's number counts from 1; "
                      "nothing written", self.refused("migrate", "--import"))
        # (c) no entry in force
        self.build("# D\n\n## In force\n\n## Superseded\n\n2. **Old.** replaced by entry 1, "
                   "2026-01-02.\n", questions=None, name="none")
        self.assertEqual(self.imported_prose("--preview").splitlines()[0], "Imported 0 entries; 1 "
                         "superseded; archive DECISIONS.md; next free number 3")
        # (d) a question file that cannot be read
        self.build(name="asked")
        with open(self.path("OPEN-QUESTIONS.md"), "wb") as handle:
            handle.write(QUESTIONS.encode("utf-8").replace(b"Retry", b"R\xfftry", 1))
        said = self.refused("migrate", "--import")
        self.assertIn("migrate: OPEN-QUESTIONS.md: unreadable: 'utf-8' codec can't decode", said)
        self.assertEqual(said.count("OPEN-QUESTIONS.md"), 1, said)
        self.assertNotIn(":0:", said)
