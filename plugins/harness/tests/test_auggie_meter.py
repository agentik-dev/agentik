"""Synthetic measurements through the same commands the three hosts use. Auggie's event, ids and log are
as Auggie 1.3.1 has them; a model or a count in its payload guards a reader that stays."""
import io
import json
import os
from pathlib import Path
import runpy
from unittest import mock

from agentik_harness import auggie_meter
from agentik_harness.agy_assets import auggie_rules_markdown
from agentik_harness.auggie_session import AuggieAdapter
from agentik_harness.hooks import handle_auggie_hook_event
from agentik_harness.session_loop import SessionSupervisor
from agentik_harness.yaml_lite import load_merged_preferences
from tests import _auggie_host
from tests.test_harness import HarnessBase


ROOT = Path(__file__).resolve().parents[1]
# An unspent `agy usage --json` answer: with none, the first turn's band notice is `unknown`
USAGE = json.dumps({"command": {"data": {"groups": [
    {"id": "gemini-5h", "remaining_fraction": 1.0}, {"id": "gemini-weekly", "remaining_fraction": 1.0}]}}})


class MeterTest(HarnessBase):
    """The logs here state no window, so the ceiling follows the model or is the 140,000 for none."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.sid = "work.1"
        self.payload = _auggie_host.payload(self.repo, self.sid)
        self.folder = _auggie_host.folder(self.home, self.repo)
        self.folder.mkdir(parents=True)
        self.log = self.folder / (self.sid + ".jsonl")
        self.cache = Path(self.state) / "agentik-harness/statusline/auggie-work.1.json"

    def command(self, payload, *args):
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
            rc, out, err = self.run_cli(*args)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.splitlines()), 1)
        return out.rstrip()

    def auggie(self, event="PromptSubmit", total=None, **fields):
        if total is not None:
            self.log.write_text(_auggie_host.line(total, None))
        return json.loads(self.command(dict(self.payload, **fields), "hook", "--host", "auggie", event))

    def check_line(self, line, tokens, ceiling, pct):
        self.assertEqual(len(line.splitlines()), 1)
        self.assertEqual(line.count("[meter:"), 1, line)
        self.assertIn("[meter: %d / %d (%d%%)]" % (tokens, ceiling, pct), line)

    def test_direct_log_latest_valid_and_payload_priority(self):
        self.log.write_text('{"usage":{"total_tokens":130000}}\n'
                            '{"usage":{"input_tokens":2400,"output_tokens":400}}\n'
                            '{"usage":{"total_tokens":-1}}\nbroken\n')
        reply = self.auggie()
        self.check_line(reply["systemMessage"], 2800, 140000, 2)
        self.assertNotIn("hookSpecificOutput", reply)
        self.log.write_text('{"usage":{"total_tokens":130000}}\n')
        for current in ({"usage": {"total_tokens": 0}},
                        {"context_window": {"current_usage": {"input_tokens": 0}}}):
            reply = self.auggie(**current)
            self.check_line(reply["systemMessage"], 0, 140000, 0)
            self.assertNotIn("hookSpecificOutput", reply)
        self.log.write_text('{"usage":{"total_tokens":0}}\n')
        self.check_line(self.auggie()["systemMessage"], 0, 140000, 0)

    def test_percent_is_not_a_count_and_legacy_display_is_not_a_model_id(self):
        self.write(str(self.cache), json.dumps(dict(self.payload, workspace=self.repo,
                   model="Claude Sonnet [1m]", estimated_tokens=139999, mark="RESPAWN")))
        reply = self.auggie(total=1400, context_window={"used_percentage": 99, "context_window_size": 200000})
        self.check_line(reply["systemMessage"], 1400, 140000, 1)
        self.assertNotIn("hookSpecificOutput", reply)

    def test_log_errors_no_stale_meter_or_estimate(self):
        other = self.folder / "other.jsonl"
        other.write_text(_auggie_host.line(130000, None) + " " * 600000)
        for data, reason in ((None, "missing"), ("", "empty"), ("broken\n", "invalid")):
            if data is not None:
                self.log.write_text(data)
            self.auggie(usage={"total_tokens": 130000})
            reply = self.auggie(transcript_path=str(other))
            line = reply["systemMessage"]
            self.assertIn(reason, line)
            self.assertNotIn("[meter:", line)
            self.assertNotIn("k/", line)
            self.assertNotIn("hookSpecificOutput", reply)
            self.assertIsNone(json.loads(self.cache.read_text())["estimated_tokens"])

    def test_invalid_counts_and_tail_boundary(self):
        for bad in (False, True, None, "130000", -1, 130000.5, float("inf"), 10**350):
            with self.subTest(bad=bad):
                self.log.write_text(json.dumps({"usage": {"total_tokens": bad}}))
                reply = self.auggie(usage={"input_tokens": bad, "output_tokens": 130000})
                self.assertNotIn("[meter:", reply["systemMessage"])
                self.assertNotIn("hookSpecificOutput", reply)
        record = _auggie_host.line(130000, None).ljust(262144)
        self.log.write_text("junk" + record)
        self.assertNotIn("[meter:", self.auggie()["systemMessage"])
        self.log.write_text("junk\n" + record)
        self.check_line(self.auggie()["systemMessage"], 130000, 140000, 93)

    def test_session_path_is_exact(self):
        other = self.folder / "other.jsonl"
        other.write_text(_auggie_host.line(130000, None))
        self.log.symlink_to(other)
        self.assertNotIn("[meter:", self.auggie()["systemMessage"])
        self.log.unlink()
        with mock.patch.dict(os.environ, AUGMENT_SESSION_ID="other"):
            self.check_line(self.auggie(conversation_id=None)["systemMessage"], 130000, 140000, 93)
            self.assertNotIn("[meter:", self.auggie()["systemMessage"])
        os.mkfifo(self.log)
        self.assertNotIn("[meter:", self.auggie()["systemMessage"])
        for sid in ("../other", ".other", None, 123):
            self.assertNotIn("[meter:", self.auggie(conversation_id=sid)["systemMessage"])

    def launch(self):
        adapter = AuggieAdapter([])
        supervisor = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(supervisor)
        os.environ.update(supervisor.child_env())
        return adapter

    def test_shared_id_helpers_are_isolated_in_both_directions(self):
        for supervised in (False, True):
            for child, role in (({"agent_id": "helper"}, "driver"),
                                ({"parent_session_id": "work.1"}, "driver"),
                                ({}, "worker"), ({}, "service")):
                with self.subTest(supervised=supervised, child=child, role=role), mock.patch.dict(os.environ):
                    if supervised:
                        self.launch()
                    self.auggie("SessionStart", model="opus[1m]")
                    original = self.cache.read_bytes()
                    with mock.patch.dict(os.environ, AGENTIK_ROLE=role):
                        reply = self.auggie("Stop", usage={"total_tokens": 170000}, **child)
                        helper_line = reply["systemMessage"]
                        self.assertNotIn("hookSpecificOutput", reply)
                        self.auggie(model="sonnet", **child)
                    after_helper = self.cache.read_bytes()
                    reply = self.auggie("Stop", usage={"total_tokens": 170000})
                    self.check_line(reply["systemMessage"], 170000, 400000, 43)
                    self.assertNotIn("hookSpecificOutput", reply)
                    self.assertEqual(after_helper, original)
                    self.check_line(helper_line, 170000, 140000, 121)

    def test_session_switch_survives_real_status_cache_failure(self):
        self.launch()
        self.auggie("SessionStart", model="sonnet")
        self.assertEqual(json.loads(self.cache.read_text())["model_id"], "sonnet")
        # The random staging name is private. Make the real replacement fail
        # against a directory, only for this cache, leaving other writes alone.
        replace = os.replace
        staged = []

        def fail_cache(src, dst):
            if Path(dst) == self.cache:
                staged.append(Path(src))
                return replace(src, self.cache.parent)
            return replace(src, dst)

        usage = {"total_tokens": 170000}
        with mock.patch("agentik_harness.io_util.os.replace", side_effect=fail_cache):
            self.check_line(self.auggie(model="opus[1m]", usage=usage)["systemMessage"],
                            170000, 400000, 43)
        self.assertTrue(staged)
        self.assertFalse(any(path.exists() for path in staged))
        self.assertEqual(json.loads(self.cache.read_text())["model_id"], "sonnet")
        reply = self.auggie("Stop", usage=usage)
        self.assertNotIn("hookSpecificOutput", reply)
        self.check_line(reply["systemMessage"], 170000, 400000, 43)

    def test_launch_model_requires_matching_workspace_generation_and_session(self):
        adapter = self.launch()
        self.auggie("SessionStart", model="sonnet")
        for fields, env in (({"conversation_id": "other"}, {}), ({"cwd": self.tmp}, {}),
                            ({}, {"AGENTIK_LAUNCH_ID": "other"})):
            with self.subTest(fields=fields, env=env), mock.patch.dict(os.environ, env):
                self.auggie(model="opus[1m]", **fields)
        reply = self.auggie("Stop", total=170000)
        self.check_line(reply["systemMessage"], 170000, 180000, 94)
        self.assertEqual(adapter.successor(os.environ)[2]["model_id"], "sonnet")
        self.launch()
        fresh = self.auggie("SessionStart", total=14000)
        self.check_line(fresh["systemMessage"], 14000, 140000, 10)

    def test_cache_failure_never_drives_the_request(self):
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(sup)
        env = sup.child_env()
        self.auggie(total=130000)
        self.log.unlink()
        replace = os.replace

        def fail_cache(src, dst):
            if Path(dst) == self.cache:
                raise OSError("cache unavailable")
            return replace(src, dst)

        with mock.patch("os.replace", fail_cache):
            for fields in ({}, {"usage": {"total_tokens": 0}}):
                reply = handle_auggie_hook_event("Stop", dict(self.payload, **fields), env)
                self.assertNotIn("hookSpecificOutput", reply)
                self.assertNotIn("RESPAWN", reply["systemMessage"])
            self.cache.write_text('{"mark":"OK"}')
            self.log.write_text(_auggie_host.line(126000, None))
            reply = handle_auggie_hook_event("Stop", self.payload, env)
            self.check_line(reply["systemMessage"], 126000, 140000, 90)
            self.assertNotIn("hookSpecificOutput", reply)
            for asked in (True, False):
                reply = handle_auggie_hook_event("PostToolUse", self.payload, env)
                self.assertEqual("hookSpecificOutput" in reply, asked)

    def test_profile_projection_and_session_model_switch(self):
        generator = runpy.run_path(str(ROOT / "scripts/project-auggie-windows"))
        self.assertEqual(generator["render"](), generator["OUTPUT"].read_text())
        usage = {"total_tokens": 90000}
        for model, ceiling, pct in (
            ("Claude Sonnet 4.5", 180000, 50), ("CLAUDE-OPUS-5-5[1M] ", 400000, 23),
            ("haiku-1m", 180000, 50), ("fable", 400000, 23), ("mythos", 400000, 23),
            ("notopus[1m]", 140000, 64),
            ({"id": "opus[1m]", "display_name": "Claude Opus"}, 400000, 23),
            (None, 400000, 23), ("opus", 180000, 50), (None, 180000, 50),
            ({"id": "other", "display_name": "Claude Opus [1m]"}, 140000, 64),
        ):
            fields = {"model": model} if model else {}
            self.check_line(self.auggie(usage=usage, **fields)["systemMessage"], 90000, ceiling, pct)
        self.auggie(modelName="sonnet[1m]")
        self.check_line(self.auggie(conversation_id="auggie-" + self.sid, usage=usage)["systemMessage"],
                        90000, 140000, 64)
        self.check_line(self.auggie(usage=usage)["systemMessage"], 90000, 400000, 23)

    def test_config_provenance_and_rules(self):
        key = "context.auggie_ceiling_tokens"
        user = Path(self.config) / "agentik/preferences.yaml"
        repo = Path(self.repo) / ".agentik/config.yaml"
        local = repo.with_name("config.local.yaml")
        self.write(str(local), "context:\n  checkpoint_pct: 0.4\n  respawn_pct: 0.6\n")
        self.write(str(user.with_name("config.yaml")), "context:\n  ceiling_tokens: 300000\n")
        for source, path, value in (("default", None, "auto"), ("user", user, 140000),
                                    ("repo", repo, 200000), ("local", local, 100000)):
            if path:
                self.write(str(path), "context:\n  auggie_ceiling_tokens: %d\n" % value)
            code, out, err = self.run_cli("config", "harness")
            self.assertEqual(code, 0, err)
            row = next(line for line in out.splitlines() if key in line)
            self.assertIn(str(value), row)
            self.assertIn(source, row)
            code, out, err = self.run_cli("config", "harness", "--json")
            self.assertEqual(code, 0, err)
            setting = next(s for s in json.loads(out)["settings"] if s["key"] == key)
            self.assertEqual(setting["source"]["layer"], source)
            if path:
                self.assertEqual(Path(setting["source"]["path"]).resolve(), path.resolve())
            else:
                self.assertIsNone(setting["source"]["path"])
            rules = auggie_rules_markdown(load_merged_preferences(cwd=self.repo)[0])
            self.assertIn(format(value, ",") if path else "model", rules)
            self.assertIn("session log", rules)
            self.assertLess(len(rules.encode()), 2048)
            if source == "user":
                reply = self.auggie(model="fable", total=84000)
                self.check_line(reply["systemMessage"], 84000, 140000, 60)
                self.assertIn("RESPAWN", reply["hookSpecificOutput"]["additionalContext"])

    def test_invalid_override(self):
        for bad in ("0", "-1", "true", "1.2", '"123"', "null"):
            self.write(os.path.join(self.repo, ".agentik/config.yaml"),
                       "context:\n  auggie_ceiling_tokens: %s\n" % bad)
            reply = self.auggie(model="sonnet", total=90000)
            self.check_line(reply["systemMessage"], 90000, 180000, 50)

    def test_status_commands_near_checkpoint(self):
        for host, ceiling in (("claude", 180000), ("agy", 350000), ("auggie", 180000)):
            for delta in (-1, 0):
                used = ceiling * 8 // 10 + delta
                payload = dict(self.payload, model="opus", terminal_width=90, context_window={
                    "context_window_size": 200000, "current_usage": {"input_tokens": used}})
                line = self.command(payload, "statusline", "--host", host)
                self.check_line(line, used, ceiling, 80)
                self.assertIn("80% " + ("CHECKPOINT" if delta == 0 else "OK"), line)

    def test_agy_turn_uses_exact_fraction_for_mark_and_half_up_for_display(self):
        os.environ["AGENTIK_AGY_USAGE_JSON"] = USAGE
        log = Path(self.repo) / "transcript.jsonl"
        payload = dict(conversationId=self.sid, cwd=self.repo, transcriptPath=str(log))
        for used, pct, mark in ((148750, 43, ""), (279999, 80, ""), (280000, 80, "CHECKPOINT"),
                                (314999, 90, "CHECKPOINT"), (315000, 90, "RESPAWN")):
            with self.subTest(used=used):
                log.write_text(json.dumps(dict(type="PLANNER_RESPONSE", input_tokens=used)))
                reply = json.loads(self.command(payload, "hook", "--host", "agy", "PreInvocation"))
                step = reply["injectSteps"][0]["systemMessage"]
                banner = step["metadata"]["user_markdown"]
                self.check_line(banner, used, 350000, pct)
                self.assertIn("(%d%%%s)" % (pct, " [%s]" % mark if mark else ""),
                              banner.split("[meter:")[0])
                if used in (280000, 315000):
                    self.assertIn(mark, step["systemMessage"])
                else:
                    self.assertEqual(step["systemMessage"], "")

    def test_agy_turn_banner_is_user_only(self):
        os.environ["AGENTIK_AGY_USAGE_JSON"] = USAGE
        log = Path(self.repo) / "transcript.jsonl"
        log.write_text('{"type":"PLANNER_RESPONSE","input_tokens":175000}\n')
        payload = dict(conversationId=self.sid, cwd=self.repo, transcriptPath=str(log))
        reply = json.loads(self.command(payload, "hook", "--host", "agy", "PreInvocation"))
        step = reply["injectSteps"][0]["systemMessage"]
        self.check_line(step["metadata"]["user_markdown"], 175000, 350000, 50)
        self.assertEqual(step["systemMessage"], "")


class LogPlaceTest(HarnessBase):
    """Where the log stands: the folder as the host names it, then the one folder that holds it."""
    SID = _auggie_host.SID

    def setUp(self):
        super().setUp()
        self.root = Path(self.home) / ".augment/sessions-v2"
        self.named = _auggie_host.folder(self.home, self.repo)

    def put(self, folder, total, name=SID + ".jsonl"):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(_auggie_host.line(total))
        return path

    def read(self, workspace=None, sid=SID):
        return auggie_meter.log_reading(workspace or self.repo, sid, os.environ)

    def test_the_folder_as_the_host_names_it(self):
        self.assertEqual(self.read(), (None, "missing session log"))
        self.assertEqual(_auggie_host.folder("/h", "/tmp/x1/y").name, "--tmp-x1-y--")
        self.put(self.root / "--other--", 9)
        self.put(self.named, 7)
        self.assertEqual(self.read(), (7, None))

    def test_a_folder_spelled_in_a_way_not_seen_yet(self):
        for at, name in enumerate(("--work-a_b--", "--work-caf\u00e9 1.2--", "0f3a", self.repo.replace("/", "-"))):
            with self.subTest(name=name):
                sid = "spelled-%d" % at
                path = self.put(self.root / name, 11 + at, sid + ".jsonl")
                self.assertEqual(self.read(sid=sid), (11 + at, None))
                path.write_text("x" * 262144 + "\n" + path.read_text())
                self.assertEqual(self.read(sid=sid), (11 + at, None))
                path.write_text(path.read_text() + "x" * 262144)
                self.assertEqual(self.read(sid=sid), (11 + at, None))
        # A path too long for one folder's name cannot be spelled as the host spells a short one.
        self.put(self.root / "--short--", 5)
        self.assertEqual(self.read("/" + "/".join(["long-folder-name"] * 20)), (5, None))

    def test_more_than_one_folder_gives_no_reading(self):
        for name in (self.repo.replace("/", "-"), "--other--"):
            self.put(self.root / name, 8)
        self.assertEqual(self.read(), (None, "more than one session log"))
        self.put(self.named, 7)
        self.assertEqual(self.read(), (7, None))

    def test_never_a_link_and_never_outside(self):
        outside = self.put(Path(self.tmp) / "elsewhere", 6)
        self.root.mkdir(parents=True)
        for folder in (self.named, self.root / "--other--"):
            with self.subTest(folder=folder.name, link="folder"):
                folder.symlink_to(outside.parent)
                self.assertEqual(self.read(), (None, "missing session log"))
                folder.unlink()
        other = self.root / "--other--"
        other.mkdir()
        link = other / outside.name
        link.symlink_to(outside)
        self.assertEqual(self.read(), (None, "missing session log"))
        link.unlink()
        os.mkfifo(link)
        self.assertEqual(self.read(), (None, "missing session log"))
        self.named.mkdir()
        (self.named / outside.name).symlink_to(outside)
        self.assertEqual(self.read(), (None, "unreadable session log"))
        (self.named / outside.name).unlink()
        # Neither a file of the root nor one deeper than a session folder is a session's log.
        self.put(self.root, 4)
        self.put(other / "deeper", 4)
        self.assertEqual(self.read(), (None, "missing session log"))
        # A link beside the real folder makes no second log.
        self.put(self.root / "--real--", 3)
        (self.root / "--alias--").symlink_to(self.root / "--real--")
        self.assertEqual(self.read(), (3, None))


class LogCountTest(HarnessBase):
    """Which line of the log gives the count, and which number of it."""

    def read(self, *lines):
        path = _auggie_host.write_log(self.home, self.repo, 0)
        path.write_text("".join(text if text.endswith("\n") else text + "\n" for text in lines))
        return auggie_meter.log_reading(self.repo, _auggie_host.SID, os.environ)

    def test_the_newest_valid_count(self):
        line = _auggie_host.line
        asked = json.dumps({"message": {"role": "user", "content": "x"}})
        detail = json.dumps({"message": {"detailedContextUsage": {"chatHistoryTokens": 12}}})
        for lines, tokens in (((line(6675),), 6675),
                              ((line(100), line(6675), asked, detail, "broken"), 6675),
                              ((line(6675), line(20)), 20),
                              ((line(6675), line(0)), 0),
                              # The shapes read before, alone and in one file with the host's own.
                              (('{"usage":{"total_tokens":30}}',), 30),
                              (('{"usage":{"input_tokens":3,"output_tokens":4}}',), 7),
                              ((line(6675), '{"usage":{"total_tokens":30}}'), 30),
                              (('{"usage":{"total_tokens":30}}', line(6675)), 6675)):
            with self.subTest(lines=lines):
                self.assertEqual(self.read(*lines), (tokens, None))

    def test_an_invalid_count_is_passed_over(self):
        for bad in (True, None, "6675", -1, 6675.0, 2**53 + 1, [6675], {"n": 1}):
            with self.subTest(bad=bad):
                self.assertEqual(self.read(_auggie_host.line(bad)), (None, "invalid session log"))
                self.assertEqual(self.read(_auggie_host.line(41), _auggie_host.line(bad)), (41, None))
        for message in ({"usage": 5}, {"usage": {"total_tokens": 5}}):
            with self.subTest(message=message):
                self.assertEqual(self.read(json.dumps({"message": message})), (None, "invalid session log"))

    def test_a_log_with_no_count_yet_is_not_invalid(self):
        """Review of batch 0101-3, part A, F2: the first prompt's hook can find the prompt alone."""
        asked = json.dumps({"message": {"role": "user"}})
        for message in (None, "text", ["usage"], {"role": "user"}, {"usage": None}, {"usage": {}},
                        {"totalTokens": 5}):
            with self.subTest(message=message):
                self.assertEqual(self.read(json.dumps({"message": message})), (None, "no count yet"))
        self.assertEqual(self.read(asked, asked, '{"message": {"ro'), (None, "no count yet"))
        self.assertEqual(self.read(asked, _auggie_host.line(7), asked), (7, None))
        # A count that is there and no count is a log that is wrong, whatever stands beside it.
        self.assertEqual(self.read(_auggie_host.line("7"), asked), (None, "invalid session log"))
        for lines in (("broken",), ("[]", "5"), ("\n",)):
            with self.subTest(lines=lines):
                self.assertEqual(self.read(*lines), (None, "invalid session log"))

    def test_lines_past_the_first_tail_are_passed(self):
        """F1 there: a tool result of 256 KiB and more hid the count before it."""
        def asked(size):
            text = json.dumps({"message": {"role": "user", "content": ""}})
            return text[:-3] + "y" * (size - len(text) - 1) + text[-3:] + "\n"
        count, first, last = _auggie_host.line(50), 262144, 4194304
        self.assertEqual(len(asked(first)), first)
        for lines in ((count, asked(first)), (count, asked(first - 1)), (count, asked(first * 3)),
                      (count, asked(first // 2), asked(first // 2), asked(first // 2)),
                      (count, "x" * first), (_auggie_host.line(9), count, asked(last - len(count)))):
            with self.subTest(sizes=[len(text) for text in lines]):
                self.assertEqual(self.read(*lines), (50, None))
        past = (None, "no count in the last 4 MiB")
        for lines in ((count, asked(last - len(count) + 1)), (count, asked(last)), (count, asked(last * 2)),
                      (count,) + (asked(first),) * 16, (count, "x" * last)):
            with self.subTest(sizes=[len(text) for text in lines]):
                self.assertEqual(self.read(*lines), past)
        # A log read whole keeps its own words.
        self.assertEqual(self.read(asked(first * 2)), (None, "no count yet"))
        self.assertEqual(self.read("x" * first * 2), (None, "invalid session log"))


class LogWindowTest(HarnessBase):
    """The ceiling from the window that the log states (design/60, part 4, R3)."""

    def read(self, *windows, tail=""):
        path = _auggie_host.write_log(self.home, self.repo, 0)
        path.write_text("".join(_auggie_host.line(5, window) for window in windows) + tail)
        return auggie_meter.read_log(self.repo, _auggie_host.SID, os.environ)

    def test_the_rule_for_a_window(self):
        for window, ceiling in ((304768, 180000), (200000, 180000), (199999, 179999), (100000, 90000),
                                (999999, 180000), (1000000, 400000), (2000000, 400000), (2, 1)):
            with self.subTest(window=window):
                log = self.read(window)
                self.assertEqual(log.window, window)
                # The window that the host states comes before the name of a model.
                for model in (None, "opus[1m]", "haiku", "other"):
                    self.assertEqual(auggie_meter.ceiling_for(model, {}, log.window), ceiling)
                self.assertEqual(auggie_meter.ceiling_for(
                    "opus", {"auggie_ceiling_tokens": 90001}, log.window), 90001)

    def test_no_window_keeps_the_rule_of_before(self):
        for model, ceiling in ((None, 140000), ("other", 140000), ("opus", 180000), ("fable", 400000)):
            self.assertEqual(auggie_meter.ceiling_for(model, {}, None), ceiling)

    def test_the_newest_valid_window(self):
        count = json.dumps({"message": {"usage": {"totalTokens": 9}}}) + "\n"
        self.assertEqual(self.read(1000000, 304768).window, 304768)
        log = self.read(304768, tail=count)
        self.assertEqual((log.tokens, log.window), (9, 304768), "the count is of a newer line")
        detail = json.dumps({"message": {"detailedContextUsage": {"maxContextTokens": 200000}}}) + "\n"
        log = self.read(1000000, tail=detail)
        self.assertEqual((log.tokens, log.window), (5, 200000), "the count is of an older line")
        for bad in (True, None, "304768", -1, 0, 1, 304768.0, 2**53 + 1, [304768]):
            with self.subTest(bad=bad):
                self.assertIsNone(self.read(bad).window)
                self.assertEqual(self.read(200000, bad).window, 200000)
        os.unlink(_auggie_host.write_log(self.home, self.repo, 0))
        self.assertEqual(auggie_meter.read_log(self.repo, _auggie_host.SID, os.environ)[:3],
                         (None, "missing session log", None))

    def test_the_line_and_the_marks(self):
        for window, total, text, mark in ((304768, 162000, "162000 / 180000 (90%)", "RESPAWN"),
                                          (304768, 161999, "161999 / 180000", "CHECKPOINT"),
                                          (1000000, 162000, "162000 / 400000", None),
                                          (100000, 81000, "81000 / 90000 (90%)", "RESPAWN")):
            with self.subTest(window=window, total=total):
                path = _auggie_host.write_log(self.home, self.repo, 0)
                path.write_text(_auggie_host.line(total, window))
                for usage in ({}, {"usage": {"total_tokens": total}}):
                    reply = handle_auggie_hook_event("PromptSubmit",
                                                     _auggie_host.payload(self.repo, **usage))
                    self.assertIn(text, reply["systemMessage"])
                    self.assertEqual("hookSpecificOutput" in reply, mark is not None)
                    if mark:
                        self.assertIn(mark, reply["systemMessage"])


class HostMeterTest(HarnessBase):
    """What follows from the log's count, through the hook command and in the host's own shapes."""
    SID = _auggie_host.SID

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.cache = Path(self.state) / ("agentik-harness/statusline/auggie-%s.json" % self.SID)

    def hook(self, event, total=None, **fields):
        if total is not None:
            _auggie_host.write_log(self.home, self.repo, total)
        if event == "PromptSubmit":
            fields.setdefault("user_prompt", "Name the next step.")
        sent = json.dumps(_auggie_host.payload(self.repo, **fields))
        with mock.patch("sys.stdin", io.StringIO(sent)):
            rc, out, err = self.run_cli("hook", "--host", "auggie", event)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def launch(self):
        adapter = AuggieAdapter([])
        supervisor = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(supervisor)
        os.environ.update(supervisor.child_env())

    def test_the_line_shows_the_numeric_meter(self):
        self.assertIn("missing session log", self.hook("SessionStart")["systemMessage"])
        for supervised in (False, True):
            with self.subTest(supervised=supervised), mock.patch.dict(os.environ):
                if supervised:
                    self.launch()
                for event in ("SessionStart", "PromptSubmit", "Stop"):
                    reply = self.hook(event, 6675)
                    self.assertIn("[meter: 6675 / 180000 (4%)]", reply["systemMessage"])
                    self.assertNotIn("hookSpecificOutput", reply)
                    self.assertEqual(json.loads(self.cache.read_text())["estimated_tokens"], 6675)

    def test_the_marks_at_the_settings_percentages(self):
        for config, steps in ((None, ((143999, None), (144000, "CHECKPOINT"), (161999, "CHECKPOINT"),
                                      (162000, "RESPAWN"))),
                              ("context:\n  checkpoint_pct: 0.4\n  respawn_pct: 0.6\n",
                               ((71999, None), (72000, "CHECKPOINT"), (107999, "CHECKPOINT"),
                                (108000, "RESPAWN")))):
            if config:
                self.write(os.path.join(self.repo, ".agentik/config.yaml"), config)
            for total, mark in steps:
                for event in ("SessionStart", "PromptSubmit"):
                    with self.subTest(config=config, total=total, event=event):
                        reply = self.hook(event, total)
                        self.assertIn("[meter: %d / 180000" % total, reply["systemMessage"])
                        self.assertEqual(json.loads(self.cache.read_text())["mark"], mark or "OK")
                        if mark is None:
                            self.assertNotIn("hookSpecificOutput", reply)
                            continue
                        self.assertIn(mark, reply["systemMessage"])
                        self.assertEqual(reply["hookSpecificOutput"]["hookEventName"], event)
                        self.assertIn("reached " + mark, reply["hookSpecificOutput"]["additionalContext"])

    def test_a_helper_writes_no_reading(self):
        for supervised in (False, True):
            for child, role in (({"agent_id": "helper"}, "driver"), ({"parent_session_id": self.SID}, "driver"),
                                ({}, "worker")):
                with self.subTest(supervised=supervised, child=child, role=role), mock.patch.dict(os.environ):
                    if supervised:
                        self.launch()
                    self.hook("PromptSubmit", 6675)
                    before = self.cache.read_bytes()
                    os.environ["AGENTIK_ROLE"] = role
                    for event in ("SessionStart", "PromptSubmit", "Stop"):
                        reply = self.hook(event, 179999, **child)
                        self.assertNotIn("[meter:", reply["systemMessage"])
                        self.assertNotIn("hookSpecificOutput", reply)
                    self.assertEqual(self.cache.read_bytes(), before)
