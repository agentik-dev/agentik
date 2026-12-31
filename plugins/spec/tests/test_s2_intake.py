"""Packet s2-intake: `agentik spec intake`, the delta, and `agentik spec status --check`.

Every run of the verbs is a child process in a temp home, inside a git repository the test
makes under its temp folder, with the user's git configuration switched off; no test reads
this repository's own configuration or a requirements folder outside its temp folder.
"""

import io
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "requirements")
DESK = os.path.join(FIXTURES, "desk")
REQLINT = os.path.join(ROOT, "plugin", "lib", "reqlint.py")
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
FLOOR = "/usr/bin/python3"
INTERPRETERS = [sys.executable] + ([FLOOR] if os.access(FLOOR, os.X_OK)
                                   and os.path.realpath(FLOOR) != os.path.realpath(sys.executable)
                                   else [])
DATE = "2026-12-01"


def module():
    """reqlint.py imported from beside the package."""
    if os.path.dirname(REQLINT) not in sys.path:
        sys.path.insert(0, os.path.dirname(REQLINT))
    import reqlint
    return reqlint


def children_cpu():
    """The processor time of the children this process has waited for."""
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def desk(n):
    with open(os.path.join(DESK, "%d.md" % n), "rb") as fh:
        return fh.read()


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-intake-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                    "AGENTIK_PYTHON": sys.executable, "TMPDIR": self.tmp,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "AGENTIK_SPEC_DATE": DATE}

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path


class TheReqlintFixes(Temp):
    """The parse the intake builds on: a linear clause build, a quality on its normal form,
    and the front matter read alone."""

    def test_a_sentence_of_2_mb_in_one_clause_of_comma_pieces_ends_inside_2_s(self):
        text = desk(1).decode("utf-8")
        old = [ln for ln in text.split("\n") if ln.startswith("- R1.1: ")][0]
        long = "- R1.1: When a member presents a card" + ", and an item" * 160000 + \
            ", the desk shall record a loan."
        path = self.write(os.path.join(self.tmp, "long.md"), text.replace(old, long))
        self.assertGreater(len(long), 2000000)
        for exe in INTERPRETERS:
            with self.subTest(exe=exe):
                cpu = children_cpu()
                p = subprocess.run([exe, REQLINT, path], env=self.env, timeout=scaled(30),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
                took = children_cpu() - cpu
                self.assertEqual(p.returncode, 0, p.stdout[-300:])
                self.assertLess(took, 2.0)

    def test_a_quality_and_its_digest_have_one_verdict(self):
        reqlint = module()
        base = desk(1).decode("utf-8")
        good = "- Q1: a. Scale: b. Meter: c. Must: d."
        old = [ln for ln in base.split("\n") if ln.startswith("- Q1: ")][0]
        for shape in (good, "- Q1: a.\tScale: b. Meter: c. Must: d.",
                      "- Q1: a.  Scale: b. Meter: c.\tMust: d."):
            with self.subTest(shape=shape):
                doc = reqlint.parse(base.replace(old, shape))
                found = [f for f in reqlint.lint(doc) if f["level"] == "refused"]
                self.assertEqual(found, [])
                self.assertEqual(reqlint.digests(doc)["ids"]["Q1"],
                                 reqlint.digest("a. Scale: b. Meter: c. Must: d."))

    def test_the_front_matter_read_alone_is_the_parses(self):
        reqlint = module()
        text = desk(1).decode("utf-8")
        head = text[:text.index("\n---\n", 4) + 5]
        alone, whole = reqlint.front(head), reqlint.parse(text)
        self.assertEqual(alone.front, whole.front)
        self.assertEqual((alone.findings, alone.stopped, alone.end), ([], False, 6))
        for bad in ("", "---\nkey: a\n", "﻿---\n---\n", "---\nformat: x\n---\n"):
            with self.subTest(bad=bad):
                self.assertTrue(reqlint.front(bad).findings)


ALL_1 = ("G1 G2 N1 N2 N3 R1.1 R1.2 R1.3 R1.4 R1.5 R2.1 R2.2 R2.3 R2.4 R2.5 R3.1 R3.2 R3.3 "
         "R3.4 R3.5 R3.6 R4.1 R4.2 R4.3 R4.4 R5.1 R5.2 R5.3 R6.1 R6.2 Q1 Q2").split()


def revised(text, revision, *changes):
    """`text` at another revision with each (old, new) replaced once."""
    text = text.replace("revision: 2\n", "revision: %d\n" % revision, 1)
    for old, new in changes:
        if text.count(old) != 1:
            raise AssertionError(old)
        text = text.replace(old, new)
    return text


def unanswered(text):
    """`text`, bytes or str, with the lines of its `## Answered` section cut: a key with no
    proposals log answers nothing (row sp1 R3), and the examples of the pages answer P3."""
    cut = re.sub(r"(?m)^- P[0-9]+: .*\n", "", text if isinstance(text, str) else
                 text.decode("utf-8"))
    return cut if isinstance(text, str) else cut.encode("utf-8")


# revision 2 of the desk with no answer line: a key with no proposals log answers nothing
# (row sp1 R3)
DESK_2 = desk(2).replace(b"## Answered\n\n- P1: taken\n- P2: taken\n\n", b"")
TWO = DESK_2.decode("utf-8")
R2_5 = ("- R2.5: Where a branch has a return slot, the desk shall list the items the slot took "
        "overnight at opening.\n")
R6_2 = ("- R6.2: Where a branch has more than one desk, the desk shall show each desk's queue on "
        "that screen.\n")
R6 = TWO[TWO.index("### R6: Staff view"):TWO.index("## Qualities")]


class Checkout(Temp):
    """A temp git checkout whose own top holds the records, and its requirements folder."""

    def setUp(self):
        Temp.setUp(self)
        self.repo = self.checkout("widget")
        self.req = os.path.join(self.repo, "requirements")
        self.live = os.path.join(self.req, "loans.md")
        self.keydir = os.path.join(self.req, "loans")
        self.log = os.path.join(self.keydir, "intake.jsonl")
        self.lives = [self.live]

    def checkout(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        subprocess.run(["git", "-C", path, "init", "-q"], env=self.env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=scaled(30))
        return path

    def run_tool(self, *argv, cwd=None, **more):
        """A run of the tool; after a run of `intake`, each live file is checked as it was."""
        before = self.live_state() if argv[:1] == ("intake",) else None
        p = subprocess.run([LAUNCHER] + list(argv), cwd=cwd or self.repo,
                           env=dict(self.env, **more), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
        if before is not None:
            self.assertEqual(self.live_state(), before, "a live file changed")
        return p

    def live_state(self):
        """Each live file's bytes, mode, modification time and inode, through a link."""
        found = {}
        for path in self.lives:
            if os.path.exists(path):
                st = os.stat(path)
                found[path] = (self.read(path), st.st_mode, st.st_mtime_ns, st.st_ino)
            elif os.path.lexists(path):
                found[path] = os.readlink(path)
        return found

    def snapshot(self, root=None):
        """Every folder and file under `root` (the temp folder, less the temp home, where the
        launcher keeps its cache), each file with its bytes."""
        root = root or self.tmp
        found = {}
        for top, dirs, names in os.walk(root):
            if top == self.tmp:
                dirs[:] = [d for d in dirs if d != "home"]
            for name in dirs:
                found[os.path.relpath(os.path.join(top, name), root) + "/"] = None
            for name in names + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
                path = os.path.join(top, name)
                if os.path.islink(path):
                    found[os.path.relpath(path, root)] = "-> " + os.readlink(path)
                    continue
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, root)] = fh.read()
        return found

    def intake(self, text, *more, **env):
        """The live file written as `text`, then `intake` of it, which `run_tool` checks."""
        self.write(self.live, text if isinstance(text, bytes) else text.encode("utf-8"))
        return self.run_tool("intake", "requirements/loans.md", *more, **env)

    def taken(self, text, *more, **env):
        p = self.intake(text, *more, **env)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        return p.stdout.decode("utf-8")

    def refused(self, text, code, *more, **env):
        """A refused run: its exit, and the temp folder as it was."""
        if text is not None:
            self.write(self.live, text)
        before = self.snapshot()
        p = self.intake(text if text is not None else self.read(self.live), *more, **env)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertEqual(self.snapshot(), before)
        return p

    def read(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def lines(self, out):
        return dict((ln.split(": ", 1)[0], ln.split(": ", 1)[1].split())
                    for ln in out.splitlines()[:-1])

    def two(self):
        self.taken(desk(1))
        self.taken(DESK_2)


class Row1RevisionOne(Checkout):
    def test_revision_1_is_frozen_and_logged_and_every_id_reads_added(self):
        out = self.taken(desk(1))
        self.assertEqual(out, "added: %s\nintake: loans revision 1 taken in (last none): "
                         "requirements/loans/1.md\n" % " ".join(ALL_1))
        self.assertEqual(self.read(os.path.join(self.keydir, "1.md")), desk(1))
        self.assertEqual(self.read(self.log), self.read(os.path.join(DESK, "intake.jsonl")))
        self.assertEqual(sorted(os.listdir(self.keydir)), ["1.md", "intake.jsonl"])

    def test_the_line_is_the_fixtures_but_for_its_date(self):
        self.taken(desk(1), AGENTIK_SPEC_DATE="2027-01-31")
        fixture = self.read(os.path.join(DESK, "intake.jsonl"))
        self.assertEqual(self.read(self.log),
                         fixture.replace(b'"date":"2026-12-01"', b'"date":"2027-01-31"'))
        line = json.loads(self.read(self.log))
        self.assertEqual(list(line), sorted(line))
        self.assertEqual(sorted(line), ["answered", "date", "format", "groups", "ids", "key",
                                        "questions", "removed", "revision"])

    def test_json_is_one_object_with_every_class(self):
        p = self.intake(desk(1), "--json")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertTrue(p.stdout.endswith(b"}\n") and p.stdout.count(b"\n") == 1)
        got = json.loads(p.stdout)
        self.assertEqual(list(got)[:3], ["schema", "ok", "tool"])
        self.assertEqual(got, {
            "schema": "agentik.spec.intake/1", "ok": True, "tool": "spec", "key": "loans",
            "revision": 1, "previous": None, "written": True,
            "copy": os.path.join(self.keydir, "1.md"), "log": self.log,
            "delta": {"removed": [], "added": ALL_1, "reworded": [], "group changed": [],
                      "held": [], "released": [], "unchanged": []},
            "held": ["Q2"], "answered": {}})


class Row2RevisionTwo(Checkout):
    def test_revision_2_rewords_two_ids_and_releases_the_questions_quality(self):
        self.taken(desk(1))
        # its answer lines name the proposals of the desk's log (row sp1 R3)
        shutil.copy(os.path.join(DESK, "proposals.jsonl"), self.keydir)
        out = self.taken(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        rest = [i for i in ALL_1 if i not in ("R1.4", "R5.2", "Q2")]
        self.assertEqual(out, "reworded: R1.4 R5.2\nreleased: Q2\nunchanged: %s\n"
                         "intake: loans revision 2 taken in (last 1): requirements/loans/2.md\n"
                         % " ".join(rest))
        logged = self.read(self.log).split(b"\n")
        self.assertEqual((len(logged), logged[-1]), (3, b""))
        two = json.loads(logged[1])
        self.assertEqual((two["revision"], two["date"], two["questions"], two["answered"]),
                         (2, "2026-12-02", {}, {"P1": "taken", "P2": "taken"}))
        self.assertEqual(self.read(os.path.join(self.keydir, "2.md")), desk(2))


class Row3Delta(Checkout):
    """R9's readings, each against revision 2's line."""

    def test_a_third_revision_adds_removes_by_its_line_and_raises_a_priority(self):
        self.two()
        three = revised(TWO, 3, (R2_5, ""), ("## Removed\n", "## Removed\n\n- R2.5: the slot is "
                                             "closed for good.\n"),
                        (R6_2, R6_2 + "- R6.3: The desk shall show the count of open flags on "
                         "that screen.\n"),
                        ("### R4: Fines\nPriority: should", "### R4: Fines\nPriority: must"))
        got = self.lines(self.taken(three))
        self.assertEqual(got["removed"], ["R2.5"])
        self.assertEqual(got["added"], ["R6.3"])
        self.assertEqual(got["group changed"], ["R4.1", "R4.2", "R4.3", "R4.4"])
        self.assertEqual(set(got), {"removed", "added", "group changed", "unchanged"})
        line = json.loads(self.read(self.log).split(b"\n")[2])
        self.assertEqual(line["removed"], ["R2.5"])
        # the removed line, held by an earlier line, has no class at the next revision
        four = self.taken(three.replace("revision: 3\n", "revision: 4\n"))
        self.assertNotIn("R2.5", four)
        self.assertEqual(set(self.lines(four)), {"unchanged"})

    def test_a_sentence_moved_to_a_new_id_reads_reworded_and_added(self):
        self.two()
        old = ("- R1.5: The desk shall print a slip that lists every item the member holds and "
               "its due date.\n")
        got = self.lines(self.taken(revised(TWO, 3, (old, old.replace(" and its due date", "")
                                                     + old.replace("R1.5", "R1.6")))))
        self.assertEqual((got["reworded"], got["added"]), (["R1.5"], ["R1.6"]))

    def test_a_renumbered_group_is_refused_by_the_history(self):
        self.two()
        three = revised(TWO, 3, ("### R6: Staff view", "### R7: Staff view"),
                        ("- R6.1: ", "- R7.1: "), ("- R6.2: ", "- R7.2: "))
        p = self.refused(three, 1)
        self.assertIn(b"history-missing", p.stdout)
        p = self.refused(three, 1, "--json")
        got = json.loads(p.stdout)
        self.assertEqual((got["refused"], got["written"], got["delta"]), ("lint", False, None))
        self.assertEqual({f["rule"] for f in got["findings"]}, {"history-missing"})

    def test_a_raised_priority_reads_group_changed_for_each_sentence(self):
        self.two()
        got = self.lines(self.taken(revised(TWO, 3, ("### R6: Staff view\nPriority: could",
                                                     "### R6: Staff view\nPriority: must"))))
        self.assertEqual(got["group changed"], ["R6.1", "R6.2"])

    def test_a_text_restored_to_an_earlier_wording_reads_reworded(self):
        self.two()
        one = [ln for ln in desk(1).decode("utf-8").split("\n") if ln.startswith("- R1.4: ")][0]
        two = [ln for ln in TWO.split("\n") if ln.startswith("- R1.4: ")][0]
        got = self.lines(self.taken(revised(TWO, 3, (two, one))))
        self.assertEqual(got["reworded"], ["R1.4"])

    def test_held_then_released_and_a_reworded_sentence_a_question_names(self):
        self.two()
        old = "- R3.3: When an item reaches the hold shelf, the desk shall notify the member"
        question = ("## Open questions\n\n", "## Open questions\n\n- ?2 (R3): Is a week right "
                    "for every branch?\n\n")
        three = revised(TWO, 3, question, (old, old.replace("notify", "tell")))
        p = self.intake(three, "--json")
        got = json.loads(p.stdout)
        self.assertEqual(got["delta"]["reworded"], ["R3.3"])
        self.assertEqual(got["delta"]["held"], ["R3.1", "R3.2", "R3.4", "R3.5", "R3.6"])
        self.assertEqual(got["held"], ["R3.1", "R3.2", "R3.3", "R3.4", "R3.5", "R3.6"])
        four = three.replace("revision: 3\n", "revision: 4\n").replace(question[1], question[0])
        got = self.lines(self.taken(four))
        self.assertEqual(got["released"], ["R3.1", "R3.2", "R3.3", "R3.4", "R3.5", "R3.6"])

    def test_a_removed_group_reads_removed_with_its_sentences(self):
        self.two()
        three = revised(TWO, 3, (R6, ""), ("## Removed\n", "## Removed\n\n- R6: the staff view "
                                           "moves to another tool.\n"))
        got = self.lines(self.taken(three))
        self.assertEqual(got["removed"], ["R6", "R6.1", "R6.2"])
        line = json.loads(self.read(self.log).split(b"\n")[2])
        self.assertEqual((line["removed"], "R6" in line["groups"]), (["R6"], False))

    def test_an_id_reads_removed_at_one_revision_alone(self):
        self.two()
        three = revised(TWO, 3, (R6_2, ""), ("## Removed\n", "## Removed\n\n- R6.2: one desk "
                                             "a branch.\n"))
        self.assertEqual(self.lines(self.taken(three))["removed"], ["R6.2"])
        # the group goes: R6.2, removed by its own line, is not printed again
        four = revised(three.replace("revision: 3\n", "revision: 4\n"), 4,
                       (R6.replace(R6_2, ""), ""),
                       ("## Removed\n", "## Removed\n\n- R6: the staff view moves to another "
                        "tool.\n"))
        self.assertEqual(self.lines(self.taken(four))["removed"], ["R6", "R6.1"])
        # a later removed line for a sentence of the removed group has no class
        five = four.replace("revision: 4\n", "revision: 5\n").replace(
            "## Removed\n", "## Removed\n\n- R6.1: the staff view moved.\n", 1)
        out = self.taken(five)
        self.assertNotIn("removed", self.lines(out))
        self.assertNotIn("R6.1", out)

    def test_a_copy_left_with_no_log_line_is_written_again(self):
        self.taken(desk(1))
        self.write(os.path.join(self.keydir, "2.md"), b"a copy cut short")
        self.taken(DESK_2)
        self.assertEqual(self.read(os.path.join(self.keydir, "2.md")), DESK_2)
        self.assertEqual(len(self.read(self.log).splitlines()), 2)
        self.assertEqual(sorted(os.listdir(self.keydir)), ["1.md", "2.md", "intake.jsonl"])

    def test_a_temp_file_an_earlier_run_left_is_removed_before_the_copy(self):
        self.taken(desk(1))
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait()
        stale = [".2.md.%d.0.tmp" % gone.pid, ".1.md.%d.7.tmp" % gone.pid]
        kept = [".2.md.%d.0.tmp" % os.getpid(), ".notes.tmp", "2.md.1.0.tmp"]
        for name in stale + kept:
            self.write(os.path.join(self.keydir, name), b"left")
        self.write(self.live, DESK_2)
        before = self.snapshot()
        self.intake(DESK_2, "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.taken(DESK_2)
        self.assertEqual(sorted(os.listdir(self.keydir)),
                         sorted(["1.md", "2.md", "intake.jsonl"] + kept))


class Row3Refusals(Checkout):
    """Each refusal's exit; the temp folder, the live file among it, as it was."""

    def test_a_lint_refusal_prints_reqlints_lines_byte_for_byte(self):
        self.taken(desk(1))
        bad = revised(TWO, 2, ("## Problem\n", "## Problem x\n"),
                      ("- R6.1: The desk shall", "- R6.1: The desk will"))
        p = self.refused(bad, 1)
        lint = subprocess.run([sys.executable, REQLINT, "requirements/loans.md", "--history",
                               "requirements/loans/intake.jsonl"], cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual((p.stdout, p.stderr), (lint.stdout, b""))
        self.assertIn(" ".encode("utf-8"), p.stdout)

    def test_a_draft_and_a_revision_not_above_the_last_exit_1(self):
        self.two()
        p = self.refused(revised(TWO, 3, ("status: ready", "status: draft")), 1)
        self.assertEqual(p.stdout, b"intake: requirements/loans.md: the status is draft; the "
                         b"intake takes a ready revision\n")
        for n in (2, 1):
            p = self.refused(revised(TWO, n), 1)
            self.assertEqual(p.stdout, ("intake: requirements/loans.md: revision %d is not "
                                        "above the last taken in, 2\n" % n).encode())
        got = json.loads(self.refused(revised(TWO, 2), 1, "--json").stdout)
        self.assertEqual((got["refused"], got["previous"], got["revision"], got["written"]),
                         ("revision", 2, 2, False))
        self.assertNotIn("findings", got)

    def test_usage_exits_2_on_one_stderr_line(self):
        self.write(self.live, desk(1))
        for argv in ([], ["--nosuch", "requirements/loans.md"], ["requirements/loans.md", "b"],
                     ["requirements/loans.md", "--dry-run", "--dry-run"]):
            for more in ((), ("--json",)):
                with self.subTest(argv=argv, json=bool(more)):
                    before = self.snapshot()
                    p = self.run_tool("intake", *(argv + list(more)))
                    self.assertEqual(p.returncode, 2)
                    self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
                    if more:
                        got = json.loads(p.stdout)
                        self.assertEqual((got["schema"], got["ok"], got["error"]["code"]),
                                         ("agentik.spec.intake/1", False, "usage"))
                    else:
                        self.assertEqual(p.stdout, b"")
                    self.assertEqual(self.snapshot(), before)

    def test_a_date_of_another_form_exits_2(self):
        for value in ("2026-13-01", "yesterday", "2026-1-01", ""):
            with self.subTest(value=value):
                p = self.refused(desk(1), 2, AGENTIK_SPEC_DATE=value)
                self.assertIn(b"AGENTIK_SPEC_DATE", p.stderr)

    def test_a_file_outside_its_place_exits_2_with_the_path_expected(self):
        cases = (
            (os.path.join(self.repo, "loans.md"), self.repo),
            (os.path.join(self.req, "other.md"), self.repo),
            (os.path.join(self.req, "loans", "loans.md"), self.repo),
        )
        for path, cwd in cases:
            with self.subTest(path=path):
                self.write(path, desk(1))
                before = self.snapshot()
                p = self.run_tool("intake", path, cwd=cwd)
                self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
                self.assertIn(self.live.encode(), p.stderr)
                self.assertEqual(self.snapshot(), before)
                os.unlink(path)

    def place_refused(self, path, *more):
        """`intake <path>`: exit 2, one stderr line naming the live file, nothing written."""
        before = self.snapshot()
        p = self.run_tool("intake", path, *more)
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        if "--json" in more:
            self.assertFalse(json.loads(p.stdout)["ok"])
        else:
            self.assertEqual(p.stdout, b"")
        self.assertEqual(self.snapshot(), before)
        return p

    def test_a_hard_link_under_another_name_exits_2_and_status_agrees(self):
        self.write(self.live, desk(1))
        os.link(self.live, os.path.join(self.req, "other.md"))
        p = self.place_refused("requirements/other.md")
        self.assertIn(self.live.encode(), p.stderr)
        self.assertEqual(self.run_tool("status", "--check").stdout.decode(),
                         "spec: loans revision 1 is ready and not taken in (last none); run: "
                         "agentik spec intake requirements/loans.md\n"
                         "spec: requirements/other.md: front matter unreadable\n")

    def test_a_name_in_another_case_exits_2_and_status_agrees(self):
        self.write(os.path.join(self.req, "LOANS.md"), desk(1))
        if not os.path.exists(self.live):
            self.skipTest("the file system keeps case apart")
        for path in ("requirements/LOANS.md", "requirements/loans.md"):
            for more in ((), ("--dry-run",)):
                with self.subTest(path=path, more=more):
                    p = self.place_refused(path, *more)
                    self.assertIn(self.live.encode(), p.stderr)
        p = self.run_tool("status", "--check")
        self.assertEqual(p.stdout, b"spec: requirements/LOANS.md: front matter unreadable\n")

    def test_a_link_that_leaves_the_requirements_folder_exits_2_and_writes_nothing(self):
        away = os.path.join(self.tmp, "away")
        os.makedirs(away)
        self.write(os.path.join(self.tmp, "elsewhere.jsonl"), b"")
        cases = (
            ("the key's folder", lambda: os.symlink(away, self.keydir)),
            ("the log", lambda: (os.makedirs(self.keydir), os.symlink(
                os.path.join(self.tmp, "elsewhere.jsonl"), self.log))),
            ("the log, dangling", lambda: (os.makedirs(self.keydir), os.symlink(
                os.path.join(self.tmp, "nothing.jsonl"), self.log))),
            ("the copy, inside", lambda: (os.makedirs(self.keydir), os.symlink(
                "../loans.md", os.path.join(self.keydir, "1.md")))),
            ("the copy, dangling", lambda: (os.makedirs(self.keydir), os.symlink(
                "0.md", os.path.join(self.keydir, "1.md")))),
            ("the live file", lambda: (os.unlink(self.live), os.symlink(
                self.write(os.path.join(self.repo, "docs", "loans.md"), desk(1)), self.live))),
        )
        for what, make in cases:
            with self.subTest(what=what):
                self.write(self.live, desk(1))
                make()
                try:
                    for more in ((), ("--dry-run",), ("--json",)):
                        self.place_refused("requirements/loans.md", *more)
                finally:
                    if os.path.islink(self.keydir):
                        os.unlink(self.keydir)
                    else:
                        shutil.rmtree(self.keydir, True)
                    if os.path.islink(self.live):
                        os.unlink(self.live)
                    for name in os.listdir(away):
                        os.unlink(os.path.join(away, name))

    def test_a_folder_in_no_checkout_exits_2(self):
        loose = self.write(os.path.join(self.tmp, "loose", "requirements", "loans.md"), desk(1))
        before = self.snapshot()
        self.lives.append(loose)
        p = self.run_tool("intake", loose, cwd=self.tmp)
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        self.assertIn(b"no git checkout", p.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_records_unset_or_broken_exit_2_on_one_stderr_line(self):
        genv = dict(GIT_AUTHOR_NAME="test", GIT_COMMITTER_NAME="test", GIT_AUTHOR_EMAIL="test",
                    GIT_COMMITTER_EMAIL="test")
        self.write(os.path.join(self.repo, ".hygiene-allow"), b"records: out\n")
        for argv in (["add", ".hygiene-allow"], ["commit", "-q", "-m", "out"]):
            subprocess.run(["git", "-C", self.repo] + argv, env=dict(self.env, **genv),
                           check=True, stdin=subprocess.DEVNULL, timeout=scaled(30))
        self.write(self.live, desk(1))
        for state, value in (("unset", None), ("broken", "relative/folder")):
            with self.subTest(state=state):
                if value:
                    subprocess.run(["git", "-C", self.repo, "config", "--local",
                                    "agentik.records", value], env=self.env, check=True,
                                   timeout=scaled(30))
                before = self.snapshot()
                p = self.run_tool("intake", "requirements/loans.md")
                self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
                self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
                self.assertIn(state.encode(), p.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_a_write_that_fails_after_the_temp_file_leaves_none(self):
        self.taken(desk(1))
        os.makedirs(os.path.join(self.keydir, "2.md"))
        log = self.read(self.log)
        p = self.intake(DESK_2)
        self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        self.assertEqual(sorted(os.listdir(self.keydir)), ["1.md", "2.md", "intake.jsonl"])
        self.assertEqual(self.read(self.log), log)

    def test_a_log_reqlint_cannot_read_and_a_file_not_utf8_exit_2(self):
        self.taken(desk(1))
        line = self.read(self.log)
        for log, words in ((line + b"\n", b"line 2 is blank"),
                           (line[:-1], b"line 1 has no newline at its end"),
                           (line + b"{}\n", b"line 2 is no agentik.spec-intake/1 object")):
            with self.subTest(log=log[-20:]):
                self.write(self.log, log)
                p = self.refused(DESK_2, 2)
                self.assertEqual(p.stdout, b"")
                self.assertIn(words, p.stderr)
        self.write(self.log, line)
        p = self.refused(DESK_2.replace(b"Check-out", b"Check\xff"), 2)
        self.assertIn(b"not UTF-8", p.stderr)


class Row4NothingWritten(Checkout):
    def test_dry_run_runs_every_check_prints_the_delta_and_writes_nothing(self):
        self.write(self.live, desk(1))
        before = self.snapshot()
        out = self.intake(desk(1), "--dry-run").stdout.decode()
        self.assertTrue(out.endswith("intake: loans revision 1 would be taken in (last none): "
                                     "requirements/loans/1.md\n"), out)
        self.assertEqual(self.snapshot(), before)
        got = json.loads(self.intake(desk(1), "--dry-run", "--json").stdout)
        self.assertEqual((got["written"], got["delta"]["added"]), (False, ALL_1))
        self.assertEqual(self.snapshot(), before)
        self.taken(desk(1))
        self.write(self.live, DESK_2)
        before = self.snapshot()
        out = self.intake(DESK_2, "--json", "--dry-run")
        self.assertEqual(json.loads(out.stdout)["delta"]["reworded"], ["R1.4", "R5.2"])
        self.assertEqual(self.snapshot(), before)
        self.refused(revised(TWO, 1), 1, "--dry-run")


class HolderOutside(Checkout):
    """The records held outside the checkout, by the resolver's key."""

    def setUp(self):
        Checkout.setUp(self)
        hq = self.checkout("hq")
        records = os.path.join(hq, "repos", "widget")
        os.makedirs(records)
        subprocess.run(["git", "-C", self.repo, "config", "--local", "agentik.records",
                        records], env=self.env, check=True, timeout=scaled(30))
        self.hq_live = os.path.join(hq, "requirements", "loans.md")
        self.lives.append(self.hq_live)

    def test_the_holders_file_is_taken_in_and_the_checkouts_own_is_refused(self):
        self.write(self.live, desk(1))
        p = self.run_tool("intake", "requirements/loans.md")
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertIn(self.hq_live.encode(), p.stderr)
        self.write(self.hq_live, desk(1))
        p = self.run_tool("intake", self.hq_live)
        self.assertEqual(p.returncode, 0, p.stderr)
        copy = os.path.join(os.path.dirname(self.hq_live), "loans", "1.md")
        self.assertTrue(p.stdout.endswith(("(last none): %s\n" % copy).encode()), p.stdout)
        self.assertEqual(self.read(copy), desk(1))
        self.assertFalse(os.path.exists(self.keydir))


def file_of(key, revision=1, status="ready"):
    return desk(1).replace(b"key: loans", b"key: " + key.encode()).replace(
        b"revision: 1", b"revision: %d" % revision).replace(b"status: ready",
                                                             b"status: " + status.encode())


def line_of(key, revision):
    return ('{"format":"agentik.spec-intake/1","key":"%s","revision":%d,"ids":{},"groups":{},'
            '"removed":[]}\n' % (key, revision))


AUDIT = """import os, sys
sys.path.insert(0, sys.argv[1])
started = []
def hook(event, args):
    if event == "subprocess.Popen":
        started.append(os.path.basename(os.fsdecode(args[0])))
sys.addaudithook(hook)
from spec.cli import main
code = main(["status", "--check"])
sys.stderr.write(" ".join(started))
raise SystemExit(code)
"""


class Row5StatusCheck(Checkout):
    def files(self):
        req = self.req
        self.write(os.path.join(req, "loans.md"), file_of("loans", 2))
        self.write(os.path.join(req, "loans", "intake.jsonl"), line_of("loans", 1))
        self.write(os.path.join(req, "fresh.md"), file_of("fresh"))
        self.write(os.path.join(req, "taken.md"), file_of("taken", 3))
        self.write(os.path.join(req, "taken", "intake.jsonl"),
                   line_of("taken", 1) + line_of("taken", 3))
        self.write(os.path.join(req, "draft.md"), file_of("draft", 1, "draft"))
        self.write(os.path.join(req, "broken.md"), file_of("broken").replace(b"format:", b"form:"))
        self.write(os.path.join(req, "named.md"), file_of("another"))
        self.write(os.path.join(req, "badlog.md"), file_of("badlog", 2))
        self.write(os.path.join(req, "badlog", "intake.jsonl"), line_of("badlog", 1) + "{\n")
        self.write(os.path.join(req, "notes.txt"), b"not a requirements file")
        os.makedirs(os.path.join(req, "folder.md"))
        outside = self.write(os.path.join(self.tmp, "elsewhere", "linked.md"), file_of("linked"))
        os.symlink(outside, os.path.join(req, "linked.md"))

    def test_one_line_for_a_ready_revision_above_the_last_and_none_for_the_others(self):
        self.files()
        before = self.snapshot()
        p = self.run_tool("status", "--check")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode(), "".join(line + "\n" for line in (
            "spec: requirements/badlog.md: intake log unreadable",
            "spec: requirements/broken.md: front matter unreadable",
            "spec: fresh revision 1 is ready and not taken in (last none); run: agentik spec "
            "intake requirements/fresh.md",
            "spec: loans revision 2 is ready and not taken in (last 1); run: agentik spec "
            "intake requirements/loans.md",
            "spec: requirements/named.md: front matter unreadable")))
        got = json.loads(self.run_tool("status", "--check", "--json").stdout)
        self.assertEqual(got, {
            "schema": "agentik.spec.status-check/1", "ok": True, "tool": "spec",
            "waiting": [{"key": "fresh", "revision": 1, "last": None,
                         "path": os.path.join(self.req, "fresh.md")},
                        {"key": "loans", "revision": 2, "last": 1,
                         "path": os.path.join(self.req, "loans.md")}],
            "unreadable": [os.path.join(self.req, n) for n in ("badlog.md", "broken.md",
                                                               "named.md")]})
        self.assertEqual(self.snapshot(), before)

    def test_fifty_files_inside_1_s(self):
        for n in range(50):
            key = "k%02d" % n
            self.write(os.path.join(self.req, key + ".md"), file_of(key, 2))
            if n % 2:
                self.write(os.path.join(self.req, key, "intake.jsonl"),
                           line_of(key, 1) + line_of(key, 2))
        self.run_tool("status", "--check")
        start = time.monotonic()
        p = self.run_tool("status", "--check")
        took = time.monotonic() - start
        self.assertEqual((p.returncode, len(p.stdout.splitlines())), (0, 25))
        self.assertLess(took, scaled(1.0))

    def test_no_holder_and_no_folder_print_nothing_and_exit_0(self):
        loose = os.path.join(self.tmp, "loose")
        os.makedirs(os.path.join(loose, "requirements"))
        self.write(os.path.join(loose, "requirements", "fresh.md"), file_of("fresh"))
        for cwd in (loose, self.repo):
            with self.subTest(cwd=cwd):
                p = self.run_tool("status", "--check", cwd=cwd)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))
                got = json.loads(self.run_tool("status", "--check", "--json", cwd=cwd).stdout)
                self.assertEqual((got["waiting"], got["unreadable"]), ([], []))

    def test_status_check_with_a_word_it_does_not_take_exits_2(self):
        # `status` and `status --json` are the states' form since packet s4d-status
        for argv in (["status", "--check", "--nosuch"], ["status", "--check", "--check"],
                     ["status", "--check", "--json", "loans"]):
            with self.subTest(argv=argv):
                p = self.run_tool(*argv)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
                if "--check" not in argv:
                    self.assertIn(b"--check", p.stderr)
                if "--json" in argv:
                    self.assertFalse(json.loads(p.stdout)["ok"])
                else:
                    self.assertEqual(p.stdout, b"")

    def test_a_log_intake_would_refuse_is_unreadable_and_never_a_run_line(self):
        logs = {"nonewline": line_of("nonewline", 1)[:-1],
                "blanks": line_of("blanks", 1) + "\n",
                "lone": "\n",
                "crlfblank": line_of("crlfblank", 1) + "\r\n",
                "notaline": line_of("notaline", 1) + '{"format":"other"}\n',
                "empty": ""}
        for key, log in logs.items():
            self.write(os.path.join(self.req, key + ".md"), file_of(key, 2))
            self.write(os.path.join(self.req, key, "intake.jsonl"), log)
        p = self.run_tool("status", "--check")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode(), "".join(line + "\n" for line in (
            "spec: requirements/blanks.md: intake log unreadable",
            "spec: requirements/crlfblank.md: intake log unreadable",
            "spec: empty revision 2 is ready and not taken in (last none); run: agentik spec "
            "intake requirements/empty.md",
            "spec: requirements/lone.md: intake log unreadable",
            "spec: requirements/nonewline.md: intake log unreadable",
            "spec: requirements/notaline.md: intake log unreadable")))
        for key in logs:
            if key != "empty":
                with self.subTest(key=key):
                    p = self.run_tool("intake", "requirements/%s.md" % key, "--dry-run")
                    self.assertEqual(p.returncode, 2, p.stdout)

    def test_the_run_lines_path_is_quoted_where_it_is_not_plain(self):
        for name in ("my desk", "it's", "a+b"):
            with self.subTest(name=name):
                top = self.checkout(name)
                path = self.write(os.path.join(top, "requirements", "fresh.md"), file_of("fresh"))
                os.makedirs(os.path.join(top, "docs"))
                p = self.run_tool("status", "--check", cwd=os.path.join(top, "docs"))
                quoted = "'" + path.replace("'", "'\"'\"'") + "'"
                self.assertEqual(p.stdout.decode(), "spec: fresh revision 1 is ready and not "
                                 "taken in (last none); run: agentik spec intake %s\n" % quoted)
                got = json.loads(self.run_tool("status", "--check", "--json",
                                               cwd=os.path.join(top, "docs")).stdout)
                self.assertEqual(got["waiting"][0]["path"], path)

    def test_a_front_matter_not_closed_inside_64_kb_is_unreadable(self):
        big = self.write(os.path.join(self.req, "big.md"),
                         file_of("big").split(b"\n---\n", 1)[0] + b"\n" + b"x: y\n" * 1048576)
        self.assertGreater(os.path.getsize(big), 5000000)
        p = self.run_tool("status", "--check")
        self.assertEqual(p.stdout, b"spec: requirements/big.md: front matter unreadable\n")
        module()
        from spec import status_check
        read = []

        class Counted(io.FileIO):
            def readinto(self, buf):
                n = io.FileIO.readinto(self, buf)
                read.append(n or 0)
                return n

            def readall(self):
                data = io.FileIO.readall(self)
                read.append(len(data))
                return data

        def counted_open(path, mode="r", *args, **kwargs):
            self.assertEqual(mode, "rb")
            return io.BufferedReader(Counted(path, "r"))

        with mock.patch.object(status_check, "open", counted_open, create=True):
            self.assertIsNone(status_check.read_front(big))
            self.assertLessEqual(sum(read), 65536)
            read[:] = []
            self.assertEqual(status_check.read_front(self.write(self.live, desk(1))).value("key"),
                             "loans")
            self.assertLessEqual(sum(read), 65536)

    def test_it_starts_no_process_but_git(self):
        self.files()
        p = subprocess.run([sys.executable, "-B", "-c", AUDIT, os.path.join(ROOT, "plugin", "lib")],
                           cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(p.stdout.splitlines()), 5)
        started = p.stderr.decode().split()
        self.assertTrue(started)
        self.assertEqual(set(started), {"git"})


class TheHelp(Temp):
    def test_the_first_line_says_what_the_tool_does_at_this_version(self):
        p = subprocess.run([LAUNCHER, "--help"], env=self.env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
        first = p.stdout.decode().split("\n", 1)[0]
        self.assertRegex(first, r"^agentik-spec [0-9.]+: checks a requirements file's form, "
                         r"takes a ready revision in and keeps the spec store$")


class HolderOutsideStatus(HolderOutside):
    def test_status_from_the_checkout_reads_the_holders_folder(self):
        self.write(self.live, file_of("loans", 1))
        self.write(self.hq_live, file_of("loans", 1))
        p = self.run_tool("status", "--check")
        self.assertEqual(p.stdout.decode(), "spec: loans revision 1 is ready and not taken in "
                         "(last none); run: agentik spec intake %s\n" % self.hq_live)


if __name__ == "__main__":
    unittest.main()
