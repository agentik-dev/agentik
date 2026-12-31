"""d55 (design/packets/d55-preferences-verbs.md): `prefer` and `prefs` on a format-2 ledger,
and I6 in `render`. The fixture is d48's: a temp git repo made by `git init` and
`init --format 2`, and the two preferences of the design's example for `spoold`, a made-up
print-queue daemon, in the section `State and moving parts`. Rows r1 to r5 are the
packet's rulings."""

import os
from unittest import mock

from decisions import preferences
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import TODAY, Base, git
from tests.test_d50_preferences_log import DESIGN_LINE, P1_TEXT, P2_TEXT, REVERSED, \
    REVERSED_TITLE, REWORDED, STATE

P1_TITLE = "Files before a service"
P2_TITLE = "Flags before a configuration language"


def add_argv(title=P1_TITLE, text=P1_TEXT, source="survey item 1", section=STATE, extra=()):
    return ["prefer", "add", "--section", section, "--title", title, "--text", text,
            "--source", source] + list(extra)


P2_ADD = add_argv(P2_TITLE, P2_TEXT, "survey item 2")
# b3 R1: the line the first `prefer` prints for the two preference files beside the ledger
PREFS_GATED = ("prefer: PREFERENCES.md and preferences/log.jsonl are now on the edit-gates "
               "list .claude/edit-gates: a session changes them through /decisions:instruct, "
               "never by its own edit; deleting a file's line there lifts the gate\n")


class Fixture(Base):

    def made(self):
        repo = self.repo(drafts={})
        self.target = os.path.join(repo, "PREFERENCES.md")
        self.log_path = os.path.join(repo, "preferences", "log.jsonl")
        return repo

    def both(self, repo):
        self.ok(*add_argv())
        self.ok(*P2_ADD)

    def events(self):
        return preferences.read(self.log_path)

    def lines(self):
        return self.read(self.log_path).splitlines()

    def rendered(self):
        """The file equals its render from the log (I6)."""
        self.assertEqual(self.read(self.target), preferences.render(self.events()))


class UnreadableView(Fixture):
    def test_invalid_utf8_is_a_lint_problem(self):
        self.made()
        self.ok(*add_argv())
        with open(self.target, "wb") as handle:
            handle.write(b"bad\xff")
        for argv in (("prefs", "--lint"), ("render", "--check"), ("render", "--lint")):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 1, out + err)
                self.assertIn("PREFERENCES.md: not UTF-8 at byte 4", out + err)

    def test_view_read_denied(self):
        self.made()
        self.ok(*add_argv())
        with mock.patch("decisions.format2_prefs.open", create=True,
                        side_effect=PermissionError("denied")):
            code, out, err = self.run_cli("prefs", "--lint")
        self.assertEqual(code, 1, out + err)
        self.assertIn("PREFERENCES.md: unreadable", out + err)


class Add(Fixture):

    def test_r2_add_the_designs_line(self):
        repo = self.made()
        code, out, err = self.run_cli(*add_argv(text="`spoold` keeps its state in plain "
                                                "files …"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.read(self.log_path),
                         DESIGN_LINE.replace("2027-01-10", TODAY) + "\n")
        self.rendered()
        self.assertIn("prefer: warning: P1 lacks the words \"even over\"", err)
        self.assertTrue(os.path.isfile(os.path.join(repo, "PREFERENCES.md")))

    def test_r2_add_two(self):
        repo = self.made()
        code, out, err = self.run_cli(*add_argv())
        self.assertEqual((code, err), (0, ""), out + err)
        # b3 R1: the first add lists the two preference files on the edit-gates list
        self.assertEqual(out, "prefer: P1 add, %s; PREFERENCES.md %d B\n%s"
                         % (P1_TITLE, os.path.getsize(self.target), PREFS_GATED))
        out = self.ok(*P2_ADD)
        self.assertTrue(out.startswith("prefer: P2 add, %s; PREFERENCES.md " % P2_TITLE), out)
        self.assertEqual([e["id"] for e in self.events()], ["P1", "P2"])
        self.assertEqual(self.events()[1]["source"], "survey item 2")
        self.rendered()
        # both files are in the question file's folder, beside the ledger here
        self.assertEqual(os.path.dirname(self.target), repo)
        self.assertEqual(os.path.dirname(os.path.dirname(self.log_path)), repo)
        self.assertIn("**P2. %s.** %s\n" % (P2_TITLE, P2_TEXT), self.read(self.target))


class Kinds(Fixture):

    def step(self, *argv):
        before = len(self.lines())
        out = self.ok(*argv)
        self.assertEqual(len(self.lines()), before + 1)
        self.rendered()
        return out

    def test_r2_kinds(self):
        repo = self.made()
        self.both(repo)
        out = self.step("prefer", "reword", "P1", "--text", REWORDED, "--source", "question 3")
        self.assertEqual(out, "prefer: P1 reword, %s; PREFERENCES.md %d B\n"
                         % (P1_TITLE, os.path.getsize(self.target)))
        self.assertIn(REWORDED, self.read(self.target))
        self.step("prefer", "reword", "P2", "--section", "Interfaces", "--source", "question 4")
        self.assertIn("## Interfaces\n\n**P2. ", self.read(self.target))
        out = self.step("prefer", "reverse", "P2", "--title", REVERSED_TITLE, "--text",
                        REVERSED, "--source", "question 5")
        self.assertTrue(out.startswith("prefer: P2 reverse, %s;" % REVERSED_TITLE), out)
        out = self.step("prefer", "retire", "P2", "--source", "question 6")
        self.assertTrue(out.startswith("prefer: P2 retire, %s;" % REVERSED_TITLE), out)
        self.assertNotIn("**P2.", self.read(self.target))
        self.assertNotIn("## Interfaces", self.read(self.target))
        out = self.step(*add_argv("Third", "One log, even over two. It yields at none."))
        self.assertTrue(out.startswith("prefer: P3 add, Third;"), out)
        self.assertEqual([e["kind"] for e in self.events()],
                         ["add", "add", "reword", "reword", "reverse", "retire", "add"])
        self.assertTrue(all(e["date"] == TODAY for e in self.events()))


class Refuse(Fixture):

    def test_r2_refuse(self):
        repo = self.made()
        self.both(repo)
        cases = [
            (["prefer", "reword", "P9", "--text", "a even over b", "--source", "s"],
             "P9 is not in force"),
            (add_argv(text="`spoold` MUST keep files, even over a database."), "MUST"),
            (add_argv(extra=["--replaces", "P4"]), "replaces 'P4'"),
            (add_argv(source=""), "--source"),
            (add_argv(source="  "), "--source"),
            (["prefer", "reword", "P1", "--source", "s"], "one of section, title and text"),
            (["prefer", "add", "--title", "T", "--text", "a even over b", "--source", "s"],
             "lacks section"),
            (["prefer", "add", "P3"] + add_argv()[2:], "issues the identifier"),
            (["prefer", "reverse", "P1", "--section", "S", "--title", "T", "--text", "x",
              "--source", "s"], "takes no --section"),
            (["prefer", "retire", "P1", "--text", "x", "--source", "s"], "takes no --text"),
            (["prefer", "retire", "--source", "s"], "names the preference"),
            (["prefer", "reword", "P1", "--title", "", "--source", "s"], "--title"),
            (["prefer", "add", "P0", "--source", "s"], "issues the identifier"),
            (["prefer", "retire", "P0", "--source", "s"], "P0 is not an identifier"),
        ]
        for argv, words in cases:
            with self.subTest(argv=argv):
                self.assertIn(words, self.refused(repo, *argv))
        code, out, err = self.run_cli("prefer", "retire", "P1")
        self.assertEqual(code, 2, out + err)

    def test_r2_refuse_a_log_holding_a_refused_event(self):
        repo = self.made()
        self.both(repo)
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(self.lines()[1].replace('"P2"', '"P1"') + "\n")
        said = self.refused(repo, *add_argv("Third", "a even over b"))
        self.assertIn("The log line 3 (P1, add) would have been refused", said)
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write("not json\n")
        said = self.refused(repo, *add_argv("Third", "a even over b"))
        self.assertIn("log.jsonl:4: not JSON", said)

    def test_r2_refuse_without_even_over_writes_and_warns(self):
        self.made()
        code, out, err = self.run_cli(*add_argv(text="`spoold` stays simple."))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "prefer: warning: P1 lacks the words \"even over\", so it names "
                         "no choice it is preferred over.\n")
        self.assertEqual(len(self.lines()), 1)

    def test_r2_refuse_the_count_at_its_bound(self):
        # the count warning: none at 15 in force, one at the sixteenth
        self.made()
        for n in range(1, 16):
            code, out, err = self.run_cli(*add_argv("T%d" % n, "a even over b", "s"))
            self.assertEqual((code, err), (0, ""), (n, out, err))
        code, out, err = self.run_cli(*add_argv("T16", "a even over b", "s"))
        self.assertEqual(err, "prefer: warning: 16 preferences are in force, past 15: merge "
                         "or retire one.\n")
        self.assertTrue(out.startswith("prefer: P16 add"), out)

    def test_r2_a_log_lacking_its_last_newline(self):
        self.made()
        self.ok(*add_argv())
        with open(self.log_path, "rb+") as handle:
            handle.seek(-1, os.SEEK_END)
            handle.truncate()
        self.ok(*P2_ADD)
        self.assertEqual([e["id"] for e in self.events()], ["P1", "P2"])
        self.assertTrue(self.read(self.log_path).endswith("}\n"))
        self.rendered()


class Atomic(Fixture):

    def failing_at(self, step):
        real, calls = os.replace, []

        def replace(src, dst):
            calls.append(dst)
            if len(calls) == step:
                raise OSError(28, "No space left on device")
            return real(src, dst)
        return replace

    def test_r2_atomic(self):
        for existing in (False, True):
            for step in (1, 2):
                with self.subTest(existing=existing, step=step):
                    repo = self.made()
                    if existing:
                        self.ok(*add_argv())
                    before = snapshot(repo)
                    with mock.patch("os.replace", side_effect=self.failing_at(step)):
                        code, out, err = self.run_cli(*P2_ADD)
                    self.assertEqual(code, 2, out + err)
                    self.assertIn("unwritable", out + err)
                    self.assertEqual(snapshot(repo), before)
                    self.assertEqual(os.path.isdir(os.path.dirname(self.log_path)), existing)
                    os.chdir(self.tmp)
                    os.rename(repo, repo + "-%d-%d" % (existing, step))


CHECKLIST = ("A preference holds:\n"
             "  1. the choice, as \"X even over Y\", where Y is what a reasonable designer "
             "would pick\n"
             "  2. the reason\n"
             "  3. where it applies\n"
             "  4. where it yields, as a concrete case\n")


class Preview(Fixture):

    def previewed(self, repo, *argv):
        """`argv --preview`'s output, exit 0, every file byte-identical."""
        before = snapshot(repo)
        out = self.ok(*(list(argv) + ["--preview"]))
        self.assertEqual(snapshot(repo), before)
        return out

    def test_r3_add_of_p1(self):
        repo = self.made()
        out = self.previewed(repo, *add_argv())
        event = {"event": "prefer", "id": "P1", "kind": "add", "date": TODAY, "section": STATE,
                 "title": P1_TITLE, "text": P1_TEXT, "source": "survey item 1"}
        head = preferences.line(event) + "\n" + CHECKLIST
        self.assertTrue(out.startswith(head + "--- PREFERENCES.md\n+++ PREFERENCES.md "
                                       "(rendered)\n@@ -0,0 +1,"), out)
        body = [row[1:] for row in out[len(head):].splitlines(keepends=True)[3:]]
        self.assertEqual("".join(body), preferences.render([event]))
        self.assertFalse(os.path.exists(self.target))
        self.assertFalse(os.path.exists(os.path.dirname(self.log_path)))

    def test_r3_each_kind(self):
        repo = self.made()
        self.both(repo)
        kinds = [
            ["prefer", "reword", "P1", "--text", "Files, even over a service.", "--source",
             "q"],
            ["prefer", "reverse", "P2", "--title", REVERSED_TITLE, "--text", "No choice.",
             "--source", "q"],
            ["prefer", "retire", "P2", "--source", "q"],
            add_argv("Third", "a even over b"),
        ]
        for argv in kinds:
            with self.subTest(argv=argv):
                out = self.previewed(repo, *argv)
                rows = out.splitlines(keepends=True)
                self.assertEqual(rows[0][0], "{")
                kind = argv[1]
                if kind == "retire":
                    self.assertNotIn("A preference holds:", out)
                    self.assertEqual(rows[1], "--- PREFERENCES.md\n")
                    self.assertIn("-**P2. %s.**" % P2_TITLE, out)
                else:
                    self.assertEqual("".join(rows[1:6]), CHECKLIST)
                    at = 6
                    if kind == "reverse":
                        self.assertEqual(rows[6], "prefer: warning: P2 lacks the words "
                                         "\"even over\", so it names no choice it is "
                                         "preferred over.\n")
                        at = 7
                    self.assertEqual(rows[at], "--- PREFERENCES.md\n")
                    self.assertIn("\n+**", out)

    def test_r3_a_refusal_exits_2(self):
        repo = self.made()
        said = self.refused(repo, *add_argv(text="It MUST be files, even over a database.",
                                            extra=["--preview"]))
        self.assertIn("MUST in capitals", said)


class Prefs(Fixture):

    def test_r4_prefs(self):
        repo = self.made()
        self.assertEqual(self.ok("prefs"), "prefs: no preferences beside this ledger\n")
        self.both(repo)
        both = ("P1 %s (%s)\n%s\n\nP2 %s (%s)\n%s\n"
                % (P1_TITLE, STATE, P1_TEXT, P2_TITLE, STATE, P2_TEXT))
        # s4a R4: a `repo:` line for the repo's file, which holds a preference
        head, rest = self.ok("prefs").split("\n", 1)
        self.assertTrue(head.startswith("repo: ") and head.endswith("/DECISIONS.md"), head)
        self.assertEqual(rest, both)
        self.assertEqual(self.ok("prefs", "P2"), "P2 %s (%s)\n%s\n" % (P2_TITLE, STATE, P2_TEXT))
        self.assertEqual(self.ok("prefs", "P2", "P1"), both)
        self.assertIn("P9 is not in force", self.refused(repo, "prefs", "P9"))
        self.assertIn("P8, P9 are not in force", self.refused(repo, "prefs", "P1", "P8", "P9"))
        self.ok("prefer", "retire", "P1", "--source", "q")
        self.assertIn("P1 is not in force", self.refused(repo, "prefs", "P1"))
        self.ok("prefer", "retire", "P2", "--source", "q")
        self.assertEqual(self.ok("prefs"), "prefs: no preference in force beside this ledger\n")

    def test_r4_order_is_the_files(self):
        repo = self.made()
        self.both(repo)
        self.ok("prefer", "reword", "P1", "--section", "Interfaces", "--source", "q")
        out = self.ok("prefs")
        # s4a R4: the `repo:` line first
        self.assertTrue(out.startswith("repo: "), out)
        self.assertTrue(out.split("\n", 1)[1].startswith("P2 %s (%s)\n" % (P2_TITLE, STATE)),
                        out)
        self.assertIn("\n\nP1 %s (Interfaces)\n" % P1_TITLE, out)

    def lint(self):
        return self.run_cli("prefs", "--lint")

    def test_r4_lint(self):
        repo = self.made()
        self.assertEqual(self.lint(), (0, "", ""))
        self.both(repo)
        self.assertEqual(self.lint(), (0, "", ""))
        text = self.read(self.target)
        self.write(self.target, text.replace("at once.", "at once, or twice."))
        code, out, err = self.lint()
        self.assertEqual(code, 1, out + err)
        line = text.splitlines().index(next(r for r in text.splitlines() if "at once." in r))
        self.assertEqual(out, "PREFERENCES.md differs from its render from the log at line %d, "
                         "and the next render overwrites a hand edit.\n" % (line + 1))
        os.remove(self.target)
        code, out, err = self.lint()
        self.assertEqual(code, 1, out + err)
        self.assertIn("at line 1,", out)
        os.remove(self.log_path)
        self.assertEqual(self.lint(), (0, "", ""))
        self.write(self.target, text)
        self.assertEqual(self.lint(), (1, "PREFERENCES.md: no preferences/log.jsonl beside it; "
                                          "the file is generated from that log\n", ""))
        self.assertIn("takes no P<n>", self.refused(repo, "prefs", "--lint", "P1"))

    def test_r4_lint_warns_on_stderr(self):
        self.made()
        self.ok(*add_argv(text="`spoold` stays simple."))
        code, out, err = self.lint()
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(err, "prefs: warning: P1 lacks the words \"even over\", so it names no "
                         "choice it is preferred over.\n")

    def test_r4_an_unreadable_log(self):
        repo = self.made()
        self.both(repo)
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write("[1]\n")
        for argv in (["prefs"], ["prefs", "P1"]):
            with self.subTest(argv=argv):
                self.assertIn("log.jsonl:3: not a JSON object", self.refused(repo, *argv))
        # s4f2 review r1 B3: for `prefs --lint` the log is one problem, exit 1
        code, out, err = self.run_cli("prefs", "--lint")
        self.assertEqual(code, 1, out + err)
        self.assertIn("log.jsonl:3: not a JSON object", out)


class Wiring(Fixture):

    def format1(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        os.chdir(repo)
        self.ok("init")
        return repo

    def test_r1_format1_refuses_with_proposes_sentence(self):
        repo = self.format1()
        said = self.refused(repo, "propose", "--title", "T", "--area", "A")
        self.assertIn("propose writes a format-2 ledger; this one is format 1", said)
        for argv in (["prefs"], ["prefs", "--lint"], ["prefs", "P1"], add_argv(),
                     add_argv(extra=["--preview"]),
                     ["prefer", "retire", "P1", "--source", "s"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.refused(repo, *argv),
                                 said.replace("propose", argv[0]))
        self.assertFalse(os.path.exists(os.path.join(repo, "preferences")))

    def test_r1_linked_worktree_on_another_branch_writes(self):
        repo = self.made()
        git(repo, "add", "DECISIONS.md", "CLAUDE.md", ".gitattributes", "decisions")
        git(repo, "commit", "-q", "-m", "fixture")
        linked = os.path.join(self.tmp, "linked")
        git(repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        out = self.ok(*add_argv())
        self.assertTrue(out.startswith("prefer: P1 add, "), out)
        self.assertTrue(os.path.isfile(os.path.join(linked, "PREFERENCES.md")))
        self.assertTrue(os.path.isfile(os.path.join(linked, "preferences", "log.jsonl")))
        self.assertFalse(os.path.exists(self.target))
        # s4a R4: the `repo:` line first
        self.assertTrue(self.ok("prefs").split("\n", 1)[1].startswith("P1 %s (%s)\n"
                                                                     % (P1_TITLE, STATE)))

    def test_r1_records_outside_the_clone(self):
        repo = self.made()
        records = os.path.join(self.tmp, "records", "spoold")
        os.makedirs(records)
        git(repo, "config", "agentik.records", records)
        self.ok(*add_argv())
        self.assertTrue(os.path.isfile(os.path.join(records, "PREFERENCES.md")))
        self.assertTrue(os.path.isfile(os.path.join(records, "preferences", "log.jsonl")))
        self.assertFalse(os.path.exists(self.target))


class Render(Fixture):

    def edited(self, repo):
        self.both(repo)
        text = self.read(self.target)
        self.write(self.target, text.replace("at once.", "at once, or twice."))
        rows = text.splitlines()
        return rows.index(next(r for r in rows if "at once." in r)) + 1

    def test_r5_a_hand_edit(self):
        repo = self.made()
        line = self.edited(repo)
        problem = ("PREFERENCES.md differs from its render from the log at line %d, and the next "
                   "render overwrites a hand edit.\n" % line)
        for argv in (["render", "--check"], ["render", "--lint"]):
            with self.subTest(argv=argv):
                before = snapshot(repo)
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, out), (1, problem), err)
                self.assertEqual(snapshot(repo), before)
        size = os.path.getsize(self.target)
        out = self.ok("render")
        self.rendered()
        after = os.path.getsize(self.target)
        self.assertIn("render: DECISIONS.md is fresh\nrender: wrote PREFERENCES.md: %d B to %d B, "
                      "%+d B\n" % (size, after, after - size), out)
        self.assertIn("render: PREFERENCES.md is fresh\n", self.ok("render"))
        self.assertEqual(self.run_cli("render", "--check")[0], 0)

    def test_r5_a_deleted_file_is_written_again(self):
        repo = self.made()
        self.both(repo)
        text = self.read(self.target)
        os.remove(self.target)
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("at line 1,", out)
        self.ok("render")
        self.assertEqual(self.read(self.target), text)

    def test_r5_a_file_with_no_log(self):
        repo = self.made()
        self.both(repo)
        os.remove(self.log_path)
        for argv in (["render", "--check"], ["render", "--lint"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, out), (1, "PREFERENCES.md: no preferences/log.jsonl "
                                                  "beside it; the file is generated from that "
                                                  "log\n"), err)
        before = snapshot(repo)
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(err, "render: warning: PREFERENCES.md: no preferences/log.jsonl beside "
                         "it; the file is generated from that log\n")
        self.assertEqual(snapshot(repo), before)

    def test_r5_no_log_and_no_file_is_the_pin(self):
        # the pin's render: format2_prefs's two hooks made inert
        repo = self.made()
        stale_view = os.path.join(repo, "DECISIONS.md")
        for stale in (False, True):
            if stale:
                self.write(stale_view, self.read(stale_view) + "\nhand edit\n")
            for argv in (["render"], ["render", "--check"], ["render", "--lint"]):
                with self.subTest(stale=stale, argv=argv):
                    before = snapshot(repo)
                    got = self.run_cli(*argv), snapshot(repo)
                    for name, data in before.items():
                        with open(name, "wb") as handle:
                            handle.write(data)
                    with mock.patch("decisions.format2_prefs.problems", return_value=[]), \
                            mock.patch("decisions.format2_prefs.stale", return_value=None):
                        pin = self.run_cli(*argv), snapshot(repo)
                    self.assertEqual(got, pin)
                    self.assertFalse(os.path.exists(self.target))
                    self.assertFalse(os.path.exists(os.path.dirname(self.log_path)))
                    for name, data in before.items():
                        with open(name, "wb") as handle:
                            handle.write(data)

    def test_r5_one_write_or_none(self):
        repo = self.made()
        self.edited(repo)
        view = os.path.join(repo, "DECISIONS.md")
        self.write(view, self.read(view) + "\nhand edit\n")
        before = snapshot(repo)
        real, calls = os.replace, []

        def replace(src, dst):
            calls.append(dst)
            # qa3 R1: call 1 is .new.journal, call 2 DECISIONS.md, call 3 PREFERENCES.md
            if len(calls) == 3:
                raise OSError(28, "No space left on device")
            return real(src, dst)
        with mock.patch("os.replace", side_effect=replace):
            code, out, err = self.run_cli("render")
        self.assertEqual(code, 2, out + err)
        self.assertIn("PREFERENCES.md: unwritable", out + err)
        self.assertEqual(snapshot(repo), before)

    def test_r5_an_unreadable_log(self):
        repo = self.made()
        self.both(repo)
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write("{\n")
        self.assertIn("log.jsonl:3: not JSON", self.refused(repo, "render"))
        for argv in (["render", "--check"], ["render", "--lint"]):
            with self.subTest(argv=argv):
                # s4f2 R6: a log that cannot be read is one problem of the check, exit 1
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 1, out + err)
                self.assertIn("log.jsonl:3: not JSON", out)


SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "design",
                      "readme", "source.md")


class Readme(Fixture):

    def test_r6_the_readme_example_runs_as_written(self):
        import shlex
        with open(SOURCE, encoding="utf-8") as handle:
            text = handle.read()
        part = text[text.index("### Preferences\n"):]
        part = part[:part.index("\n## ")]
        rows = part.splitlines()
        runs = [n for n, row in enumerate(rows) if row.startswith("$ agentik decisions ")]
        self.assertEqual(len(runs), 1)
        self.made()
        for n in runs:
            code, out, err = self.run_cli(*shlex.split(rows[n])[3:])
            # b3 R1: the example shows the first line; the gate line follows it
            self.assertEqual((code, out, err), (0, rows[n + 1] + "\n" + PREFS_GATED, ""))
        self.assertEqual(self.lines(), [preferences.line(
            {"event": "prefer", "id": "P1", "kind": "add", "date": TODAY, "section": STATE,
             "title": P1_TITLE, "text": P1_TEXT, "source": "survey item 1"})])

    def test_r6_help_names_both_verbs(self):
        for verb in ("prefer", "prefs"):
            with self.subTest(verb=verb):
                code, out, err = self.run_cli(verb, "--help")
                self.assertEqual(code, 0, out + err)
                self.assertIn("exit codes:", out + err)
                self.assertIn("a format-1 ledger", out + err)


class ReviewOne(Fixture):

    def test_r2_atomic_a_file_named_preferences(self):
        # review r1 F1: a regular file where the folder goes is a refusal, exit 2
        repo = self.made()
        self.write(os.path.join(repo, "preferences"), "not a folder\n")
        said = self.refused(repo, *add_argv())
        self.assertIn("unwritable", said)
        self.assertFalse(os.path.exists(self.target))

    def test_r2_atomic_a_folder_that_cannot_be_written(self):
        repo = self.made()
        self.ok(*add_argv())
        folder = os.path.dirname(self.log_path)
        os.chmod(folder, 0o555)
        self.addCleanup(os.chmod, folder, 0o755)
        said = self.refused(repo, *P2_ADD)
        self.assertIn("unwritable", said)

    def test_r4_a_log_line_not_utf8_is_named_by_its_number(self):
        # review r1 N1
        repo = self.made()
        self.both(repo)
        with open(self.log_path, "ab") as handle:
            handle.write(b'{"event":"prefer","title":"\xff"}\n')
        for argv in (["prefs"], ["prefs", "--lint"], ["render", "--check"],
                     add_argv("Third", "a even over b")):
            with self.subTest(argv=argv):
                if argv in (["render", "--check"], ["prefs", "--lint"]):
                    # s4f2 R6 and review r1 B3: one problem of the check, exit 1
                    code, out, err = self.run_cli(*argv)
                    self.assertEqual(code, 1, out + err)
                    said = " ".join((out + err).split())
                else:
                    said = self.refused(repo, *argv)
                self.assertIn("log.jsonl:3: not UTF-8: the byte 0xff", said)
                self.assertNotIn("position", said)
        # CRLF line ends count as the text mode's read counts them
        with open(self.log_path, "rb") as handle:
            data = handle.read().replace(b"\n", b"\r\n")
        with open(self.log_path, "wb") as handle:
            handle.write(data)
        self.assertIn("log.jsonl:3: not UTF-8", self.refused(repo, "prefs"))

    def test_r6_the_replaces_help_is_one_sentence(self):
        # review r1 N3
        code, out, err = self.run_cli("prefer", "--help")
        self.assertEqual(code, 0, out + err)
        self.assertIn("add: the preference of a file above (user:P<n> or tree:P<n>) that this "
                      "one takes the place of", " ".join((out + err).split()))

    def test_r2_refuse_a_title_ending_in_a_full_stop(self):
        # review r1 N4
        repo = self.made()
        self.both(repo)
        for argv in (add_argv("Ends here.", "a even over b"),
                     add_argv("Ends here. ", "a even over b"),
                     ["prefer", "reword", "P1", "--title", "Ends here.", "--source", "q"],
                     ["prefer", "reverse", "P2", "--title", "Ends here.", "--text",
                      "a even over b", "--source", "q"],
                     add_argv("Ends here.", "a even over b", extra=["--preview"])):
            with self.subTest(argv=argv):
                self.assertIn("a title takes no closing full stop, since the render adds it",
                              self.refused(repo, *argv))
        self.ok(*add_argv("Ends here, after `x.y`", "a even over b"))
        self.ok(*add_argv("Ends here…", "a even over b"))
