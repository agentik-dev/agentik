#!/usr/bin/python3
"""Packet ob11-doctor-agents: the doctor reports a link on PATH whose target is gone.

`shutil.which` passes over a symbolic link whose target does not exist, so a dangling
`agentik-agents` read `not on PATH` and a dangling old name gave no row. Each case builds its own
PATH folders, HOME and link targets in a temporary folder and runs the doctor's checks in this
process, the python and lane checks replaced by stand-ins: no test reads the real home or PATH.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))

import agents_plug  # noqa: E402

OLD = ("agentroute", "claude-local", "localrig", "claude-agents")
REMEDY = "/agents:install-cli"


def python_ok(c):
    return [{"name": c["name"], "status": "ok", "detail": "3.12.0 at /stand/in", "remedy": None}]


def python_fail(c):
    return [{"name": c["name"], "status": "fail", "detail": "/stand/in does not run",
             "remedy": None}]


def lane_none(c):
    return [{"name": c["name"], "status": "note", "detail": agents_plug.NO_LANE, "remedy": None}]


class DanglingLinks(unittest.TestCase):

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="agents-ob11-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.home = os.path.join(self.t, "home")
        self.first = os.path.join(self.t, "first", "bin")
        self.second = os.path.join(self.t, "second", "bin")
        self.tree = os.path.join(self.t, "share", "agentik-agents", "1.0.0")
        for d in (self.home, self.first, self.second, self.tree):
            os.makedirs(d)
        env = {"PATH": os.pathsep.join([self.first, self.second]), "HOME": self.home,
               "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        kinds = mock.patch.dict(agents_plug.KINDS, {"python": python_ok, "lane": lane_none})
        kinds.start()
        self.addCleanup(kinds.stop)
        api = mock.patch.object(agents_plug, "api_checks", lambda *a, **k: [])
        api.start()
        self.addCleanup(api.stop)
        # install-cli's read of the API lane, off unless a case turns it on: no case reads the
        # real account
        self.lane = mock.Mock(return_value=False)
        seam = mock.patch.object(agents_plug, "_fanout_lane_on", self.lane, create=True)
        seam.start()
        self.addCleanup(seam.stop)

    def live(self, folder, name):
        """A link at `name` in `folder` to an executable file in the frozen tree."""
        target = os.path.join(self.tree, name)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(target, 0o755)
        link = os.path.join(folder, name)
        os.symlink(target, link)
        return link, target

    def dangling(self, folder, name):
        """A link at `name` in `folder` to a file in a tree that was removed."""
        gone = os.path.join(self.t, "share", "agentik-agents", "0.9.0")
        os.makedirs(gone, exist_ok=True)
        target = os.path.join(gone, name)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(target, 0o755)
        link = os.path.join(folder, name)
        os.symlink(target, link)
        shutil.rmtree(gone)
        return link, target

    def rows(self, name):
        doc = agents_plug.doctor()
        return [c for c in doc["checks"] if c["name"] == name]

    def expect_warn(self, name, link, target):
        rows = self.rows(name)
        self.assertEqual(rows, [{
            "name": name, "status": "warn",
            "detail": "%s is a link to %s, which does not exist" % (link, target),
            "remedy": REMEDY}])

    def test_r1_dangling_tool_link_is_a_warn(self):
        for name in ("agentik-agents", "agentik"):
            with self.subTest(name=name):
                link, target = self.dangling(self.first, name)
                self.expect_warn(name, link, target)

    def test_r1_dangling_before_a_live_one_is_a_warn(self):
        link, target = self.dangling(self.first, "agentik-agents")
        self.live(self.second, "agentik-agents")
        self.expect_warn("agentik-agents", link, target)

    def test_r1_live_tool_link_stays_ok(self):
        link, _ = self.live(self.first, "agentik-agents")
        self.assertEqual(self.rows("agentik-agents"), [
            {"name": "agentik-agents", "status": "ok", "detail": link, "remedy": None}])
        self.assertEqual(self.rows("agentik")[0]["status"], "note")

    def test_r1_live_first_and_dangling_later_is_no_warn(self):
        link, _ = self.live(self.first, "agentik-agents")
        self.dangling(self.second, "agentik-agents")
        self.assertEqual(self.rows("agentik-agents"), [
            {"name": "agentik-agents", "status": "ok", "detail": link, "remedy": None}])

    def test_relative_path_entry_skipped(self):
        # a relative entry ahead of the absolute ones holds a dangling link; R1 walks only the
        # absolute entries, so the live link in the first absolute one keeps its ok
        rel = os.path.join(self.t, "rel")
        os.makedirs(rel)
        self.dangling(rel, "agentik-agents")
        link, _ = self.live(self.first, "agentik-agents")
        here = os.getcwd()
        os.chdir(self.t)
        self.addCleanup(os.chdir, here)
        os.environ["PATH"] = os.pathsep.join(["rel", self.first])
        self.assertEqual(self.rows("agentik-agents"), [
            {"name": "agentik-agents", "status": "ok", "detail": link, "remedy": None}])

    def test_r2_dangling_old_name_is_a_warn(self):
        for name in OLD:
            with self.subTest(name=name):
                link, target = self.dangling(self.second, name)
                self.expect_warn(name, link, target)

    def test_r2_live_old_name_stays_a_note(self):
        for name in OLD:
            with self.subTest(name=name):
                link, _ = self.live(self.first, name)
                self.assertEqual(self.rows(name), [{
                    "name": name, "status": "note",
                    "detail": "%s (an old name's link, until 2026-12-31)" % link,
                    "remedy": None}])

    def test_r3_dangling_fanout_lane_off_says_rm(self):
        # install-cli leaves a claude-fanout path alone while the lane is off, so its fix is rm
        link, target = self.dangling(self.first, "claude-fanout")
        self.assertEqual(self.rows("claude-fanout"), [{
            "name": "claude-fanout", "status": "warn",
            "detail": "%s is a link to %s, which does not exist" % (link, target),
            "remedy": "rm %s" % link}])
        self.assertTrue(self.lane.called)

    def test_r3_dangling_fanout_lane_on_says_install_cli(self):
        self.lane.return_value = True
        link, target = self.dangling(self.first, "claude-fanout")
        self.expect_warn("claude-fanout", link, target)
        self.assertTrue(self.lane.called)

    def test_r3_absent_fanout_gives_no_row(self):
        self.assertIn("claude-fanout", [c["name"] for c in agents_plug.CHECKS])
        self.assertEqual(self.rows("claude-fanout"), [])

    def test_r3_live_fanout_gives_no_row(self):
        self.assertIn("claude-fanout", [c["name"] for c in agents_plug.CHECKS])
        self.live(self.first, "claude-fanout")
        self.assertEqual(self.rows("claude-fanout"), [])

    def doctor_json(self):
        out, err = io.StringIO(), io.StringIO()
        code = agents_plug.main(["1.0.0", "doctor", "--json"], out=out, err=err)
        return code, json.loads(out.getvalue())

    def test_r4_json_shape_and_exit_with_a_dangling_link(self):
        link, target = self.dangling(self.first, "agentik-agents")
        self.dangling(self.first, "claude-fanout")
        code, doc = self.doctor_json()
        self.assertEqual(doc["schema"], "agentik.doctor/1")
        for c in doc["checks"]:
            self.assertEqual(sorted(c), ["detail", "name", "remedy", "status"], c)
        warned = [c["name"] for c in doc["checks"] if c["status"] == "warn"]
        self.assertIn("agentik-agents", warned)
        self.assertIn("claude-fanout", warned)
        self.assertEqual(doc["warned"], len(warned))
        self.assertEqual(doc["failed"], 0)
        self.assertEqual(code, 0)
        with mock.patch.dict(agents_plug.KINDS, {"python": python_fail}):
            code, doc = self.doctor_json()
        self.assertEqual(doc["failed"], 1)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
