"""Comprehensive unit tests for `agentik-harness` (Python 3.9+ stdlib)."""

import io
import json
import os
import stat
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import VERSION
from tests._fixtures import clean_env, init_repo, workspace
from agentik_harness.band import (
    bucket_for_model,
    classify_band,
    collect_band_snapshot,
    format_band_markdown,
    normalize_auggie_usage,
    read_auggie_usage,
    read_meter,
    state_dir,
)
from agentik_harness.cli import main as cli_main
from agentik_harness.decisions_bridge import sync_agents_md
from agentik_harness.hooks import handle_auggie_hook_event, handle_hook_event
from agentik_harness.statusline import detect_statusline_host, render_statusline, statusline_with_state
from agentik_harness.plug import config_object
from agentik_harness.sync import sync_targets
from agentik_harness.vocabulary import check_files, check_text, load_vocabulary_spec
from agentik_harness.yaml_lite import dump_yaml, load_merged_preferences, parse_yaml


SAMPLE_USAGE = {
    "command": {
        "data": {
            "groups": [
                {
                    "id": "gemini-5h",
                    "remaining_fraction": 0.80,
                    "reset_time": "2026-12-06T06:00:00Z",
                },
                {
                    "id": "gemini-weekly",
                    "remaining_fraction": 0.78,
                    "reset_time": "2026-12-10T06:00:00Z",
                },
            ]
        }
    }
}

SAMPLE_VOCAB = """\
version: 1
domain: "cluster lifecycle"
rules:
  no_bare_row_codes_to_owner: true
  no_em_dash: true
preferred:
  - term: "release slice"
    instead_of: ["dropzone"]
    severity: error
retired:
  - phrase: "window"
    severity: error
    exceptions: ["usage window", "context window"]
    fix: "retired metaphor; name the concrete phase"
  - phrase: "source"
    severity: error
    scopes: ["docs/chores/*.md"]
    fix: "state the repository path directly"
"""


class HarnessBase(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = workspace(self, "agentik-harness-test-", "home", "config", "state")
        self.home = os.path.join(self.tmp, "home")
        self.config = os.path.join(self.tmp, "config")
        self.state = os.path.join(self.tmp, "state")
        self.plugin_dir = os.path.join(self.home, ".gemini", "config", "plugins", "agentik-agy")
        self.env = clean_env(self.home, root=self.tmp, AGENTIK_AGY_PLUGIN_DIR=self.plugin_dir)
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.repo = os.path.join(self.tmp, "workspace", "sample-repo")
        os.makedirs(self.repo)
        init_repo(self.repo, self.home)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = cli_main(list(argv), out=out, err=err)
        return rc, out.getvalue(), err.getvalue()


class YamlAndLayersTest(HarnessBase):

    def test_yaml_parser_handles_nested_maps_lists_and_blocks(self):
        raw = """\
version: 1
context:
  ceiling_tokens: 350000
  avoid_compaction: true
command_guards:
  - deny_pattern: "ssh prod-box"
    reason: >-
      Never SSH directly
      to the live box.
"""
        parsed = parse_yaml(raw)
        self.assertEqual(parsed["version"], 1)
        self.assertEqual(parsed["context"]["ceiling_tokens"], 350000)
        self.assertIs(parsed["context"]["avoid_compaction"], True)
        self.assertEqual(len(parsed["command_guards"]), 1)
        self.assertEqual(
            parsed["command_guards"][0]["reason"], "Never SSH directly to the live box."
        )

    def test_yaml_escape_and_comment_boundaries(self):
        parsed = parse_yaml(r"""
path: "C:\\new\\token" # note
items: ["a # b", "c\", # still c", 'd''s # name', plain] # note
block: |- # note
  # literal
""")
        self.assertEqual(parsed["path"], r"C:\new\token")
        self.assertEqual(parsed["items"], ["a # b", 'c", # still c', "d's # name", "plain"])
        self.assertEqual(parsed["block"], "# literal")

    def test_inline_list_with_an_unclosed_quote_cuts_its_comment_as_the_base(self):
        # Review 2's F1: a quote opens a quoted item only where its closing quote is followed by
        # `,`, `]` or the end; any other quote is text, and a value left without its `]` is cut
        # at the first ` #`, as the base cut it.
        cases = {
            "['til, tll] # don't": ["'til, tll"],
            '[a, "b] # say "zed"': ["a", '"b'],
            "[docs/*, 'notes/*] # it's": ["docs/*", "'notes/*"],
            "['til, tll] # [don't]": ["'til, tll"],
            "['til, tll] # do not": ["'til, tll"],
            # A quote that closes at the comment's end leaves no mark: the value is still a list.
            "[a, 'b, c] # do'": ["a", "'b, c"],
            # The ruled readings stay.
            '["a # b", "c, d", "e] # f"]': ["a # b", "c, d", "e] # f"],
            '["a\\"b, c", d] # e\'s': ['a"b, c', "d"],
            "[a, b] # it's": ["a", "b"],
            "[don't, x]": ["don't", "x"],
            "[x 'y, z]": ["x 'y", "z"],
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(parse_yaml("instead_of: " + value + "\n")["instead_of"], expected)

    def test_guard_texts_read_as_the_base_reads_them(self):
        # A guard or vocabulary pattern that worked keeps its meaning: regex escapes stay text,
        # an exponent stays a string, and every key of a list item is kept.
        cases = {
            "F1 word boundary": ('  - id: a\n    deny_pattern: "\\bgit\\s+push\\b"\n',
                                 [{"id": "a", "deny_pattern": r"\bgit\s+push\b"}]),
            "F1 form feed": ('  - deny_pattern: "a\\fb"\n', [{"deny_pattern": r"a\fb"}]),
            "F1 ascii unicode": ('  - deny_pattern: "a\\u002eb"\n', [{"deny_pattern": r"a\u002eb"}]),
            "F1 decoded once": ('  - deny_pattern: "C:\\\\new\\ttab\\r\\u00e9\\u0007\\"q"\n',
                                [{"deny_pattern": 'C:\\new\ttab\r\u00e9\x07"q'}]),
            "F2 exponent": ("  - deny_pattern: 1e3\n  - deny_pattern: 2E5\n  - deny_pattern: 1.5\n",
                            [{"deny_pattern": "1e3"}, {"deny_pattern": "2E5"}, {"deny_pattern": 1.5}]),
            "F5 wide dash": ("  -   id: a\n      deny_pattern: foo\n",
                             [{"id": "a", "deny_pattern": "foo"}]),
            "F6 deep key": ("  - id: a\n      deny_pattern: foo\n",
                            [{"id": "a", "deny_pattern": "foo"}]),
            "F7 no space": ("  - deny_pattern:foo\n    id: a\n", [{"deny_pattern": "foo", "id": "a"}]),
            "F8 empty item": ("  - deny_pattern: x\n    hosts: [a, , b]\n",
                              [{"deny_pattern": "x", "hosts": ["a", "b"]}]),
            "F9 late quote": ("  - id: a\n    deny_pattern: it 's #x\n    reason: b\n",
                              [{"id": "a", "deny_pattern": "it 's", "reason": "b"}]),
            "plain": ("  - id: a\n    deny_pattern: git push # note\n    reason: no\n",
                      [{"id": "a", "deny_pattern": "git push", "reason": "no"}]),
            "single quoted": ("  - deny_pattern: '\\bgit''s'\n", [{"deny_pattern": "\\bgit's"}]),
            "quoted then comment": ('  - deny_pattern: "\\bgit" # note\n', [{"deny_pattern": r"\bgit"}]),
            "block": ("  - id: a\n    deny_pattern: |-\n      \\bgit\\s+push\n", None),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name):
                guards = parse_yaml("command_guards:\n" + text)["command_guards"]
                if expected is None:
                    self.assertEqual(guards[0]["deny_pattern"], r"\bgit\s+push")
                else:
                    self.assertEqual(guards, expected)
        vocab = parse_yaml('retired:\n  - pattern: "\\bsitting\\b"\n    why: x\n')
        self.assertEqual(vocab["retired"], [{"pattern": r"\bsitting\b", "why": "x"}])

    def test_dump_writes_what_the_base_number_and_escape_rules_read_back(self):
        for value in ("a\bb\fc", "\\b\\u0041", 1e16, -2.5e-07, 3.0, "1e3"):
            with self.subTest(value=value):
                source = {"scalar": value, "items": [value, "tail"]}
                text = dump_yaml(source)
                self.assertEqual(parse_yaml(text), source)
        self.assertIn('"a\\u0008b\\u000cc"', dump_yaml({"s": "a\bb\fc"}))
        self.assertEqual(dump_yaml({"f": 1e-05}), "f: 1.0e-05\n")

    def test_yaml_scalar_round_trips(self):
        for value in ("", "true", "false", "Null", "null", "~", "007", "42", "1.5", "1e-05",
                      " x", "x ", "a,b", ">", "'quoted'", r"C:\new", r"\token", "a\tb\nc",
                      "\x00\x1b\r", "\u2028", "a # b", "a:b", "\U0001f603", True, 1, 1e-5, None):
            with self.subTest(value=value):
                source = {"scalar": value, "items": [value, "tail"]}
                result = parse_yaml(dump_yaml(source))
                self.assertEqual(result, source)
                self.assertIs(type(result["scalar"]), type(value))

    def test_yaml_ignores_a_stray_indented_line(self):
        # Hold 1 of pile B: a stray or tab-indented line is skipped, never an error, so one bad
        # line in the user's settings cannot deny a plain tool call or stop the status line.
        for raw in ("a: 1\n  b: 2\nc: 3", "a: 1\n\tb: 2\nc: 3", "a: 1\nc: 3\n  - 2"):
            with self.subTest(raw=raw):
                parsed = parse_yaml(raw)
                self.assertEqual((parsed.get("a"), parsed.get("c")), (1, 3))
        self.write(os.path.join(self.config, "agentik", "preferences.yaml"),
                   "context:\n  ceiling_tokens: 222222\n      stray: 1\n\tpacing: x\n")
        prefs, _ = load_merged_preferences(cwd=self.repo)
        self.assertEqual(prefs["context"]["ceiling_tokens"], 222222)
        payload = {"cwd": self.repo, "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}
        self.assertEqual(handle_hook_event("PreToolUse", payload, host="agy", env=self.env)["decision"],
                         "allow")

    def test_setting_provenance_follows_each_value_including_null_inheritance(self):
        user = Path(self.config, "agentik", "preferences.yaml")
        second = user.with_name("config.yaml")
        repo = Path(self.repo, ".agentik", "config.yaml")
        local = repo.with_name("config.local.yaml")
        self.write(user, "context:\n  ceiling_tokens: 222222\nhost:\n  default: agy\n")
        self.write(second, "pacing:\n  reserve_5h: 0.75\n")
        self.write(repo, "alignment:\n  cutoff_severity: S2\ncontext:\n  ceiling_tokens: null\n")
        self.write(local, "alignment:\n  max_parallel_workers: null\npacing:\n  steady_max_5h: null\n")
        body = config_object(cwd=self.repo, env=self.env)
        rows = {row["key"]: row for row in body["settings"]}
        for key, value, layer, path in (
            ("context.ceiling_tokens", 222222, "user", user),
            ("defaults.host", "agy", "user", user),
            ("pacing.reserve_5h", 0.75, "user", second),
            ("alignment.cutoff_severity", "S2", "repo", repo),
            ("alignment.max_parallel_workers", 1, "default", None),
            ("pacing.steady_max_5h", 0.65, "default", None),
        ):
            with self.subTest(key=key):
                self.assertEqual(rows[key]["value"], value)
                self.assertEqual(rows[key]["source"],
                                 {"layer": layer, "path": str(path) if path else None, "line": None})

    def test_null_ceiling_keeps_default_and_host_warning_names_its_own_file(self):
        user = Path(self.config, "agentik", "harness", "config.yaml")
        self.write(user, "defaults:\n  host: unknown-choice\n")
        self.write(Path(self.repo, ".agentik", "config.yaml"), "context:\n  ceiling_tokens: null\n")
        body = config_object(key="context.ceiling_tokens", cwd=self.repo, env=self.env)
        self.assertEqual(body["settings"][0]["value"], 350000)
        self.assertEqual(body["settings"][0]["source"]["layer"], "default")
        self.assertEqual(body["warnings"][0]["path"], str(user))

    def test_layered_preferences_merge_order(self):
        self.write(
            os.path.join(self.config, "agentik", "preferences.yaml"),
            "context:\n  ceiling_tokens: 320000\nalignment:\n  cutoff_severity: S3\n",
        )
        self.write(
            os.path.join(self.repo, ".agentik", "config.yaml"),
            "alignment:\n  cutoff_severity: S2\n",
        )
        self.write(
            os.path.join(self.repo, ".agentik", "config.local.yaml"),
            "context:\n  ceiling_tokens: 350000\n",
        )
        merged, layers = load_merged_preferences(cwd=self.repo)
        self.assertEqual(merged["context"]["ceiling_tokens"], 350000)
        self.assertEqual(merged["alignment"]["cutoff_severity"], "S2")
        present = [ly["name"] for ly in layers if ly["present"]]
        self.assertEqual(present, ["default", "user", "repo", "local"])


class BandAndMeterTest(HarnessBase):

    def test_steady_paced_conserve_and_reserve_transitions(self):
        now_ep = 1796518800.0  # 2026-12-06T01:00:00Z
        steady = classify_band(SAMPLE_USAGE, now=now_ep)
        self.assertEqual(steady["band"], "steady")
        self.assertEqual(steady["build_model"], "flash")
        self.assertEqual(steady["design_model"], "pro")

        paced_usage = json.loads(json.dumps(SAMPLE_USAGE))
        paced_usage["command"]["data"]["groups"][0]["remaining_fraction"] = 0.25  # 75% used
        paced = classify_band(paced_usage, now=now_ep)
        self.assertEqual(paced["band"], "paced")
        self.assertEqual(paced["build_model"], "flash_lite")
        self.assertEqual(paced["cooldown_seconds"], 90)

        conserve_usage = json.loads(json.dumps(SAMPLE_USAGE))
        conserve_usage["command"]["data"]["groups"][0]["remaining_fraction"] = 0.14  # 86% used
        conserve = classify_band(conserve_usage, now=now_ep)
        self.assertEqual(conserve["band"], "conserve")
        self.assertIs(conserve["routine_only"], True)

        reserve_usage = json.loads(json.dumps(SAMPLE_USAGE))
        reserve_usage["command"]["data"]["groups"][0]["remaining_fraction"] = 0.05  # 95% used
        reserve = classify_band(reserve_usage, now=now_ep)
        self.assertEqual(reserve["band"], "reserve")
        self.assertEqual(reserve["max_workers"], 0)
        self.assertGreater(reserve["sleep_seconds"], 18000)

    def test_live_nested_buckets_schema_parses_cleanly(self):
        nested = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "remaining_fraction": 0.97,
                                    "reset_time": "2026-12-13T01:47:36Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "remaining_fraction": 0.90,
                                    "reset_time": "2026-12-06T06:47:36Z",
                                },
                            ],
                        }
                    ]
                }
            }
        }
        res = classify_band(nested, now=1796533200.0)
        self.assertTrue(res["source_available"])
        self.assertEqual(res["band"], "steady")
        self.assertAlmostEqual(res["used_5h"], 0.10, places=2)
        self.assertAlmostEqual(res["used_7d"], 0.03, places=2)

    def test_context_meter_marks_ok_checkpoint_and_respawn(self):
        tpath = os.path.join(self.tmp, "transcript.jsonl")
        self.write(tpath, "x" * (42 * 4200))  # ~42k tokens
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)

        snap_ok = collect_band_snapshot(
            cwd=self.repo, conversation_id="conv-1", transcript_path=tpath
        )
        self.assertEqual(snap_ok["context"]["mark"], "OK")
        banner = format_band_markdown(snap_ok)
        self.assertIn("band `steady`", banner)
        self.assertNotIn("\u2014", banner)

        self.write(tpath, "x" * int(290000 * 4.2))
        snap_cp = collect_band_snapshot(
            cwd=self.repo, conversation_id="conv-1", transcript_path=tpath
        )
        self.assertEqual(snap_cp["context"]["mark"], "CHECKPOINT")

        self.write(tpath, "x" * int(325000 * 4.2))
        snap_rs = collect_band_snapshot(
            cwd=self.repo, conversation_id="conv-1", transcript_path=tpath
        )
        self.assertEqual(snap_rs["context"]["mark"], "RESPAWN")

    def test_claude_3p_and_gemini_bucket_routing_and_cli_model_flag(self):
        self.assertEqual(bucket_for_model("Claude Opus 5.5 (Medium)"), "claude")
        self.assertEqual(bucket_for_model("claude-opus-5-5-high"), "claude")
        self.assertEqual(
            bucket_for_model({"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}),
            "claude",
        )
        self.assertEqual(bucket_for_model("gpt-4o"), "claude")
        self.assertEqual(bucket_for_model("o3-mini"), "claude")
        self.assertEqual(bucket_for_model("o1"), "claude")
        self.assertEqual(bucket_for_model("gemini-4-carbon-high"), "gemini")
        self.assertEqual(bucket_for_model("Gemini 4 Carbon (High)"), "gemini")
        self.assertEqual(bucket_for_model("pro"), "gemini")
        self.assertEqual(bucket_for_model("repo1"), "gemini")
        self.assertEqual(bucket_for_model(None), "gemini")

        now_ep = 1796533200.0
        dual_usage = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-5h",
                                    "remaining_fraction": 0.0,
                                    "reset_time": "2026-12-06T09:00:00Z",
                                },
                                {
                                    "id": "gemini-weekly",
                                    "remaining_fraction": 0.0,
                                    "reset_time": "2026-12-13T01:00:00Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude & GPT",
                            "buckets": [
                                {
                                    "id": "3p-5h",
                                    "remaining_fraction": 0.80,
                                    "reset_time": "2026-12-06T08:00:00Z",
                                },
                                {
                                    "id": "3p-weekly",
                                    "remaining_fraction": 0.82,
                                    "reset_time": "2026-12-12T01:00:00Z",
                                },
                            ],
                        },
                    ]
                }
            }
        }
        claude_res = classify_band(dual_usage, now=now_ep, model="Claude Opus 5.5 (Medium)")
        self.assertEqual(claude_res["bucket"], "claude")
        self.assertEqual(claude_res["band"], "steady")
        self.assertAlmostEqual(claude_res["used_5h"], 0.20, places=2)
        self.assertAlmostEqual(claude_res["used_7d"], 0.18, places=2)
        self.assertEqual(claude_res["buckets"]["gemini"]["band"], "reserve")
        self.assertEqual(claude_res["buckets"]["claude"]["band"], "steady")

        gemini_res = classify_band(dual_usage, now=now_ep, model="Gemini 4 Carbon (High)")
        self.assertEqual(gemini_res["bucket"], "gemini")
        self.assertEqual(gemini_res["band"], "reserve")
        self.assertEqual(gemini_res["max_workers"], 0)

        # Reverse exhaustion: 3p exhausted while Gemini is steady
        reverse_usage = json.loads(json.dumps(dual_usage))
        reverse_usage["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = 0.90
        reverse_usage["command"]["data"]["groups"][0]["buckets"][1]["remaining_fraction"] = 0.92
        reverse_usage["command"]["data"]["groups"][1]["buckets"][0]["remaining_fraction"] = 0.04
        self.assertEqual(
            classify_band(reverse_usage, now=now_ep, model="claude-opus-5-5-high")["band"],
            "reserve",
        )
        self.assertEqual(
            classify_band(reverse_usage, now=now_ep, model="gemini-4-carbon-high")["band"],
            "steady",
        )

        # CLI `band --model` and dual-bucket markdown banner
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(dual_usage)
        rc_c, out_c, err_c = self.run_cli(
            "band", "--repo", self.repo, "--model", "claude-opus-5-5-high", "--json"
        )
        self.assertEqual(rc_c, 0, err_c)
        snap_c = json.loads(out_c)
        self.assertEqual(snap_c["band"]["bucket"], "claude")
        self.assertEqual(snap_c["band"]["band"], "steady")
        md_c = format_band_markdown(snap_c)
        self.assertIn("band `steady` (claude 5h 20% wk 18% · gemini 5h 100% wk 100%", md_c)
        self.assertNotIn("\u2014", md_c)

        rc_g, out_g, err_g = self.run_cli(
            "band", "--repo", self.repo, "--model", "gemini-4-carbon-high", "--json"
        )
        self.assertEqual(rc_g, 0, err_g)
        self.assertEqual(json.loads(out_g)["band"]["band"], "reserve")


class VocabularyScannerTest(HarnessBase):

    def setUp(self):
        super().setUp()
        self.vpath = os.path.join(self.repo, ".agentik", "vocabulary.yaml")
        self.write(self.vpath, SAMPLE_VOCAB)
        self.spec = load_vocabulary_spec(self.vpath)

    def test_catches_retired_preferred_em_dash_and_bare_row_codes(self):
        bad = "Hold the drain window in the dropzone for p8c \u2014 now.\n"
        hits = check_text(bad, self.spec, rel_path="OPEN-QUESTIONS.md", owner_facing=True)
        kinds = {h["kind"] for h in hits}
        self.assertEqual(kinds, {"retired", "preferred", "bare_row_code", "em_dash"})

    def test_respects_exceptions_scopes_and_backticks(self):
        clean = "Keep the 350k context window for `p8c` on k8s and p2p.\n"
        hits = check_text(clean, self.spec, rel_path="OPEN-QUESTIONS.md", owner_facing=True)
        self.assertEqual(hits, [])

        # Scoped rule (`source` under `docs/chores/*.md` only).
        unscoped = os.path.join(self.repo, "docs", "notes.md")
        scoped = os.path.join(self.repo, "docs", "chores", "cleanup.md")
        self.write(unscoped, "Read the source file.\n")
        self.write(scoped, "Read the source file.\n")
        rep_ok = check_files([unscoped], repo=self.repo)
        self.assertTrue(rep_ok["ok"])
        rep_bad = check_files([scoped], repo=self.repo)
        self.assertFalse(rep_bad["ok"])
        self.assertEqual(rep_bad["errors"], 1)

    def test_an_inline_list_with_an_unclosed_quote_and_a_quoted_comment_stays_a_list(self):
        # Review 2's F1 through the verb: the list is never read as a string, whose letters
        # would each become a rule.
        doc = os.path.join(self.repo, "doc.md")
        self.write(doc, "The term starts.\nUse a, b and c.\n")
        for line in ("instead_of: ['til, b] # don't", 'instead_of: [a, "b] # say "zed"'):
            with self.subTest(line=line):
                self.write(self.vpath, "preferred:\n  - term: zed\n    " + line + "\n")
                code, out, err = self.run_cli("vocabulary", "check", doc, "--repo", self.repo, "--json")
                report = json.loads(out)
                expected = 1 if '"b' in line else 0
                self.assertEqual((code, report["warnings"], report["errors"]), (0, expected, 0), out)

    def test_exception_covers_only_the_matched_phrase(self):
        hits = check_text("usage window, bad window, context window", self.spec)
        self.assertEqual([hit["match"] for hit in hits], ["window"])

    def test_invalid_vocabulary_reports_a_file_error_and_denies_questions(self):
        self.write(self.vpath, 'retired:\n  - pattern: "["\n')
        code, out, err = self.run_cli("vocabulary", "check", "--vocabulary", self.vpath, "--json")
        self.assertEqual(code, 2, err)
        self.assertIn("invalid vocabulary rule", json.loads(out)["error"])
        payload = {"cwd": self.repo, "toolCall": {"name": "ask_question",
                   "args": {"questions": [{"question": "Allow?"}]}}}
        reply = handle_hook_event("PreToolUse", payload, host="agy", env=self.env)
        self.assertEqual(reply["decision"], "deny")
        self.assertIn("vocabulary.yaml", reply["reason"])
        disabled = dict(self.env, AGENTIK_NO_AUTO_VOCAB="1")
        self.assertEqual(handle_hook_event("PreToolUse", payload, host="agy", env=disabled),
                         {"decision": "allow"})

    def test_missing_explicit_vocabulary_is_an_error(self):
        code, out, err = self.run_cli("vocabulary", "check", "--vocabulary", self.vpath + ".missing", "--json")
        self.assertEqual(code, 2, err)
        self.assertIn("vocabulary.yaml.missing", json.loads(out)["error"])

    def test_no_auto_vocab_env_vars_disable_discovery(self):
        scoped = os.path.join(self.repo, "docs", "chores", "cleanup.md")
        self.write(scoped, "Read the source file.\n")
        for var in ("AGENTIK_NO_AUTO_VOCAB", "RESPEAK_NO_AUTO_VOCAB"):
            with mock.patch.dict(os.environ, {var: "1"}):
                rep = check_files([scoped], repo=self.repo)
                self.assertTrue(rep["ok"], var)
                self.assertIsNone(rep["vocabulary"], var)
                # Explicit --vocabulary still works even when auto-discovery is disabled
                rep_exp = check_files([scoped], repo=self.repo, vocab_file=self.vpath)
                self.assertFalse(rep_exp["ok"], var)


class HooksContractTest(HarnessBase):

    def setUp(self):
        super().setUp()
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)
        self.write(os.path.join(self.repo, ".agentik", "vocabulary.yaml"), SAMPLE_VOCAB)
        self.write(
            os.path.join(self.repo, ".agentik", "config.yaml"),
            'command_guards:\n  - deny_pattern: "\\\\bssh\\\\s+live-nas\\\\b"\n'
            '    reason: "Live NAS denies direct SSH."\n',
        )
        self.write(os.path.join(self.repo, ".claude", "edit-gates"), "DECISIONS.md\nAGENTS.md\n")

    def test_pre_invocation_emits_zero_token_banner_in_steady_ok(self):
        resp = handle_hook_event(
            "PreInvocation",
            {"conversationId": "c1", "cwd": self.repo},
        )
        step = resp["injectSteps"][0]["systemMessage"]
        self.assertEqual(step["systemMessage"], "")
        self.assertIn("**Agentik**", step["metadata"]["user_markdown"])

    def test_gate_names_are_relative_to_the_checkout(self):
        # A relative path is read against the payload's cwd, never the hook process's own folder.
        self.write(Path(self.repo, ".claude/edit-gates"), "README.md\ndocs/*.txt\n")
        for path, decision in (("README.md", "deny"), ("docs/guide.txt", "deny"),
                               ("docs/notes.md", "allow")):
            with self.subTest(path=path):
                payload = {"cwd": self.repo, "toolCall": {"name": "edit_file", "args": {"Path": path}}}
                self.assertEqual(handle_hook_event("PreToolUse", payload, host="agy")["decision"], decision)

    def test_gate_entry_of_a_bare_file_name_covers_every_folder(self):
        # The audited bare name match stays: an entry README.md also gates docs/README.md.
        self.write(Path(self.repo, ".claude/edit-gates"), "README.md\n")
        for path in ("docs/README.md", os.path.join(self.repo, "docs", "README.md")):
            with self.subTest(path=path):
                payload = {"cwd": self.repo, "toolCall": {"name": "edit_file", "args": {"Path": path}}}
                self.assertEqual(handle_hook_event("PreToolUse", payload, host="agy")["decision"], "deny")

    def _linked_gate(self):
        # F3 of review 1: the gate reads a path both as written and with its links resolved.
        from agentik_harness.decisions_bridge import is_gated_path
        self.write(Path(self.repo, ".claude/edit-gates"),
                   "docs/GATED.md\ndocs/NEW.md\ndocs/sub/*\nout/GATED.md\n")
        self.write(Path(self.repo, "docs/GATED.md"), "gated\n")
        links = Path(self.tmp, "links")
        links.mkdir()
        os.symlink(os.path.join(self.repo, "docs"), links / "doclink")
        return is_gated_path, links

    def test_gate_resolves_a_working_folder_that_links_into_a_checkout(self):
        gated, links = self._linked_gate()
        os.symlink(links / "doclink", links / "doclink2")
        for cwd in ("doclink", "doclink2"):
            for target in ("GATED.md", "../docs/GATED.md", "./GATED.md"):
                with self.subTest(cwd=cwd, target=target):
                    self.assertTrue(gated(target, cwd=str(links / cwd))[0])
        self.assertFalse(gated("OTHER.md", cwd=str(links / "doclink"))[0])
        self.assertTrue(gated(str(links / "doclink" / "GATED.md"), cwd=self.tmp)[0])
        payload = {"cwd": str(links / "doclink"), "toolCall": {"name": "edit_file", "args": {"Path": "GATED.md"}}}
        self.assertEqual(handle_hook_event("PreToolUse", payload, host="agy")["decision"], "deny")

    def test_gate_keeps_a_path_gated_as_written_when_its_link_leads_out(self):
        gated, links = self._linked_gate()
        outside = links / "outside"
        outside.mkdir()
        os.symlink(outside, os.path.join(self.repo, "out"))
        self.assertTrue(gated("out/GATED.md", cwd=self.repo)[0])
        self.assertTrue(gated("GATED.md", cwd=os.path.join(self.repo, "out"))[0])
        self.assertTrue(gated(os.path.join(self.repo, "out", "GATED.md"))[0])
        self.assertFalse(gated(str(outside / "GATED.md"), cwd=self.tmp)[0])

    def test_gate_resolves_a_target_that_is_a_link(self):
        gated, links = self._linked_gate()
        os.symlink(os.path.join(self.repo, "docs", "GATED.md"), links / "alias.md")
        os.symlink(links / "alias.md", links / "alias2.md")
        for target in ("alias.md", "alias2.md", str(links / "alias2.md")):
            with self.subTest(target=target):
                self.assertTrue(gated(target, cwd=str(links))[0])

    def test_gate_resolves_a_target_that_does_not_exist_yet(self):
        gated, links = self._linked_gate()
        for target in ("NEW.md", "sub/new.md", "sub/deeper/../new.md"):
            with self.subTest(target=target):
                self.assertFalse(os.path.lexists(os.path.join(self.repo, "docs", target)))
                self.assertTrue(gated(target, cwd=str(links / "doclink"))[0])
        self.assertFalse(gated("LATER.md", cwd=str(links / "doclink"))[0])

    def test_gate_reads_a_working_folder_that_is_gone(self):
        gated, links = self._linked_gate()
        gone_in, gone_out = Path(self.repo, "gone"), links / "gone"
        for folder in (gone_in, gone_out):
            folder.mkdir()
            folder.rmdir()
        self.assertTrue(gated("../docs/GATED.md", cwd=str(gone_in))[0])
        self.assertTrue(gated(os.path.join(self.repo, "docs", "GATED.md"), cwd=str(gone_out))[0])
        self.assertTrue(gated("../doclink/GATED.md", cwd=str(gone_out))[0])
        self.assertFalse(gated("GATED.md", cwd=str(gone_out))[0])

    def test_pre_tool_use_denies_gated_file_with_exit_zero_json(self):
        resp = handle_hook_event(
            "PreToolUse",
            {
                "cwd": self.repo,
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": os.path.join(self.repo, "AGENTS.md")},
                },
            },
        )
        self.assertEqual(resp["decision"], "deny")
        self.assertIn("AGENTS.md", resp["reason"])

    def test_pre_tool_use_denies_ask_question_with_retired_word_or_em_dash(self):
        resp = handle_hook_event(
            "PreToolUse",
            {
                "cwd": self.repo,
                "toolCall": {
                    "name": "ask_question",
                    "args": {
                        "questions": [
                            {
                                "question": "Keep the drain window open?",
                                "options": ["(Recommended) Yes: Keeps it", "No: Drops it"],
                            }
                        ]
                    },
                },
            },
        )
        self.assertEqual(resp["decision"], "deny")
        self.assertIn("window", resp["reason"])

    def test_pre_tool_use_enforces_command_guards(self):
        denied = handle_hook_event(
            "PreToolUse",
            {
                "cwd": self.repo,
                "toolCall": {"name": "run_command", "args": {"CommandLine": "ssh live-nas uname -a"}},
            },
        )
        self.assertEqual(denied["decision"], "deny")
        self.assertIn("Live NAS", denied["reason"])

        allowed = handle_hook_event(
            "PreToolUse",
            {
                "cwd": self.repo,
                "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            },
        )
        self.assertEqual(allowed["decision"], "allow")

    def test_hook_verb_denies_git_push_for_guards_the_base_read(self):
        guards = {
            "F1": 'command_guards:\n  - deny_pattern: "\\bgit\\s+push\\b"\n    reason: "No push."\n',
            "F5": "command_guards:\n  -   deny_pattern: git\\s+push\n      reason: No push.\n",
        }
        for name, text in guards.items():
            with self.subTest(name):
                self.write(os.path.join(self.repo, ".agentik", "config.yaml"), text)
                for command, decision in (("git push origin main", "deny"), ("git status", "allow")):
                    payload = {"cwd": self.repo,
                               "toolCall": {"name": "run_command", "args": {"CommandLine": command}}}
                    with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
                        rc, out, err = self.run_cli("hook", "--host", "agy", "PreToolUse")
                    self.assertEqual(rc, 0, err)
                    reply = json.loads(out)
                    self.assertEqual(reply["decision"], decision, command)
                    if decision == "deny":
                        self.assertIn("No push.", reply["reason"])

    def test_hook_verb_denies_for_a_block_scalar_whose_text_holds_a_colon(self):
        # A list item's block scalar whose text sits at the key's column and holds a colon with no
        # space before it is the guard's pattern, as on main, and the hook denies its command.
        guards = {
            "url": ("command_guards:\n  - deny_pattern: |-\n    curl\\s+https?://evil\n",
                    "curl https://evil/x"),
            "refspec": ("command_guards:\n  - deny_pattern: |-\n    git\\s+push\\s+\\S+\\s+HEAD:main\n",
                        "git push origin HEAD:main"),
        }
        for name, (text, command) in guards.items():
            with self.subTest(name):
                self.write(os.path.join(self.repo, ".agentik", "config.yaml"), text)
                for line, decision in ((command, "deny"), ("git status", "allow")):
                    payload = {"cwd": self.repo,
                               "toolCall": {"name": "run_command", "args": {"CommandLine": line}}}
                    with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
                        rc, out, err = self.run_cli("hook", "--host", "agy", "PreToolUse")
                    self.assertEqual(rc, 0, err)
                    self.assertEqual(json.loads(out)["decision"], decision, line)

    def test_stop_hook_prevents_continuation_loops(self):
        resp = handle_hook_event("Stop", {"continuationActive": True, "cwd": self.repo})
        self.assertEqual(resp, {"decision": "stop"})

    def test_pre_invocation_routes_claude_session_to_3p_bucket_from_meter_or_payload(self):
        dual_usage = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini",
                            "buckets": [
                                {"id": "gemini-5h", "remaining_fraction": 0.0, "reset_time": "2026-12-06T09:00:00Z"},
                                {"id": "gemini-weekly", "remaining_fraction": 0.0, "reset_time": "2026-12-13T01:00:00Z"},
                            ],
                        },
                        {
                            "name": "3P",
                            "buckets": [
                                {"id": "3p-5h", "remaining_fraction": 0.85, "reset_time": "2026-12-06T08:00:00Z"},
                                {"id": "3p-weekly", "remaining_fraction": 0.75, "reset_time": "2026-12-12T01:00:00Z"},
                            ],
                        },
                    ]
                }
            }
        }
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(dual_usage)
        # Seed statusline telemetry with Claude model on `conv-claude-1`
        render_statusline(
            {
                "cwd": self.repo,
                "conversation_id": "conv-claude-1",
                "conversation_title": "Claude Swarm Worker",
                "model": {"id": "claude-opus-5-5-medium", "display_name": "Claude Opus 5.5 (Medium)"},
                "context_window": {"current_usage": {"input_tokens": 40000}},
                "agent_state": "working",
            },
            color=False,
        )
        tpath = os.path.join(self.tmp, "claude_turn.jsonl")
        self.write(
            tpath,
            '{"step_index":1,"type":"PLANNER_RESPONSE","input_tokens":45000,"cache_read_tokens":5000,"output_tokens":1000}\n',
        )
        # Hook payload without explicit model reads `Claude Opus 5.5 (Medium)` from meter.json
        resp = handle_hook_event(
            "PreInvocation",
            {"conversationId": "conv-claude-1", "cwd": self.repo, "transcriptPath": tpath},
        )
        step = resp["injectSteps"][0]["systemMessage"]
        self.assertEqual(step["systemMessage"], "")
        self.assertIn("band `steady` (claude 5h 15% wk 25%", step["metadata"]["user_markdown"])
        meter = read_meter("conv-claude-1")
        self.assertEqual(meter["quota_bucket"], "claude")
        self.assertEqual(meter["conversation_title"], "Claude Swarm Worker")


class SyncDualRenderAndPlugTest(HarnessBase):

    def setUp(self):
        super().setUp()
        self.write(os.path.join(self.repo, "DECISIONS.md"), "# Decisions\n\n## In force\n")
        self.write(
            os.path.join(self.repo, "CLAUDE.md"),
            "# Contract\n\n<!-- BEGIN GENERATED: decisions -->\n"
            "Generated from `DECISIONS.md` by `agentik decisions render`; edit the ledger and rerun it, never this block.\n\n"
            "- 1 Test rule (Build)\n"
            "<!-- END GENERATED: decisions -->\n",
        )
        self.write(
            os.path.join(self.repo, "OPEN-QUESTIONS.md"),
            "# Decisions for the owner\n\n"
            "## 4. Choose cache ttl\n\n"
            "**Where things stand.** Usage polling runs locally.\n\n"
            "**The choice.** Poll every 180 seconds?\n\n"
            "**What each answer sets in motion.**\n\n"
            "- **Keep 180s (Recommended).** Fast hook reads.\n"
            "- **Use 60s.** Fresher window numbers.\n\n"
            "**Recommendation.** Keep 180 seconds.\n\n"
            "**Your answer:**\n",
        )

    def test_sync_creates_new_host_files_with_the_umask_mode(self):
        # Hold 3 of pile B: a new target is 0666 less the umask, as the audited open() made it,
        # never the atomic writer's private 0600; an existing file keeps its own mode.
        hooks = os.path.join(self.plugin_dir, "hooks.json")
        old = os.umask(0o022)
        try:
            sync_targets(host="agy", repos=[self.repo], env=self.env)
            self.assertEqual(stat.S_IMODE(os.stat(hooks).st_mode), 0o644)
            os.chmod(hooks, 0o600)
            os.remove(os.path.join(self.plugin_dir, "plugin.json"))
            with open(hooks, "a", encoding="utf-8") as fh:
                fh.write("\n")
            sync_targets(host="agy", repos=[self.repo], env=self.env)
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(hooks).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.plugin_dir, "plugin.json")).st_mode), 0o644)

    def test_a_bad_settings_file_falls_back_to_the_defaults_outside_the_guards(self):
        # Hold 1's condition: a settings file that cannot be read never stops the status line or
        # the Stop hook, which use the defaults; a command guard still fails closed on it.
        from agentik_harness import hooks
        from agentik_harness.yaml_lite import YamlError
        prefs = os.path.join(self.config, "agentik", "preferences.yaml")
        os.makedirs(os.path.dirname(prefs))
        with open(prefs, "wb") as fh:
            fh.write(b"context:\n  ceiling_tokens: \xff\xfe\n")
        line = render_statusline({"cwd": self.repo}, host="agy", color=False, env=self.env)
        self.assertTrue(line)
        self.assertIsInstance(handle_hook_event("Stop", {"cwd": self.repo}, host="agy", env=self.env), dict)
        payload = {"cwd": self.repo, "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}
        with self.assertRaises((YamlError, OSError, UnicodeDecodeError)):
            handle_hook_event("PreToolUse", payload, host="agy", env=self.env)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
            hooks._run_hook("PreToolUse", self.env, "agy", out, err)
        self.assertEqual(json.loads(out.getvalue())["decision"], "deny")

    def test_sync_scopes_preferences_to_each_target_in_either_order(self):
        user = Path(self.config, "agentik", "preferences.yaml")
        self.write(user, "context:\n  ceiling_tokens: 333000\n")
        repos = [self.repo, os.path.join(self.tmp, "second")]
        os.makedirs(os.path.join(repos[1], ".git"))
        expected = {}
        for i, repo in enumerate(repos):
            config = Path(repo, ".agentik", "config.yaml")
            self.write(config, f"context:\n  ceiling_tokens: {110000 * (i + 1)}\n")
            expected[repo] = [str(user), str(config)]
            self.write(Path(repo, "DECISIONS.md"), "# Decisions\n")
            self.write(Path(repo, "CLAUDE.md"), "<!-- BEGIN GENERATED: decisions -->\n"
                       f"Only repo {i}\n<!-- END GENERATED: decisions -->\n")

        rules = Path(self.plugin_dir, "rules", "AGENTS.md")
        targets = [rules] + [Path(repo, "AGENTS.md") for repo in repos]
        with mock.patch("os.getcwd", return_value=self.repo):
            preview = sync_targets(host="agy", repos=repos, env=self.env, dry_run=True)
            self.assertEqual(preview["repo_layers"], expected)
            self.assertFalse(any(path.exists() for path in targets))
            for order in (repos, repos[::-1]):
                with self.subTest(order=order):
                    result = sync_targets(host="agy", repos=order, env=self.env)
                    self.assertEqual(result["layers"], [str(user)])
                    self.assertEqual(result["repo_layers"], expected)
                    self.assertIn("333,000", rules.read_text(encoding="utf-8"))
                    for i, path in enumerate(targets[1:]):
                        self.assertIn(f"Only repo {i}", path.read_text(encoding="utf-8"))
                    before = [path.stat().st_ino for path in targets]
                    repeat = sync_targets(host="agy", repos=order, env=self.env)
                    self.assertEqual({a["status"] for a in repeat["actions"]}, {"fresh"})
                    self.assertEqual([path.stat().st_ino for path in targets], before)

    def test_sync_names_a_repository_it_cannot_read_and_goes_on(self):
        repos = []
        for name in ("one", "broken", "three"):
            repo = os.path.join(self.tmp, name)
            os.makedirs(os.path.join(repo, ".git"))
            self.write(Path(repo, "DECISIONS.md"), "# Decisions\n")
            self.write(Path(repo, "CLAUDE.md"), "<!-- BEGIN GENERATED: decisions -->\n"
                       f"Only {name}\n<!-- END GENERATED: decisions -->\n")
            repos.append(repo)
        config = Path(repos[1], ".agentik", "config.yaml")
        config.parent.mkdir()
        config.write_bytes(b"context:\n  a: \xff\xfe\n")
        for host in ("agy", "claude"):
            with self.subTest(host=host):
                rc, out, err = self.run_cli("sync", "--host", host, *repos)
                self.assertEqual(rc, 2, err)
                (line,) = [ln for ln in out.splitlines() if "unreadable" in ln]
                self.assertIn("broken", line)
        for repo in repos:
            self.assertIn("Only", Path(repo, "AGENTS.md").read_text(encoding="utf-8"))
        rc, out, _ = self.run_cli("sync", "--host", "agy", "--json", *repos)
        doc = json.loads(out)
        self.assertEqual((rc, doc["ok"]), (2, False))
        (row,) = [a for a in doc["actions"] if a["status"] == "unreadable"]
        self.assertEqual(row["target"], repos[1])
        self.assertIn(str(config), row["error"])
        self.assertEqual(list(doc["repo_layers"]), [repos[0], repos[2]])

    def test_sync_still_refuses_a_user_layer_it_cannot_read(self):
        user = Path(self.config, "agentik", "preferences.yaml")
        self.write(user, "")
        user.write_bytes(b"context:\n  a: \xff\n")
        rc, _, _ = self.run_cli("sync", "--host", "agy", self.repo)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(self.plugin_dir))

    def test_sync_writes_agy_plugin_auggie_rules_and_dual_agents_md(self):
        rc, out, err = self.run_cli("sync", "--host", "all", self.repo)
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(self.plugin_dir, "plugin.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.plugin_dir, "hooks.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.plugin_dir, "rules", "AGENTS.md")))
        cli_ux_path = os.path.join(self.plugin_dir, "skills", "cli-ux", "SKILL.md")
        self.assertTrue(os.path.isfile(cli_ux_path))
        with open(cli_ux_path, encoding="utf-8") as fh:
            cli_ux_text = fh.read()
        self.assertIn("github.com/agentik-dev/cli-base", cli_ux_text)
        self.assertNotIn("\u2014", cli_ux_text)
        with open(os.path.join(self.plugin_dir, "rules", "AGENTS.md"), encoding="utf-8") as fh:
            agy_rules_text = fh.read()
        self.assertIn("cli-ux", agy_rules_text)
        self.assertIn("One Designer/Coordinator per project tree", agy_rules_text)
        self.assertIn("3,000", agy_rules_text)
        self.assertIn("since=<last_seen_seq>", agy_rules_text)
        self.assertIn("agentik harness session", agy_rules_text)
        self.assertNotIn("agentik harness agy", agy_rules_text)
        self.assertNotIn("\u2014", agy_rules_text)
        for sk in ("cli-ux", "decisions", "respeak", "session", "unattended"):
            sk_path = os.path.join(self.plugin_dir, "skills", sk, "SKILL.md")
            with open(sk_path, encoding="utf-8") as fh:
                sk_text = fh.read()
            self.assertNotIn("\u2014", sk_text, sk)
            self.assertNotIn("agentik harness agy", sk_text, sk)
            fm = parse_yaml(sk_text.split("---", 2)[1])
            self.assertLessEqual(len(str(fm["description"])), 200, sk)
        with open(os.path.join(self.plugin_dir, "skills", "session", "SKILL.md"), encoding="utf-8") as fh:
            sess_sk = fh.read()
        self.assertIn("defaults.host", sess_sk)
        self.assertIn("250", sess_sk)
        with open(os.path.join(self.plugin_dir, "skills", "unattended", "SKILL.md"), encoding="utf-8") as fh:
            unatt_sk = fh.read()
        self.assertIn("since=<last_seen_seq>", unatt_sk)
        self.assertIn("3,000", unatt_sk)
        self.assertTrue(
            os.path.isfile(
                os.path.join(self.plugin_dir, "skills", "unattended", "scripts", "orchestrate.py")
            )
        )
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".augment", "settings.json")))
        agents_path = os.path.join(self.repo, "AGENTS.md")
        self.assertTrue(os.path.isfile(agents_path))
        with open(agents_path, encoding="utf-8") as fh:
            agents_text = fh.read()
        self.assertIn("agentik decisions render --into AGENTS.md", agents_text)
        self.assertNotIn("\u2014", agents_text)

    def test_spawn_dry_run_uses_explicit_environment(self):
        out, err = io.StringIO(), io.StringIO()
        env = dict(self.env, ANTIGRAVITY_PROJECT_ID="synthetic", ANTIGRAVITY_ENVIRONMENT_ID="local")
        code = cli_main(["spawn", "--dry-run", "check"], env=env, out=out, err=err)
        self.assertEqual(code, 0, err.getvalue())
        request = json.loads(out.getvalue())["request"]
        self.assertEqual((request["projectId"], request["environmentId"]), ("synthetic", "local"))

    def test_ask_format_agy_standalone_bridge(self):
        rc, out, err = self.run_cli("ask", "--repo", self.repo, "--format", "agy")
        self.assertEqual(rc, 0, err)
        batches = json.loads(out)
        self.assertEqual(len(batches), 1)
        q = batches[0]["questions"][0]
        self.assertTrue(q["question"].startswith("[Decision 4: Choose cache ttl]"))
        self.assertTrue(q["options"][0].startswith("(Recommended) Keep 180s:"))
        self.assertIs(q["is_multi_select"], False)

    def test_plug_describe_config_doctor_and_respawn_dry_run(self):
        rc_d, out_d, err_d = self.run_cli("describe", "--json")
        self.assertEqual(rc_d, 0, err_d)
        desc = json.loads(out_d)
        self.assertEqual(desc["schema"], "agentik.describe/1")
        self.assertEqual(desc["tool"], "harness")
        self.assertEqual(desc["version"], VERSION)

        rc_c, out_c, err_c = self.run_cli("describe", "config", "--json")
        self.assertEqual(rc_c, 0, err_c)
        cfg = json.loads(out_c)
        self.assertEqual(cfg["schema"], "agentik.config/1")

        # The system folders alone: no sibling tool's command is found, so no sibling doctor
        # reports on this temp home with whatever interpreter its launcher finds.
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}):
            rc_doc, out_doc, err_doc = self.run_cli("doctor", "--json")
        self.assertEqual(rc_doc, 0, err_doc)
        doc = json.loads(out_doc)
        self.assertEqual(doc["schema"], "agentik.doctor/1")
        self.assertEqual(doc["failed"], 0)
        self.assertEqual([g["name"] for g in doc["tools"]], ["harness"])

        charter = os.path.join(self.repo, "charter.md")
        self.write(charter, "# Sitting\n")
        rc_r, out_r, err_r = self.run_cli("respawn", "--charter", charter, "--dry-run")
        self.assertEqual(rc_r, 0, err_r)
        resp = json.loads(out_r)
        self.assertTrue(resp["dry_run"])
        self.assertEqual(resp["request"]["model"], "pro")

    def test_spawn_dry_run_and_project_inheritance(self):
        pfile = os.path.join(self.tmp, "brief.txt")
        self.write(pfile, "Survey the workspace read-only.\n")
        os.environ["ANTIGRAVITY_PROJECT_ID"] = "default-cli-project"
        rc_s, out_s, err_s = self.run_cli(
            "spawn",
            "--prompt-file",
            pfile,
            "--title",
            "Read-only orientation",
            "--tag",
            "agentik",
            "--tag",
            "survey",
            "--dry-run",
        )
        self.assertEqual(rc_s, 0, err_s)
        sp = json.loads(out_s)
        self.assertTrue(sp["dry_run"])
        self.assertEqual(sp["request"]["projectId"], "default-cli-project")
        self.assertEqual(sp["request"]["tags"], ["agentik", "survey"])
        self.assertEqual(
            sp["request"]["prompt"], [{"text": "Survey the workspace read-only.\n"}]
        )

    def test_statusline_renders_bar_persists_telemetry_and_exact_tokens(self):
        tpath = os.path.join(self.tmp, "exact_transcript.jsonl")
        self.write(
            tpath,
            '{"step_index":1,"type":"PLANNER_RESPONSE","input_tokens":50000,"cache_read_tokens":12000,"output_tokens":1000}\n',
        )
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)
        snap = collect_band_snapshot(
            cwd=self.repo, conversation_id="conv-exact", transcript_path=tpath
        )
        self.assertEqual(snap["context"]["estimated_tokens"], 63000)

        payload = {
            "cwd": self.repo,
            "conversation_id": "conv-status-1",
            "conversation_title": "Test Status",
            "model": {"id": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
            "context_window": {
                "current_usage": {
                    "input_tokens": 70000,
                    "cache_read_input_tokens": 15000,
                    "output_tokens": 2000,
                }
            },
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.88, "reset_time": "2026-12-06T09:00:00Z"},
                "gemini-weekly": {"remaining_fraction": 0.96, "reset_time": "2026-12-13T01:00:00Z"},
            },
            "agent_state": "working",
            "subagents": [{"name": "r1", "status": "running"}],
            "task_count": 2,
        }
        line = render_statusline(payload, color=False, now=1796533200.0)
        self.assertTrue(line.startswith("ak-agy · sample-repo · BUSY · Gemini 4 Carbon (High) · ctx "))
        self.assertIn("sample-repo", line)
        self.assertIn("BUSY", line)
        self.assertIn("87k/350k", line)
        self.assertIn("steady (gemini 5h 12%, 4h00m · 7d 4% used", line)
        self.assertIn("helpers 1/2", line)
        self.assertIn("questions 1 open", line)
        self.assertNotIn("\u2014", line)

    def test_render_and_ask_use_supplied_decisions_and_environment(self):
        binary = Path(self.tmp, "stub/agentik-decisions")
        self.write(binary, '#!/bin/sh\nprintf "%s-%s\\n" "$1" "$MARKER"\n')
        binary.chmod(0o755)
        env = dict(self.env, PATH=str(binary.parent), MARKER="injected")
        agents = Path(self.repo, "AGENTS.md")
        self.write(agents, "kept\n")
        for words in (["render", "--no-agents-md"], ["ask", "--format", "claude"]):
            with self.subTest(words=words):
                out, err = io.StringIO(), io.StringIO()
                code = cli_main(words + ["--repo", self.repo], env=env, out=out, err=err)
                self.assertEqual(code, 0, err.getvalue())
                self.assertIn(words[0] + "-injected", out.getvalue())
        self.assertEqual(agents.read_bytes(), b"kept\n")

    def test_sync_does_not_replace_an_instruction_link(self):
        agents = Path(self.repo, "AGENTS.md")
        agents.symlink_to("CLAUDE.md")
        result = sync_agents_md(self.repo)
        self.assertFalse(result["ok"])
        self.assertTrue(agents.is_symlink())
        self.assertFalse(Path(self.repo, ".claude/edit-gates").exists())

    def test_sync_agents_md_creates_project_files_with_the_umask_mode(self):
        # A new project file is 0666 less the umask, as before the shared writer, never 0600;
        # an existing file keeps its own mode.
        gates = os.path.join(self.repo, ".claude", "edit-gates")
        self.write(gates, "CLAUDE.md\n")
        os.chmod(gates, 0o640)
        old = os.umask(0o022)
        try:
            res = sync_agents_md(self.repo)
        finally:
            os.umask(old)
        self.assertTrue(res["ok"], res)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.repo, "AGENTS.md")).st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(os.stat(gates).st_mode), 0o640)

    def test_sync_agents_md_updates_hygiene_allow_idempotently(self):
        allow_path = os.path.join(self.repo, ".hygiene-allow")
        initial = (
            "# allowlist\n"
            "LICENSE: person\n"
            "CLAUDE.md: sibling  # rendered contract\n"
            "DECISIONS.md: sibling\n"
        )
        self.write(allow_path, initial)

        chk = sync_agents_md(self.repo, check_only=True)
        self.assertFalse(chk["ok"])
        dry = sync_agents_md(self.repo, dry_run=True)
        self.assertTrue(dry["ok"])
        with open(allow_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), initial)

        res = sync_agents_md(self.repo)
        self.assertTrue(res["ok"])
        self.assertTrue(res["hygiene_allow_added"])
        with open(allow_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        idx = lines.index("CLAUDE.md: sibling  # rendered contract")
        self.assertEqual(lines[idx + 1], "AGENTS.md: sibling")

        res_again = sync_agents_md(self.repo)
        self.assertTrue(res_again["ok"])
        self.assertFalse(res_again["hygiene_allow_added"])
        with open(allow_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("AGENTS.md: sibling"), 1)

    def test_statusline_caches_quota_for_band_and_hooks_without_subprocess(self):
        os.environ.pop("AGENTIK_AGY_USAGE_JSON", None)
        payload = {
            "cwd": self.repo,
            "conversation_id": "conv-cache-1",
            "model": {"id": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
            "context_window": {"current_usage": {"input_tokens": 12000}},
            "quota": {
                "gemini-5h": {"remaining_fraction": 0.88, "reset_time": "2026-12-06T09:00:00Z"},
                "gemini-weekly": {"remaining_fraction": 0.96, "reset_time": "2026-12-13T01:00:00Z"},
            },
            "agent_state": "idle",
        }
        render_statusline(payload, color=False)
        cache_path = os.path.join(state_dir(), "agy-usage.json")
        self.assertTrue(os.path.isfile(cache_path))
        with open(cache_path, encoding="utf-8") as fh:
            cached = json.load(fh)
        buckets = cached["command"]["data"]["groups"][0]["buckets"]
        self.assertEqual({b["id"] for b in buckets}, {"gemini-5h", "gemini-weekly"})

        with mock.patch.dict(os.environ, {"AGENTIK_AUGGIE_BIN": ""}), mock.patch(
            "subprocess.run",
            side_effect=AssertionError("unexpected subprocess call"),
        ):
            snap = collect_band_snapshot(cwd=self.repo)
            self.assertEqual(snap["usage_source"], "cache")
            self.assertEqual(snap["band"]["band"], "steady")
            self.assertAlmostEqual(snap["band"]["used_5h"], 0.12, places=2)
            self.assertAlmostEqual(snap["band"]["used_7d"], 0.04, places=2)

            resp = handle_hook_event(
                "PreInvocation", {"conversationId": "conv-cache-1", "cwd": self.repo}
            )
            banner = resp["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
            self.assertIn("5h 12%", banner)

    def test_statusline_host_and_full_model_at_any_width(self):
        label = "Claude Opus 5.5 (Medium)"
        for host, prefix in (("claude", "ak-cc"), ("agy", "ak-agy"), ("auggie", "ak-aug")):
            for width in (90, 150):
                with self.subTest(host=host, width=width):
                    payload = {
                        "cwd": self.repo,
                        "client": "auggie" if host != "auggie" else "unknown",
                        "terminal_width": width,
                        "model": {"id": "claude-opus-5-5", "display_name": label},
                        "context_window": {"current_usage": {"input_tokens": 50000}},
                    }
                    line, state = statusline_with_state(payload, host=host, plain=True)
                    self.assertEqual(state["model_label"], label)
                    self.assertNotIn("\x1b", line)
                    self.assertTrue(line.startswith(f"{prefix} · sample-repo · READY · {label} · ctx "))
                    colored = render_statusline(payload, driver=host, force_color=True)
                    self.assertTrue(colored.startswith(f"\x1b[1m{prefix}\x1b[0m "))
                    self.assertIn(f" {label} ", colored)

    def test_statusline_dual_bucket_claude_vs_gemini_wide_and_narrow(self):
        dual_quota = {
            "gemini-5h": {"remaining_fraction": 0.0, "reset_time": "2026-12-06T09:00:00Z"},
            "gemini-weekly": {"remaining_fraction": 0.0, "reset_time": "2026-12-13T01:00:00Z"},
            "3p-5h": {"remaining_fraction": 0.80, "reset_time": "2026-12-06T08:00:00Z"},
            "3p-weekly": {"remaining_fraction": 0.82, "reset_time": "2026-12-12T01:00:00Z"},
        }
        claude_wide = render_statusline(
            {
                "cwd": self.repo,
                "conversation_id": "conv-sl-claude",
                "model": {"id": "claude-opus-5-5-medium", "display_name": "Claude Opus 5.5 (Medium)"},
                "context_window": {"current_usage": {"input_tokens": 50000}},
                "quota": dual_quota,
                "terminal_width": 150,
            },
            color=False,
            now=1796533200.0,
        )
        self.assertIn("steady (claude 5h 20%, 3h00m · 7d 18% used, 5d20h · gemini 7d 100% used", claude_wide)
        meter_c = read_meter("conv-sl-claude")
        self.assertEqual(meter_c["quota_bucket"], "claude")
        self.assertEqual(meter_c["band"], "steady")

        claude_narrow = render_statusline(
            {
                "cwd": self.repo,
                "conversation_id": "conv-sl-claude",
                "model": {"id": "claude-opus-5-5-medium", "display_name": "Claude Opus 5.5 (Medium)"},
                "context_window": {"current_usage": {"input_tokens": 50000}},
                "quota": dual_quota,
                "terminal_width": 120,
            },
            color=False,
            now=1796533200.0,
        )
        self.assertIn("steady (claude 5h 20%, 3h00m · 7d 18% used,", claude_narrow)
        self.assertNotIn("gemini 7d", claude_narrow)
        self.assertTrue(claude_narrow.startswith("ak-agy · sample-repo · READY · Claude Opus 5.5 (Medium) · ctx "))

        gemini_wide = render_statusline(
            {
                "cwd": self.repo,
                "conversation_id": "conv-sl-gemini",
                "model": {"id": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
                "context_window": {"current_usage": {"input_tokens": 50000}},
                "quota": dual_quota,
                "terminal_width": 150,
            },
            color=False,
            now=1796533200.0,
        )
        self.assertIn("reserve (gemini 5h 100%, 4h00m · 7d 100% used, 6d20h · claude 7d 18% used", gemini_wide)
        meter_g = read_meter("conv-sl-gemini")
        self.assertEqual(meter_g["quota_bucket"], "gemini")
        self.assertEqual(meter_g["band"], "reserve")
        self.assertNotIn("\n", claude_wide)
        self.assertNotIn("\n", gemini_wide)

    def test_statusline_claude_host_from_stdin_and_session_state(self):
        cstate = os.path.join(self.state, "-".join(("claude", "code", "session")))
        sdir = os.path.join(cstate, "sessions", "cc-sid-1")
        adir = os.path.join(cstate, "admission")
        os.makedirs(sdir, exist_ok=True)
        os.makedirs(adir, exist_ok=True)
        self.write(
            os.path.join(sdir, "meter.json"),
            json.dumps({
                "session_id": "cc-sid-1",
                "context": 176000,
                "ceilings": {"context": 400000, "turns": 400},
                "window": 1000000,
                "zone": "clear",
                "model": "claude-opus-5-5",
            }),
        )
        none_entry = {
            "P": None,
            "P7": 88.0,
            "until": "2026-12-11T13:00:00Z",
            "resetsAt": "2026-12-11T13:00:00Z",
            "window": "none",
            "running": 2,
        }
        # hb1 L12: the band fills the payload's missing windows only from an entry band.json
        # ties to this session through its `sessions` map.
        self.write(
            os.path.join(adir, "band.json"),
            json.dumps(dict(none_entry, subs={"cc-sid-1": 2},
                            accounts={"2026-12-11T13:00Z": none_entry},
                            sessions={"cc-sid-1": "2026-12-11T13:00Z"})),
        )
        # Non-waiting observer headline stays hidden so status remains one clean line
        obs_dir = os.path.join(self.state, "agentik-observer")
        os.makedirs(obs_dir, exist_ok=True)
        self.write(
            os.path.join(obs_dir, "headline.json"),
            json.dumps({"v": 1, "at": 1796533200.0, "fresh_s": 300, "writer": "watch", "line": "0 sessions", "waits": False}),
        )
        os.utime(os.path.join(obs_dir, "headline.json"), (1796533200.0, 1796533200.0))

        payload = {
            "hook_event_name": "Status",
            "session_id": "cc-sid-1",
            "cwd": self.repo,
            "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
        }
        self.assertEqual(detect_statusline_host(payload), "claude")
        line = render_statusline(payload, color=False, now=1796533200.0)
        self.assertNotIn("\n", line)
        self.assertTrue(line.startswith("ak-cc · sample-repo · READY · Claude Opus 5.5 · ctx "))
        self.assertIn("ctx ████░░░░ 176k/400k (44% OK)", line)
        self.assertIn("band conserve (7d 88% used, 5d8h)", line)
        self.assertIn("helpers 2", line)
        self.assertNotIn("obs ", line)
        # Never writes Claude sessions into agentik-harness/sessions/
        self.assertFalse(os.path.exists(os.path.join(state_dir(), "sessions", "cc-sid-1")))

        # Native rate_limits + limited.json + waiting observer alert all stay on one line
        self.write(os.path.join(sdir, "limited.json"), "{}")
        self.write(
            os.path.join(obs_dir, "headline.json"),
            json.dumps({"v": 1, "at": 1796533200.0, "fresh_s": 300, "writer": "watch", "line": "1 waiting on you", "waits": True}),
        )
        os.utime(os.path.join(obs_dir, "headline.json"), (1796533200.0, 1796533200.0))
        rl_line = render_statusline(
            {
                "hook_event_name": "Status",
                "session_id": "cc-sid-1",
                "cwd": self.repo,
                "model": {"id": "claude-sonnet-5-5", "display_name": "Sonnet"},
                "context_window": {
                    "context_window_size": 1000000,
                    "current_usage": {"input_tokens": 330000, "output_tokens": 5000},
                },
                "rate_limits": {
                    "five_hour": {"used_percentage": 14, "resets_at": 1796544000},
                    "seven_day": {"used_percentage": 22, "resets_at": 1796965200},
                },
            },
            color=False,
            now=1796533200.0,
        )
        self.assertNotIn("\n", rl_line)
        self.assertIn("LIMITED", rl_line)
        self.assertIn("Claude Sonnet 5.5", rl_line)
        self.assertIn("335k/400k (84% CHECKPOINT)", rl_line)
        self.assertIn("band steady (5h 14%, 3h00m · 7d 22% used, 5d0h)", rl_line)
        self.assertIn("obs \u23f81", rl_line)

    def test_statusline_auggie_host_and_hooks(self):
        aug_payload = {
            "session_id": "aug-1",
            "cwd": self.repo,
            "client": "auggie",
            "model": "Claude Sonnet 4.5",
            "usage": {"input_tokens": 28000, "output_tokens": 2000},
            "credits": {"used_usd": 30, "monthly_limit_usd": 200},
        }
        self.assertEqual(detect_statusline_host(aug_payload), "auggie")
        line = render_statusline(aug_payload, color=False, now=1796533200.0)
        self.assertNotIn("\n", line)
        self.assertTrue(line.startswith("ak-aug · sample-repo · READY · Claude Sonnet 4.5 · ctx "))
        self.assertIn("30k/180k (17% OK)", line)
        self.assertIn("band steady ($30/$200 mo · 15%)", line)

        # Auggie UserPromptSubmit hook emits single-line systemMessage and zero model context at OK
        resp_ok = handle_auggie_hook_event(
            "UserPromptSubmit",
            {"session_id": "aug-1", "cwd": self.repo, "usage": {"total_tokens": 35000}},
        )
        self.assertTrue(resp_ok["continue"])
        self.assertIn("BUSY", resp_ok["systemMessage"])
        self.assertNotIn("\n", resp_ok["systemMessage"])
        self.assertNotIn("hookSpecificOutput", resp_ok)

        # Crossing 90% of Sonnet's 180k (162k+) adds RESPAWN additionalContext on UserPromptSubmit
        resp_rs = handle_auggie_hook_event(
            "UserPromptSubmit",
            {"session_id": "aug-1", "cwd": self.repo, "usage": {"total_tokens": 162000}},
        )
        self.assertIn("RESPAWN", resp_rs["systemMessage"])
        self.assertIn("RESPAWN", resp_rs["hookSpecificOutput"]["additionalContext"])

        # Auggie PreToolUse blocks direct edits to gated DECISIONS.md
        self.write(os.path.join(self.repo, ".claude", "edit-gates"), "DECISIONS.md\n")
        deny = handle_auggie_hook_event(
            "PreToolUse",
            {
                "cwd": self.repo,
                "tool_name": "save-file",
                "tool_input": {"path": os.path.join(self.repo, "DECISIONS.md")},
            },
        )
        self.assertFalse(deny["continue"])
        self.assertEqual(deny["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_sync_wires_claude_statusline_and_auggie_hooks_idempotently(self):
        cset = os.path.join(self.tmp, "claude-settings.json")
        aset = os.path.join(self.tmp, "augment-settings.json")
        self.write(cset, json.dumps({"model": "opus", "tui": "fullscreen"}))
        self.write(
            aset,
            json.dumps({
                "statusLine": {"type": "command", "command": "~/.local/bin/agentik-harness statusline --host auggie"},
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "bash", "hooks": [{"type": "command", "command": "/opt/custom/guard.sh"}]}
                    ]
                }
            }),
        )
        env = dict(os.environ)
        env["AGENTIK_CLAUDE_SETTINGS"] = cset
        env["AGENTIK_AUGGIE_SETTINGS"] = aset

        res_c = sync_targets(host="claude", repos=[self.repo], env=env)
        self.assertTrue(res_c["ok"])
        with open(cset, encoding="utf-8") as fh:
            cdoc = json.load(fh)
        self.assertEqual(cdoc["model"], "opus")
        expected_launcher = os.path.join(
            os.path.abspath(env.get("HOME") or os.path.expanduser("~")),
            ".local",
            "bin",
            "agentik-harness",
        )
        self.assertEqual(
            cdoc["statusLine"],
            {"type": "command", "command": "%s statusline --host claude" % expected_launcher,
             "refreshInterval": 60},
        )
        # Second run is fresh; custom non-agentik statusLine is preserved
        res_c2 = sync_targets(host="claude", repos=[self.repo], env=env)
        self.assertEqual(res_c2["actions"][0]["status"], "fresh")
        self.write(cset, json.dumps({"statusLine": {"type": "command", "command": "/opt/other/bar"}}))
        res_c3 = sync_targets(host="claude", repos=[self.repo], env=env)
        self.assertEqual(res_c3["actions"][0]["status"], "preserved_custom")

        res_a = sync_targets(host="auggie", repos=[self.repo], env=env)
        self.assertTrue(res_a["ok"])
        with open(aset, encoding="utf-8") as fh:
            adoc = json.load(fh)
        self.assertNotIn("statusLine", adoc)
        for ev in ("SessionStart", "UserPromptSubmit", "PreToolUse", "Stop"):
            self.assertIn(ev, adoc["hooks"])
        # User's custom /opt/custom/guard.sh hook is preserved alongside agentik-harness
        pre_cmds = [
            h["command"]
            for grp in adoc["hooks"]["PreToolUse"]
            for h in grp.get("hooks", [])
        ]
        self.assertIn("/opt/custom/guard.sh", pre_cmds)
        self.assertTrue(any("agentik-harness hook --host auggie PreToolUse" in c for c in pre_cmds))
        res_a2 = sync_targets(host="auggie", repos=[self.repo], env=env)
        self.assertEqual(res_a2["actions"][0]["status"], "fresh")

    def test_statusline_observer_alert_glyphs_counts_regex_and_ascii_fallback(self):
        import unicodedata
        from agentik_harness.agy_assets import render_agy_plugin_files
        from agentik_harness.yaml_lite import DEFAULT_PREFERENCES

        obs_dir = os.path.join(self.state, "agentik-observer")
        os.makedirs(obs_dir, exist_ok=True)
        hpath = os.path.join(obs_dir, "headline.json")
        now = 1796533200.0
        base_payload = {
            "cwd": self.repo,
            "conversation_id": "conv-obs-1",
            "model": {"id": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
            "context_window": {"current_usage": {"input_tokens": 50000}},
            "subagents": [{"name": "r1", "status": "running"}],
            "task_count": 2,
        }

        # 1. Structured counts from observer 0.9.0
        self.write(
            hpath,
            json.dumps({
                "v": 1,
                "at": now,
                "fresh_s": 300,
                "waits": True,
                "line": "8 sessions; 4 wait on you, 1 open question; first: sample-hq",
                "counts": {
                    "sessions": 8,
                    "stuck": 0,
                    "limited": 0,
                    "waiting": 4,
                    "helpers": 2,
                    "questions": 1,
                    "first_repo": "sample-hq",
                },
            }),
        )
        os.utime(hpath, (now, now))
        line_struct = render_statusline(base_payload, color=False, now=now)
        self.assertIn("obs \u25c98 \u23f84 \u26961 \u2192 sample-hq", line_struct)
        self.assertNotIn("\u29d6", line_struct)
        for ch in line_struct:
            self.assertNotIn(unicodedata.east_asian_width(ch), ("W", "F"))

        # 2. Helpers shown only when no stuck/waiting
        self.write(
            hpath,
            json.dumps({
                "v": 1,
                "at": now,
                "fresh_s": 300,
                "waits": True,
                "counts": {
                    "sessions": 3,
                    "stuck": 0,
                    "limited": 0,
                    "waiting": 0,
                    "helpers": 2,
                    "questions": 0,
                    "first_repo": "harness",
                },
            }),
        )
        os.utime(hpath, (now, now))
        self.assertIn("obs \u25c93 \u29d62 \u2192 harness", render_statusline(base_payload, color=False, now=now))

        # 3. Legacy prose fallback (no counts key) + zero mid-word truncation
        self.write(
            hpath,
            json.dumps({
                "v": 1,
                "at": now,
                "fresh_s": 300,
                "waits": True,
                "line": "8 sessions; 1 stuck, 4 wait on you, 1 open question; first: sample-hq",
            }),
        )
        os.utime(hpath, (now, now))
        line_prose = render_statusline(base_payload, color=False, now=now)
        self.assertIn("obs \u25c98 \u27171 \u23f84 \u26961 \u2192 sample-hq", line_prose)
        self.assertNotIn("firs", line_prose.replace("sample-hq", ""))

        # 4. ASCII fallback for TERM=dumb and LC_ALL=C
        for extra_env in ({"TERM": "dumb"}, {"LC_ALL": "C"}):
            env = dict(os.environ, **extra_env)
            ascii_line = render_statusline(base_payload, color=False, env=env, now=now)
            self.assertIn("obs 8s x1 !4 ?1 -> sample-hq", ascii_line)

        # 5. Tight-width counter compaction (Unicode and ASCII)
        tight_payload = dict(base_payload, terminal_width=100)
        tight_line = render_statusline(tight_payload, color=False, now=now)
        self.assertIn("\u29d61/2", tight_line)
        self.assertIn("\u26961", tight_line)
        tight_ascii = render_statusline(
            tight_payload, color=False, env=dict(os.environ, TERM="dumb"), now=now
        )
        self.assertIn("h1/2", tight_ascii)
        self.assertIn("q1", tight_ascii)

        # 6. Skill template and harness doctor guidance
        session_md = render_agy_plugin_files(DEFAULT_PREFERENCES)["skills/session/SKILL.md"]
        self.assertIn("agentik harness session --host claude --profile orchestrator-opus --park", session_md)
        self.assertIn("agentik harness exec", session_md)
        self.assertIn("agentik observer watch", session_md)
        self.assertIn("agentik observer inspect", session_md)

    def test_doctor_prints_session_guidance_on_healthy_check(self):
        from agentik_harness.doctor import harness_checks
        from tests._fixtures import doctor_read

        checks = harness_checks(cwd=self.repo, env=self.env)
        with mock.patch("agentik_suite.doctor.read", return_value=doctor_read(checks)):
            rc_doc, doc_txt, err = self.run_cli("doctor", "--plain")
        self.assertEqual(rc_doc, 0, err)
        self.assertIn("agentik harness session", doc_txt)
        self.assertIn("agentik harness session --host claude --profile orchestrator-opus --park", doc_txt)
        self.assertIn('agentik harness exec --host claude --model opus -- "<prompt>"', doc_txt)
        self.assertIn("agentik observer watch", doc_txt)

    def test_auggie_usage_probing_normalization_cache_and_scrubbed_diagnostics(self):
        import stat

        # 1. Nested JSON and plain-text normalization
        nested = {
            "subscription": {"billing": {"allowance": {"usedCredits": 450, "totalCredits": 1000}}},
            "renewsAt": "2026-12-31T00:00:00Z",
        }
        norm_nested = normalize_auggie_usage(nested)
        self.assertEqual(norm_nested["credits_used"], 450.0)
        self.assertEqual(norm_nested["credits_ceiling"], 1000.0)
        self.assertEqual(norm_nested["used_ratio"], 0.45)
        self.assertEqual(norm_nested["reset_at"], "2026-12-31T00:00:00Z")

        norm_rem = normalize_auggie_usage({"quota": {"limit": 500, "remaining": 100}})
        self.assertEqual(norm_rem["used_ratio"], 0.8)

        norm_text = normalize_auggie_usage("Plan: Pro\nUsage: 1,700 / 2,000 credits (85%)\n")
        self.assertEqual(norm_text["credits_used"], 1700.0)
        self.assertEqual(norm_text["credits_ceiling"], 2000.0)
        self.assertEqual(norm_text["used_ratio"], 0.85)

        # 2. Fake auggie CLI advertising `--help` + `account` + `--json` via AGENTIK_AUGGIE_BIN
        fake_auggie = os.path.join(self.tmp, "bin", "auggie")
        self.write(
            fake_auggie,
            "#!/usr/bin/python3\nimport json, sys\n"
            "if sys.argv[1:] == ['--help']:\n"
            "    print('Commands:\\n  account  Manage account\\nOptions:\\n  --json  JSON output')\n"
            "    sys.exit(0)\n"
            "if sys.argv[1:] == ['account', 'status', '--json']:\n"
            "    print(json.dumps({'usage': {'creditsUsed': 720, 'creditsLimit': 1000}, 'email': 'secret' + '@' + 'example.invalid'}))\n"
            "    sys.exit(0)\n"
            "sys.exit(1)\n",
        )
        os.chmod(fake_auggie, 0o755)
        env = dict(os.environ, AGENTIK_AUGGIE_BIN=fake_auggie, AGENTIK_HOST="auggie")
        env.pop("AGENTIK_AGY_USAGE_JSON", None)

        aug_res = read_auggie_usage(refresh=True, env=env, now=1796533200.0)
        self.assertTrue(aug_res["available"])
        self.assertTrue(aug_res["parsed"])
        self.assertEqual(aug_res["source"], "live")
        self.assertEqual(aug_res["used_ratio"], 0.72)

        cache_path = os.path.join(state_dir(env), "auggie-usage.json")
        self.assertTrue(os.path.isfile(cache_path))
        self.assertEqual(stat.S_IMODE(os.stat(cache_path).st_mode), 0o600)

        # Cached read succeeds with zero subprocess calls; band snapshot classifies paced at 72%
        with mock.patch(
            "subprocess.run",
            side_effect=AssertionError("should use auggie-usage.json cache"),
        ):
            cached_res = read_auggie_usage(refresh=False, ttl_seconds=180, env=env, now=1796533250.0)
            self.assertEqual(cached_res["source"], "cache")
            snap = collect_band_snapshot(cwd=self.repo, refresh=False, env=env, host="auggie")
            self.assertEqual(snap["auggie_usage"]["used_ratio"], 0.72)
            self.assertEqual(snap["band"]["band"], "paced")
            self.assertEqual(snap["band"]["bucket"], "auggie")
            self.assertIn("auggie 72%", format_band_markdown(snap))
            sl_line = render_statusline(
                {"cwd": self.repo, "client": "auggie", "session_id": "aug-probe-1"},
                color=False,
                env=env,
                now=1796533250.0,
            )
            self.assertIn("band paced (auggie 72%)", sl_line)

        # 3. Never runs bare positional `auggie account status` when `--help` lacks `--json`
        tui_log = os.path.join(self.tmp, "auggie_tui_calls.log")
        text_bin_dir = os.path.join(self.tmp, "path-bin")
        text_auggie = os.path.join(text_bin_dir, "auggie")
        self.write(
            text_auggie,
            "#!/usr/bin/python3\nimport os, sys\n"
            "with open(%r, 'a', encoding='utf-8') as fh:\n"
            "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:] == ['--help']:\n"
            "    print('Commands:\\n  account  Manage account\\n  login  Sign in')\n"
            "    sys.exit(0)\n"
            "sys.exit(2)\n" % tui_log,
        )
        os.chmod(text_auggie, 0o755)
        env_path = dict(os.environ, PATH=text_bin_dir + ":" + os.environ.get("PATH", ""), AGENTIK_HOST="auggie")
        env_path.pop("AGENTIK_AUGGIE_BIN", None)
        env_path.pop("AGENTIK_AGY_USAGE_JSON", None)
        nojson_res = read_auggie_usage(refresh=True, env=env_path, now=1796533300.0)
        self.assertFalse(nojson_res["parsed"])
        self.assertEqual(nojson_res["probe_attempts"][0]["cmd"], "auggie --help")
        self.assertEqual(nojson_res["probe_attempts"][0]["key_shape"]["subcommands"], ["account", "login"])
        with open(tui_log, encoding="utf-8") as tfh:
            self.assertEqual(tfh.read().splitlines(), ["--help"])

        # 4. Unrecognized JSON key-shape diagnostics scrub all raw secrets and surface `auggie ?` + bucket='auggie'
        secret_tok = "tok_live_SECRET_VALUE_999"
        secret_mail = "private.person" + "@" + "corp.invalid"
        secret_org = "AcmeSecretOrg"
        secret_path = "/opt/private-tree/creds"
        unknown_auggie = os.path.join(self.tmp, "bin", "auggie-unknown")
        self.write(
            unknown_auggie,
            "#!/usr/bin/python3\nimport json, sys\n"
            "if sys.argv[1:] == ['--help']:\n"
            "    print('Commands:\\n  account  Account\\nOptions:\\n  --json  JSON')\n"
            "    sys.exit(0)\n"
            "if '--json' in sys.argv:\n"
            "    print(json.dumps({\n"
            "        'identity': {'email': %r, 'org': %r, 'token': %r},\n"
            "        'deep': {'a': {'b': {'c': 'inner'}}},\n"
            "        'flags': [True, False],\n"
            "        'tier_code': 3,\n"
            "    }))\n"
            "    sys.exit(0)\n"
            "sys.stderr.write(%r + '/' + %r + '\\n')\n"
            "sys.exit(1)\n" % (secret_mail, secret_org, secret_tok, secret_path, secret_tok),
        )
        os.chmod(unknown_auggie, 0o755)
        env_unk = dict(os.environ, AGENTIK_AUGGIE_BIN=unknown_auggie)
        env_unk.pop("AGENTIK_AGY_USAGE_JSON", None)

        snap_unk = collect_band_snapshot(cwd=self.repo, refresh=True, env=env_unk, host="auggie")
        aug_unk = snap_unk["auggie_usage"]
        self.assertFalse(aug_unk["available"])
        self.assertFalse(aug_unk["parsed"])
        self.assertIsNone(aug_unk["used_ratio"])
        self.assertEqual(snap_unk["band"]["bucket"], "auggie")
        self.assertIn("auggie ?", format_band_markdown(snap_unk))

        attempts = snap_unk["probe_attempts"]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["cmd"], "auggie --help")
        self.assertEqual(
            attempts[1]["key_shape"],
            {
                "identity": {"email": "str", "org": "str", "token": "str"},
                "deep": {"a": {"b": "dict"}},
                "flags": "list",
                "tier_code": "int",
            },
        )
        serialized = json.dumps(snap_unk)
        for leaked in (secret_tok, secret_mail, secret_org, secret_path):
            self.assertNotIn(leaked, serialized)
        with open(cache_path, encoding="utf-8") as cf:
            cache_raw = cf.read()
        for leaked in (secret_tok, secret_mail, secret_org, secret_path):
            self.assertNotIn(leaked, cache_raw)

        # CLI `band --host auggie --json` includes probe_attempts, available=False, exit 3 for driver
        with mock.patch.dict(os.environ, {"AGENTIK_AUGGIE_BIN": unknown_auggie}):
            rc_b, out_b, err_b = self.run_cli("band", "--host", "auggie", "--refresh", "--json")
        self.assertEqual(rc_b, 3, err_b)
        b_doc = json.loads(out_b)
        self.assertFalse(b_doc["available"])
        self.assertEqual(len(b_doc["probe_attempts"]), 2)
        self.assertEqual(b_doc["auggie_usage"]["parsed"], False)
        self.assertEqual(b_doc["band"]["bucket"], "auggie")

        # 5. Local $AUGMENT_HOME/*.json records scrubbed filenames + key_shape and parses usage.json (zero network)
        aug_home = os.path.join(self.tmp, "augment-home")
        self.write(
            os.path.join(aug_home, "session.json"),
            json.dumps({"tenantURL": "https://tenant.example.invalid", "accessToken": secret_tok}),
        )
        self.write(
            os.path.join(aug_home, "usage.json"),
            json.dumps({
                "credits_used": 950,
                "credits_limit": 1000,
                "token": secret_tok,
                "user": {"email": secret_mail},
            }),
        )
        env_local = dict(os.environ, AGENTIK_AUGGIE_BIN="", AUGMENT_HOME=aug_home)
        local_res = read_auggie_usage(refresh=True, env=env_local, now=1796533400.0)
        self.assertTrue(local_res["available"])
        self.assertTrue(local_res["parsed"])
        self.assertEqual(local_res["source"], "local")
        self.assertEqual(local_res["used_ratio"], 0.95)
        local_cmds = {a["cmd"]: a for a in local_res["probe_attempts"] if a["cmd"].startswith("local:")}
        self.assertIn("local:session.json", local_cmds)
        self.assertEqual(local_cmds["local:session.json"]["key_shape"], {"tenantURL": "str", "accessToken": "str"})
        self.assertNotIn(secret_tok, json.dumps(local_res))
        self.assertNotIn(secret_mail, json.dumps(local_res))
        self.assertNotIn("tenant.example.invalid", json.dumps(local_res))


if __name__ == "__main__":
    unittest.main()
