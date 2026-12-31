"""qa2-harness-sanitization: the start hook's line from `status --check` carries no escape, direction
mark, unbounded text or file started from the working folder (R1 to R4); an unread usage window
reads `unknown`, never `steady` (R5, R6); `sync` keeps a user's own `statusLine` (R7).

The check's and the full read's cases run the CLI in its own process, as
tests/test_hr1_spec_revisions.py does: a stub `agentik-spec` on a temp PATH, a temp HOME. The
band and status-line cases run in this process under a temp HOME, XDG folders and a PATH that
holds no `agy` or `auggie`; `subprocess.run` is faked for the workflow script.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
import unittest
from unittest import mock

from agentik_harness import agy_assets, statusline, sync
from agentik_harness.band import classify_band, collect_band_snapshot, format_band_markdown, read_agy_usage
from agentik_harness.hooks import handle_hook_event
from agentik_harness.statusline import render_statusline
from agentik_suite import status
from agentik_term import term
from tests.test_harness import HarnessBase
from tests.test_hr1_spec_revisions import (CONTROL, LIB, RUN, STUB, SYSTEM_PATH, SpecRevisionsBase, answer,
                                          describe, entry)
from tests._timing import scaled

LINE_MAX = 1024
HIDDEN = ("Cc", "Cf", "Cs")

# R1: each hostile sequence, put inside the key `auth` as "au" + seq + "th"
HOSTILE = {
    "csi7": "\x1b[31m",
    "csi8": "\x9b31m",
    "osc_bel": "\x1b]0;pwned\x07",
    "osc_st": "\x1b]0;pwned\x1b\\",
    "dcs": "\x1bPq#0;2;0;0;0\x1b\\",
    "u202e": "‮",
    "u2066": "⁦",
    "u200b": "​",
    "ufeff": "﻿",
    "u00ad": "­",
    "u2060": "⁠",
}


def hidden(text):
    return [c for c in text if c != "\n" and unicodedata.category(c) in HIDDEN]


def raw(schema="agentik.spec.status-check/1", ok=True, waiting=(), unreadable=(), drop=()):
    obj = {"schema": schema, "ok": ok, "tool": "spec", "waiting": list(waiting),
           "unreadable": list(unreadable)}
    for key in drop:
        obj.pop(key)
    return json.dumps(obj) + "\n"


class CheckSanitizeTest(SpecRevisionsBase):
    """R1 to R4 in the check's text, its --json and the full read."""

    def assert_clean_lines(self, out):
        for line in out.splitlines():
            self.assertLessEqual(len(line), LINE_MAX, line[:120])
            self.assertEqual(hidden(line), [], repr(line[:200]))
            self.assertIsNone(CONTROL.search(line), repr(line[:200]))

    def assert_hostile_key(self, seq):
        self.spec(answer([entry("au" + seq + "th", 3, "/w/req/a‮uth.md")]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assert_clean_lines(out)
        for residue in ("[31m", "31m", "]0;", "pwned", "q#0", "\\"):
            self.assertNotIn(residue, out)
        self.assertIn("auth", out)
        rc, obj, text = self.check_json()
        self.assertEqual(rc, 1)
        waiting = obj["revisions"]["waiting"]
        self.assertEqual(waiting[0]["key"], "auth")
        self.assertEqual(waiting[0]["path"], "/w/req/a‮uth.md")  # a path is data: raw

    def test_r1_key_cleans_to_empty_counts_nothing(self):
        self.spec(answer([entry("\x1b[31m​‮", 3, "/w/req/auth.md")]))
        self.assertEqual(self.check(), (0, "", ""))
        rc, obj, _ = self.check_json()
        self.assertEqual(rc, 0)
        self.assertEqual(obj["revisions"]["state"], "changed")
        self.assertEqual(obj["revisions"]["waiting"], [])
        full = self.full()
        self.assertIsNone(full["owner"]["revisions"])
        self.assertEqual(self.source(full, "revisions")["state"], "changed")
        self.assertEqual([h for h in full["hand"] if h["part"] == "owner"], [])

    def test_r1_full_read_hand_names(self):
        self.spec(answer([entry("au‮\x1b]0;x\x07th⁦", 3, "/w/req/auth.md")],
                         ["/w/‮bad​.md"]))
        owner = [h for h in self.full()["hand"] if h["part"] == "owner"]
        self.assertEqual([h["name"] for h in owner], ["auth", "/w/bad.md"])

    def test_r2_waiting_path_at_512_and_513(self):
        p512 = "/" + "a" * 511
        self.spec(answer([entry("auth", 3, p512)]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertIn("agentik spec intake " + p512, out)
        self.assert_clean_lines(out)
        self.spec(answer([entry("auth", 3, p512 + "b")]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertNotIn("spec intake", out)
        self.assertIn("agentik spec status --check", out)
        self.assert_clean_lines(out)

    def test_r2_unreadable_path_at_512_and_513(self):
        p512 = "/" + "u" * 511
        self.spec(answer([], [p512]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertIn(p512 + " cannot be read", out)
        self.spec(answer([], [p512 + "v"]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertNotIn("u" * 400, out)
        self.assertIn("a requirements file cannot be read", out)
        self.assert_clean_lines(out)

    def test_r2_paths_of_100_kb(self):
        big = "/" + "x" * (100 * 1024)
        self.spec(answer([entry("k" * 5000, 3, big)], [big]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertEqual(len(out.splitlines()), 2, out[:300])
        self.assert_clean_lines(out)
        full = self.full()
        owner = [h for h in full["hand"] if h["part"] == "owner"]
        self.assertEqual(owner[0]["remedy"], "agentik spec status --check")
        self.assertLessEqual(len(owner[1]["name"]), status.PATH_MAX)
        self.assertLessEqual(len(owner[0]["name"]), status.TEXT_MAX)

    def test_r2_quoted_path_keeps_the_line_bound(self):
        self.spec(answer([entry("auth", 3, "/" + "'" * 511)], ["/" + "'" * 511]))
        rc, out, err = self.check()
        self.assertEqual(rc, 1, err)
        self.assertEqual(len(out.splitlines()), 2, out[:300])
        self.assert_clean_lines(out)

    def test_r2_revision_bound(self):
        self.spec(answer([entry("auth", 10 ** 30, "/w/req/auth.md")]))
        self.assertEqual(self.check(), (0, "", ""))
        rc, obj, out = self.check_json()
        self.assertEqual(obj["revisions"]["state"], "changed", out)
        self.assertIsNone(self.full()["owner"]["revisions"])
        for bad in (2 ** 53 + 1, -(2 ** 53) - 1, 1e300):
            self.spec(answer([entry("auth", bad, "/w/req/auth.md")]))
            self.assertEqual(self.check(), (0, "", ""), bad)
        for good in (2 ** 53, -(2 ** 53)):
            self.spec(answer([entry("auth", good, "/w/req/auth.md")]))
            rc, out, err = self.check()
            self.assertEqual(rc, 1, err)
            self.assertIn("revision %d waits" % good, out)
            self.assert_clean_lines(out)

    def assert_not_counted(self, text, field):
        self.spec(text)
        self.assertEqual(self.check(), (0, "", ""))
        rc, obj, out = self.check_json()
        self.assertEqual(rc, 0)
        self.assertEqual(obj["revisions"], {"state": "changed", "ms": obj["revisions"]["ms"],
                                            "waiting": [], "unreadable": []})
        full = self.full()
        self.assertIsNone(full["owner"]["revisions"])
        src = self.source(full, "revisions")
        self.assertEqual(src["state"], "changed")
        self.assertIn(field, src["fields"])
        self.assertEqual([h for h in full["hand"] if h["part"] == "owner"], [])

    def r4_stub(self, folder):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "spec.json"), "w", encoding="utf-8") as fh:
            json.dump({"log": self.log, "pids": self.pids, "describe": describe(),
                       "answer": answer([entry("auth", 3, "/w/req/auth.md")]), "exit": 0,
                       "sleep": None}, fh)
        path = os.path.join(folder, "agentik-spec")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(STUB)
        os.chmod(path, 0o755)

    def check_with_path(self, path):
        env = dict(self.env(), PATH=path)
        proc = subprocess.run([sys.executable, "-c", RUN, LIB, "status", "--check"], cwd=self.work,
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def log_text(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log, encoding="utf-8") as fh:
            return fh.read()

    def test_r4_empty_path_entry_starts_no_file(self):
        self.r4_stub(self.work)
        self.assertEqual(self.check_with_path(":" + SYSTEM_PATH), (0, "", ""))
        self.assertEqual(self.log_text(), "")

    def test_r4_relative_path_entry_starts_no_file(self):
        self.r4_stub(os.path.join(self.work, "rel"))
        self.assertEqual(self.check_with_path("rel:" + SYSTEM_PATH), (0, "", ""))
        self.assertEqual(self.log_text(), "")


def _r1_case(name, seq):
    def test(self):
        self.assert_hostile_key(seq)
    test.__name__ = "test_r1_hostile_key_%s" % name
    return test


for _name, _seq in HOSTILE.items():
    setattr(CheckSanitizeTest, "test_r1_hostile_key_%s" % _name, _r1_case(_name, _seq))

R3_CASES = {
    "schema_other_tool": (dict(schema="agentik.other.status/1"), "schema"),
    "schema_word": (dict(schema="something-else"), "schema"),
    "schema_number": (dict(schema=5), "schema"),
    "schema_missing": (dict(drop=("schema",)), "schema"),
    "ok_false": (dict(ok=False), "ok"),
    "ok_missing": (dict(drop=("ok",)), "ok"),
    "ok_string": (dict(ok="true"), "ok"),
    "ok_one": (dict(ok=1), "ok"),
}


def _r3_case(kwargs, field):
    def test(self):
        self.assert_not_counted(raw(waiting=[entry("auth", 3, "/w/req/auth.md")], **kwargs), field)
    return test


for _name, (_kw, _field) in R3_CASES.items():
    setattr(CheckSanitizeTest, "test_r3_%s" % _name, _r3_case(_kw, _field))


class PsFallbackTest(unittest.TestCase):
    """R4: the `ps` fallback takes only an absolute path."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa2-ps-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.tmp)
        os.makedirs(os.path.join(self.tmp, "rel"))
        for folder in (self.tmp, os.path.join(self.tmp, "rel")):
            path = os.path.join(folder, "ps")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, 0o755)

    def test_r4_ps_fallback_takes_only_an_absolute_path(self):
        with mock.patch.object(status, "PS", os.path.join(self.tmp, "none", "ps")):
            self.assertIsNone(status.ps_argv({"PATH": ""}))
            self.assertIsNone(status.ps_argv({"PATH": ":"}))
            self.assertIsNone(status.ps_argv({"PATH": "rel"}))
            self.assertIsNone(status.ps_argv({"PATH": ":rel:."}))
            got = status.ps_argv({"PATH": ":rel:" + os.path.join(self.tmp, "rel")})
            self.assertEqual(got[0], os.path.join(self.tmp, "rel", "ps"))


GROUPS = ("gemini-5h", "gemini-weekly", "3p-5h", "3p-weekly")


def usage(**fractions):
    """An `agy usage --json` answer with one group per keyword (`gemini_5h=0.9`)."""
    groups = []
    for key, frac in fractions.items():
        g = {"id": key.replace("_", "-"), "reset_time": "2026-12-06T08:00:00Z"}
        if frac is not ABSENT:
            g["remaining_fraction"] = frac
        groups.append(g)
    return {"command": {"data": {"groups": groups}}}


ABSENT = object()
NOW = 1796533200.0


class UsageUnreadTest(HarnessBase):
    """R5 and R6 under a temp HOME, with no `agy` or `auggie` on PATH."""

    def setUp(self):
        super().setUp()
        empty = os.path.join(self.tmp, "bin")
        os.makedirs(empty)
        os.environ["PATH"] = empty + ":/usr/bin:/bin"
        os.environ["AGENTIK_AUGGIE_BIN"] = ""

    def assert_unknown(self, res, models=None):
        fast = (models or {}).get("workhorse_fast", "flash_lite")
        self.assertEqual(res["band"], "unknown")
        self.assertFalse(res["source_available"])
        self.assertEqual(res["max_workers"], 0)
        self.assertTrue(res["routine_only"])
        self.assertEqual(res["sleep_seconds"], 0)
        self.assertEqual(res["design_model"], fast)
        self.assertEqual(res["build_model"], fast)
        self.assertIn("agentik harness band --refresh", res["action"])

    def test_r5_no_answer_or_no_group(self):
        for raw_usage in (None, {}, [], "text", 7, {"groups": []},
                          {"command": {"data": {"groups": [{"id": "other-5h", "remaining_fraction": 0.5}]}}}):
            self.assert_unknown(classify_band(raw_usage, now=NOW))
        prefs = {"models": {"agy": {"workhorse_fast": "tiny", "frontier": "big"}}}
        self.assert_unknown(classify_band(None, prefs=prefs, now=NOW), prefs["models"]["agy"])

    def test_r5_a_present_group_without_a_figure(self):
        for bad in (ABSENT, True, False, "0.5", "abc", None, float("nan"), float("inf"),
                    float("-inf"), -0.01, 1.01, [0.5], {"v": 1}):
            for gid in GROUPS:
                kw = {"gemini_5h": 0.9, "gemini_weekly": 0.9}
                kw[gid.replace("-", "_")] = bad
                self.assert_unknown(classify_band(usage(**kw), now=NOW))

    def test_r5_never_raises_on_any_content(self):
        shapes = (
            {"data": {"groups": 5}},
            {"data": {"groups": [{"id": "x", "buckets": 5}]}},
            {"data": {"groups": [{"id": "x", "buckets": [{"id": "gemini-5h", "remaining_fraction": "x"}]}]}},
            {"command": {"data": []}},
            {"command": "x", "data": {"groups": [{"id": "gemini-5h", "remaining_fraction": 0.5,
                                                  "reset_time": 12}]}},
        )
        for shape in shapes:
            res = classify_band(shape, now=NOW)
            self.assertIn(res["band"], ("unknown", "steady"), shape)
        self.assert_unknown(classify_band(shapes[2], now=NOW))
        # an answer with a figure is unchanged
        ok = classify_band(usage(gemini_5h=0.9, gemini_weekly=0.97), now=NOW)
        self.assertEqual(ok["band"], "steady")
        self.assertTrue(ok["source_available"])
        self.assertAlmostEqual(ok["used_5h"], 0.1, places=4)

    def test_r5_override_that_does_not_parse(self):
        env = dict(os.environ, AGENTIK_AGY_USAGE_JSON="{not json")
        self.assertEqual(read_agy_usage(env=env), (None, "unreadable"))
        bad = os.path.join(self.tmp, "usage.json")
        self.write(bad, "[[[")
        env = dict(os.environ, AGENTIK_AGY_USAGE_JSON=bad)
        self.assertEqual(read_agy_usage(env=env), (None, "unreadable"))
        snap = collect_band_snapshot(cwd=self.repo, env=env)
        self.assert_unknown(snap["band"])

    def test_r6_band_and_markdown_say_unknown(self):
        snap = collect_band_snapshot(cwd=self.repo)
        self.assert_unknown(snap["band"])
        self.assertIn("band `unknown`", format_band_markdown(snap))
        rc, out, err = self.run_cli("band", "--repo", self.repo, "--plain")
        self.assertEqual(rc, 0, err)
        self.assertIn("unknown", out)
        self.assertNotIn("steady", out)

    def tones(self, payload, **kw):
        calls = []
        real = term.paint_token

        def paint(text, token, mode):
            calls.append((text, token))
            return real(text, token, mode)

        with mock.patch.object(statusline.term, "paint_token", side_effect=paint):
            line = render_statusline(payload, color=False, now=NOW, **kw)
        return line, calls

    def test_r6_antigravity_line_reads_unknown_in_the_warning_tone(self):
        line, calls = self.tones({"conversation_id": "c-agy", "cwd": self.repo, "agent_state": "idle"},
                                 host="agy")
        self.assertIn("band unknown", line)
        self.assertIn(("unknown", term.TokenWarn), calls)

    def test_r6_antigravity_line_shows_the_figures_read_beside_an_unknown_band(self):
        for weekly in ({"remaining_fraction": None}, {"remaining_fraction": "bad"}):
            line, calls = self.tones({"conversation_id": "c-agy", "cwd": self.repo, "quota": {
                "gemini-5h": {"remaining_fraction": 1.0}, "gemini-weekly": weekly}}, host="agy")
            self.assertIn("band unknown (gemini 5h 0% · 7d ?)", line)
            self.assertIn(("unknown", term.TokenWarn), calls)
        line, _ = self.tones({"conversation_id": "c-agy", "cwd": self.repo, "quota": {
            "gemini-5h": {"remaining_fraction": None}}}, host="agy")
        self.assertIn("band unknown ", line)
        self.assertNotIn("5h", line)

    def test_r6_auggie_line_reads_unknown_in_the_warning_tone(self):
        line, calls = self.tones({"session_id": "aug-qa2", "cwd": self.repo, "client": "auggie",
                                  "model": "Claude Sonnet 4.5"}, host="auggie")
        self.assertIn("band unknown", line)
        self.assertNotIn("steady", line)
        self.assertIn(("unknown", term.TokenWarn), calls)

    def test_r6_claude_line_omits_the_band_with_no_figure(self):
        payload = {"hook_event_name": "Status", "session_id": "cc-qa2", "cwd": self.repo,
                   "model": {"id": "claude-opus-5-5", "display_name": "Opus"}}
        line, _ = self.tones(payload, host="claude")
        self.assertNotIn("band", line)
        self.assertNotIn("steady", line)
        self.assertIn("ctx ", line)
        payload["rate_limits"] = {"five_hour": {"used_percentage": 14, "resets_at": NOW + 3600}}
        line, _ = self.tones(payload, host="claude")
        self.assertIn("band steady (5h 14%", line)

    def test_r6_antigravity_start_notice_names_unknown(self):
        resp = handle_hook_event("SessionStart", {"conversationId": "c-qa2", "cwd": self.repo})
        self.assertIn("Agentik pacing band is `unknown`", json.dumps(resp))

    def test_r20_antigravity_turn_notice_names_unknown_once(self):
        """With usage unread the first turn's system message names the band, the second's does not."""
        log = os.path.join(self.repo, "transcript.jsonl")
        self.write(log, '{"type":"PLANNER_RESPONSE","input_tokens":175000}\n')
        payload = {"conversationId": "c-qa2-turn", "cwd": self.repo, "transcriptPath": log}
        first, second = [handle_hook_event("PreInvocation", dict(payload))["injectSteps"][0]["systemMessage"]
                         for _ in range(2)]
        self.assertIn("Agentik pacing band is `unknown`", first["systemMessage"])
        self.assertIn("agentik harness band --refresh", first["systemMessage"])
        self.assertEqual(second["systemMessage"], "")
        for step in (first, second):
            self.assertIn("[meter:", step["metadata"]["user_markdown"])


class WorkflowScriptTest(unittest.TestCase):
    """R6: the unattended workflow script halts before a packet where the band is unread."""

    def setUp(self):
        files = agy_assets.render_agy_plugin_files({})
        self.files = files
        body = files["skills/unattended/scripts/orchestrate.py"]
        head, _, rest = body.partition("import json\n")
        source = "def _workflow(args, phase, agent):\n" + textwrap.indent("import json\n" + rest, "    ")
        self.space = {}
        exec(compile(source, "orchestrate.py", "exec"), self.space)

    def run_script(self, fake, packets=None):
        if packets is None:
            packets = [{"name": "p1", "brief": "b1"}]
        built = []

        class Phase:
            def __init__(self, name):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def agent(brief, **kw):
            built.append(brief)
            return "done"

        with mock.patch("subprocess.run", side_effect=fake):
            out = self.space["_workflow"]({"packets": packets, "repo": "/r"}, Phase, agent)
        return json.loads(out), built

    def test_validate_every_brief_before_band_or_dispatch(self):
        for bad in (None, [], "text", {}, {"brief": None}, {"brief": 7}, {"brief": ""}, {"brief": "  "}):
            with self.subTest(bad=bad):
                packets = [{"brief": "first"}, bad, {"brief": "last"}]
                result, built = self.run_script(AssertionError("unexpected usage read"), packets)
                self.assertEqual(built, [])
                self.assertEqual(result["completed"], [])
                self.assertEqual(result["halted"]["reason"], "invalid_packet")
                self.assertEqual(result["halted"]["index"], 1)
                self.assertEqual(result["halted"]["remaining_packets"], packets)

    def test_invalid_packet_container_halts_and_empty_list_finishes(self):
        fake = AssertionError("unexpected usage read")
        result, built = self.run_script(fake, {"brief": "one"})
        self.assertEqual(built, [])
        self.assertEqual(result["halted"]["reason"], "invalid_packets")
        self.assertEqual(self.run_script(fake, []), ({"completed": [], "halted": None}, []))

    def test_after_success_only_unstarted_packets_remain(self):
        packets = [{"brief": "first"}, {"brief": "second"}, {"brief": "third"}]
        steady = subprocess.CompletedProcess([], 0, '{"band":{"band":"steady"}}')
        reserve = subprocess.CompletedProcess([], 0, '{"band":{"band":"reserve"}}')
        for stop, reason in ((reserve, "reserve"), (subprocess.TimeoutExpired("band", 15), "usage_unreadable")):
            with self.subTest(reason=reason):
                result, built = self.run_script([steady, stop], packets)
                self.assertEqual(len(built), 2)
                self.assertEqual(built[0], "first")
                self.assertEqual(len(result["completed"]), 1)
                self.assertEqual(result["halted"]["reason"], reason)
                self.assertEqual(result["halted"]["remaining_packets"], packets[1:])

    def test_r6_workflow_halts_where_usage_is_unread(self):
        def proc(code=0, out=""):
            return lambda *a, **kw: subprocess.CompletedProcess(a[0], code, out, "")

        def timeout(*a, **kw):
            raise subprocess.TimeoutExpired(a[0], 15)

        def missing(*a, **kw):
            raise FileNotFoundError("agentik-harness")

        unknown = json.dumps({"band": {"band": "unknown", "max_workers": 0}})
        for fake in (proc(code=1), timeout, missing, proc(out="not json"), proc(out="[1]"),
                     proc(out=""), proc(out=unknown), proc(out=json.dumps({"band": "x"}))):
            result, built = self.run_script(fake)
            self.assertEqual(built, [])
            self.assertEqual(result["completed"], [])
            self.assertEqual(result["halted"]["reason"], "usage_unreadable")
            self.assertEqual(result["halted"]["remaining_packets"], [{"name": "p1", "brief": "b1"}])
        steady = json.dumps({"band": {"band": "steady", "build_model": "flash"}})
        result, built = self.run_script(proc(out=steady))
        self.assertEqual(built[0], "b1")  # the builder, then the reviewer
        self.assertEqual(len(built), 2)
        self.assertIsNone(result["halted"])

    def test_r6_rendered_band_lists_say_what_unknown_means(self):
        self.assertIn("in `unknown`", self.files["rules/AGENTS.md"])
        self.assertIn("- `unknown`:", self.files["skills/unattended/SKILL.md"])
        self.assertIn("`unknown`", self.files["skills/unattended/scripts/orchestrate.py"].split('"""')[1])


class SyncStatusLineTest(unittest.TestCase):
    """R7: `sync` replaces only agentik's own forms of a `statusLine` command."""

    AGENTIK = (
        "~/.local/bin/agentik-harness statusline --host claude",
        "agentik-harness statusline",
        "/opt/bin/" + "claude-" + "session statusline",
        "/opt/bin/" + "claude-" + "code-session statusline --host claude",
        "agentik harness statusline --host claude",
        "/usr/local/bin/agentik harness statusline",
        "python3 -m claude_session.statusline",
        "/usr/bin/python3.12 -m claude_session.statusline",
        "bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
        'sh "${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh"',
        "/bin/bash $CLAUDE_PLUGIN_ROOT/hooks/band-statusline.sh",
    )
    CUSTOM = (
        "/usr/local/bin/custom-statusline",
        "npx ccstatusline",
        "/opt/tools/agentik/bar.sh",
        "bash ${CLAUDE_PLUGIN_ROOT}/run.sh",
        "bash /opt/x/hooks/band-statusline.sh",
        "bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh --more",
        "/opt/bin/" + "claude-" + "code-session statusline --x",
        "agentik-harness statusline 2>/dev/null",
        "agentik-harness statusline --host claude mine",
        "agentik-harness statusline --host",
        "agentik harness statusline mine",
        "python3 -m claude_session.statusline mine",
        "agentik-harness status",
        "agentik statusline",
        "python3 -m claude_session.other",
        "python3 /opt/claude_session/statusline.py",
        "sh -c 'agentik-harness statusline'",
        "echo agentik statusline",
        "agentik-harness 'statusline",
        "zsh ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
    )

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qa2-sync-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "settings.json")
        self.env = {"HOME": self.tmp}
        self.want = os.path.join(self.tmp, ".local", "bin", "agentik-harness") + " statusline --host claude"

    def sync(self, value, force=False, absent=False):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({} if absent else {"statusLine": value}, fh)
        got = sync._sync_claude_statusline(self.path, force=force, env=self.env)
        with open(self.path, encoding="utf-8") as fh:
            return got, json.load(fh).get("statusLine")

    def test_r7_agentik_forms_upgraded_and_custom_kept(self):
        for cmd in self.AGENTIK:
            got, line = self.sync({"type": "command", "command": cmd})
            self.assertEqual(got, "wrote", cmd)
            self.assertEqual(line["command"], self.want, cmd)
        for cmd in self.CUSTOM:
            got, line = self.sync({"type": "command", "command": cmd})
            self.assertEqual(got, "preserved_custom", cmd)
            self.assertEqual(line, {"type": "command", "command": cmd}, cmd)
            got, line = self.sync({"type": "command", "command": cmd}, force=True)
            self.assertEqual((got, line["command"]), ("wrote", self.want), cmd)

    def test_r7_not_an_object_or_another_type_kept_unless_force(self):
        for value in ("bar.sh", 5, ["x"], True,
                      {"type": "static", "command": "agentik-harness statusline"},
                      {"type": "text", "text": "hi"},
                      {"type": "command", "command": 5}):
            got, line = self.sync(value)
            self.assertEqual((got, line), ("preserved_custom", value), value)
            got, line = self.sync(value, force=True)
            self.assertEqual((got, line["command"]), ("wrote", self.want), value)
        for value in ({}, {"type": "command"}, {"command": ""}, {"type": "command", "command": None},
                      {"padding": 2}):
            got, line = self.sync(value)
            self.assertEqual((got, line["command"]), ("wrote", self.want), value)
        got, line = self.sync(None, absent=True)
        self.assertEqual((got, line["command"]), ("wrote", self.want))

    def test_r11_a_shell_list_is_the_users(self):
        for cmd in ("agentik-harness statusline && /usr/local/bin/mine",
                    "agentik-harness statusline --host claude | /usr/local/bin/my-filter",
                    "agentik-harness statusline > /tmp/x; cat /tmp/x | mine",
                    "agentik-harness statusline; /usr/local/bin/mine",
                    "agentik-harness statusline;mine",
                    "agentik-harness statusline & mine",
                    "agentik harness statusline|tee /tmp/x",
                    "/opt/bin/" + "claude-" + "session statusline||true",
                    "python3 -m claude_session.statusline || echo fallback",
                    "bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh && mine",
                    # an operator inside a quoted word is no list, and no character of R21's set
                    "agentik-harness statusline --host 'a;b'"):
            got, line = self.sync({"type": "command", "command": cmd})
            self.assertEqual((got, line), ("preserved_custom", {"type": "command", "command": cmd}), cmd)
            got, line = self.sync({"type": "command", "command": cmd}, force=True)
            self.assertEqual((got, line["command"]), ("wrote", self.want), cmd)

    def test_r14_a_second_program_is_the_users(self):
        launchers = ("agentik-harness statusline", "agentik harness statusline",
                     "/opt/bin/" + "claude-" + "session statusline",
                     "python3 -m claude_session.statusline")
        tails = ("\n/usr/local/bin/mine", " --host claude\n/usr/local/bin/mine", " --host\nmine",
                 ' --host "$(/usr/local/bin/mine)"', " --host $(mine)", " $(mine)",
                 " --host `mine`", ' --host "`/usr/local/bin/mine`"', " `mine`",
                 " --host <(mine)", " <(mine)", " --host claude <(mine)", " --host >(mine)")
        for cmd in [a + b for a in launchers for b in tails] + [
                "$(mine)/agentik-harness statusline", "`mine`/agentik-harness statusline",
                "bash $(mine)${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
                "bash\n${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh"]:
            with self.subTest(cmd=cmd):
                got, line = self.sync({"type": "command", "command": cmd})
                self.assertEqual((got, line), ("preserved_custom", {"type": "command", "command": cmd}))
                got, line = self.sync({"type": "command", "command": cmd}, force=True)
                self.assertEqual((got, line["command"]), ("wrote", self.want))

    def assert_kept_without_force(self, cmd):
        """`cmd` is the user's: every byte of the file stays, and `--force` alone replaces it."""
        value = {"type": "command", "command": cmd, "padding": 1}
        got, line = self.sync(value)
        self.assertEqual((got, line), ("preserved_custom", value))
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), json.dumps({"statusLine": value}))
        got, line = self.sync(value, force=True)
        self.assertEqual((got, line["command"]), ("wrote", self.want))

    def test_r21_a_joined_redirection_or_assignment_is_the_users(self):
        session = "claude-" + "session"
        for cmd in ("/opt/mine>/tmp/agentik-harness statusline",
                    "/opt/mine</dev/null>/tmp/agentik-harness statusline",
                    "/opt/mine>/tmp/agentik harness statusline",
                    "/opt/mine>/tmp/" + session + " statusline",
                    "/opt/mine>/tmp/python3 -m claude_session.statusline",
                    ">/tmp/agentik-harness statusline",
                    "X=/agentik-harness statusline",
                    "X=/agentik harness statusline",
                    "X=/python3 -m claude_session.statusline",
                    "X=/bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
                    "/opt/mine>/tmp/bash ${CLAUDE_PLUGIN_ROOT}/hooks/band-statusline.sh",
                    "agentik-harness statusline --host claude>/tmp/x",
                    "agentik-harness statusline --host claude>>/tmp/x",
                    "agentik-harness statusline --host claude&>/tmp/x",
                    "agentik-harness statusline --host claude>&/tmp/x",
                    "agentik-harness statusline --host >/tmp/x",
                    "agentik-harness\rstatusline",
                    "agentik harness statusline --host claude>/tmp/x",
                    "python3 -m claude_session.statusline --host claude>/tmp/x"):
            with self.subTest(cmd=cmd):
                self.assert_kept_without_force(cmd)

    def test_r21_a_substitution_of_another_shell_is_the_users(self):
        for launcher in ("agentik-harness statusline", "agentik harness statusline",
                         "python3 -m claude_session.statusline"):
            for host in ('"${ mine; }"', '"${| mine; }"', "=(prog)"):
                with self.subTest(launcher=launcher, host=host):
                    self.assert_kept_without_force("%s --host %s" % (launcher, host))

    def test_r21_a_word_with_a_character_outside_the_set_is_the_users(self):
        for char in "<>=(){}$*?[]!#;&|`\\'\"\t\r\n%^":
            for cmd in ("agentik-harness statusline --host " + shlex.quote("claude%sx" % char),
                        shlex.quote("/opt/a%sb/agentik-harness" % char) + " statusline",
                        shlex.quote("/opt/a%sb/agentik" % char) + " harness statusline",
                        shlex.quote("/opt/a%sb/python3" % char) + " -m claude_session.statusline"):
                with self.subTest(char=char, cmd=cmd):
                    self.assert_kept_without_force(cmd)

    def test_r21_a_word_of_the_set_alone_is_agentiks(self):
        for cmd in ("'/opt/My Tools_1.2/a-b+c:d@e,f~g/agentik-harness' statusline --host 'my host'",
                    "/opt/ren\u00e9/.local/bin/agentik-harness statusline --host claude"):
            with self.subTest(cmd=cmd):
                got, line = self.sync({"type": "command", "command": cmd})
                self.assertEqual((got, line["command"]), ("wrote", self.want))

    def test_r21_every_line_sync_writes_reads_as_agentiks(self):
        """Whatever `sync` writes as a `statusLine`, for each host, a later `sync` upgrades (a home
        that moved stands for the change). `codex` writes from the owner's terminal alone, and its
        preview names no `statusLine`."""
        written = []
        for host in ("claude", "agy", "auggie", "all"):
            home = os.path.join(self.tmp, host)
            env = {"HOME": home, "PATH": "/usr/bin:/bin", "XDG_STATE_HOME": os.path.join(home, "state")}
            os.makedirs(os.path.join(home, ".claude"))
            sync.sync_targets(host=host, repos=[home], env=env)
            for folder, _, names in os.walk(home):
                for name in names:
                    path = os.path.join(folder, name)
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                    if "statusLine" in text:
                        self.assertTrue(name.endswith(".json"), path)
                        written.append((host, path, json.loads(text)["statusLine"]))
        self.assertEqual([host for host, _, _ in written], ["claude", "all"])
        for host, path, line in written:
            with self.subTest(host=host, line=line):
                got = sync._sync_claude_statusline(path, env=self.env)
                with open(path, encoding="utf-8") as fh:
                    self.assertEqual((got, json.load(fh)["statusLine"]), ("wrote", dict(line, command=self.want)))
                self.assertEqual(sync._sync_claude_statusline(path, env=self.env), "fresh")
        env = {"HOME": self.tmp, "PATH": "/usr/bin:/bin", "XDG_STATE_HOME": os.path.join(self.tmp, "state")}
        res = sync.sync_targets(host="codex", repos=[self.tmp], env=env, dry_run=True)
        self.assertNotIn("statusLine", json.dumps(res))

    ODD_HOMES = ("a=b", "a%b", "a#b", "a(b", "Zoe\u0308", "a b", "a'b")

    def test_r22_the_line_sync_writes_now_is_agentiks_under_any_home(self):
        for name in self.ODD_HOMES:
            with self.subTest(home=name):
                self.env = {"HOME": os.path.join(self.tmp, name)}
                got, line = self.sync(None, absent=True)
                self.assertEqual(got, "wrote")
                self.assertEqual(sync._sync_claude_statusline(self.path, env=self.env), "fresh")
                got, again = self.sync({"type": "command", "command": line["command"]})
                self.assertEqual((got, again), ("wrote", line))  # the interval alone is filled

    def test_r22_an_older_form_under_a_home_outside_the_set_is_kept(self):
        for name in self.ODD_HOMES:
            home = os.path.join(self.tmp, name)
            self.env = {"HOME": home}
            self.want = home + "/.local/bin/agentik-harness statusline --host claude"
            for cmd in (home + "/.local/bin/agentik-harness statusline",
                        home + "/.local/bin/" + "claude-" + "session statusline --host claude",
                        self.want + " "):
                with self.subTest(home=name, cmd=cmd):
                    self.assert_kept_without_force(cmd)

    def test_r22_the_scripts_word_is_held_to_the_set_beside_one_naming(self):
        script = "/hooks/band-statusline.sh"
        for var in ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT"):
            for word in ("/opt/mine>/tmp/" + var, "/opt/mine</dev/null>/tmp" + var, "/opt/mine>" + var,
                         "$X" + var, "${X}" + var, "/opt/*" + var, var + "/a=b", var + var, var + "/%x",
                         "'/opt/a;b'" + var, "/opt/mine;" + var):
                with self.subTest(word=word):
                    self.assert_kept_without_force("bash " + word + script)
                    self.assert_kept_without_force("/bin/sh " + word + script)
        for word in ("/opt/CLAUDE_PLUGIN_ROOT", "$CLAUDE_PLUGIN_ROOT_OLD", "${CLAUDE_PLUGIN_ROOT:-/opt}",
                     "$OLD_CLAUDE_PLUGIN_ROOT"):
            with self.subTest(word=word):
                self.assert_kept_without_force("bash " + word + script)

    def test_r24_the_scripts_word_is_the_variable_and_the_scripts_path_alone(self):
        """Review 4's F1: a path of the user's before the variable, after it or between, runs the
        user's own file where the variable is unset (or, for the last three, in one shell)."""
        script = "/hooks/band-statusline.sh"
        for cmd in ("bash /opt/mine${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash ${CLAUDE_PLUGIN_ROOT}/opt/mine" + script,
                    "sh /opt/mine$CLAUDE_PLUGIN_ROOT" + script,
                    "bash ~/mine${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash ./mine${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash /opt/mine/${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash ${CLAUDE_PLUGIN_ROOT}/../mine" + script,
                    "bash ${CLAUDE_PLUGIN_ROOT}/" + script,
                    "bash $CLAUDE_PLUGIN_ROOT:h/mine" + script,
                    "bash $CLAUDE_PLUGIN_ROOT\u00e9" + script,
                    "bash -c${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash /opt/mine\\ ${CLAUDE_PLUGIN_ROOT}" + script,
                    "bash '/opt/mine '${CLAUDE_PLUGIN_ROOT}" + script):
            with self.subTest(cmd=cmd):
                self.assert_kept_without_force(cmd)

    def test_r25_a_naming_the_shell_does_not_expand_is_the_users(self):
        """Review 4's N1: in single quotes, or after a backslash, the word names a folder whose
        name is the variable's text."""
        script = "/hooks/band-statusline.sh"
        for var in ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT"):
            for word in ("'%s%s'" % (var, script), "'%s'%s" % (var, script), "\\" + var + script,
                         '"\\%s%s"' % (var, script), "'$'" + var[1:] + script):
                with self.subTest(word=word):
                    self.assert_kept_without_force("bash " + word)
                    self.assert_kept_without_force("/bin/sh " + word + " ")

    def test_r24_the_scripts_word_as_the_shell_expands_it_is_agentiks(self):
        script = "/hooks/band-statusline.sh"
        for var in ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT"):
            for word in (var + script, '"%s%s"' % (var, script), '"%s"%s' % (var, script)):
                for cmd in ("bash " + word, "/bin/sh  " + word + " ", "'/bin/bash'\t" + word):
                    with self.subTest(cmd=cmd):
                        got, line = self.sync({"type": "command", "command": cmd})
                        self.assertEqual((got, line["command"]), ("wrote", self.want))

    def test_r13_null_is_not_an_object(self):
        got, line = self.sync(None)
        self.assertEqual((got, line), ("preserved_custom", None))
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"statusLine": None})
        got, line = self.sync(None, force=True)
        self.assertEqual((got, line["command"]), ("wrote", self.want))


class WorkflowUndecodableTest(unittest.TestCase):
    """R12: `band` printing bytes that are not UTF-8 halts the workflow script, no exception."""

    setUp = WorkflowScriptTest.setUp
    run_script = WorkflowScriptTest.run_script

    def test_r12_output_not_utf8_halts(self):
        def undecodable(*a, **kw):
            out = b"\xff\xfe{}"
            if kw.get("text") or kw.get("universal_newlines") or kw.get("encoding") or kw.get("errors"):
                out = out.decode(kw.get("encoding") or "utf-8", kw.get("errors") or "strict")
            return subprocess.CompletedProcess(a[0], 0, out, "")

        result, built = self.run_script(undecodable)
        self.assertEqual(built, [])
        self.assertEqual(result["completed"], [])
        self.assertEqual(result["halted"]["reason"], "usage_unreadable")
        self.assertEqual(result["halted"]["remaining_packets"], [{"name": "p1", "brief": "b1"}])


if __name__ == "__main__":
    unittest.main()
