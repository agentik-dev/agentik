"""Local fake hosts only. No account, service or real session is used."""
import io
import itertools
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import sys
from unittest import mock

from agentik_harness.auggie_session import AuggieAdapter
from agentik_harness.hooks import handle_auggie_hook_event

from agentik_harness.session_loop import SessionSupervisor
from tests import _auggie_host
from tests.test_harness import HarnessBase
from tests.test_session_loop import FAKE_AGY
from tests._timing import scaled


class AuggieSessionTest(HarnessBase):
    def setUp(self):
        super().setUp()
        os.environ["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "plugin/lib")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.log = Path(self.tmp) / "calls"
        self.host = Path(self.tmp) / "fake"
        self.handover = Path(self.repo) / "handover.md"
        self.handover.write_text("## Next act\nRun the fixture check.\n")

    def fake(self, source):
        self.host.write_text(source.replace("{python}", sys.executable))
        self.host.chmod(0o755)
        os.environ.update(AUGGIE_BIN=str(self.host), TEST_CALLS=str(self.log))

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def bound(self):
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(sup)
        os.environ.update(sup.child_env())
        handle_auggie_hook_event("SessionStart", _auggie_host.payload(self.repo, "parent"))
        return adapter

    def test_worker_publication(self):
        self.fake(WORKER)
        os.environ.update(CLAUDE_BIN=str(self.host))
        adapter = self.bound()
        os.environ.update(AUGMENT_SESSION_ID="parent")
        for host in ("auggie", "claude"):
            for flag in ("--handover", "--done"):
                with self.subTest(host=host, flag=flag):
                    os.environ["TEST_FLAG"] = flag
                    rc, out, err = self.run_cli("exec", "--host", host, "--lane", "subscription",
                                                "--cwd", self.repo, "work")
                    self.assertEqual(rc, 0, (out, err))
                    call = self.calls()[-1]
                    self.assertEqual(call["role"], "worker")
                    self.assertEqual(call["driver"], host)
                    self.assertEqual(call["parent"], "parent")
                    self.assertNotIn("handover_state", adapter.successor(os.environ)[2])
                    self.assertEqual(call["inherited"], [])
        self.assertEqual(self.run_cli("respawn", "--handover", "handover.md")[0], 0)
        self.assertEqual(self.run_cli("respawn", "--done")[0], 2)
        self.assertEqual(adapter.successor(os.environ)[1], str(self.handover.resolve()))

    def test_publication_identity(self):
        for name, value in (("AGENTIK_DRIVER", "claude"), ("AGENTIK_ROLE", "worker"),
                            ("AGENTIK_ROLE", "service"), ("AGENTIK_SESSION_ID", "child"),
                            ("AUGMENT_SESSION_ID", "child"), ("AUGGIE_SESSION_ID", "child"),
                            ("AGENTIK_LAUNCH_ID", "different"), ("AGENTIK_SUPERVISOR_PID", "0"),
                            ("--conversation-id", "child")):
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ):
                adapter = self.bound()
                os.environ.update(AGENTIK_SESSION_ID="parent")
                args = []
                if name.startswith("--"):
                    args = [name, value]
                else:
                    os.environ[name] = value
                for flags in (["--handover", "handover.md"], ["--done"]):
                    self.assertEqual(self.run_cli("respawn", *flags, *args)[0], 2)
                self.assertNotIn("handover_state", adapter.successor(os.environ)[2])

    def test_early_exit_audit(self):
        self.fake(FAKE_AGY % {"python": sys.executable})
        plan = Path(self.tmp) / "plan"
        plan.write_text(json.dumps([{"cid": "old", "successor": "fresh"}, {"cid": "fresh"}]))
        os.environ.update(FAKE_AGY_LOG=str(self.log), FAKE_AGY_PLAN=str(plan))
        sup = SessionSupervisor([], agy_bin=str(self.host), auto_rotate=True, quiet_seconds=60,
                                clock=lambda: 48, poll_interval=0.1)
        self.assertEqual(sup.run(), 0)
        self.assertEqual([call["argv"] for call in self.calls()], [[], ["-r", "fresh"]])

    def test_auggie_recorded_then_clean_exit(self):
        self.fake(FAKE)
        rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate",
                                    "--quiet-seconds", "60", "-m", "example", "-i", "original")
        self.assertEqual(rc, 0, err)
        first, second = self.calls()
        self.assertTrue(first["launch"])
        self.assertNotEqual(first["launch"], second["launch"])
        self.assertEqual(first["terminal"], second["terminal"])
        self.assertEqual(second["args"][:-1], ["--model", "example"])
        self.assertIn("Run the fixture check.", second["args"][-1])
        self.assertNotIn("original", second["args"])
        self.assertNotIn("--resume", out + err)


    def test_session_log_without_payload_usage(self):
        from agentik_harness.statusline import _auggie_log_tokens
        sid = "fixture-linux.1"
        log = _auggie_host.folder(self.home, os.getcwd()) / (sid + ".jsonl")
        self.assertIsNone(_auggie_log_tokens(os.getcwd(), sid, os.environ))
        self.write(str(log), "bad log")
        self.assertIsNone(_auggie_log_tokens(os.getcwd(), sid, os.environ))
        self.write(str(log), _auggie_host.line(200) + _auggie_host.line(139999))
        for invalid in (".hidden", "bad..id", "../escape", "sub/file", "x" * 129):
            with self.subTest(invalid=invalid), mock.patch("os.open") as opened:
                self.assertIsNone(_auggie_log_tokens(os.getcwd(), invalid, os.environ))
                opened.assert_not_called()
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(sup)
        result = handle_auggie_hook_event("Stop", _auggie_host.payload(os.getcwd(), sid),
                                          sup.child_env())
        self.assertEqual(result["hookSpecificOutput"]["decision"], "block")

    def test_busy_stops_delay_request_and_termination(self):
        adapter = self.bound()
        busy = [dict(agent_state=state) for state in
                ("working", "tool_use", "reviewing", "initializing", "error")]
        busy.extend([{field: 1} for field in ("error", "running_subagents",
                     "tool_confirmation_pending", "continuationActive", "pending_tool_calls",
                     "running_tools")])

        _auggie_host.write_log(self.home, self.repo, 139999, "parent")

        def stop(**fields):
            return handle_auggie_hook_event("Stop", _auggie_host.payload(self.repo, "parent", **fields))

        for fields in busy:
            with self.subTest(fields=fields):
                self.assertNotIn("hookSpecificOutput", stop(**fields))
                self.assertNotIn("handover_requested", adapter.successor(os.environ)[2])
        self.assertEqual(stop(agent_state="idle")["hookSpecificOutput"]["decision"], "block")
        self.assertIn("already requested", stop()["systemMessage"])
        self.assertEqual(self.run_cli("respawn", "--handover", "handover.md")[0], 0)

        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True, quiet_seconds=0)
        sup.child = mock.Mock()
        sup.terminate_child = mock.Mock()
        events = iter(busy + [dict(agent_state="idle")])

        def wait(timeout=None):
            if timeout is None:
                return 0
            stop(**next(events))
            raise subprocess.TimeoutExpired("fake", timeout)

        sup.child.wait.side_effect = wait
        self.assertEqual(sup.wait_child(), (0, True))
        sup.terminate_child.assert_called_once_with()
        self.assertEqual(list(events), [])

    def test_interactive_opt_out_keeps_auggie_stop_manual(self):
        self.bound()
        _auggie_host.write_log(self.home, self.repo, 139999, "parent")
        payload = _auggie_host.payload(self.repo, "parent")
        for setting in ("off", "on"):
            self.write(os.path.join(self.repo, ".agentik", "config.yaml"),
                       "context:\n  auto_handover_interactive: %s\n" % setting)
            reply = handle_auggie_hook_event("PromptSubmit", payload)
            notice = reply["hookSpecificOutput"]["additionalContext"]
            stop = handle_auggie_hook_event("Stop", payload)
            if setting == "off":
                self.assertIn("automatic handover is off", notice)
                self.assertIn("manually", notice)
                self.assertNotIn("run agentik harness respawn", notice)
                self.assertNotIn("hookSpecificOutput", stop)
            else:
                self.assertIn("run agentik harness respawn --handover FILE", notice)
                self.assertEqual(stop["hookSpecificOutput"]["decision"], "block")

    def test_stop_latch_and_no_supervisor(self):
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(sup)
        env = sup.child_env()
        _auggie_host.write_log(self.home, self.repo, 139999)
        payload = _auggie_host.payload(self.repo)

        def stop(**kwargs):
            return handle_auggie_hook_event("Stop", dict(payload, **kwargs), env)
        self.assertNotIn("hookSpecificOutput", handle_auggie_hook_event("Stop", payload))
        self.assertNotIn("hookSpecificOutput", stop(running_subagents=1))
        block = stop()["hookSpecificOutput"]
        self.assertEqual(block["decision"], "block")
        self.assertIn("respawn --handover", block["reason"])
        self.assertIn("Wait for the next user request.", block["reason"])
        self.assertNotIn("--done", block["reason"])
        self.assertEqual(adapter.successor(env)[2]["handover_requested"], 1)
        second = stop()
        self.assertNotIn("hookSpecificOutput", second)
        self.assertIn("already requested", second["systemMessage"])

    def test_chartered_no_handover_and_passthrough(self):
        self.fake(FAKE)
        os.environ["TEST_MODE"] = "plain"
        self.assertEqual(self.run_cli("session", "--host", "auggie", "-i", "first")[0], 0)
        Path("history/sittings").mkdir(parents=True)
        args = ("session", "--host", "auggie", "-i", "second", "--", "--example", "value")
        self.assertEqual(self.run_cli(*args)[0], 0)
        a, b = self.calls()
        self.assertFalse(a["launch"])
        self.assertFalse(b["launch"])
        self.assertEqual(b["args"], ["--example", "value", "second"])
        with mock.patch("os.execvpe", side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                self.run_cli("session", "--host", "auggie", "--exec", "--", "--example")
            execute.assert_called_once_with(str(self.host), [str(self.host), "--example"], mock.ANY)

    def test_start_prompt_goes_only_where_nothing_else_starts_the_work(self):
        self.fake(FAKE)
        text = "Read the newest charter."
        os.environ.update(TEST_MODE="plain", AGENTIK_START_PROMPT=text)
        cases = [
            ([], [], [text]),
            (["-m", "example"], ["--rules", "r.md"], ["--model", "example", "--rules", "r.md", text]),
            (["-i", "mine"], [], ["mine"]),
            ([], ["mine"], ["mine"]),
            ([], ["--", "mine"], ["--", "mine"]),
            ([], ["--resume", "one"], ["--resume", "one"]),
            ([], ["-c"], ["-c"]),
        ]
        for options, own, want in cases:
            with self.subTest(options=options, own=own):
                self.log.unlink(missing_ok=True)
                rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate",
                                            *options, "--", *own)
                self.assertEqual(rc, 0, out + err)
                call, = self.calls()
                self.assertEqual(call["args"], want)
                self.assertIsNone(call["start"])

    def test_start_prompt_stays_out_of_successors_handovers_and_direct_runs(self):
        self.fake(FAKE)
        os.environ["AGENTIK_START_PROMPT"] = "Read the newest charter."
        rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate")
        self.assertEqual(rc, 0, out + err)
        first, second = self.calls()
        self.assertEqual(first["args"], ["Read the newest charter."])
        self.assertIn("Run the fixture check.", second["args"][-1])
        self.assertNotIn("newest charter", second["args"][-1])
        self.assertEqual([first["start"], second["start"]], [None, None])
        for mode, options in (("matched", ["--handover", "handover.md"]), ("plain", [])):
            with self.subTest(options=options):
                self.log.unlink()
                os.environ["TEST_MODE"] = mode
                rc, out, err = self.run_cli("session", "--host", "auggie", *options)
                self.assertEqual(rc, 0, out + err)
                call, = self.calls()
                self.assertNotIn("newest charter", "".join(call["args"]))
                self.assertIsNone(call["start"])

    def test_charter_from_subdirectory(self):
        self.fake(FAKE)
        os.environ["TEST_MODE"] = "plain"
        folder = Path("history/sittings")
        folder.mkdir(parents=True)
        (folder / "notes.md").write_text("unrelated")
        (folder / "2026-01-01-1.md").mkdir()
        self.assertEqual(self.run_cli("session", "--host", "auggie")[0], 0)
        (folder / "2026-01-01-2-chain.md").write_text(self.handover.read_text())
        Path("subdir").mkdir()
        os.chdir("subdir")
        self.assertEqual(self.run_cli("session", "--host", "auggie")[0], 0)
        a, b = self.calls()
        with self.subTest("nested"):
            self.assertTrue(b["launch"])
        self.assertFalse(a["launch"])

    def test_prompt_fields_through_hook_cli(self):
        def hook(event, **fields):
            payload = _auggie_host.payload(self.repo, "fresh", **fields)
            with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
                rc, out, err = self.run_cli("hook", "--host", "auggie", event)
            self.assertEqual(rc, 0, err)
            self.assertTrue(json.loads(out)["continue"])

        # The host sends `user_prompt`. `prompt`, which is read first, keeps its table.
        # A trailing space changes the digest, even though blank fields are skipped.
        missing = object()
        expected = AuggieAdapter([]).seed(str(self.handover))[-1]
        cases = ((missing, None), (None, None), ("", None), (" \t", None), (42, None),
                 (expected, True), (expected + " ", False))
        for primary, first in cases:
            for alternate, second in cases:
                with self.subTest(primary=primary, alternate=alternate), mock.patch.dict(os.environ):
                    adapter = AuggieAdapter([])
                    adapter.seed(str(self.handover))
                    sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
                    adapter.prepare(sup)
                    os.environ.update(sup.child_env())
                    fields = {}
                    if primary is not missing:
                        fields["prompt"] = primary
                    if alternate is not missing:
                        fields["user_prompt"] = alternate
                    match = first if first is not None else second
                    hook("PromptSubmit", **fields)
                    doc = adapter.successor(os.environ)[2]
                    self.assertIs(doc.get("submitted"), match)
                    self.assertEqual(bool(adapter.unconfirmed(doc)), match is not True)
                    hook("PromptSubmit", **fields)
                    hook("PreToolUse", tool_name="read", prompt=" ")
                    doc = adapter.successor(os.environ)[2]
                    self.assertEqual(doc.get("user_turns", 0), int(match is False))
                    self.assertIs(doc.get("submitted"), match)
                    self.assertEqual(bool(adapter.unconfirmed(doc)), match is False)

    def hook(self, event, driver="auggie", **fields):
        """The hook command, as the host runs it."""
        sent = json.dumps(_auggie_host.payload(self.repo, **fields))
        with mock.patch("sys.stdin", io.StringIO(sent)):
            rc, out, err = self.run_cli("hook", "--host", driver, event)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def test_the_prompt_event_under_both_names(self):
        for event in ("PromptSubmit", "UserPromptSubmit"):
            with self.subTest(event=event, driver="auto"):
                # The event's name alone says whose it is.
                self.assertIn("ak-aug", self.hook(event, "auto", user_prompt="x")["systemMessage"])
            with self.subTest(event=event), mock.patch.dict(os.environ):
                adapter = AuggieAdapter([])
                seeded = adapter.seed(str(self.handover))[-1]
                sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
                adapter.prepare(sup)
                os.environ.update(sup.child_env())
                self.assertIn("BUSY", self.hook(event, user_prompt=seeded)["systemMessage"])
                doc = adapter.successor(os.environ)[2]
                self.assertIs(doc.get("submitted"), True)
                self.assertEqual(doc.get("agent_state"), "working")
                self.assertNotIn("user_turns", doc)
                self.assertFalse(adapter.unconfirmed(doc))
                # One turn, though a settings file that holds both entries may run the hook twice.
                self.hook(event, user_prompt="Name the next step.")
                self.hook("PromptSubmit", user_prompt="Name the next step.")
                self.assertEqual(adapter.successor(os.environ)[2]["user_turns"], 1)

    def test_the_help_names_the_prompt_event(self):
        rc, out, err = self.run_cli("hook", "--help")
        self.assertEqual(rc, 0, err)
        self.assertIn("Auggie's prompt event is PromptSubmit", " ".join(out.split()))

    def test_a_reply_names_the_event_that_the_host_sent(self):
        _auggie_host.write_log(self.home, self.repo, 139999)
        for event, field, named in (("PromptSubmit", None, "PromptSubmit"),
                                    ("UserPromptSubmit", None, "UserPromptSubmit"),
                                    ("PromptSubmit", "PromptSubmit", "PromptSubmit"),
                                    ("UserPromptSubmit", "PromptSubmit", "PromptSubmit"),
                                    ("PromptSubmit", "other", "PromptSubmit"),
                                    ("SessionStart", "SessionStart", "SessionStart")):
            with self.subTest(event=event, field=field):
                fields = {"hook_event_name": field} if field else {}
                reply = self.hook(event, **fields)
                self.assertEqual(reply["hookSpecificOutput"]["hookEventName"], named)
                self.assertIn("RESPAWN", reply["hookSpecificOutput"]["additionalContext"])
                if event != "SessionStart":
                    self.assertIn("BUSY", reply["systemMessage"])

    def test_fresh_session_with_alternate_prompt(self):
        self.fake(FAKE)
        cli = Path(__file__).resolve().parents[1] / "plugin/lib/agentik-harness"
        for mode, code in (("alternate", 0), ("alternate_mismatch", 2)):
            with self.subTest(mode=mode):
                os.environ.update(TEST_MODE=mode, TEST_CLI=str(cli))
                result = subprocess.run([sys.executable, str(cli), "session", "--host", "auggie",
                                         "--handover", str(self.handover)], capture_output=True,
                                        text=True, timeout=scaled(15))
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual("did not confirm" in result.stderr, code == 2)
                call, hooks = self.calls()[-2:]
                self.assertEqual(hooks["sent"], mode)
                self.assertTrue(call["launch"])
                self.assertIn("Run the fixture check.", call["args"][-1])

    def test_initial_prompt_evidence(self):
        self.fake(FAKE)
        for mode, code in (("mismatch", 2), ("tool_only", 0), ("tool_then_mismatch", 2),
                           ("matched", 0), ("idle", 2)):
            with self.subTest(mode=mode):
                os.environ["TEST_MODE"] = mode
                rc, out, err = self.run_cli("session", "--host", "auggie",
                                            "--handover", "handover.md")
                self.assertEqual(rc, code, (out, err))
                self.assertEqual("did not confirm" in err, code == 2)
                self.log.unlink()

    def test_detached_recovery_driver_precedence(self):
        explicit = (({}, None), (dict(AGENTIK_DRIVER="auggie"), True),
                    (dict(AGENTIK_DRIVER="agy"), False), (dict(AGENTIK_HOST="auggie"), True),
                    (dict(AGENTIK_HOST="claude"), False), (dict(AGENTIK_HOST="auto"), None),
                    (dict(AGENTIK_DRIVER="auggie", AGENTIK_HOST="agy"), True),
                    (dict(AGENTIK_DRIVER="claude", AGENTIK_HOST="auggie"), False))
        native = ({}, dict(AUGMENT_SESSION_ID="one"), dict(AUGGIE_SESSION_ID="two"),
                  dict(AUGMENT_SESSION_ID="one", AUGGIE_SESSION_ID="two"))
        others = ({}, dict(CLAUDE_CODE_SESSION_ID="other"), dict(ANTIGRAVITY_CONVERSATION_ID="old"))
        path = self.handover.rename("pending work.md").resolve()
        for (choice, selected), ids, other in itertools.product(explicit, native, others):
            env = dict(choice, **ids, **other)
            auggie = selected if selected is not None else bool(ids and not other)
            with self.subTest(env=env), tempfile.TemporaryDirectory(dir=self.tmp) as state, \
                    mock.patch.dict(os.environ, env, XDG_STATE_HOME=state), \
                    mock.patch("agentik_harness.conversations_client.call_conversation_service",
                               return_value=(None, "offline")) as service:
                rc, out, err = self.run_cli("respawn", "--handover", str(path))
                self.assertEqual(rc, 2, (out, err))
                if auggie:
                    service.assert_not_called()
                    self.assertEqual(shlex.split(err.splitlines()[-1]),
                                     ["agentik", "harness", "session", "--host", "auggie",
                                      "--handover", str(path)])
                    self.assertNotIn("agy -i", out + err)
                else:
                    service.assert_called()
                    self.assertIn("agy -i", out)

    def test_bad_launch_binding_never_falls_back_to_conversation_service(self):
        adapter = self.bound()
        os.environ.update(AGENTIK_AUGGIE_LAUNCH="auggie-invalid", AGENTIK_DRIVER="agy")
        with mock.patch("agentik_harness.conversations_client.call_conversation_service") as service:
            for flags in (["--handover", "handover.md"], ["--done"]):
                self.assertEqual(self.run_cli("respawn", *flags)[0], 2)
            service.assert_not_called()
        self.assertNotIn("handover_state", adapter.successor(os.environ)[2])

    def test_detached_recovery_fresh_and_idle_failure(self):
        self.fake(FAKE)
        os.environ.update(AUGMENT_SESSION_ID="old", TEST_MODE="plain")
        path = self.handover.rename("pending work.md").resolve()
        with mock.patch("agentik_harness.conversations_client.call_conversation_service",
                        return_value=(None, "offline")) as service:
            rc, out, err = self.run_cli("respawn", "--handover", str(path))
            self.assertEqual(rc, 2)
            service.assert_not_called()
        command = shlex.split(err.splitlines()[-1])
        self.assertEqual(command[:2], ["agentik", "harness"])
        args = command[2:]
        self.assertEqual(self.run_cli(*args)[0], 0)
        self.assertIn("Run the fixture check.", self.calls()[0]["args"][-1])
        os.environ["TEST_MODE"] = "idle"
        rc, out, err = self.run_cli(*args)
        self.assertEqual(rc, 2)
        self.assertIn("did not confirm", err)
        self.assertNotIn("--resume", out + err)

    def test_stop_completes_live_hop_without_copying_pins(self):
        self.fake(FAKE)
        os.environ["TEST_MODE"] = "live"
        rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate",
                                    "--quiet-seconds", "0", "--", "--resume", "old")
        self.assertEqual(rc, 0, err)
        first, second = self.calls()
        self.assertEqual(first["args"], ["--resume", "old"])
        self.assertEqual(len(second["args"]), 1)
        self.assertIn("Run the fixture check.", second["args"][0])

    def test_respawn_json(self):
        for done in (False, True):
            for flags in (["--json"], ["--dry-run"], ["--dry-run", "--json"]):
                with self.subTest(done=done, flags=flags):
                    adapter = self.bound()
                    before = adapter.successor(os.environ)[2]
                    args = ["--done"] if done else ["--handover", "handover.md"]
                    rc, out, err = self.run_cli("respawn", *args, *flags)
                    self.assertEqual(rc, 0, err)
                    result = json.loads(out)
                    _, path, after = adapter.successor(os.environ)
                    dry = "--dry-run" in flags
                    self.assertTrue(result["ok"])
                    self.assertEqual(result["recorded"], not dry)
                    self.assertEqual(result["dry_run"], dry)
                    self.assertEqual(result["done"], done)
                    self.assertEqual(result["predecessor_cid"], "parent")
                    self.assertIsNone(result["successor_cid"])
                    self.assertEqual(result["handover_state"], after.get("handover_state"))
                    self.assertEqual(path, None if dry or done else str(self.handover.resolve()))
                    if dry:
                        self.assertEqual(before, after)
                    else:
                        self.assertEqual(result["handover_state"], "completed")
                        self.assertEqual(result["handover_kind"], after["handover_kind"])
                        self.assertEqual(result["handover_kind"] == "done", done)

    def test_rotation_floor(self):
        self.fake(FAKE)
        for mode in ("turns", "no_turns", "duplicates"):
            with self.subTest(mode=mode):
                os.environ["TEST_MODE"] = mode
                rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate")
                calls = self.calls()
                self.log.unlink()
                if mode == "turns":
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(calls), 3)
                    self.assertIn("Second check.", calls[2]["args"][-1])
                else:
                    self.assertEqual(rc, 2, (out, err))
                    self.assertIn("floor", err)
                    self.assertEqual(len(calls), 2)

    def test_rotation_cap_after_owner_turns(self):
        self.fake(FAKE)
        os.environ["TEST_MODE"] = "turns"
        rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate",
                                    "--max-rotations", "1")
        self.assertEqual(rc, 2, (out, err))
        self.assertIn("1 rotations in 24 h", err)
        self.assertEqual(len(self.calls()), 2)

    def test_failed_auggie_launch_preserves_recovery_command(self):
        self.fake(FAKE)
        os.environ["AUGGIE_BIN"] = str(self.host) + ".missing"
        rc, out, err = self.run_cli("session", "--driver", "auggie", "--handover", "handover.md")
        self.assertEqual(rc, 127, err)
        self.assertFalse(self.log.exists())
        self.assertIn("agentik harness session --host auggie --handover", err)
        self.assertIn(str(self.handover.resolve()), err)

    def test_interactive_wait_mixed_and_explicit_finish(self):
        self.fake(FAKE)
        for mode, count in (("done", 2), ("mixed", 2), ("finish", 1)):
            with self.subTest(mode=mode):
                os.environ["TEST_MODE"] = mode
                rc, out, err = self.run_cli("session", "--driver", "auggie", "--auto-rotate")
                self.assertEqual(rc, 0, err)
                calls = self.calls()
                self.log.unlink()
                self.assertEqual(len(calls), count)
                if mode == "done":
                    self.assertIn("wait for the next user request", calls[1]["args"][-1])
                    self.assertNotIn("execute once", calls[1]["args"][-1])
                if mode == "mixed":
                    self.assertEqual(calls[1]["args"][-1].count("Check tests."), 1)

    def test_changed_handover_and_rotation_cap(self):
        self.fake(FAKE)
        for mode in ("changed", "cap"):
            self.handover.write_text("## Next act\nRun the fixture check.\n")
            os.environ["TEST_MODE"] = mode
            rc, out, err = self.run_cli("session", "--host", "auggie", "--auto-rotate",
                                        "--max-rotations", "0" if mode == "cap" else "2")
            self.assertEqual(rc, 2, (mode, out, err))
            self.assertEqual(len(self.calls()), 1)
            self.log.unlink()


WORKER = r"""#!{python}
import json, os
from unittest import mock
from agentik_harness.cli import main
names = ("AGENTIK_AUGGIE_LAUNCH", "AGENTIK_LAUNCH_ID", "AGENTIK_SUPERVISOR_PID",
         "AGENTIK_INTERACTIVE_WRAPPER", "AUGMENT_SESSION_ID", "AUGGIE_SESSION_ID")
with open(os.environ["TEST_CALLS"], "a") as f:
    f.write(json.dumps(dict(driver=os.getenv("AGENTIK_DRIVER"), role=os.getenv("AGENTIK_ROLE"),
                            parent=os.getenv("AGENTIK_PARENT_SID"),
                            inherited=[name for name in names if name in os.environ])) + "\n")
args = ["--done"] if os.environ["TEST_FLAG"] == "--done" else ["--handover", "handover.md"]
with mock.patch("agentik_harness.conversations_client.create_spawned_conversation",
                return_value=(None, "offline")):
    main(["respawn"] + args)
"""


FAKE = r"""#!{python}
import json, os, sys
from pathlib import Path
path = Path(os.environ["TEST_CALLS"])
first = not path.exists()
launch = os.environ.get("AGENTIK_LAUNCH_ID")
with path.open("a") as f:
    f.write(json.dumps(dict(launch=launch, args=sys.argv[1:], terminal=os.fstat(0).st_ino,
                            sup=os.environ.get("AGENTIK_SUPERVISOR_PID"),
                            start=os.environ.get("AGENTIK_START_PROMPT"))) + "\n")
mode = os.environ.get("TEST_MODE")
if not launch or mode == "idle":
    sys.exit(0)
from agentik_harness.hooks import handle_auggie_hook_event as hook
from agentik_harness.cli import main
generation = len(path.read_text().splitlines())
payload = dict(conversation_id="generation-%d" % generation, cwd=os.getcwd(),
               user_prompt=sys.argv[-1])
log = Path(os.environ["HOME"], ".augment/sessions-v2", "--%s--" % os.getcwd()[1:].replace("/", "-"),
           payload["conversation_id"] + ".jsonl")
log.parent.mkdir(parents=True, exist_ok=True)
log.write_text(json.dumps(dict(message=dict(usage=dict(totalTokens=500)))) + "\n")
if mode in ("alternate", "alternate_mismatch"):
    import subprocess
    def send(event, **fields):
        payload = dict(conversation_id="fresh", cwd=os.getcwd(), **fields)
        result = subprocess.run([sys.executable, os.environ["TEST_CLI"], "hook", "--host",
                                 "auggie", event], input=json.dumps(payload), text=True,
                                capture_output=True, check=True)
        assert json.loads(result.stdout)["continue"]
    send("PromptSubmit", user_prompt=sys.argv[-1] if mode == "alternate" else "other")
    if mode == "alternate_mismatch":
        send("PreToolUse", tool_name="read")
    with path.open("a") as f:
        f.write(json.dumps(dict(sent=mode)) + "\n")
    sys.exit(0)
if mode in ("mismatch", "tool_only", "tool_then_mismatch", "matched"):
    tool = dict(conversation_id=payload["conversation_id"], cwd=os.getcwd(), tool_name="read")
    if mode in ("tool_only", "tool_then_mismatch"):
        hook("PreToolUse", tool)
    if mode != "tool_only":
        hook("PromptSubmit", payload if mode == "matched" else dict(payload, user_prompt="other"))
        hook("PreToolUse", tool)
        hook("PromptSubmit", dict(payload, user_prompt="other") if mode == "matched" else payload)
    sys.exit(0)
hook("PromptSubmit", payload)
if generation == 2 and mode in ("turns", "duplicates", "no_turns"):
    if mode != "no_turns":
        hook("PromptSubmit", payload)
        hook("PreToolUse", dict(payload, user_prompt="tool"))
        hook("PromptSubmit", dict(payload, agent_id="helper", user_prompt="worker"))
        hook("PromptSubmit", dict(payload, parent_session_id="parent", user_prompt="child"))
        for turn in (1, 2, 1):
            hook("PromptSubmit", dict(payload, user_prompt="continue", turn_id=turn))
        if mode == "turns":
            hook("PromptSubmit", dict(payload, user_prompt="another"))
    Path("second.md").write_text("## Next act\nSecond check.\n")
    sys.exit(main(["respawn", "--handover", "second.md"]))
if first and mode != "plain":
    if mode == "finish":
        sys.exit(main(["respawn", "--done"]))
    if mode == "mixed":
        Path("handover.md").write_text("## Next act\nNone. Check tests.\n")
    if mode == "done":
        Path("handover.md").write_text("## Next act\nNone.\n")
    rc = main(["respawn", "--handover", "handover.md"])
    if mode == "changed":
        Path("handover.md").write_text("## Next act\nChanged.\n")
    if mode == "live":
        hook("Stop", payload)
        import time
        time.sleep(4)
        sys.exit(3)
    sys.exit(rc)
"""


class ChecklistPromptTest(HarnessBase):
    def test_checklist_is_data(self):
        note = Path(self.repo) / "note.md"
        note.write_text("## Next act\nVerify requests.\n- [ ] private task\n  #42 private\n"
                        "    * [x] private\n\nReport results.\n")
        prompt = AuggieAdapter([]).seed(note)[-1]
        self.assertIn("never permission", prompt)
        self.assertIn("Verify requests.", prompt)
        self.assertIn("Report results.", prompt)
        self.assertNotIn("private task", prompt)
        self.assertNotIn("#42 private", prompt)
        note.write_text("## Next act\n- [ ] private task\n")
        with self.assertRaisesRegex(ValueError, "Next act"):
            AuggieAdapter([]).seed(note)

    def test_parent_paragraph_stays_out_of_both_actions(self):
        from agentik_harness.conversations_client import _next_act
        note = Path(self.repo) / "note.md"
        for parent in (" ", "x"):
            for between in ("", "    - [ ] child\n", "    - [x] child\n", "  ~~~\n  example\n  ~~~\n"):
                with self.subTest(parent=parent, between=between):
                    note.write_text(f"## Next act\n- [{parent}] parent\n" + between
                                    + "\n  #42 private parent detail\n\nCheck status.\n")
                    prompt = AuggieAdapter([]).seed(note)[-1]
                    self.assertEqual(prompt.split("Next act (execute once):")[-1].strip(), "Check status.")
                    self.assertEqual(_next_act(note), "check status.")
