"""The spec tool's answers as moves (packet ob8-spec-moves, A1 to A11).

A stub `agentik-spec` stands in a temp folder on the fixture's temp PATH: it appends its argv
and its pid to files and prints the answer a test gives it. No test runs the real tool.
"""
import collections
import contextlib
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from observer import cli, guard, resources, sources
from tests import kit

NOW_ISO = kit.NOW_ISO
CHECK = "agentik.spec.status-check/1"
STATUS = "agentik.spec.status/1"
V = collections.namedtuple("V", "name")
STUB = r'''#!/usr/bin/python3
import json, os, sys, time
with open(os.environ["OB8_STUB"], encoding="utf-8") as fh:
    cfg = json.load(fh)
with open(cfg["log"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
with open(cfg["pids"], "a", encoding="utf-8") as fh:
    fh.write("%d\n" % os.getpid())
time.sleep(cfg.get("sleep", 0))
form = "check" if "--check" in sys.argv else "status"
name = os.path.basename(sys.argv[-1])
answer = cfg.get(form + ":" + name, cfg.get(form))
if answer is not None:
    sys.stdout.write(answer if isinstance(answer, str) else json.dumps(answer))
sys.exit(cfg.get("code", 0))
'''


def check_doc(waiting=(), unreadable=()):
    return {"schema": CHECK, "ok": True, "tool": "spec", "waiting": list(waiting), "unreadable": list(unreadable)}


def status_doc(keys=()):
    return {"schema": STATUS, "keys": list(keys), "lists": [], "unread": []}


def waiting(key, revision=1, path=None):
    return {"key": key, "revision": revision, "last": None, "path": path or "/x/requirements/%s.md" % key}


def spec_texts(moves):
    return [m for m in moves if "requirements" in m["text"]]


class TestGuardForms(unittest.TestCase):
    """A1: the two forms with an absolute folder, nothing else."""

    def test_both_forms_pass_with_an_absolute_folder(self):
        for argv in (["agentik-spec", "status", "--check", "--json", "--repo", "/work/alpha"],
                     ["agentik-spec", "status", "--json", "--repo", "/work/a folder"]):
            self.assertEqual(guard.check(argv), argv)

    def test_refuses_other_forms(self):
        for argv in (["agentik-spec", "status", "--check", "--repo", "/work/alpha"],
                     ["agentik-spec", "intake", "/work/alpha/requirements/loans.md"],
                     ["agentik-spec", "status", "--json", "--repo", "/work/alpha", "--all"],
                     ["agentik-spec", "status", "--json", "--repo", "work/alpha"],
                     ["agentik-spec", "status", "--json", "--repo", ""],
                     ["agentik-spec", "status", "--json", "--repo", "/work/al\npha"],
                     ["agentik-spec", "status", "--check", "--json", "--repo", "/work/\x1b[31m"],
                     ["agentik-spec", "status", "--json", "--repo"],
                     ["/usr/local/bin/agentik-spec", "status", "--json", "--repo", "/work/alpha"]):
            with mock.patch.object(guard.subprocess, "run", side_effect=AssertionError("started")):
                with self.assertRaises(guard.GuardError, msg=repr(argv)):
                    guard.run(argv)


class SpecCase(kit.FixtureCase):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "spec-argv.log")
        self.pids = os.path.join(self.tmp, "spec-pids.log")
        self.cfg = os.path.join(self.tmp, "spec-stub.json")
        env = mock.patch.dict(os.environ, {"OB8_STUB": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        self.answer()

    def stub(self):
        path = os.path.join(self.bin, "agentik-spec")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(STUB)
        os.chmod(path, 0o755)

    def answer(self, check=None, status=None, **rest):
        cfg = {"log": self.log, "pids": self.pids,
               "check": check_doc() if check is None else check,
               "status": status_doc() if status is None else status}
        cfg.update(rest)
        with open(self.cfg, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)

    def argvs(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    @contextlib.contextmanager
    def live(self):
        """A look with no `--ps`: the fixture's ps text, no lsof, no machine resources."""
        with mock.patch.object(sources, "ps_listing", return_value=self.ps_text), \
                mock.patch.object(sources, "ps_ttys", return_value={}), \
                mock.patch.object(sources, "ps_cpu", return_value=[]), \
                mock.patch.object(sources, "lsof_cwds", return_value={}), \
                mock.patch.object(resources, "snapshot", return_value=None):
            yield

    def run_live(self, *argv):
        """The verb over a fresh observer state, so a report's cursor is the same each run."""
        state = tempfile.mkdtemp(prefix="obs-", dir=self.tmp)
        shutil.rmtree(state)
        with self.live(), mock.patch.dict(os.environ, {"AGENTIK_OBSERVER_STATE": state}):
            return self.cli(*argv)

    def moves(self):
        code, out, err = self.run_live("status", "--json", "--now", NOW_ISO)
        self.assertEqual(code, 0, err)
        return json.loads(out)["moves"]

    def you(self):
        code, out, err = self.run_live("report", "--json", "--now", NOW_ISO)
        self.assertEqual(code, 0, err)
        return json.loads(out)["you"]

    def tops(self):
        return [argv[-1] for argv in self.argvs() if "--check" in argv]


class TestSpecMoves(SpecCase):
    def setUp(self):
        super().setUp()
        self.stub()

    def test_a2_a_waiting_entry_is_a_move_with_its_paste(self):
        self.answer(check_doc([waiting("loans", 1, "/x/requirements/loan desk.md")]))
        moves = spec_texts(self.moves())
        self.assertEqual(len(moves), 1, moves)
        top = self.tops()[0]
        name = os.path.basename(top)
        # `status --json` holds the move with no paste, as every move there (slice 3 ruling 2)
        self.assertEqual(moves[0], {"rank": 3, "sid": None, "repo": name,
                                    "text": "%s  requirements loans revision 1 waits for its intake" % name})
        self.assertNotIn("paste", moves[0])
        # its paste is read in `report --json`
        you = spec_texts(self.you())
        self.assertEqual((you[0]["rank"], you[0]["sid"], you[0]["text"], you[0]["paste"]),
                         (3, None, moves[0]["text"], "agentik spec intake '/x/requirements/loan desk.md'"))

    def test_a3_held_and_open_proposals(self):
        key = {"key": "loans", "revision": 2, "counts": {"held": 2, "ready": 1}, "ids": [], "questions": [],
               "proposals": [{"id": "p1", "stale": True}, {"id": "p2", "stale": False}, {"id": "p3"}]}
        self.answer(status=status_doc([key]))
        you = spec_texts(self.you())
        self.assertEqual(len(you), 2, you)
        top = self.tops()[0]
        name = os.path.basename(top)
        paste = "cd %s && agentik spec status loans" % top
        self.assertEqual([(m["text"], m["paste"], m["rank"]) for m in you], [
            ("%s  requirements loans: 2 held by an open question" % name, paste, 3),
            ("%s  requirements loans: 3 open proposals (1 stale)" % name, paste, 3)])

    def test_a3_one_proposal_and_one_unreadable_file_are_singular(self):
        key = {"key": "loans", "revision": 2, "counts": {"held": 0}, "proposals": [{"stale": False}]}
        self.answer(check_doc(unreadable=["/x/requirements/bad.md"]), status_doc([key]))
        texts = [m["text"].split("  ", 1)[1] for m in spec_texts(self.you())]
        self.assertEqual(texts, ["requirements loans: 1 open proposal", "1 requirements file cannot be read"])

    def test_a4_two_forms_once_for_each_checkout(self):
        self.moves()
        argvs = self.argvs()
        tops = self.tops()
        self.assertEqual(len(tops), 2, argvs)
        self.assertEqual(len(set(tops)), 2)
        want = []
        for top in tops:
            want += [["status", "--check", "--json", "--repo", top], ["status", "--json", "--repo", top]]
        self.assertEqual(argvs, want)

    def test_a5_equal_answers_of_two_checkouts_give_one_move_of_each_kind(self):
        key = {"key": "loans", "revision": 2, "counts": {"held": 1}, "proposals": [{"stale": False}]}
        self.answer(check_doc([waiting("loans")], ["/x/bad.md"]), status_doc([key]))
        moves = spec_texts(self.moves())
        self.assertEqual(len(self.tops()), 2)
        self.assertEqual(len(moves), 4, moves)
        self.assertEqual(len({m["repo"] for m in moves}), 1)

    def test_a7_a_stub_that_sleeps_is_cut_at_the_wall(self):
        self.assertEqual((sources.SPEC_TIMEOUT, sources.SPEC_LOOK_S), (2, 4))
        self.answer(check_doc([waiting("loans")]), sleep=30)
        with mock.patch.object(sources, "SPEC_TIMEOUT", 0.5), \
                mock.patch.object(sources, "SPEC_LOOK_S", 1):
            start = time.monotonic()
            moves = spec_texts(self.moves())
            self.assertLess(time.monotonic() - start, 6)
        self.assertEqual(moves, [])
        self.assertEqual(len(self.tops()), 1)  # the look's 1 s gone to the first checkout: no second
        with open(self.pids, encoding="utf-8") as fh:
            pids = [int(line) for line in fh]
        self.assertEqual(len(pids), 2)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_a8_a_failed_read_gives_no_move_and_keeps_the_exit_code(self):
        self.answer()
        code0, _out, _err = self.run_live("status", "--json", "--now", NOW_ISO)
        good = check_doc([waiting("loans")])
        for case in ({"check": good, "code": 2}, {"check": "no json here"},
                     {"check": dict(good, schema="agentik.spec.other/1")},
                     {"check": dict(good, waiting="loans")},
                     {"check": check_doc([waiting("loans", "one")])},
                     {"status": status_doc([{"key": "loans", "counts": [], "proposals": []}])}):
            self.answer(**case)
            code, out, err = self.run_live("status", "--json", "--now", NOW_ISO)
            self.assertEqual(code, code0, (case, err))
            self.assertEqual(spec_texts(json.loads(out)["moves"]), [], case)

    def test_a9_control_characters_are_never_printed(self):
        key = "lo\x1b[31mans\n"
        path = "/x/re\x1b[31mq\n.md"
        held = {"key": key, "revision": 1, "counts": {"held": 1}, "proposals": []}
        self.answer(check_doc([waiting(key, 1, path), waiting("plain", 1, path)]), status_doc([held]),
                    **{"check:beacon": check_doc(), "status:beacon": status_doc()})
        outs = []
        for argv in (("status",), ("status", "--json"), ("report",), ("report", "--json"),
                     ("watch", "--ticks", "1")):
            code, out, err = self.run_live(*(argv + ("--now", NOW_ISO)))
            self.assertIn(code, (0, 1), (argv, err))
            self.assertNotIn("\x1b", out, argv)
            for line in out.splitlines():
                self.assertNotIn("\r", line, argv)
            outs.append(out)
        you = spec_texts(self.you())
        top = [t for t in self.tops() if os.path.basename(t) != "beacon"][0]
        safe = "cd %s && agentik spec status --check" % top
        self.assertEqual([(m["text"].split("  ", 1)[1], m["paste"]) for m in you], [
            ("requirements loans revision 1 waits for its intake", safe),
            ("requirements plain revision 1 waits for its intake", safe),
            ("requirements loans: 1 held by an open question", safe)])
        for text in (m["text"] for m in you):
            self.assertFalse(guard.CONTROL.search(text), text)
        for out in outs:  # A16: a whole escape sequence leaves the key, not its ESC alone
            self.assertNotIn("[31m", out)
        self.assertIn("loans revision 1", outs[4])
        self.assertIn(safe, outs[4])

    def test_a10_nine_waiting_entries_are_six_moves_and_a_count(self):
        self.answer(check_doc([waiting("k%d" % n) for n in range(1, 10)]),
                    **{"check:beacon": check_doc()})
        you = spec_texts(self.you())
        self.assertEqual(len(you), 7, you)
        self.assertEqual([m["text"].split("  ", 1)[1] for m in you[:6]],
                         ["requirements k%d revision 1 waits for its intake" % n for n in range(1, 7)])
        self.assertEqual((you[6]["text"], you[6]["paste"], you[6]["rank"]),
                         ("requirements  3 more moves", "agentik spec status", 3))

    def test_a11_with_ps_the_stub_is_never_started(self):
        for argv in (("status", "--json"), ("report",), ("watch", "--ticks", "1")):
            code, _out, err = self.cli(*(argv + tuple(self.hooks())))
            self.assertIn(code, (0, 1), err)
        self.assertEqual(self.argvs(), [])

    def test_r5_the_question_glyph_counts_spec_moves(self):
        from observer import report, verdict
        moves = [{"rank": verdict.RANK["question"], "sid": None, "repo": "alpha",
                  "text": "alpha  requirements loans revision 1 waits for its intake", "paste": None}]
        self.assertIn("2", report.compact_glyph_summary([], {}, moves * 2, unicode_ok=False))

    def test_a16_a_direction_character_in_a_key_or_path_reaches_no_output(self):
        key, path = "lo‮ans​", "/x/re‮q .md"
        held = {"key": key, "revision": 1, "counts": {"held": 1}, "proposals": []}
        self.answer(check_doc([waiting(key, 1, path)]), status_doc([held]),
                    **{"check:beacon": check_doc(), "status:beacon": status_doc()})
        for argv in (("status",), ("status", "--json"), ("report",), ("report", "--json"),
                     ("watch", "--ticks", "1")):
            code, out, err = self.run_live(*(argv + ("--now", NOW_ISO)))
            self.assertIn(code, (0, 1), (argv, err))
            for char in ("‮", "​", " "):
                self.assertFalse(char in out or json.dumps(char)[1:-1] in out, (argv, repr(char)))
        you = spec_texts(self.you())
        top = [t for t in self.tops() if os.path.basename(t) != "beacon"][0]
        safe = "cd %s && agentik spec status --check" % top
        self.assertEqual([(m["text"].split("  ", 1)[1], m["paste"]) for m in you], [
            ("requirements loans revision 1 waits for its intake", safe),
            ("requirements loans: 1 held by an open question", safe)])

    def test_a16_inspect_starts_no_spec_read(self):
        self.answer(check_doc([waiting("loans")]))
        code, _out, err = self.run_live("inspect", "beacon", "--now", NOW_ISO)
        self.assertIn(code, (0, 1), err)
        self.assertEqual(self.argvs(), [])
        self.run_live("status", "--now", NOW_ISO)  # the same fixture's look does start it
        self.assertNotEqual(self.argvs(), [])


class TestBandCountsSpecMoves(unittest.TestCase):
    """A15 (R5a): a spec move counts in the band's line and the glyph as an open question does."""

    @staticmethod
    def spec(*keys):
        from observer import verdict
        return verdict.spec_moves([{"top": "/work/beacon", "repo": "beacon",
                                    "check": check_doc([waiting(k) for k in keys]), "status": status_doc()}])

    @staticmethod
    def session(sid, repo, questions=None):
        s = {"sid": sid, "repo": "/work/" + repo, "repo_name": repo}
        if questions:
            s["open_questions"] = list(questions)
        return s

    def test_one_spec_move_and_no_open_question(self):
        from observer import report
        sessions = [self.session("f1", "alpha")]
        verdicts = {"f1": V("busy")}
        moves = self.spec("loans")
        self.assertEqual(report.band_line(sessions, verdicts, moves), "1 session; 1 open question; first: beacon")
        self.assertEqual(report.compact_glyph_summary(sessions, verdicts, moves, unicode_ok=False), "o1 ?1")

    def test_one_open_question_and_two_spec_moves_count_three(self):
        from observer import report, verdict
        sessions = [self.session("f1", "alpha", ["1. a question"])]
        verdicts = {"f1": V("busy")}
        moves = verdict.question_moves(sessions) + self.spec("loans", "rates")
        self.assertEqual(report.band_line(sessions, verdicts, moves), "1 session; 3 open questions; first: alpha")
        self.assertEqual(report.compact_glyph_summary(sessions, verdicts, moves, unicode_ok=False), "o1 ?3")

    def test_no_spec_move_keeps_the_pin(self):
        from observer import report, verdict
        sessions = [self.session("f1", "alpha", ["1. a question"]), self.session("f2", "beacon")]
        verdicts = {"f1": V("busy"), "f2": V("idle")}
        moves = verdict.question_moves(sessions)
        self.assertEqual(report.band_line(sessions, verdicts, moves), "2 sessions; 1 open question; first: alpha")
        self.assertEqual(report.band_line(sessions, verdicts, []), "2 sessions; 1 open question")
        self.assertEqual(report.compact_glyph_summary(sessions, verdicts, moves, unicode_ok=False), "o2 ?1")
        self.assertEqual(report.band_line(sessions[1:], verdicts, []), "1 session; nothing waits on you")


class TestNoTool(SpecCase):
    """A6: no `agentik-spec` on the PATH."""

    def test_a6_no_move_and_the_bytes_of_a_look_without_the_reads(self):
        outs = []
        for argv in (("status",), ("status", "--json"), ("report",), ("report", "--json")):
            outs.append(self.run_live(*(argv + ("--now", NOW_ISO))))
        self.assertEqual(spec_texts(json.loads(outs[1][1])["moves"]), [])
        with mock.patch.object(sources, "spec_reads", return_value=[]):
            for argv, got in zip((("status",), ("status", "--json"), ("report",), ("report", "--json")), outs):
                self.assertEqual(self.run_live(*(argv + ("--now", NOW_ISO))), got, argv)

    def test_a6_doctor_holds_the_row(self):
        facts = cli.doctor_facts()
        self.assertEqual(facts["spec"], {"name": "agentik-spec", "on_path": False, "path": None})
        rows = {name: (state, detail) for state, name, detail, _path in cli.doctor_checks(facts)}
        self.assertEqual(rows["spec"][0], "note")
        self.stub()
        facts = cli.doctor_facts()
        self.assertTrue(facts["spec"]["on_path"])
        rows = {name: (state, detail) for state, name, detail, _path in cli.doctor_checks(facts)}
        self.assertEqual(rows["spec"], ("ok", "on PATH"))

    def test_a6_a_missing_program_ends_the_reads(self):
        calls = []

        def run(argv, timeout=guard.TIMEOUT):
            calls.append(argv)
            return guard.Result(127, "", "agentik-spec: not found on PATH")

        with mock.patch.object(guard, "run", side_effect=run):
            self.assertEqual(sources.spec_reads([("/work/alpha", "alpha"), ("/work/beacon", "beacon")]), [])
        self.assertEqual(len(calls), 1)


class TestLookBounds(unittest.TestCase):
    """R2's bounds over `sources.spec_reads`, with `guard.run` stubbed."""

    def test_at_most_twelve_checkouts(self):
        seen = []

        def run(argv, timeout=guard.TIMEOUT):
            seen.append(argv[-1])
            self.assertEqual(timeout, 2)
            return guard.Result(0, json.dumps(check_doc() if "--check" in argv else status_doc()), "")

        with mock.patch.object(guard, "run", side_effect=run):
            reads = sources.spec_reads([("/w/r%d" % n, "r%d" % n) for n in range(20)])
        self.assertEqual(len(reads), 12)
        self.assertEqual(len(seen), 24)


if __name__ == "__main__":
    unittest.main()
