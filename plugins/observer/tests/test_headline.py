"""headline.json: the band's facts (band-r1 sections 1, 2, 5 and 6; slice 5 ruling 1).

The fixture runs use the kit (`TZ=UTC`, a fresh `AGENTIK_OBSERVER_STATE`, the
fixture `--ps`, `--now 2026-10-16T12:00:00Z`); the pure cases use made-up
sessions. Nothing reads the live state roots.
"""
import ast
import collections
import json
import os
import re
import types
import unittest
from unittest import mock

from observer import cli, headline, report, roots
from tests import kit

V = collections.namedtuple("V", "name")
LINE_1 = "13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 open question; first: alpha/62a565e4"


def session(sid, repo=None, questions=None):
    s = {"sid": sid}
    if repo:
        s.update(repo="/work/" + repo, repo_name=repo)
    if questions:
        s["open_questions"] = list(questions)
    return s


def move(rank, sid, repo):
    return {"rank": rank, "sid": sid, "repo": repo, "text": "x", "paste": None}


class TestBandLine(unittest.TestCase):
    """band-r1 §6 line 1, and F4: the questions are counted, not their repos."""

    def test_busy_alone_with_no_question_nothing_waits(self):
        sessions = [session("a" * 8 + "-1", "alpha"), session("b" * 8 + "-2", "beacon")]
        verdicts = {s["sid"]: V("busy") for s in sessions}
        self.assertEqual(report.band_line(sessions, verdicts, []), "2 sessions; nothing waits on you")

    def test_one_session_reads_singular(self):
        s = session("c" * 8 + "-3", "alpha")
        self.assertEqual(report.band_line([s], {s["sid"]: V("idle")}, []), "1 session; nothing waits on you")

    def test_open_questions_count_the_questions_over_the_live_repos(self):
        sessions = [session("d1", "alpha", ["q1", "q2", "q3"]), session("d2", "alpha", ["q1", "q2", "q3"]),
                    session("d3", "beacon", ["q9"])]
        verdicts = {s["sid"]: V("busy") for s in sessions}
        moves = [move(3, None, "alpha"), move(3, None, "beacon")]
        self.assertEqual(report.band_line(sessions, verdicts, moves), "3 sessions; 4 open questions; first: alpha")

    def test_first_names_the_most_urgent_move(self):
        sessions = [session("e1", "alpha"), session("e2", "beacon")]
        verdicts = {"e1": V("waiting on you"), "e2": V("stuck")}
        moves = [move(2, "e1", "alpha"), move(0, "e2", "beacon")]
        self.assertEqual(report.band_line(sessions, verdicts, moves),
                         "2 sessions; 1 stuck, 1 waits on you; first: beacon")

    def test_waits_reads_the_owner_ranks(self):
        self.assertFalse(headline.waits([]))
        self.assertTrue(headline.waits([move(3, None, "alpha")]))

    def test_the_line_is_cut_at_160(self):
        sessions = [session("f%d" % n, "repo-with-a-very-long-name-%d" % n) for n in range(3)]
        verdicts = {s["sid"]: V("stuck") for s in sessions}
        long_name = "r" * 200
        moves = [move(0, None, long_name)]
        got = headline.facts(sessions, verdicts, moves, 1.5, "report", 300)
        self.assertEqual(len(got["line"]), 160)
        self.assertTrue(got["line"].endswith("…"))
        self.assertEqual(sorted(got), sorted(headline.KEYS))
        self.assertEqual(got["at"], 1)


class TestHeadlineFixture(kit.FixtureCase):
    def look(self):
        args = types.SimpleNamespace(ps=self.ps_path, now=kit.NOW_ISO)
        sessions, verdicts, _meta = cli.look(args, kit.NOW)
        live = [s for s in sessions if verdicts[s["sid"]].name != "gone" and s.get("parent_cid") is None]
        return live, verdicts, cli._moves(live, verdicts, kit.NOW)

    def file(self):
        with open(os.path.join(self.observer_state, "headline.json"), encoding="utf-8") as fh:
            return fh.read()

    def test_band_line_over_the_live_fixture(self):
        live, verdicts, moves = self.look()
        self.assertEqual(len(live), 13)
        self.assertEqual(report.band_line(live, verdicts, moves), LINE_1)

    def test_write_replaces_the_file_whole(self):
        live, verdicts, moves = self.look()
        headline.write(headline.facts(live, verdicts, moves, kit.NOW, "report", 300))
        headline.write(headline.facts(live, verdicts, [], kit.NOW + 60, "watch", 180))
        self.assertEqual(os.listdir(self.observer_state), ["headline.json"])
        got = json.loads(self.file())
        self.assertEqual((got["at"], got["writer"], got["waits"]), (kit.NOW + 60, "watch", False))

    def test_watch_writes_exactly_six_keys(self):
        with mock.patch("observer.watch.sleep"):
            code, _out, err = self.cli("watch", "--ticks", "1", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.file()), {"v": 1, "at": 1792152000, "fresh_s": 180, "writer": "watch",
                                                   "line": LINE_1, "waits": True})

    def test_watch_every_300_gives_fresh_s_900(self):
        with mock.patch("observer.watch.sleep"):
            code, _out, err = self.cli("watch", "--ticks", "1", "--every", "300", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.file())["fresh_s"], 900)

    def test_report_peek_writes_the_report_kind(self):
        code, _out, err = self.cli("report", "--peek", *self.hooks())
        self.assertEqual(code, 0, err)
        got = json.loads(self.file())
        self.assertEqual((got["writer"], got["fresh_s"], got["line"]), ("report", 300, LINE_1))

    def test_status_writes_no_file(self):
        for argv in (("status",), ("status", "--json")):
            code, _out, err = self.cli(*(argv + tuple(self.hooks())))
            self.assertEqual(code, 0, err)
            self.assertFalse(os.path.exists(os.path.join(self.observer_state, "headline.json")), argv)

    def test_the_file_is_under_1024_bytes(self):
        code, _out, err = self.cli("report", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertLess(len(self.file().encode("utf-8")), 1024)


def twins():
    """HEADLINE and BAND_LINE, read from the band's test file as agentik-session's twins read theirs."""
    with open(os.path.join(kit.ROOT, "plugin", "hooks", "band.test.tsx"), encoding="utf-8") as fh:
        text = fh.read()
    headline_ = re.search(r"^const HEADLINE = '(.*)'$", text, re.M).group(1)
    band = re.search(r"^const BAND_LINE = '(.*)'$", text, re.M).group(1)
    return headline_, band


class TestTwins(kit.FixtureCase):
    """band-r1 §6 line 6: the fixture's headline.json is the band test's HEADLINE, which draws BAND_LINE."""

    def test_the_fixture_line_is_headlines_and_the_band_draws_band_line(self):
        headline_, band = twins()
        with mock.patch("observer.watch.sleep"):
            code, _out, err = self.cli("watch", "--ticks", "1", *self.hooks())
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.observer_state, "headline.json"), encoding="utf-8") as fh:
            written = json.load(fh)
        self.assertEqual(written, json.loads(headline_))
        self.assertEqual(band, "Observer: " + written["line"])


class TestPath(unittest.TestCase):
    """band-r1 §6 line 10, as `roots.resolve_observer`, `~` expanded (F5)."""

    def at(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return headline.path(), roots.resolve_observer()[0]

    def test_the_override_then_xdg_then_home(self):
        tail = os.path.join("agentik-observer", "headline.json")
        self.assertEqual(self.at({"AGENTIK_OBSERVER_STATE": "/s/obs", "HOME": "/h"})[0], "/s/obs/headline.json")
        self.assertEqual(self.at({"XDG_STATE_HOME": "/x", "HOME": "/h"})[0], os.path.join("/x", tail))
        self.assertEqual(self.at({"HOME": "/h"})[0], os.path.join("/h", ".local", "state", tail))
        self.assertEqual(self.at({"AGENTIK_OBSERVER_STATE": "~/obs", "HOME": "/h"})[0], "/h/obs/headline.json")
        self.assertEqual(self.at({"XDG_STATE_HOME": "~/x", "HOME": "/h"})[0], os.path.join("/h/x", tail))


class TestOneWrite(unittest.TestCase):
    """band-r1 §6 line 5 and F2: the module's one write is one call of the guard's write."""

    def test_one_guard_write_call(self):
        with open(os.path.join(kit.ROOT, "observer", "headline.py"), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "write" and isinstance(n.func.value, ast.Name) and n.func.value.id == "guard"]
        self.assertEqual(len(calls), 1)
        opened = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                  and n.func.id == "open" and len(n.args) > 1]
        self.assertEqual(opened, [], "headline.py opens no file to write")



class TestTheDocsSayTheRule(unittest.TestCase):
    """slice-5 review F4 and its fourth observation: the docs say what report and the skill do."""

    def read(self, *parts):
        with open(os.path.join(kit.ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_the_readme_names_the_kept_fresh_s(self):
        rule = "`report`: 300, or the `fresh_s` on disk while that file is fresh, whoever wrote it"
        for parts in (("README.md",), ("design", "readme", "source.md")):
            with self.subTest(doc=parts[-1]):
                self.assertIn(rule, self.read(*parts))

    def test_the_skill_says_report_writes_it_and_a_session_never_by_hand(self):
        skill = " ".join(self.read("plugin", "skills", "observer", "SKILL.md").split())
        self.assertIn("`/observer:report` runs `report`, so it writes the file too", skill)
        self.assertIn("never writes the file by hand", skill)


if __name__ == "__main__":
    unittest.main()
