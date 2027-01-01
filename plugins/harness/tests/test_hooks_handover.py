"""`cx2-stop-handover`: Stop predicates, at-most-once latch, /swarm wave guard, stale wakeups, thin guards."""

import io
import json
import os
import subprocess
from unittest import mock

from agentik_harness import hooks
from agentik_harness.agy_assets import render_agy_plugin_files
from agentik_harness.band import patch_meter, read_meter, session_dir
from agentik_harness.hooks import evaluate_stop_handover, handle_hook_event, swarm_names
from agentik_harness.statusline import render_statusline
from agentik_harness.yaml_lite import DEFAULT_PREFERENCES
from tests.test_harness import SAMPLE_USAGE, HarnessBase

CID = "conv-stop-1"
SUCC = "conv-succ-9"


def board_note(n):
    return (
        "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n<SYSTEM_MESSAGE>\n"
        "[Message] timestamp=2026-12-06T15:31:15Z sender=system priority=MESSAGE_PRIORITY_HIGH "
        "content=[swarm] new board message #%d\n</SYSTEM_MESSAGE>" % n
    )


def task_note_quoting_board():
    return (
        "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n<SYSTEM_MESSAGE>\n"
        "[Message] timestamp=2026-12-06T16:00:00Z sender=conv/task-9 priority=MESSAGE_PRIORITY_HIGH "
        "content=Task id \"conv/task-9\" finished with result:\nCommand output:\n"
        "[Message] timestamp=2026-12-06T15:31:15Z sender=system priority=MESSAGE_PRIORITY_HIGH "
        "content=[swarm] new board message #1\n[board] the latest message is #7 (you have read up to #4)\n"
        "</SYSTEM_MESSAGE>"
    )


class HookHandoverBase(HarnessBase):

    def setUp(self):
        super().setUp()
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)

    def seed(self, cid=CID, tokens=320000, **extra):
        fields = {
            "estimated_tokens": tokens,
            "ceiling_tokens": 350000,
            "mark": "RESPAWN" if tokens >= 315000 else ("CHECKPOINT" if tokens >= 280000 else "OK"),
            "running_subagents": 0,
            "workspace": self.repo,
        }
        fields.update(extra)
        return patch_meter(cid, fields)

    def stop_payload(self, cid=CID, **over):
        p = {
            "conversationId": cid,
            "cwd": self.repo,
            "terminationReason": "NO_TOOL_CALL",
            "fullyIdle": True,
            "continuationActive": False,
        }
        p.update(over)
        return p

    def stop(self, cid=CID, **over):
        return handle_hook_event("Stop", self.stop_payload(cid, **over), host="agy")

    def swarm(self, action, name, cid=CID, error=None, **extra):
        """PreToolUse, then (unless denied) PostToolUse, as agy runs a swarm call."""
        args = {"action": action, "name": name}
        args.update(extra)
        call = {"conversationId": cid, "cwd": self.repo, "toolCall": {"name": "swarm", "args": args}}
        pre = handle_hook_event("PreToolUse", call, host="agy")
        if pre.get("decision") != "deny":
            post = dict(call)
            if error:
                post["error"] = error
            self.assertEqual(handle_hook_event("PostToolUse", post, host="agy"), {})
        return pre

    def pre_invocation(self, cid=CID, tpath=None, invocation=None):
        p = {"conversationId": cid, "cwd": self.repo}
        if tpath:
            p["transcriptPath"] = tpath
        if invocation is not None:
            p["invocationNum"] = invocation
        return handle_hook_event("PreInvocation", p, host="agy")

    def write_config(self, text):
        self.write(os.path.join(self.repo, ".agentik", "config.yaml"), text)


class StopHandoverTest(HookHandoverBase):

    def test_fires_once_with_ephemeral_instruction_and_latches(self):
        self.seed()
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        reason = resp["reason"]
        handover = os.path.join(session_dir(CID), "handover.md")
        self.assertIn("RESPAWN (320k/350k tokens)", reason)
        self.assertIn("`%s`" % handover, reason)
        self.assertIn("`## Goal`, `## Completed`, `## Working tree and branches`, `## Next act`", reason)
        self.assertIn("`manage_task`", reason)
        self.assertIn("Run `agentik harness respawn --ephemeral --mode interactive`.", reason)
        self.assertNotIn("--done", reason)
        self.assertIn("Wait for the next user request.", reason)
        self.assertNotIn("wave-state.json", reason)
        meter = read_meter(CID)
        self.assertEqual(meter["handover_state"], "requested")
        self.assertEqual(meter["handover_mode"], "interactive")
        self.assertEqual(meter["handover_kind"], "respawn")
        self.assertIsInstance(meter["handover_requested_at"], float)
        self.assertTrue(os.path.isfile(os.path.join(session_dir(CID), "handover.latch")))

    def test_each_predicate_blocks_the_handover(self):
        cases = [
            ("below-respawn", {"tokens": 250000}, {}),
            ("termination", {}, {"terminationReason": "USER_CANCELED"}),
            ("termination", {}, {"terminationReason": "ERROR"}),
            ("termination", {}, {"terminationReason": "MAX_TOKEN_BUDGET_EXCEEDED"}),
            ("termination", {}, {"terminationReason": "TERMINAL_CUSTOM_HOOK"}),
            ("termination", {}, {"error": "boom"}),
            ("not-idle", {}, {"fullyIdle": False}),
            ("not-idle", {}, {"fullyIdle": None}),
            ("not-idle", {"running_subagents": 1}, {}),
            ("continuation", {}, {"continuationActive": True}),
            ("latched", {"handover_state": "requested"}, {}),
            ("latched", {"handover_state": "completed", "successor_cid": SUCC}, {}),
            ("latched", {"successor_cid": SUCC}, {}),
            ("pending-approval", {}, {"tool_confirmation_pending": True}),
            ("swarm-active", {"swarm_active": True, "swarm_worker_names": ["w"]}, {}),
        ]
        for idx, (why, meter_over, payload_over) in enumerate(cases):
            with self.subTest(why=why, idx=idx):
                cid = "conv-pred-%d" % idx
                tokens = meter_over.pop("tokens", 320000)
                meter = self.seed(cid, tokens=tokens, **meter_over)
                fire, got = evaluate_stop_handover(
                    self.stop_payload(cid, **payload_over), meter, DEFAULT_PREFERENCES["context"], env={}
                )
                self.assertEqual((fire, got), (False, why))
                self.assertEqual(self.stop(cid, **payload_over)["decision"], "stop")
                self.assertFalse(os.path.exists(os.path.join(session_dir(cid), "handover.latch")))

    def test_latch_holds_across_later_turns_even_if_meter_is_reset(self):
        self.seed()
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertEqual(self.stop()["decision"], "continue")
            # The owner sends another prompt; continuationActive resets, the turn ends idle again.
            self.assertEqual(self.stop()["decision"], "stop")
            # Even a meter rewritten back to `none` cannot re-arm the handover.
            patch_meter(CID, {"handover_state": "none"})
            self.assertEqual(self.stop()["decision"], "stop")
            self.assertEqual(self.stop(continuationActive=True)["decision"], "stop")

    def test_compare_and_set_refuses_a_meter_changed_after_evaluation(self):
        self.seed(handover_state="completed", successor_cid=SUCC)
        with mock.patch.object(hooks, "evaluate_stop_handover", return_value=(True, "respawn")):
            self.assertEqual(self.stop()["decision"], "stop")
        self.assertEqual(read_meter(CID)["handover_state"], "completed")
        self.assertFalse(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))

    def test_lost_compare_and_set_keeps_the_latch_free(self):
        # A wave that turned live after evaluation loses the CAS; the latch stays unused.
        self.seed(swarm_active=True, swarm_worker_names=["w"])
        with mock.patch.object(hooks, "evaluate_stop_handover", return_value=(True, "respawn")):
            self.assertEqual(self.stop()["decision"], "stop")
        self.assertFalse(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))
        patch_meter(CID, {"swarm_active": False, "swarm_worker_names": []})
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertEqual(self.stop()["decision"], "continue")

    def test_failed_meter_write_returns_the_latch(self):
        self.seed()
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            with mock.patch.object(hooks, "modify_meter", side_effect=lambda cid, fn, env=None: (fn({}), None)[1]):
                self.assertEqual(self.stop()["decision"], "stop")
            self.assertFalse(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))
            self.assertEqual(self.stop()["decision"], "continue")

    def test_unsafe_or_missing_conversation_id_stops(self):
        self.assertEqual(handle_hook_event("Stop", {"terminationReason": "NO_TOOL_CALL"}, host="agy"),
                         {"decision": "stop"})
        self.assertEqual(self.stop("../escape")["decision"], "stop")

    def test_live_charter_from_hygiene_live_and_fresh_mtime(self):
        sdir = os.path.join(self.repo, "history", "sittings")
        self.write(os.path.join(sdir, "2026-12-05-9.md"), "# old\n")
        self.write(os.path.join(sdir, "2026-12-06-10.md"), "# newest\n")
        self.write(os.path.join(sdir, "2026-12-06-11-other.md"), "# other chain\n")
        self.write(os.path.join(self.repo, ".hygiene-live"), "# chains\n-\n")
        os.utime(os.path.join(sdir, "2026-12-05-9.md"), (1, 1))
        os.utime(os.path.join(sdir, "2026-12-06-11-other.md"), (1, 1))
        self.assertEqual(hooks.resolve_handover_target(self.repo, {}),
                         os.path.join(sdir, "2026-12-06-10.md"))
        self.seed()
        charter = os.path.join(sdir, "2026-12-06-10.md")
        # A tab with no wrapper and a charter on disk hands over through the charter (design/46 4.1a)
        self.assertEqual(
            evaluate_stop_handover(
                self.stop_payload(), read_meter(CID), DEFAULT_PREFERENCES["context"], env={}, charter=charter
            ),
            (True, "respawn"),
        )
        resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        reason = resp["reason"]
        self.assertIn("Update the sitting charter `%s`" % charter, reason)
        self.assertIn("respawn --charter %s --mode interactive" % charter, reason)

        os.remove(os.path.join(self.repo, ".hygiene-live"))
        self.assertIsNone(hooks.resolve_handover_target(self.repo, {}))
        self.assertIsNone(hooks.resolve_handover_target(self.repo, {"started_at_epoch": 2e9}))
        self.assertEqual(hooks.resolve_handover_target(self.repo, {"started_at_epoch": 100}),
                         charter)

    def test_unattended_mode_from_env_or_meter(self):
        self.seed(session_mode="unattended")
        reason = self.stop()["reason"]
        self.assertIn("--mode unattended", reason)
        self.assertIn("--done", reason)
        self.assertIn("the successor resumes `Next act` on its own", reason)
        os.environ["AGENTIK_SESSION_MODE"] = "interactive"
        self.seed("conv-env", session_mode="unattended")
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertIn("--mode interactive", self.stop("conv-env")["reason"])

    def test_interactive_opt_out_keeps_charters_and_unattended(self):
        self.write_config("context:\n  auto_handover_interactive: false\n")
        self.seed()
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertEqual(self.stop()["decision"], "stop")
        self.seed("conv-loop", session_mode="unattended")
        self.assertEqual(self.stop("conv-loop")["decision"], "continue")
        self.write_config("context:\n  auto_handover_interactive: true\n")
        self.seed("conv-opt-in")
        self.assertEqual(self.stop("conv-opt-in")["decision"], "continue")
        self.write_config("context:\n  auto_handover_unattended: false\n")
        self.seed("conv-loop2", session_mode="unattended")
        self.assertEqual(self.stop("conv-loop2")["decision"], "stop")

    HINT = (
        "At 350k ceiling: finish current step, then run 'agentik harness respawn "
        "--ephemeral' or start a fresh 'agentik harness session'."
    )

    def test_bare_interactive_tab_hands_over_once_by_default(self):
        self.assertIs(DEFAULT_PREFERENCES["context"]["auto_handover_interactive"], True)
        self.seed()
        for cfg in ({}, {"auto_handover_interactive": None}, DEFAULT_PREFERENCES["context"]):
            self.assertEqual(
                evaluate_stop_handover(self.stop_payload(), read_meter(CID), cfg, env={}, charter=None),
                (True, "respawn"),
            )
        for ev in ("SessionStart", "PreInvocation"):
            resp = handle_hook_event(ev, {"conversationId": CID, "cwd": self.repo}, host="agy")
            self.assertNotIn(self.HINT, json.dumps(resp), ev)
            self.assertIn("the Stop hook hands over automatically", json.dumps(resp), ev)
        first = self.stop()
        self.assertEqual(first["decision"], "continue")
        self.assertIn("Run `agentik harness respawn --ephemeral --mode interactive`.", first["reason"])
        self.assertTrue(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))
        self.assertEqual(self.stop()["decision"], "stop")

    def test_no_wrapper_stop_step_and_banner_carry_respawns_paste_line(self):
        # F4: one function builds the paste line; the Stop step, respawn and the banner agree
        import shlex
        from agentik_harness import conversations_client as cc
        from tests.test_respawn_handover import FakeLS
        self.seed()
        reason = self.stop()["reason"]
        prompt = cc.build_handover_prompt(
            "interactive", handover_path=cc.ephemeral_handover_path(CID), predecessor_cid=CID)
        self.assertIn("\n    cd <repo> && agy -r <successor> -i %s\n" % shlex.quote(prompt), reason + "\n")
        self.assertIn("then execute that `Next act` at once without waiting for confirmation", reason)
        self.assertNotIn("zero file edits", reason.casefold())
        # j3: the Stop step says what the pasted line opens; orient-and-park is gone
        self.assertIn("which opens the successor with its prompt to execute the handover's "
                      "`Next act`, and stop.", reason)
        self.assertNotIn("orient-and-park", reason)

        self.write(cc.ephemeral_handover_path(CID),
                   "## Goal\ng\n\n## Completed\nc\n\n## Working tree and branches\nw\n\n## Next act\nn\n")
        with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": CID, "PWD": self.repo,
                                          "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:9",
                                          "ANTIGRAVITY_CSRF_TOKEN": "t"}):
            with mock.patch.object(cc, "call_conversation_service", FakeLS(new_cid=SUCC)):
                rc, out, err = self.run_cli("respawn", "--ephemeral", "--mode", "interactive")
        self.assertEqual(rc, 0, err)
        paste = out.split("attach this terminal to the successor:\n    ", 1)[1].splitlines()[0]
        self.assertIn("agentik session run --host agy", out)
        self.assertEqual(paste, cc.attach_command(self.repo, SUCC, prompt))
        self.assertIn(paste.split(" -i ", 1)[1], reason)

        md = self.pre_invocation()["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("```\n%s\n```" % paste, md)
        # once the wrapper has started the successor with its prompt, the banner drops the -i
        patch_meter(SUCC, {"initial_prompt_consumed": True})
        md = self.pre_invocation()["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("```\ncd %s && agy -r %s\n```" % (shlex.quote(self.repo), SUCC), md)

    def test_every_paste_line_is_built_by_the_one_function(self):
        # fix 2 F2 and F3: each caller's output, listed; -i drops only where the wrapper started it
        from agentik_harness import conversations_client as cc
        from agentik_harness.session_loop import SessionSupervisor
        self.seed()
        patch_meter(CID, {"workspace": self.repo, "successor_cid": SUCC, "handover_state": "completed"})
        prompt = "Read the handover, summarize, then execute its `Next act` without waiting."
        patch_meter(SUCC, {"predecessor_cid": CID, "initial_prompt": prompt, "workspace": self.repo})
        self.write(cc.ephemeral_handover_path(CID),
                   "## Goal\ng\n\n## Completed\nc\n\n## Working tree and branches\nw\n\n## Next act\nn\n")
        stop_prompt = cc.build_handover_prompt(
            "interactive", handover_path=cc.ephemeral_handover_path(CID), predecessor_cid=CID)
        wrapper = {"AGENTIK_INTERACTIVE_WRAPPER": "1"}

        def outputs():
            got = {}
            with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": CID, "PWD": self.repo}):
                got["respawn refusal"] = self.run_cli("respawn", "--ephemeral")[2]
            meter = read_meter(CID)
            for name, extra in (("no wrapper", {}), ("wrapper", wrapper)):
                with mock.patch.dict(os.environ, extra):
                    got["Stop step, %s" % name] = hooks.build_handover_instruction(
                        CID, meter, {}, "interactive")
                    got["banner, %s" % name] = hooks._handover_callout(meter, self.repo)
            got["session_loop attach line"] = SessionSupervisor._attach_line(meter, SUCC, None)
            return got

        def check(got, succ_prompt):
            line = cc.attach_command(self.repo, SUCC, succ_prompt)
            stop_line = "cd <repo> && " + cc.agy_resume_line("<successor>", stop_prompt)
            for name, text in sorted(got.items()):
                with self.subTest(caller=name, consumed=succ_prompt is None):
                    want = stop_line if name.startswith("Stop step") else line
                    self.assertGreater(text.count("agy -r "), 0, text)
                    self.assertEqual(text.count("agy -r "), text.count(want), text)

        check(outputs(), prompt)
        # the wrapper starts the successor with its prompt and marks it consumed: -i drops
        patch_meter(SUCC, {"initial_prompt_consumed": True})
        got = outputs()
        self.assertNotIn(" -i ", "".join(v for k, v in got.items() if not k.startswith("Stop step")))
        check(got, None)

    def test_opt_out_reads_false_no_off_zero_in_any_case(self):
        # F5: false, no, off, 0 (bool, number or string, any case) opt out; any other value is true
        self.seed()
        meter = read_meter(CID)
        offs = [False, 0, "false", "no", "off", "0", "FALSE", "No", "OFF", "oFf", " no "]
        ons = [True, 1, "true", "yes", "on", "1", "TRUE", "maybe", "", None]
        for val in offs:
            with self.subTest(off=val):
                self.assertEqual(
                    evaluate_stop_handover(self.stop_payload(), meter, {"auto_handover_interactive": val}, env={}),
                    (False, "opt-out"),
                )
        for val in ons:
            with self.subTest(on=val):
                self.assertEqual(
                    evaluate_stop_handover(self.stop_payload(), meter, {"auto_handover_interactive": val}, env={}),
                    (True, "respawn"),
                )
        for idx, text in enumerate(("false", "no", "Off", '"FALSE"', "'No'", "0", "OFF")):
            with self.subTest(config=text):
                self.write_config("context:\n  auto_handover_interactive: %s\n" % text)
                cid = "conv-f5-%d" % idx
                self.seed(cid)
                self.assertEqual(self.stop(cid)["decision"], "stop")
                self.assertIn("`context.auto_handover_interactive: false`", json.dumps(self.pre_invocation(cid)))
        self.write_config("context:\n  auto_handover_interactive: yes\n")
        self.seed("conv-f5-on")
        self.assertEqual(self.stop("conv-f5-on")["decision"], "continue")

    def test_unattended_opt_out_reads_values_as_the_interactive_key_does(self):
        # fix 2 F6: auto_handover_unattended shares the interactive key's reading
        self.seed()
        meter = dict(read_meter(CID), session_mode="unattended")
        offs = [False, 0, "false", "no", "off", "0", "FALSE", "No", "OFF", "oFf", " no "]
        ons = [True, 1, "true", "yes", "on", "1", "TRUE", "maybe", "", None]
        for key in ("auto_handover_unattended", "auto_handover_interactive"):
            mode_meter = meter if key == "auto_handover_unattended" else dict(meter, session_mode="interactive")
            for val in offs:
                with self.subTest(key=key, off=val):
                    self.assertEqual(
                        evaluate_stop_handover(self.stop_payload(), mode_meter, {key: val}, env={}),
                        (False, "opt-out"))
            for val in ons:
                with self.subTest(key=key, on=val):
                    self.assertEqual(
                        evaluate_stop_handover(self.stop_payload(), mode_meter, {key: val}, env={}),
                        (True, "respawn"))
        # each key reads only its own mode
        self.assertEqual(evaluate_stop_handover(
            self.stop_payload(), meter, {"auto_handover_interactive": "no"}, env={}), (True, "respawn"))

    def test_unattended_opt_out_notice_matches_stop(self):
        self.write_config("context:\n  auto_handover_unattended: off\n")
        self.seed(session_mode="unattended")
        self.assertEqual(self.stop()["decision"], "stop")
        notice = json.dumps(self.pre_invocation())
        self.assertIn("context.auto_handover_unattended: false", notice)
        self.assertNotIn("automatically when", notice)

    def test_opt_out_tab_stops_quietly_and_shows_banner_hint(self):
        self.write_config("context:\n  auto_handover_interactive: false\n")
        self.seed()
        self.assertEqual(
            evaluate_stop_handover(
                self.stop_payload(), read_meter(CID), {"auto_handover_interactive": False}, env={}, charter=None
            ),
            (False, "opt-out"),
        )
        self.assertEqual(self.stop()["decision"], "stop")
        self.assertFalse(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))

        for ev in ("SessionStart", "PreInvocation"):
            resp = handle_hook_event(ev, {"conversationId": CID, "cwd": self.repo}, host="agy")
            md = resp["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
            self.assertIn(self.HINT, md, ev)
        self.assertIn("`context.auto_handover_interactive: false`", json.dumps(self.pre_invocation()))

        # The wrapper changes only the /exit text and the paste line, never whether Stop hands over.
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertEqual(self.stop()["decision"], "stop")
            wrapped_md = self.pre_invocation()["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
            self.assertIn(self.HINT, wrapped_md)


class SwarmWaveGuardTest(HookHandoverBase):

    def test_swarm_names_expand_n_and_tasks(self):
        self.assertEqual(swarm_names({"name": "w"}), ["w"])
        self.assertEqual(swarm_names({"name": "w", "n": 3}), ["w-1", "w-2", "w-3"])
        self.assertEqual(swarm_names({"name": "w", "tasks": ["a", "b"]}), ["w-1", "w-2"])
        self.assertEqual(swarm_names({"name": "w", "tasks": ["a"]}), ["w-1"])
        self.assertEqual(swarm_names({}), [])

    def test_roster_tracks_add_and_kill_across_waves(self):
        self.seed(tokens=100000)
        self.assertEqual(self.swarm("add", "builder", n=2), {"decision": "allow"})
        self.assertEqual(self.swarm("add", "verifier"), {"decision": "allow"})
        meter = read_meter(CID)
        self.assertEqual(meter["swarm_worker_names"], ["builder-1", "builder-2", "verifier"])
        self.assertTrue(meter["swarm_active"])
        self.assertEqual(meter["swarm_waves"], 1)
        self.swarm("kill", "builder-1")
        self.swarm("kill", "builder-2")
        self.assertTrue(read_meter(CID)["swarm_active"])
        self.swarm("kill", "verifier")
        meter = read_meter(CID)
        self.assertFalse(meter["swarm_active"])
        self.assertEqual(meter["swarm_worker_names"], [])
        self.assertIn("swarm_wave_closed_at", meter)
        self.swarm("add", "next")
        self.assertEqual(read_meter(CID)["swarm_waves"], 2)
        self.swarm("status", "next")
        self.assertEqual(read_meter(CID)["swarm_worker_names"], ["next"])

    def test_mid_wave_suppression_then_release_on_close(self):
        self.seed(tokens=100000)
        self.swarm("add", "w", n=2)
        self.seed(tokens=330000)
        self.assertEqual(self.stop()["decision"], "stop")
        self.seed(tokens=440000)
        self.assertEqual(self.stop()["decision"], "stop")
        self.swarm("kill", "w-1")
        self.assertEqual(self.stop()["decision"], "stop")
        self.swarm("kill", "w-2")
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        state = os.path.join(session_dir(CID), "wave-state.json")
        self.assertIn("`%s`" % state, resp["reason"])
        self.assertIn("--state %s" % state, resp["reason"])
        self.assertIn("coordinator epoch 2", resp["reason"])

    def test_wave_boundary_handover_fires_past_cutoff_below_respawn(self):
        self.seed(tokens=100000)
        self.swarm("add", "w")
        self.swarm("kill", "w")
        self.seed(tokens=250000)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        self.assertIn("the /swarm wave cutoff (245k) with no live workers", resp["reason"])
        self.assertEqual(read_meter(CID)["handover_kind"], "wave-boundary")
        # A non-swarm conversation at 250K stays below RESPAWN and does not hand over.
        self.seed("conv-plain", tokens=250000)
        self.assertEqual(self.stop("conv-plain")["decision"], "stop")

    def test_new_wave_blocked_past_cutoff_and_adds_blocked_past_drain(self):
        self.seed(tokens=250000)
        resp = self.swarm("add", "w")
        self.assertEqual(resp["decision"], "deny")
        self.assertIn("wave cutoff reached (250k tokens, cutoff 245k)", resp["reason"])
        self.assertNotIn("swarm_worker_names", read_meter(CID))

        self.seed("conv-live", tokens=100000)
        self.swarm("add", "w", cid="conv-live")
        self.seed("conv-live", tokens=250000)
        self.assertEqual(self.swarm("add", "helper", cid="conv-live"), {"decision": "allow"})
        self.seed("conv-live", tokens=460000)
        resp = self.swarm("add", "more", cid="conv-live")
        self.assertEqual(resp["decision"], "deny")
        self.assertIn("drain cap reached (460k tokens, cap 450k)", resp["reason"])
        self.assertEqual(self.swarm("kill", "w", cid="conv-live"), {"decision": "allow"})

        os.environ["AGENTIK_ALLOW_SWARM_WAVE"] = "1"
        self.assertEqual(self.swarm("add", "w"), {"decision": "allow"})

    def test_a_call_with_no_objection_is_allowed_and_never_asked(self):
        # Past the drain cap, where an `add` is denied: only the wave's own limits object.
        self.seed(tokens=460000)
        self.assertEqual(self.swarm("add", "w")["decision"], "deny")
        for action in ("post", "kill", "status", ""):
            with self.subTest(action=action):
                self.assertEqual(self.swarm(action, "w"), {"decision": "allow"})

    def test_add_needs_a_conversation_even_with_the_threshold_override(self):
        self.seed(tokens=0)
        for override in ("0", "1"):
            with mock.patch.dict(os.environ, AGENTIK_ALLOW_SWARM_WAVE=override,
                                 ANTIGRAVITY_CONVERSATION_ID=CID):
                for cid in (None, "", "../escape", False, 42):
                    with self.subTest(cid=cid, override=override):
                        self.assertEqual(self.swarm("add", "w", cid=cid)["decision"], "deny")
                call = {"cwd": self.repo, "toolCall": {"name": "swarm", "args": {"action": "add"}}}
                self.assertEqual(handle_hook_event("PreToolUse", call, host="agy")["decision"], "deny")

    def test_no_estimate_denies_only_add_and_leaves_the_meter_untouched(self):
        folder = session_dir(CID)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "meter.json")
        for raw in (None, b"private-value", b"[]", b"{}", b'{"estimated_tokens": null}',
                    b'{"estimated_tokens": true}', b'{"estimated_tokens": "private-value"}',
                    b'{"estimated_tokens": -1}', b'{"estimated_tokens": NaN}',
                    b'{"estimated_tokens": 1e309}'):
            with self.subTest(raw=raw):
                if raw is not None:
                    with open(path, "wb") as fh:
                        fh.write(raw)
                for action in ("add", "Add"):
                    reply = self.swarm(action, "w")
                    self.assertEqual(reply["decision"], "deny")
                    self.assertIn("meter", reply["reason"])
                    self.assertNotIn("private-value", reply["reason"])
                self.assertEqual(self.swarm("status", "w"), {"decision": "allow"})
                if raw is None:
                    self.assertFalse(os.path.exists(path))
                else:
                    with open(path, "rb") as fh:
                        self.assertEqual(fh.read(), raw)
        with mock.patch.dict(os.environ, AGENTIK_ALLOW_SWARM_WAVE="1"):
            self.assertEqual(self.swarm("add", "w")["decision"], "deny")
        self.assertEqual(self.swarm("kill", "w"), {"decision": "allow"})

    def test_measured_zero_and_case_variants_use_the_same_roster_and_limits(self):
        self.seed(tokens=0)
        self.assertEqual(self.swarm("Add", "w"), {"decision": "allow"})
        self.assertEqual(read_meter(CID)["swarm_worker_names"], ["w"])
        self.seed(tokens=245000)
        self.assertEqual(self.swarm("ADD", "helper"), {"decision": "allow"})
        self.seed(tokens=450000)
        self.assertEqual(self.swarm("Add", "held")["decision"], "deny")
        self.assertEqual(read_meter(CID)["swarm_worker_names"], ["w", "helper"])
        self.assertEqual(self.swarm("kill", "w"), {"decision": "allow"})
        self.assertEqual(self.swarm("kill", "helper"), {"decision": "allow"})
        self.seed(tokens=245000)
        self.assertEqual(self.swarm("Add", "held")["decision"], "deny")

    def test_a_cased_kill_leaves_the_roster_as_a_cased_add_enters_it(self):
        # review 1 F1: `ADD` then `Kill` leaves no roster, and Stop hands over at RESPAWN.
        self.seed(tokens=100000)
        self.assertEqual(self.swarm("ADD", "w"), {"decision": "allow"})
        self.assertEqual(self.swarm("Kill", "w"), {"decision": "allow"})
        meter = read_meter(CID)
        self.assertEqual(meter["swarm_worker_names"], [])
        self.assertFalse(meter["swarm_active"])
        self.seed(tokens=330000)
        self.assertEqual(evaluate_stop_handover(self.stop_payload(), read_meter(CID), {}, env={}),
                         (True, "respawn"))
        # `kill` in other cases, beside an `add` in lower case.
        for kill in ("KILL", "kIlL", " kill", "kill\n", "\tKill\t"):
            with self.subTest(kill=kill):
                self.seed(tokens=100000)
                self.swarm("add", "v")
                self.assertEqual(read_meter(CID)["swarm_worker_names"], ["v"])
                self.assertEqual(self.swarm(kill, "v"), {"decision": "allow"})
                self.assertEqual(read_meter(CID)["swarm_worker_names"], [])
        # Every other action, in any case, leaves the roster as it is.
        self.swarm("add", "u")
        for other in ("status", "Status", "POST", "", "killall", "add-more"):
            with self.subTest(other=other):
                self.assertEqual(self.swarm(other, "u"), {"decision": "allow"})
                self.assertEqual(read_meter(CID)["swarm_worker_names"], ["u"])

    def test_failed_add_leaves_no_phantom_worker(self):
        self.seed(tokens=100000)
        self.swarm("add", "dup", error="worker dup already exists")
        meter = read_meter(CID)
        self.assertFalse(meter.get("swarm_active"))
        self.assertFalse(meter.get("swarm_worker_names"))
        self.assertFalse(meter.get("swarm_waves"))
        self.seed(tokens=330000)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            self.assertEqual(self.stop()["decision"], "continue")

    def test_failed_kill_keeps_the_worker(self):
        self.seed(tokens=100000)
        self.swarm("add", "w")
        self.swarm("kill", "w", error="denied by the owner")
        self.assertEqual(read_meter(CID)["swarm_worker_names"], ["w"])

    def test_live_wave_past_drain_cap_hands_over_and_names_workers(self):
        self.seed(tokens=100000)
        self.swarm("add", "w", n=2)
        self.seed(tokens=455000)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        self.assertIn("the /swarm drain cap (450k) with workers still live", resp["reason"])
        self.assertIn("Live workers are still on this board (w-1, w-2)", resp["reason"])
        self.assertIn("--state ", resp["reason"])
        self.assertEqual(read_meter(CID)["handover_kind"], "drain-cap")

    def test_denied_first_wave_makes_stop_hand_over_at_the_boundary(self):
        self.seed(tokens=250000)
        self.assertEqual(self.swarm("add", "w")["decision"], "deny")
        self.assertTrue(read_meter(CID)["swarm_wave_denied"])
        msg = self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("wave boundary past the 245k cutoff", msg)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = self.stop()
        self.assertEqual(resp["decision"], "continue")
        self.assertIn("the /swarm wave cutoff (245k) with no live workers", resp["reason"])

    def test_pre_invocation_cutoff_notice_once_and_drain_every_turn(self):
        self.seed(tokens=100000)
        self.swarm("add", "w")
        self.seed(tokens=250000)
        msg = self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("/swarm wave cutoff reached (250k tokens, cutoff 245k)", msg)
        self.assertIn("(w)", msg)
        self.assertNotIn("wave cutoff", self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.seed(tokens=460000)
        for _ in range(2):
            msg = self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("drain cap reached (460k/450k tokens)", msg)
            self.assertNotIn("respawn --ephemeral", msg)
        self.swarm("kill", "w")
        msg = self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("wave boundary past the 245k cutoff", msg)


class StaleWakeupTest(HookHandoverBase):

    def transcript(self, records):
        path = os.path.join(self.tmp, "transcript.jsonl")
        self.write(path, "".join(json.dumps(r) + "\n" for r in records))
        return path

    def live_successor(self, cid=SUCC):
        """The successor's own meter, recording a client process that exists (this test's)."""
        return patch_meter(cid, {"agy_pid": os.getpid()})

    @staticmethod
    def dead_pid():
        child = subprocess.Popen(["/usr/bin/true"])
        child.wait()
        return child.pid

    def handed_over(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)

    def wakeup(self, step=5, stamp="2026-12-12T00:00:00Z"):
        return self.transcript([
            {"step_index": step - 1, "type": "PLANNER_RESPONSE", "source": "MODEL", "input_tokens": 10},
            {"step_index": step, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": stamp, "content": "[scheduled] resume Next act"},
        ])

    def test_owner_turn_after_handover_runs_its_tool_rounds(self):
        # hv1 R1, R3 (a): the records as the host writes them; the hook's own injected step
        # (SYSTEM_MESSAGE from SYSTEM_SDK) and the tool's result follow the owner's prompt.
        self.handed_over()
        self.live_successor()
        records = [
            {"step_index": 20, "type": "USER_INPUT", "source": "USER_EXPLICIT", "status": "DONE",
             "created_at": "2026-12-12T00:00:00Z", "content": "one more question about the build"},
        ]
        resp = self.pre_invocation(tpath=self.transcript(records), invocation=0)
        self.assertNotIn("terminationBehavior", resp)
        self.assertIn("already handed over to `%s`" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"])
        records += [
            {"step_index": 21, "type": "SYSTEM_MESSAGE", "source": "SYSTEM_SDK", "status": "DONE",
             "created_at": "2026-12-12T00:00:01Z"},
            {"step_index": 22, "type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
             "created_at": "2026-12-12T00:00:02Z", "input_tokens": 10, "output_tokens": 5,
             "tool_calls": [{"name": "view_file", "args": {"path": "notes.md"}}]},
            {"step_index": 23, "type": "GENERIC", "source": "MODEL", "status": "DONE",
             "created_at": "2026-12-12T00:00:03Z", "content": "notes.md: three lines"},
        ]
        tpath = self.transcript(records)
        for invocation in (1, 2):
            resp = self.pre_invocation(tpath=tpath, invocation=invocation)
            self.assertNotIn("terminationBehavior", resp, invocation)
            self.assertIn("already handed over to `%s`" % SUCC,
                          resp["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertFalse(read_meter(CID).get("stale_wakeup_steps"))

    def test_system_wakeup_at_invocation_zero_terminates_once(self):
        # hv1 R3 (b): a wakeup starts its own turn, at invocation 0.
        self.handed_over()
        self.live_successor()
        tpath = self.wakeup()
        resp = self.pre_invocation(tpath=tpath, invocation=0)
        self.assertEqual(resp["terminationBehavior"], "terminate")
        self.assertIn("stale scheduled or system wakeup",
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath, invocation=0))

    def assert_wakeup_terminated_at_first_invocation_only(self, step, label):
        """One wakeup record: invocation 1 passes; invocation 0 terminates once; no field terminates."""
        tpath = self.wakeup(step=step, stamp="2026-12-12T00:%02d:00Z" % (step % 60))
        resp = self.pre_invocation(tpath=tpath, invocation=1)
        self.assertNotIn("terminationBehavior", resp, label)
        self.assertIn("already handed over to `%s`" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"], label)
        resp = self.pre_invocation(tpath=tpath, invocation=0)
        self.assertEqual(resp.get("terminationBehavior"), "terminate", label)
        self.assertIn("handed over to `%s`; Agentik terminated a stale" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"], label)
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath, invocation=0), label)
        tpath = self.wakeup(step=step + 1, stamp="2026-12-12T00:%02d:01Z" % (step % 60))
        self.assertEqual(self.pre_invocation(tpath=tpath).get("terminationBehavior"), "terminate", label)

    def test_wakeup_with_successor_never_recorded_is_terminated(self):
        # hv1 R5 (split from build 1's R3 (c) test): no meter, or a meter with no usable process
        # id (R6), is followed: the wakeup would make two conversations write the same work.
        self.handed_over()
        cases = [
            ("absent", None),
            ("unattached", {"workspace": self.repo}),
            ("no pid", {"agy_pid": None}),
            ("bad pid", {"agy_pid": "x"}),
            ("zero", {"agy_pid": 0}),
            ("negative", {"agy_pid": -5}),
        ] +[(label, {"agy_pid": pid}) for label, pid in self.unusable_pids()]
        for n, (label, succ_meter) in enumerate(cases):
            with self.subTest(successor=label):
                if succ_meter is None:
                    meter = os.path.join(session_dir(SUCC), "meter.json")
                    if os.path.exists(meter):
                        os.unlink(meter)
                    self.assertFalse(read_meter(SUCC))
                else:
                    patch_meter(SUCC, succ_meter)
                self.assert_wakeup_terminated_at_first_invocation_only(10 + 2 * n, label)

    def test_wakeup_with_successor_process_gone_is_not_terminated(self):
        # hv1 R5 (split from build 1's R3 (c) test): only a recorded process that is gone is
        # not followed; the notice is kept.
        self.handed_over()
        for n, (label, pid) in enumerate((("dead", self.dead_pid()), ("no such pid", 2 ** 31 - 1))):
            with self.subTest(successor=label):
                patch_meter(SUCC, {"agy_pid": pid})
                tpath = self.wakeup(step=30 + n, stamp="2026-12-12T00:00:%02dZ" % n)
                for invocation in (1, 0, None):
                    resp = self.pre_invocation(tpath=tpath, invocation=invocation)
                    self.assertNotIn("terminationBehavior", resp)
                    self.assertIn("already handed over to `%s`" % SUCC,
                                  resp["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertFalse(read_meter(CID).get("stale_wakeup_steps"))
        # The same wakeup is followed once the successor is alive, at its first invocation only.
        self.live_successor()
        self.assert_wakeup_terminated_at_first_invocation_only(40, "live")

    def assert_signal_error_reads_as_gone(self, error, step):
        """A valid recorded process id whose signal call raises `error`: the wakeup at
        invocation 0 is not terminated, and the notice is kept."""
        self.handed_over()
        pid = 4242
        patch_meter(SUCC, {"agy_pid": pid})
        real_kill = os.kill

        def kill(target, sig):
            if target == pid:
                raise error(1, "mocked")
            return real_kill(target, sig)

        tpath = self.wakeup(step=step, stamp="2026-12-12T03:00:%02dZ" % (step % 60))
        with mock.patch.object(hooks.os, "kill", side_effect=kill) as signal:
            resp = self.pre_invocation(tpath=tpath, invocation=0)
        self.assertIn(mock.call(pid, 0), signal.call_args_list)
        self.assertNotIn("terminationBehavior", resp)
        self.assertIn("already handed over to `%s`" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertFalse(read_meter(CID).get("stale_wakeup_steps"))

    def test_wakeup_with_successor_process_not_signallable_is_not_terminated(self):
        # hv1 R8: a successor runs under the caller's own user, so a refused signal means the
        # recorded id now belongs to another user's process: the successor is gone.
        self.assert_signal_error_reads_as_gone(PermissionError, 70)

    def test_wakeup_with_successor_process_lookup_error_is_not_terminated(self):
        # hv1 R8: the signal call's other error, beside `PermissionError`.
        self.assert_signal_error_reads_as_gone(ProcessLookupError, 72)

    @staticmethod
    def unusable_pids():
        """Recorded values outside `type(pid) is int and 1 < pid < 2**31` (review 1, F1 then F2,
        then `True` and process 1, which always exists and is never a client's)."""
        live = os.getpid()
        return (
            ("2**31", 2 ** 31), ("2**63", 2 ** 63), ("1e300", 1e300), ("Infinity", float("inf")),
            ("str live", str(live)), ("1.5", 1.5), ("live+0.9", live + 0.9),
            ("True", True), ("1", 1),
        )

    def hook_cli(self, tpath, invocation=0):
        payload = {"conversationId": CID, "cwd": self.repo, "transcriptPath": tpath,
                   "invocationNum": invocation}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
            return self.run_cli("hook", "--host", "agy", "PreInvocation")

    def test_unusable_pid_never_raises_and_is_never_signalled(self):
        # hv1 R6: such a value reads as never recorded; the hook exits 0 with the notice.
        self.handed_over()
        real_kill = os.kill
        for n, (label, pid) in enumerate(self.unusable_pids()):
            with self.subTest(pid=label):
                patch_meter(SUCC, {"agy_pid": pid})
                tpath = self.wakeup(step=60 + n, stamp="2026-12-12T02:00:%02dZ" % n)
                with mock.patch.object(hooks.os, "kill", side_effect=real_kill) as kill:
                    rc, out, _ = self.hook_cli(tpath)
                self.assertEqual(rc, 0)
                self.assertEqual(kill.call_args_list, [])
                msg = json.loads(out)["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertIn("handed over to `%s`" % SUCC, msg)

    def test_payload_without_invocation_keeps_todays_behaviour(self):
        # hv1 R1, R3 (d): an older host sends no invocationNum; any system record newest after
        # the handover terminates, as before.
        self.handed_over()
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 20, "type": "USER_INPUT", "source": "USER_EXPLICIT",
             "created_at": "2026-12-12T00:00:00Z", "content": "one more question"},
            {"step_index": 21, "type": "SYSTEM_MESSAGE", "source": "SYSTEM_SDK",
             "created_at": "2026-12-12T00:00:01Z"},
            {"step_index": 23, "type": "GENERIC", "source": "MODEL",
             "created_at": "2026-12-12T00:00:03Z", "content": "tool output"},
        ])
        self.assertEqual(self.pre_invocation(tpath=tpath).get("terminationBehavior"), "terminate")
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath))
        # A value that is not a whole number reads as no field.
        for n, bad in enumerate(("1", True, 1.0)):
            tpath = self.wakeup(step=50 + n, stamp="2026-12-12T01:00:%02dZ" % n)
            self.assertEqual(self.pre_invocation(tpath=tpath, invocation=bad).get("terminationBehavior"),
                             "terminate", repr(bad))

    def test_system_wakeup_after_handover_terminates_once(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 4, "type": "PLANNER_RESPONSE", "source": "MODEL", "input_tokens": 10},
            {"step_index": 5, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-12T00:00:00Z", "content": "[scheduled] resume Next act"},
        ])
        resp = self.pre_invocation(tpath=tpath)
        self.assertEqual(resp["terminationBehavior"], "terminate")
        step = resp["injectSteps"][0]["systemMessage"]
        self.assertIn("stale scheduled or system wakeup", step["systemMessage"])
        self.assertIn("cd %s && agy -r %s" % (self.repo, SUCC), step["metadata"]["user_markdown"])
        # The same record never terminates twice (an owner prompt not yet flushed is preserved).
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath))

    def test_wakeups_without_step_index_are_keyed_by_time(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        for stamp in ("2026-12-12T00:00:00Z", "2026-12-12T01:00:00Z"):
            tpath = self.transcript([{"type": "SYSTEM_MESSAGE", "source": "SYSTEM",
                                      "created_at": stamp, "content": "[scheduled] go"}])
            self.assertEqual(self.pre_invocation(tpath=tpath).get("terminationBehavior"), "terminate", stamp)
            self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath))

    def test_task_notification_quoting_board_text_is_still_stale(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 11, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-12T00:00:00Z", "content": task_note_quoting_board()},
        ])
        self.assertEqual(self.pre_invocation(tpath=tpath).get("terminationBehavior"), "terminate")

    def test_owner_turns_are_counted_once_per_input(self):
        self.seed(tokens=100000)
        for step in (1, 2):
            tpath = self.transcript([{"step_index": step, "type": "USER_INPUT", "source": "USER",
                                      "created_at": "2026-12-12T00:00:0%dZ" % step, "content": "hi"}])
            self.pre_invocation(tpath=tpath)
            self.pre_invocation(tpath=tpath)
        self.assertEqual(read_meter(CID)["user_turns"], 2)

    def test_board_wakeups_are_never_terminated(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 9, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-12T00:00:00Z", "content": board_note(40)},
        ])
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath))

    def test_owner_prompt_after_handover_is_kept_with_banner(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 7, "type": "USER_INPUT", "source": "USER",
             "created_at": "2026-12-12T00:00:00Z", "content": "one more thing"},
        ])
        resp = self.pre_invocation(tpath=tpath)
        self.assertNotIn("terminationBehavior", resp)
        step = resp["injectSteps"][0]["systemMessage"]
        self.assertIn("already handed over to `%s`" % SUCC, step["systemMessage"])
        self.assertIn("**Handed over** to `%s`" % SUCC, step["metadata"]["user_markdown"])
        self.assertIn("```\ncd %s && agy -r %s\n```" % (self.repo, SUCC), step["metadata"]["user_markdown"])

    def test_system_message_older_than_handover_is_not_stale(self):
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=1796000000.0)
        self.live_successor()
        tpath = self.transcript([
            {"step_index": 2, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-01-01T00:00:00Z", "content": "old"},
        ])
        self.assertNotIn("terminationBehavior", self.pre_invocation(tpath=tpath))

    def test_unspawned_and_requested_banners(self):
        self.seed(handover_state="written_unspawned", fallback_command="cd /r && agy -i 'Read x and continue'")
        md = self.pre_invocation()["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("no successor started", md)
        self.assertIn("```\ncd /r && agy -i 'Read x and continue'\n```", md)
        self.seed("conv-req", handover_state="requested")
        msg = self.pre_invocation("conv-req")["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("handover was requested at RESPAWN but no successor is recorded", msg)

    def test_respawn_notice_names_both_paths(self):
        self.seed()
        msg = self.pre_invocation()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("agentik harness respawn --charter <charter.md>", msg)
        self.assertIn("agentik harness respawn --ephemeral", msg)


class ThinGuardsTest(HookHandoverBase):

    def pre_tool(self, name, args):
        return handle_hook_event(
            "PreToolUse",
            {"conversationId": CID, "cwd": self.repo, "toolCall": {"name": name, "args": args}},
            host="agy",
        )

    def test_off_by_default(self):
        self.assertEqual(self.pre_tool("run_command", {"CommandLine": "make check"}), {"decision": "allow"})
        big = os.path.join(self.repo, "big.txt")
        self.write(big, "x" * 70000)
        self.assertEqual(self.pre_tool("read_file", {"Path": big}), {"decision": "ask"})
        matcher = json.loads(render_agy_plugin_files(DEFAULT_PREFERENCES)["hooks.json"])[
            "agentik-harness"]["PreToolUse"][0]["matcher"]
        self.assertIn("|swarm", matcher)
        self.assertNotIn("read_file", matcher)
        post = json.loads(render_agy_plugin_files(DEFAULT_PREFERENCES)["hooks.json"])[
            "agentik-harness"]["PostToolUse"][0]
        self.assertEqual(post["matcher"], "swarm")
        self.assertTrue(post["hooks"][0]["command"].endswith("hook PostToolUse"))

    def test_unlinked_cwd_cannot_bypass_tool_guards(self):
        with mock.patch("os.getcwd", side_effect=FileNotFoundError()):
            reply = handle_hook_event("PreToolUse", {"toolCall": {"name": "edit_file"}}, host="agy")
            self.assertEqual(reply["decision"], "deny")
            self.assertEqual(handle_hook_event("Stop", {}, host="agy"), {"decision": "stop"})

    def test_runner_wrap_and_read_bounds_when_on(self):
        self.write_config("context:\n  thin_orchestrator_guards: true\n")
        resp = self.pre_tool("run_command", {"CommandLine": "make check 2>&1 | tail -5"})
        self.assertEqual(resp["decision"], "allow")
        self.assertEqual(resp["overwrite"]["CommandLine"],
                         self.home + "/.local/bin/agentik-harness run-bounded -- sh -c 'make check 2>&1 | tail -5'")
        self.assertEqual(self.pre_tool("run_command", {"CommandLine": "agentik-harness run-bounded -- make check"}),
                         {"decision": "allow"})
        self.assertEqual(self.pre_tool("run_command", {"CommandLine": "git status"}), {"decision": "allow"})
        for runner in ("pytest -q", "python3 -m unittest discover", "go test ./...", "make test"):
            self.assertIn("overwrite", self.pre_tool("run_command", {"CommandLine": runner}), runner)

        big = os.path.join(self.repo, "big.txt")
        self.write(big, ("x" * 99 + "\n") * 700)
        resp = self.pre_tool("read_file", {"Path": big})
        self.assertEqual(resp["decision"], "deny")
        self.assertIn("big.txt is 68 KB", resp["reason"])
        self.assertEqual(self.pre_tool("read_file", {"Path": big, "StartLine": 1, "EndLine": 250}), {"decision": "ask"})
        self.assertEqual(self.pre_tool("read_file", {"Path": big, "StartLine": 1, "EndLine": 251})["decision"],
                         "deny")
        small = os.path.join(self.repo, "small.txt")
        self.write(small, "tiny\n")
        self.assertEqual(self.pre_tool("read_file", {"Path": small}), {"decision": "ask"})
        prefs = json.loads(json.dumps(DEFAULT_PREFERENCES))
        prefs["context"]["thin_orchestrator_guards"] = True
        matcher = json.loads(render_agy_plugin_files(prefs)["hooks.json"])[
            "agentik-harness"]["PreToolUse"][0]["matcher"]
        self.assertTrue(matcher.endswith("|swarm|read_file"))


class SwarmWorkerTest(HookHandoverBase):

    def transcript(self, records):
        path = os.path.join(self.tmp, "worker.jsonl")
        self.write(path, "".join(json.dumps(r) + "\n" for r in records))
        return path

    def test_worker_never_hands_over_and_gets_a_board_notice_once_per_step(self):
        self.seed()
        tpath = self.transcript([
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-06T15:31:15Z", "content": board_note(1)},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL",
             "input_tokens": 300000, "cache_read_tokens": 20000, "output_tokens": 10},
        ])
        resp = handle_hook_event("Stop", self.stop_payload(transcriptPath=tpath), host="agy")
        self.assertEqual(resp, {"decision": "stop"})
        self.assertTrue(read_meter(CID)["swarm_worker"])
        self.assertFalse(os.path.exists(os.path.join(session_dir(CID), "handover.latch")))
        # Sticky: a later Stop without the board message in the tail still stops.
        self.assertEqual(self.stop()["decision"], "stop")
        msg = self.pre_invocation(tpath=tpath)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("in this /swarm worker", msg)
        self.assertIn("ask @coordinator for a fresh replacement", msg)
        self.assertNotIn("respawn --ephemeral", msg)
        again = self.pre_invocation(tpath=tpath)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertNotIn("/swarm worker", again)

    def test_coordinator_with_roster_is_not_a_worker(self):
        self.seed(tokens=100000)
        tpath = self.transcript([
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-06T15:31:15Z", "content": board_note(3)},
        ])
        self.assertFalse(hooks._is_swarm_worker(CID, tpath, {"swarm_waves": 1}))
        self.assertTrue(hooks._is_swarm_worker(CID, tpath, {}))
        # A seen worker that adds and kills its own helpers stays a worker.
        self.assertTrue(hooks._is_swarm_worker(CID, None, {"swarm_worker": True, "swarm_waves": 2}))

    def test_quoted_board_text_in_a_task_notification_is_not_a_worker(self):
        self.seed()
        tpath = self.transcript([
            {"step_index": 0, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": "2026-12-06T16:00:00Z", "content": task_note_quoting_board()},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "source": "MODEL",
             "input_tokens": 300000, "cache_read_tokens": 20000, "output_tokens": 10},
        ])
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp = handle_hook_event("Stop", self.stop_payload(transcriptPath=tpath), host="agy")
        self.assertEqual(resp["decision"], "continue")
        self.assertNotIn("swarm_worker", read_meter(CID))
        self.assertFalse(hooks._is_board_message(task_note_quoting_board()))
        self.assertTrue(hooks._is_board_message(board_note(2)))
        self.assertTrue(hooks._is_board_message(
            "[board] the latest message is #21 (you have read up to #20). Read anything you missed."))

    def test_wrapper_notices_and_dotdir_workspace_protection_and_process_metadata(self):
        # 1. Interactive wrapper surfaces 1-line /exit (or Ctrl+D twice) prompt in Stop and callout
        self.seed("conv-wrap", tokens=320000)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            stop_resp = self.stop("conv-wrap")
            self.assertEqual(stop_resp["decision"], "continue")
            self.assertIn("type /exit (or Ctrl+D twice) to switch this terminal tab in place", stop_resp["reason"])
            patch_meter("conv-wrap", {"handover_state": "completed", "successor_cid": SUCC})
            pre_resp = self.pre_invocation("conv-wrap")
            md = pre_resp["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
            self.assertIn("type `/exit` (or `Ctrl+D` twice) to switch this terminal tab in place", md)
            self.assertIn(SUCC, md)

        # 2. Hooks and statusline NEVER record ~/.gemini, ~/.claude, ~/.local, or ~/.config as workspace
        parent_cid = "conv-coord-parent"
        patch_meter(parent_cid, {"workspace": self.repo})
        dotdirs = [
            self.plugin_dir,
            os.path.join(self.home, ".claude", "plugins", "cache"),
            os.path.join(self.home, ".local", "share", "agentik-harness"),
            os.path.join(self.config, "agentik"),
        ]
        for d in dotdirs:
            os.makedirs(d, exist_ok=True)
        cwd_saved = os.getcwd()
        os.chdir(self.plugin_dir)
        self.addCleanup(os.chdir, cwd_saved)
        os.environ["PWD"] = self.plugin_dir
        os.environ["AGENTIK_LAUNCH_ID"] = "11112222-3333-4444-8888-99990000aaaa"

        # Child subagent inherits parent_cid workspace even when cwd is ~/.gemini/...
        handle_hook_event(
            "SessionStart",
            {
                "conversationId": "conv-child-sub",
                "parentConversationId": parent_cid,
                "cwd": self.plugin_dir,
                "agyPid": 7777,
            },
            host="agy",
        )
        child_m = read_meter("conv-child-sub")
        self.assertEqual(child_m["workspace"], self.repo)
        self.assertEqual(child_m["parent_cid"], parent_cid)
        self.assertEqual(child_m["agy_pid"], 7777)
        self.assertEqual(child_m["launch_id"], "11112222-3333-4444-8888-99990000aaaa")

        # Orphan conversation started inside dotdirs with no repo anywhere gets "" workspace, never dotdir
        for idx, bad_dir in enumerate(dotdirs):
            orphan_cid = "conv-orphan-%d" % idx
            handle_hook_event(
                "PreInvocation",
                {"conversationId": orphan_cid, "cwd": bad_dir},
                host="agy",
            )
            self.assertEqual(read_meter(orphan_cid)["workspace"], "")

    def test_child_with_parent_cid_skips_stop_handover(self):
        parent_uuid = "a7c6fc62-db3d-4ce8-a908-19df2857a04e"
        child_cid = "conv-child-meter-1"
        meter = self.seed(child_cid, tokens=330000, parent_cid=parent_uuid)
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            fire, why = evaluate_stop_handover(
                self.stop_payload(child_cid), meter, DEFAULT_PREFERENCES["context"]
            )
            self.assertEqual((fire, why), (False, "child-worker"))
            resp = self.stop(child_cid)
        self.assertEqual(resp, {"decision": "stop"})
        self.assertNotIn("handover_state", read_meter(child_cid))
        self.assertFalse(os.path.exists(os.path.join(session_dir(child_cid), "handover.latch")))

    def test_statusline_inherits_workspace_from_transcript_parent(self):
        parent = "a7c6fc62-db3d-4ce8-a908-19df2857a04e"
        patch_meter(parent, {"workspace": self.repo})
        path = os.path.join(self.tmp, "transcript.jsonl")
        self.write(path, json.dumps({"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                                     "content": f"[Message] sender={parent} priority=MESSAGE_PRIORITY_HIGH"}))
        render_statusline({"conversationId": "child-status", "transcriptPath": path,
                           "cwd": self.plugin_dir}, host="agy", color=False)
        self.assertEqual(read_meter("child-status")["workspace"], self.repo)

    def test_child_subagent_detected_from_transcript_line_one(self):
        parent_uuid = "a7c6fc62-db3d-4ce8-a908-19df2857a04e"
        msg = (
            "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
            "<SYSTEM_MESSAGE>\n"
            "[Message] timestamp=2026-12-07T01:44:03Z sender=%s priority=MESSAGE_PRIORITY_HIGH "
            "content=Do the task.\n</SYSTEM_MESSAGE>" % parent_uuid
        )
        # 1. Via brain/<cid>/.system_generated/logs/transcript.jsonl without transcriptPath in Stop payload
        child_cid = "11112222-3333-4444-5555-666677778888"
        self.seed(child_cid, tokens=330000)
        brain_tpath = os.path.join(
            self.home,
            ".gemini",
            "antigravity-cli",
            "brain",
            child_cid,
            ".system_generated",
            "logs",
            "transcript.jsonl",
        )
        self.write(
            brain_tpath,
            json.dumps({
                "step_index": 0,
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "content": msg,
            }) + "\n",
        )
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            fire, why = evaluate_stop_handover(
                self.stop_payload(child_cid), read_meter(child_cid), DEFAULT_PREFERENCES["context"]
            )
            self.assertEqual((fire, why), (False, "child-worker"))
            self.assertEqual(read_meter(child_cid)["parent_cid"], parent_uuid)
            resp = self.stop(child_cid)
        self.assertEqual(resp, {"decision": "stop"})
        self.assertNotIn("handover_state", read_meter(child_cid))
        self.assertFalse(os.path.exists(os.path.join(session_dir(child_cid), "handover.latch")))

        # 2. Via explicit transcriptPath on Stop payload
        child_cid2 = "conv-child-tpath-2"
        self.seed(child_cid2, tokens=330000)
        tpath2 = self.transcript([
            {"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": msg},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
             "input_tokens": 325000, "cache_read_tokens": 5000, "output_tokens": 20},
        ])
        with mock.patch.dict(os.environ, {"AGENTIK_INTERACTIVE_WRAPPER": "1"}):
            resp2 = self.stop(child_cid2, transcriptPath=tpath2)
        self.assertEqual(resp2, {"decision": "stop"})
        m2 = read_meter(child_cid2)
        self.assertEqual(m2["parent_cid"], parent_uuid)
        self.assertNotIn("handover_state", m2)
        self.assertFalse(os.path.exists(os.path.join(session_dir(child_cid2), "handover.latch")))


SUCCESSOR_RULE = (
    "A successor started from a handover reads it and executes its `Next act` without waiting "
    "for confirmation, pausing only where the handover names an owner's decision that blocks the act."
)


class SuccessorRuleTextTest(HarnessBase):
    """j3 R4: the rendered rules and the session skill say what a successor does first."""

    def test_rules_skill_and_auggie_session_file_say_the_successor_executes_next_act(self):
        from agentik_harness.agy_assets import auggie_command_files
        rendered = render_agy_plugin_files(DEFAULT_PREFERENCES)
        auggie = auggie_command_files({})["agentik-session.md"]
        for name, text in (("rules/AGENTS.md", rendered["rules/AGENTS.md"]),
                           ("skills/session/SKILL.md", rendered["skills/session/SKILL.md"]),
                           ("agentik-session.md", auggie)):
            with self.subTest(asset=name):
                self.assertEqual(text.count(SUCCESSOR_RULE), 1)
                self.assertIn("Wait for the next user request.", text)
        self.assertIn("full attach line including `-i`", rendered["skills/session/SKILL.md"])
        self.assertIn("respawn --handover FILE", auggie)
        self.assertNotIn("agy -r", auggie)
