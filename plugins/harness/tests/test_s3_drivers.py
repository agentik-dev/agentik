"""Row s3-prep-driver-auggie: one standard-library module reads and sets the host-agnostic driver
contract (`AGENTIK_DRIVER`, `AGENTIK_SESSION_ID`, `AGENTIK_ROLE`) and compiles the harness's hooks
into a user-level Auggie `settings.json` document (R1 to R10). Each table runs as subtests; no test
reads or writes a home folder, starts a process or imports `sync`."""

import ast
import copy
import hashlib
import json
import os
import types
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest import mock

from agentik_harness import band
from agentik_harness import drivers
from agentik_harness.drivers import (
    AUGGIE_EVENTS,
    DRIVERS,
    ROLES,
    VARS,
    Contract,
    ContractError,
    apply_contract,
    compile_auggie_settings,
    contract_for_hook,
    read_contract,
)

SOURCE = Path(drivers.__file__).resolve()
LAUNCHER = "/opt/example/bin/agentik-harness"
OTHER = "/srv/example/tools/agentik-harness"
EM_DASH = "\u2014"

# What the harness's `sync` writes at the base (c937c107) into an absent `~/.augment/settings.json`
# with LAUNCHER: produced once by a probe in a temporary home, pasted here (R7). The prompt's event
# has Auggie's own name since.
BASE_SYNC_TEXT = """{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/opt/example/bin/agentik-harness hook --host auggie SessionStart",
            "timeout": 8000
          }
        ]
      }
    ],
    "PromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/opt/example/bin/agentik-harness hook --host auggie PromptSubmit",
            "timeout": 8000
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/opt/example/bin/agentik-harness hook --host auggie Stop",
            "timeout": 8000
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": ".*",
        "hooks": [
          {
            "type": "command",
            "command": "/opt/example/bin/agentik-harness hook --host auggie PreToolUse",
            "timeout": 8000
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": ".*",
        "hooks": [
          {
            "type": "command",
            "command": "/opt/example/bin/agentik-harness hook --host auggie PostToolUse",
            "timeout": 8000
          }
        ]
      }
    ]
  }
}
"""


def bad_spellings(word):
    """At least six invalid spellings of a valid value: case, a space, a newline, a NUL, a Cyrillic
    look-alike, a prefix (and a longer form)."""
    cyr = {"a": "\u0430", "c": "\u0441", "e": "\u0435", "o": "\u043e", "r": "\u0440", "i": "\u0456"}
    first = next(i for i, ch in enumerate(word) if ch in cyr)
    look = word[:first] + cyr[word[first]] + word[first + 1:]
    return {
        "upper": word.upper(),
        "title": word.title(),
        "lead space": " " + word,
        "trail space": word + " ",
        "newline": word + "\n",
        "nul": word + "\x00",
        "cyrillic": look,
        "prefix": word[:-1],
        "longer": word + "x",
    }


class ValuesTest(unittest.TestCase):
    """R1 and R3: the names the module exports, its value sets, and the checks of each value."""

    def test_the_exported_names_and_values(self):
        self.assertEqual(sorted(drivers.__all__), sorted([
            "DRIVERS", "ROLES", "VARS", "AUGGIE_EVENTS", "Contract", "ContractError",
            "read_contract", "contract_for_hook", "apply_contract", "compile_auggie_settings",
        ]))
        self.assertEqual(DRIVERS, ("claude", "auggie", "agy", "codex"))
        self.assertEqual(ROLES, ("driver", "worker", "service"))
        self.assertEqual(VARS, ("AGENTIK_DRIVER", "AGENTIK_SESSION_ID", "AGENTIK_ROLE"))
        self.assertEqual(AUGGIE_EVENTS, ("SessionStart", "PromptSubmit", "Stop", "PreToolUse", "PostToolUse"))
        self.assertEqual(Contract._fields, ("driver", "session_id", "role"))
        self.assertTrue(issubclass(ContractError, ValueError))

    def test_each_valid_driver_and_role_reads(self):
        for d in DRIVERS:
            with self.subTest(driver=d):
                self.assertEqual(read_contract({"AGENTIK_DRIVER": d}).driver, d)
        for r in ROLES:
            with self.subTest(role=r):
                self.assertEqual(
                    read_contract({"AGENTIK_DRIVER": "claude", "AGENTIK_ROLE": r}).role, r
                )

    def test_invalid_spellings_raise_naming_the_variable_never_the_value(self):
        table = [("AGENTIK_DRIVER", d) for d in DRIVERS] + [("AGENTIK_ROLE", r) for r in ROLES]
        for var, word in table:
            for kind, value in bad_spellings(word).items():
                with self.subTest(var=var, word=word, kind=kind):
                    with self.assertRaises(ContractError) as cm:
                        read_contract({var: value})
                    msg = str(cm.exception)
                    self.assertIn(var, msg)
                    self.assertNotIn(value, msg)
                    field = "driver" if var == "AGENTIK_DRIVER" else "role"
                    with self.assertRaises(ContractError) as cm:
                        apply_contract(Contract(**{"driver": None, "session_id": None, "role": None,
                                                   field: value}), {})
                    self.assertIn(var, str(cm.exception))
                    self.assertNotIn(value, str(cm.exception))

    def test_session_ids_take_the_verdict_of_valid_conversation_id(self):
        table = [
            ("a" * 128, True), ("a" * 129, False), (".x", False), ("_x", True), ("a..b", False),
            ("a/b", False), ("a b", False), ("", False), ("caf\u00e9", False), ("x", True),
            ("A_1.2-3", True), ("-x", False), ("x\n", False), ("x\x00", False), ("x.", True),
            ("a..", False), ("0f8e7d6c-1b2a-4c3d-9e8f-7a6b5c4d3e2f", True), ("\u0430bc", False),
        ]
        self.assertGreaterEqual(len(table), 14)
        for sid, valid in table:
            with self.subTest(sid=sid):
                self.assertEqual(band.valid_conversation_id(sid), valid)
                if sid == "":
                    self.assertIsNone(read_contract({"AGENTIK_SESSION_ID": sid}).session_id)
                elif valid:
                    self.assertEqual(read_contract({"AGENTIK_SESSION_ID": sid}).session_id, sid)
                else:
                    with self.assertRaises(ContractError) as cm:
                        read_contract({"AGENTIK_SESSION_ID": sid})
                    self.assertIn("AGENTIK_SESSION_ID", str(cm.exception))
                    self.assertNotIn(sid, str(cm.exception))
                if valid:
                    self.assertEqual(apply_contract(Contract(None, sid, None), {}),
                                     {"AGENTIK_SESSION_ID": sid})
                else:
                    with self.assertRaises(ContractError):
                        apply_contract(Contract(None, sid, None), {})


class ReadContractTest(unittest.TestCase):
    """R4: the three variables, inference from exactly one host's variables, empty values."""

    def test_the_table(self):
        uuid = "0f8e7d6c-1b2a-4c3d-9e8f-7a6b5c4d3e2f"
        table = [
            ("nothing", {}, Contract(None, None, None)),
            ("claude session id", {"CLAUDE_CODE_SESSION_ID": uuid}, Contract("claude", uuid, None)),
            ("CLAUDECODE", {"CLAUDECODE": "1"}, Contract("claude", None, None)),
            ("augment session id", {"AUGMENT_SESSION_ID": "aug1"}, Contract("auggie", "aug1", None)),
            ("auggie session id", {"AUGGIE_SESSION_ID": "aug2"}, Contract("auggie", "aug2", None)),
            ("augment before auggie", {"AUGMENT_SESSION_ID": "aug1", "AUGGIE_SESSION_ID": "aug2"},
             Contract("auggie", "aug1", None)),
            ("antigravity conversation", {"ANTIGRAVITY_CONVERSATION_ID": "cv1"},
             Contract("agy", "cv1", None)),
            ("antigravity address", {"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:1"},
             Contract("agy", None, None)),
            ("claude and auggie", {"CLAUDE_CODE_SESSION_ID": uuid, "AUGMENT_SESSION_ID": "aug1"},
             Contract(None, None, None)),
            ("claude and agy", {"CLAUDECODE": "1", "ANTIGRAVITY_LS_ADDRESS": "x"},
             Contract(None, None, None)),
            ("auggie and agy", {"AUGGIE_SESSION_ID": "aug2", "ANTIGRAVITY_CONVERSATION_ID": "cv1"},
             Contract(None, None, None)),
            ("all three", {"CLAUDECODE": "1", "AUGGIE_SESSION_ID": "a", "ANTIGRAVITY_LS_ADDRESS": "x"},
             Contract(None, None, None)),
            ("explicit driver over another host's", {"AGENTIK_DRIVER": "auggie",
                                                     "CLAUDE_CODE_SESSION_ID": uuid},
             Contract("auggie", None, None)),
            ("explicit driver takes its own id", {"AGENTIK_DRIVER": "agy",
                                                  "CLAUDE_CODE_SESSION_ID": uuid,
                                                  "ANTIGRAVITY_CONVERSATION_ID": "cv1"},
             Contract("agy", "cv1", None)),
            ("explicit id over the host's", {"AGENTIK_SESSION_ID": "s1",
                                             "CLAUDE_CODE_SESSION_ID": uuid},
             Contract("claude", "s1", None)),
            ("id with no driver", {"AGENTIK_SESSION_ID": "s1"}, Contract(None, "s1", None)),
            ("role never inferred", {"CLAUDE_CODE_SESSION_ID": uuid}, Contract("claude", uuid, None)),
            ("all three set", {"AGENTIK_DRIVER": "claude", "AGENTIK_SESSION_ID": "s1",
                               "AGENTIK_ROLE": "worker"}, Contract("claude", "s1", "worker")),
            ("empty driver reads unset", {"AGENTIK_DRIVER": "", "AUGMENT_SESSION_ID": "aug1"},
             Contract("auggie", "aug1", None)),
            ("empty id reads unset", {"AGENTIK_SESSION_ID": "", "AUGMENT_SESSION_ID": "aug1"},
             Contract("auggie", "aug1", None)),
            ("empty role reads unset", {"AGENTIK_ROLE": ""}, Contract(None, None, None)),
            ("empty host variable", {"CLAUDECODE": "", "AUGMENT_SESSION_ID": "aug1"},
             Contract("auggie", "aug1", None)),
            ("empty augment falls to auggie", {"AUGMENT_SESSION_ID": "", "AUGGIE_SESSION_ID": "aug2"},
             Contract("auggie", "aug2", None)),
        ]
        for name, env, want in table:
            with self.subTest(name):
                before = dict(env)
                self.assertEqual(read_contract(env), want)
                self.assertEqual(env, before)

    def test_an_invalid_host_session_id_names_its_variable(self):
        with self.assertRaises(ContractError) as cm:
            read_contract({"CLAUDE_CODE_SESSION_ID": "../x"})
        self.assertIn("CLAUDE_CODE_SESSION_ID", str(cm.exception))
        self.assertNotIn("../x", str(cm.exception))

    def test_none_reads_the_environment_at_call_time(self):
        with mock.patch.dict(os.environ, {"AGENTIK_DRIVER": "agy", "AGENTIK_ROLE": "service"},
                             clear=True):
            self.assertEqual(read_contract(), Contract("agy", None, "service"))
        with mock.patch.dict(os.environ, {"AUGGIE_SESSION_ID": "z9"}, clear=True):
            self.assertEqual(read_contract(None), Contract("auggie", "z9", None))


class HookContractTest(unittest.TestCase):
    """R5: what a process `hook --host <host> <Event>` starts is; nested hosts; payload shapes."""

    def test_the_table(self):
        nested = {"AGENTIK_DRIVER": "claude", "AGENTIK_SESSION_ID": "c1", "AGENTIK_ROLE": "driver",
                  "CLAUDE_CODE_SESSION_ID": "c1"}
        own = {"AGENTIK_DRIVER": "auggie", "AGENTIK_SESSION_ID": "w1", "AGENTIK_ROLE": "worker"}
        table = [
            ("payload id", "auggie", {"session_id": "p1"}, {}, Contract("auggie", "p1", None)),
            ("conversation_id", "auggie", {"conversation_id": "p2"}, {},
             Contract("auggie", "p2", None)),
            ("conversationId", "agy", {"conversationId": "p3"}, {}, Contract("agy", "p3", None)),
            ("session_id first", "auggie", {"session_id": "a", "conversation_id": "b",
                                            "conversationId": "c"}, {}, Contract("auggie", "a", None)),
            ("empty skipped", "auggie", {"session_id": "", "conversation_id": "b"}, {},
             Contract("auggie", "b", None)),
            ("null skipped", "auggie", {"session_id": None, "conversationId": "c"}, {},
             Contract("auggie", "c", None)),
            ("nested in claude, no payload id", "auggie", {}, nested, Contract("auggie", None, None)),
            ("nested in claude, payload id", "auggie", {"session_id": "p1"}, nested,
             Contract("auggie", "p1", None)),
            ("nested in agy", "auggie", {}, {"ANTIGRAVITY_CONVERSATION_ID": "cv1"},
             Contract("auggie", None, None)),
            ("host variable without the driver variable", "auggie", {},
             {"AUGMENT_SESSION_ID": "aug1"}, Contract("auggie", None, None)),
            ("own driver, no payload id", "auggie", {}, own, Contract("auggie", "w1", "worker")),
            ("own driver, payload id", "auggie", {"session_id": "p1"}, own,
             Contract("auggie", "p1", "worker")),
            ("own driver, host variable", "auggie", {},
             {"AGENTIK_DRIVER": "auggie", "AUGMENT_SESSION_ID": "aug1"},
             Contract("auggie", "aug1", None)),
            ("invalid driver variable is ignored", "auggie", {},
             {"AGENTIK_DRIVER": "Auggie", "AGENTIK_ROLE": "worker"}, Contract("auggie", None, None)),
            ("claude host", "claude", {"session_id": "s"}, {}, Contract("claude", "s", None)),
        ]
        for name, host, payload, env, want in table:
            with self.subTest(name):
                p_before, e_before = copy.deepcopy(payload), dict(env)
                self.assertEqual(contract_for_hook(host, payload, env), want)
                self.assertEqual((payload, env), (p_before, e_before))

    def test_payload_shapes_that_read_as_empty(self):
        own = {"AGENTIK_DRIVER": "auggie", "AGENTIK_SESSION_ID": "w1"}
        for payload in (None, [], ["session_id"], "session_id", 5, ("a", "b")):
            with self.subTest(payload=payload):
                self.assertEqual(contract_for_hook("auggie", payload, {}),
                                 Contract("auggie", None, None))
                self.assertEqual(contract_for_hook("auggie", payload, own),
                                 Contract("auggie", "w1", None))

    def test_invalid_fields_raise_naming_the_field(self):
        non_strings = [
            ("session_id", 5), ("session_id", ["a"]), ("conversation_id", {"x": 1}),
            ("conversationId", True),
        ]
        for field, value in non_strings:
            with self.subTest(host="auggie", field=field, value=value):
                with self.assertRaises(ContractError) as cm:
                    contract_for_hook("auggie", {field: value}, {})
                self.assertIn(field, str(cm.exception))
        bad_strings = [
            ("session_id", "../etc"), ("conversation_id", "a b"),
            ("conversationId", "x" * 129),
        ]
        for host in ("claude", "agy"):
            for field, value in bad_strings:
                with self.subTest(host=host, field=field, value=value):
                    with self.assertRaises(ContractError) as cm:
                        contract_for_hook(host, {field: value}, {})
                    self.assertIn(field, str(cm.exception))
                    self.assertNotIn(value, str(cm.exception))

    def test_non_dict_mapping_payloads_give_session_id(self):
        class CustomMapping(Mapping):
            def __init__(self, data):
                self._data = dict(data)

            def __getitem__(self, key):
                return self._data[key]

            def __iter__(self):
                return iter(self._data)

            def __len__(self):
                return len(self._data)

        table = [
            ("MappingProxyType session_id",
             types.MappingProxyType({"session_id": "p1"}), "p1"),
            ("MappingProxyType conversation_id",
             types.MappingProxyType({"conversation_id": "p2"}), "p2"),
            ("CustomMapping session_id",
             CustomMapping({"session_id": "p3"}), "p3"),
            ("CustomMapping conversationId",
             CustomMapping({"conversationId": "p4"}), "p4"),
        ]
        for name, payload, want in table:
            with self.subTest(name):
                self.assertNotIsInstance(payload, dict)
                self.assertEqual(contract_for_hook("auggie", payload, {}),
                                 Contract("auggie", want, None))

    def test_a_host_outside_the_drivers_raises(self):
        for host in ("Auggie", "unknown", "", None, "auggie "):
            with self.subTest(host=host):
                with self.assertRaises(ContractError):
                    contract_for_hook(host, {"session_id": "s"}, {})

    def test_an_invalid_role_of_the_own_driver_raises(self):
        with self.assertRaises(ContractError) as cm:
            contract_for_hook("auggie", {}, {"AGENTIK_DRIVER": "auggie", "AGENTIK_ROLE": "Worker"})
        self.assertIn("AGENTIK_ROLE", str(cm.exception))


class ApplyContractTest(unittest.TestCase):
    """R6: a new dict, the three variables replaced, the round trip over the product."""

    def test_the_round_trip_over_the_product(self):
        ids = ("s1", "0f8e7d6c-1b2a-4c3d-9e8f-7a6b5c4d3e2f", "a" * 128, None)
        for d in DRIVERS + (None,):
            for r in ROLES + (None,):
                for sid in ids:
                    c = Contract(d, sid, r)
                    with self.subTest(contract=c):
                        if d is None and r is not None:
                            with self.assertRaises(ContractError) as cm:
                                apply_contract(c, {})
                            self.assertIn("AGENTIK_ROLE", str(cm.exception))
                        else:
                            self.assertEqual(read_contract(apply_contract(c, {})), c)

    def test_only_the_three_variables_are_removed(self):
        env = {"AGENTIK_DRIVER": "claude", "AGENTIK_SESSION_ID": "old", "AGENTIK_ROLE": "driver",
               "AGENTIK_OTHER": "keep", "PATH": "/usr/bin", "CLAUDECODE": "1"}
        before = dict(env)
        out = apply_contract(Contract("auggie", None, "worker"), env)
        self.assertEqual(env, before)
        self.assertIsNot(out, env)
        self.assertEqual(out, {"AGENTIK_DRIVER": "auggie", "AGENTIK_ROLE": "worker",
                               "AGENTIK_OTHER": "keep", "PATH": "/usr/bin", "CLAUDECODE": "1"})
        self.assertEqual(apply_contract(Contract(None, None, None), env),
                         {"AGENTIK_OTHER": "keep", "PATH": "/usr/bin", "CLAUDECODE": "1"})

    def test_role_requires_explicit_driver(self):
        class UntouchedEnv(Mapping):
            def __getitem__(self, key):
                raise AssertionError("env read before role/driver check")

            def __iter__(self):
                raise AssertionError("env copied before role/driver check")

            def __len__(self):
                raise AssertionError("env inspected before role/driver check")

        for r in ROLES:
            for sid in (None, "s1"):
                with self.subTest("apply_contract", role=r, sid=sid):
                    with self.assertRaises(ContractError) as cm:
                        apply_contract(Contract(None, sid, r), UntouchedEnv())
                    self.assertIn("AGENTIK_ROLE", str(cm.exception))
        for bad in ("Worker", "driver ", "unknown"):
            with self.subTest("apply_contract invalid role with explicit driver", role=bad):
                with self.assertRaises(ContractError) as cm:
                    apply_contract(Contract("claude", None, bad), {})
                self.assertIn("AGENTIK_ROLE", str(cm.exception))
                self.assertNotIn(bad, str(cm.exception))
        read_cases = [
            ("no host vars", {"AGENTIK_ROLE": "worker"}),
            ("empty driver", {"AGENTIK_DRIVER": "", "AGENTIK_ROLE": "driver"}),
            ("claude session var", {"CLAUDE_CODE_SESSION_ID": "c1", "AGENTIK_ROLE": "worker"}),
            ("claude empty driver", {"AGENTIK_DRIVER": "", "CLAUDE_CODE_SESSION_ID": "c1",
                                     "AGENTIK_ROLE": "service"}),
            ("CLAUDECODE", {"CLAUDECODE": "1", "AGENTIK_ROLE": "worker"}),
            ("augment var", {"AUGMENT_SESSION_ID": "aug1", "AGENTIK_ROLE": "worker"}),
            ("auggie var", {"AUGGIE_SESSION_ID": "aug2", "AGENTIK_ROLE": "driver"}),
            ("agy conv var", {"ANTIGRAVITY_CONVERSATION_ID": "cv1", "AGENTIK_ROLE": "service"}),
            ("agy ls var", {"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:1", "AGENTIK_ROLE": "worker"}),
            ("two hosts", {"CLAUDECODE": "1", "AUGMENT_SESSION_ID": "aug1",
                           "AGENTIK_ROLE": "worker"}),
        ]
        for name, env in read_cases:
            with self.subTest("read_contract", case=name):
                with self.assertRaises(ContractError) as cm:
                    read_contract(env)
                self.assertIn("AGENTIK_ROLE", str(cm.exception))
        with self.subTest("contract_for_hook unchanged when AGENTIK_DRIVER unset"):
            self.assertEqual(
                contract_for_hook("auggie", {"session_id": "p1"}, {"AGENTIK_ROLE": "worker"}),
                Contract("auggie", "p1", None),
            )


class AuggieSessionHashTest(unittest.TestCase):
    """R3 (note 4): an Auggie session id outside the id rule is hashed, never refused."""

    HASH_COLON = "auggie-6783a31eabf68ccc0660f935c0826282bdd2241f3a80a9f2d10d59aea9ebb5d8"
    HASH_SEMI = "auggie-5719af18823567701f70e9f302f75d96e574215493286286a57b0a4959672283"

    def test_auggie_env_and_payload_ids_hash_outside_rule(self):
        surrogate = "a\ud800b"
        hash_surrogate = "auggie-" + hashlib.sha256(
            surrogate.encode("utf-8", "surrogatepass")
        ).hexdigest()
        pairs = [
            ("colon", "a:b", self.HASH_COLON),
            ("semicolon", "a;b", self.HASH_SEMI),
            ("dotdot", "../etc", "auggie-" + hashlib.sha256(b"../etc").hexdigest()),
            ("space", "a b", "auggie-" + hashlib.sha256(b"a b").hexdigest()),
            ("too long", "x" * 129, "auggie-" + hashlib.sha256(b"x" * 129).hexdigest()),
            ("surrogate", surrogate, hash_surrogate),
            ("valid unchanged", "aug_1.2-3", "aug_1.2-3"),
        ]
        self.assertNotEqual(self.HASH_COLON, self.HASH_SEMI)
        for name, raw, want in pairs:
            self.assertTrue(band.valid_conversation_id(want))
            with self.subTest("read_contract inferred AUGMENT", case=name):
                self.assertEqual(read_contract({"AUGMENT_SESSION_ID": raw}),
                                 Contract("auggie", want, None))
            with self.subTest("read_contract explicit AUGMENT", case=name):
                self.assertEqual(
                    read_contract({"AGENTIK_DRIVER": "auggie", "AUGMENT_SESSION_ID": raw}),
                    Contract("auggie", want, None),
                )
            with self.subTest("read_contract inferred AUGGIE", case=name):
                self.assertEqual(read_contract({"AUGGIE_SESSION_ID": raw}),
                                 Contract("auggie", want, None))
            with self.subTest("read_contract explicit AUGGIE", case=name):
                self.assertEqual(
                    read_contract({"AGENTIK_DRIVER": "auggie", "AUGGIE_SESSION_ID": raw}),
                    Contract("auggie", want, None),
                )
            with self.subTest("hook env AUGMENT", case=name):
                self.assertEqual(
                    contract_for_hook("auggie", {}, {"AGENTIK_DRIVER": "auggie",
                                                     "AUGMENT_SESSION_ID": raw}),
                    Contract("auggie", want, None),
                )
            with self.subTest("hook env AUGGIE", case=name):
                self.assertEqual(
                    contract_for_hook("auggie", {}, {"AGENTIK_DRIVER": "auggie",
                                                     "AUGGIE_SESSION_ID": raw}),
                    Contract("auggie", want, None),
                )
            for field in ("session_id", "conversation_id", "conversationId"):
                with self.subTest("hook payload", field=field, case=name):
                    self.assertEqual(contract_for_hook("auggie", {field: raw}, {}),
                                     Contract("auggie", want, None))

    def test_non_auggie_and_agentik_session_id_still_raise(self):
        cases = [
            ("AGENTIK_SESSION_ID explicit auggie",
             lambda: read_contract({"AGENTIK_DRIVER": "auggie", "AGENTIK_SESSION_ID": "a:b"}),
             "AGENTIK_SESSION_ID"),
            ("AGENTIK_SESSION_ID hook auggie",
             lambda: contract_for_hook("auggie", {}, {"AGENTIK_DRIVER": "auggie",
                                                      "AGENTIK_SESSION_ID": "a:b"}),
             "AGENTIK_SESSION_ID"),
            ("CLAUDE_CODE_SESSION_ID inferred",
             lambda: read_contract({"CLAUDE_CODE_SESSION_ID": "a:b"}),
             "CLAUDE_CODE_SESSION_ID"),
            ("CLAUDE_CODE_SESSION_ID explicit",
             lambda: read_contract({"AGENTIK_DRIVER": "claude", "CLAUDE_CODE_SESSION_ID": "a:b"}),
             "CLAUDE_CODE_SESSION_ID"),
            ("ANTIGRAVITY_CONVERSATION_ID inferred",
             lambda: read_contract({"ANTIGRAVITY_CONVERSATION_ID": "a:b"}),
             "ANTIGRAVITY_CONVERSATION_ID"),
            ("ANTIGRAVITY_CONVERSATION_ID explicit",
             lambda: read_contract({"AGENTIK_DRIVER": "agy", "ANTIGRAVITY_CONVERSATION_ID": "a:b"}),
             "ANTIGRAVITY_CONVERSATION_ID"),
            ("non-string AUGMENT_SESSION_ID",
             lambda: read_contract({"AGENTIK_DRIVER": "auggie", "AUGMENT_SESSION_ID": 7}),
             "AUGMENT_SESSION_ID"),
            ("non-string AUGGIE_SESSION_ID",
             lambda: read_contract({"AGENTIK_DRIVER": "auggie", "AUGGIE_SESSION_ID": ["a"]}),
             "AUGGIE_SESSION_ID"),
        ]
        for name, fn, want_var in cases:
            with self.subTest(name):
                with self.assertRaises(ContractError) as cm:
                    fn()
                self.assertIn(want_var, str(cm.exception))
                self.assertNotIn("a:b", str(cm.exception))

    def test_docstring_notes_hashed_id_is_not_auggies_own(self):
        doc = drivers.__doc__ or ""
        self.assertIn("hashed id", doc)
        self.assertIn("not Auggie's own id", doc)

    def test_none_copies_the_environment_at_call_time(self):
        with mock.patch.dict(os.environ, {"X_KEEP": "1", "AGENTIK_ROLE": "driver"}, clear=True):
            out = apply_contract(Contract("agy", "s2", None))
            self.assertEqual(out, {"X_KEEP": "1", "AGENTIK_DRIVER": "agy", "AGENTIK_SESSION_ID": "s2"})
            self.assertEqual(os.environ.get("AGENTIK_ROLE"), "driver")
            self.assertIsInstance(out, dict)


def owned(launcher, event):
    return {"type": "command", "command": "%s hook --host auggie %s" % (launcher, event),
            "timeout": 8000}


def foreign(cmd):
    return {"type": "command", "command": cmd, "timeout": 5}


class CompileAuggieTest(unittest.TestCase):
    """R7: the compiler keeps every foreign entry and owns only its five-token commands."""

    def compile_checked(self, doc, launcher=LAUNCHER):
        before = copy.deepcopy(doc)
        out = compile_auggie_settings(doc, launcher)
        self.assertEqual(doc, before)
        self.assertEqual(compile_auggie_settings(out, launcher), out)
        return out

    def test_the_literal_text_of_the_base(self):
        out = self.compile_checked(None)
        self.assertEqual(json.dumps(out, indent=2) + "\n", BASE_SYNC_TEXT)
        self.assertEqual(json.dumps(compile_auggie_settings({}, LAUNCHER), indent=2) + "\n",
                         BASE_SYNC_TEXT)

    def test_the_cases(self):
        lint = foreign("/opt/example/bin/lint-hook --fast")
        doc_foreign = {"model": "x", "hooks": {"Stop": [{"hooks": [lint]}],
                                               "PostToolUse": [{"matcher": "Bash", "hooks": [lint]}]}}
        mixed = {"hooks": {"Stop": [{"matcher": "m", "hooks": [owned("/old/agentik-harness", "Stop"),
                                                               lint]}]}}
        own_cmd = {"hooks": {"SessionStart": [
            {"command": "/old/bin/agentik-harness hook --host auggie SessionStart"},
            {"command": "/opt/example/bin/notify start"},
        ]}}
        not_dict = {"hooks": {"Stop": ["text", 3, None, {"hooks": ["raw", owned(OTHER, "Stop")]}]}}
        four = foreign("/x/agentik-harness hook --host auggie")
        six = foreign("/x/agentik-harness hook --host auggie Stop --extra")
        other_host = foreign("/x/agentik-harness hook --host claude Stop")
        unknown_event = foreign("/x/agentik-harness hook --host auggie PostToolUse")
        lookalike = {"hooks": {"Stop": [{"hooks": [four, six, other_host, unknown_event]}]}}
        other_key = {"hooks": {"PostToolUse": [{"hooks": [owned(OTHER, "PreToolUse")]}]}}
        empty_group = {"hooks": {"Stop": [{"hooks": []}]}}
        table = [
            ("foreign hooks kept", doc_foreign, {
                "model": "x",
                "Stop": [{"hooks": [lint]}],
                "PostToolUse": [{"matcher": "Bash", "hooks": [lint]}],
            }),
            ("a mixed group keeps its foreign entry", mixed,
             {"Stop": [{"matcher": "m", "hooks": [lint]}]}),
            ("a group with its own command", own_cmd,
             {"SessionStart": [{"command": "/opt/example/bin/notify start"}]}),
            ("items that are not dicts", not_dict,
             {"Stop": ["text", 3, None, {"hooks": ["raw"]}]}),
            ("four, six tokens, another host, an unknown event", lookalike,
             {"Stop": [{"hooks": [four, six, other_host, unknown_event]}]}),
            ("an owned entry under another key", other_key, {"PostToolUse": []}),
            ("an empty group is kept", empty_group, {"Stop": [{"hooks": []}]}),
        ]
        for name, doc, kept in table:
            with self.subTest(name):
                out = self.compile_checked(doc)
                hooks = out["hooks"]
                for key, value in out.items():
                    if key != "hooks":
                        self.assertEqual(value, kept[key])
                for ev in AUGGIE_EVENTS:
                    group = {"hooks": [owned(LAUNCHER, ev)]}
                    if ev in ("PreToolUse", "PostToolUse"):
                        group = {"matcher": ".*", "hooks": group["hooks"]}
                    want = list(kept.get(ev, [])) + [group]
                    self.assertEqual(hooks[ev], want)
                for key in hooks:
                    if key not in AUGGIE_EVENTS:
                        self.assertEqual(hooks[key], kept[key])
                self.assertEqual(list(hooks)[:len(doc["hooks"])], list(doc["hooks"]))

    def test_the_entry_under_the_old_prompt_event_goes(self):
        """Auggie never runs `UserPromptSubmit`, which an older `sync` registered."""
        old, new = "UserPromptSubmit", "PromptSubmit"
        mine = owned("/old/agentik-harness", old)
        lint, note = foreign("/opt/example/bin/lint-hook"), foreign("/opt/example/bin/note")
        table = [
            ("the older sync's own group", {old: [{"hooks": [mine]}]}, None, []),
            ("the entry as a group's own command", {old: [mine]}, None, []),
            ("the new command under the old key", {old: [{"hooks": [owned(OTHER, new)]}]}, None, []),
            ("the old command under the new key", {new: [{"hooks": [mine]}]}, None, []),
            ("under both keys", {old: [{"hooks": [mine]}], new: [{"hooks": [owned(OTHER, new)]}]},
             None, []),
            ("beside foreign entries, in order",
             {old: [{"hooks": [lint]}, {"matcher": "m", "hooks": [note, mine, lint]}, "text"]},
             [{"hooks": [lint]}, {"matcher": "m", "hooks": [note, lint]}, "text"], []),
            ("foreign entries alone", {old: [{"hooks": [note]}, {"hooks": [lint]}]},
             [{"hooks": [note]}, {"hooks": [lint]}], []),
            ("foreign entries under the new name", {new: [{"hooks": [note]}, {"hooks": [lint, mine]}]},
             None, [{"hooks": [note]}, {"hooks": [lint]}]),
            ("an empty list that stood there", {old: []}, [], []),
            ("an empty group that stood there", {old: [{"hooks": [mine]}, {"hooks": []}]},
             [{"hooks": []}], []),
        ]
        for name, hooks, kept, before in table:
            with self.subTest(name):
                out = self.compile_checked({"hooks": dict(hooks, Stop=[{"hooks": [lint]}])})["hooks"]
                self.assertEqual(out.get(old), kept)
                self.assertEqual(old in out, kept is not None)
                self.assertEqual(out[new], before + [{"hooks": [owned(LAUNCHER, new)]}])
                self.assertEqual(out["Stop"][0], {"hooks": [lint]})

    def test_a_launcher_change_leaves_only_the_new_entries(self):
        first = self.compile_checked({"hooks": {"Stop": [{"hooks": [foreign("/opt/example/x")]}]}})
        second = self.compile_checked(first, OTHER)
        text = json.dumps(second)
        self.assertNotIn(LAUNCHER, text)
        self.assertEqual(text.count(OTHER), 5)
        self.assertEqual(second["hooks"]["Stop"][0], {"hooks": [foreign("/opt/example/x")]})
        self.assertEqual(second, compile_auggie_settings(
            {"hooks": {"Stop": [{"hooks": [foreign("/opt/example/x")]}]}}, OTHER))

    def test_status_line_forms(self):
        table = [
            ("owned string", "/opt/example/bin/agentik-harness statusline", False),
            ("owned string, bare name", "agentik-harness statusline --host auggie", False),
            ("owned dict", {"type": "command", "command": "/x/agentik-harness statusline"}, False),
            ("foreign string", "/opt/example/bin/my-line agentik-harness", True),
            ("foreign dict", {"type": "command", "command": "/opt/example/bin/my-line"}, True),
            ("dict with no command", {"type": "command"}, True),
            ("dict with a list command", {"command": ["/x/agentik-harness"]}, True),
            ("a number", 7, True),
            ("an empty string", "", True),
            ("a name ending in it", "/x/not-agentik-harness", True),
        ]
        for name, value, kept in table:
            with self.subTest(name):
                out = self.compile_checked({"statusLine": value, "theme": "dark"})
                self.assertEqual(out["theme"], "dark")
                if kept:
                    self.assertEqual(out["statusLine"], value)
                else:
                    self.assertNotIn("statusLine", out)

    def test_owned_lookalike_table_kept_in_place(self):
        lookalikes = [
            ("token 1 mixed case", "/x/Agentik-Harness hook --host auggie Stop"),
            ("token 1 .sh suffix", "/x/agentik-harness.sh hook --host auggie Stop"),
            ("token 2 upper", "/x/agentik-harness HOOK --host auggie Stop"),
            ("token 2 title", "/x/agentik-harness Hook --host auggie Stop"),
            ("token 2 plural", "/x/agentik-harness hooks --host auggie Stop"),
            ("token 3 upper", "/x/agentik-harness hook --HOST auggie Stop"),
            ("token 3 title", "/x/agentik-harness hook --Host auggie Stop"),
            ("token 3 typo", "/x/agentik-harness hook --hots auggie Stop"),
            ("token 3 short", "/x/agentik-harness hook -h auggie Stop"),
            ("token 3 suffix", "/x/agentik-harness hook --hostx auggie Stop"),
            ("token 4 title", "/x/agentik-harness hook --host Auggie Stop"),
            ("token 4 upper", "/x/agentik-harness hook --host AUGGIE Stop"),
            ("token 4 claude", "/x/agentik-harness hook --host claude Stop"),
            ("token 4 typo", "/x/agentik-harness hook --host augie Stop"),
            ("token 5 Stop.", "/x/agentik-harness hook --host auggie Stop."),
        ]
        for ev in AUGGIE_EVENTS:
            lookalikes.append(("token 5 lower " + ev,
                               "/x/agentik-harness hook --host auggie " + ev.lower()))
            lookalikes.append(("token 5 upper " + ev,
                               "/x/agentik-harness hook --host auggie " + ev.upper()))
        for name, cmd in lookalikes:
            entry = foreign(cmd)
            with self.subTest(name, placement="AUGGIE_EVENTS"):
                doc = {"hooks": {"Stop": [{"hooks": [entry]}]}}
                out = self.compile_checked(doc)
                self.assertEqual(out["hooks"]["Stop"][0], {"hooks": [entry]})
            with self.subTest(name, placement="foreign event"):
                doc = {"hooks": {"SessionEnd": [{"hooks": [entry]}]}}
                out = self.compile_checked(doc)
                self.assertEqual(out["hooks"]["SessionEnd"], [{"hooks": [entry]}])
            with self.subTest(name, placement="group command"):
                doc = {"hooks": {"Stop": [{"command": cmd}],
                                 "SessionEnd": [{"command": cmd}]}}
                out = self.compile_checked(doc)
                self.assertEqual(out["hooks"]["Stop"][0], {"command": cmd})
                self.assertEqual(out["hooks"]["SessionEnd"], [{"command": cmd}])

    def test_status_line_case_variants_kept(self):
        table = [
            ("mixed-case string", "/x/Agentik-Harness statusline"),
            ("upper-case string", "/x/AGENTIK-HARNESS statusline"),
            ("mixed-case bare", "Agentik-Harness statusline"),
            ("upper-case bare", "AGENTIK-HARNESS statusline"),
            ("mixed-case dict", {"type": "command", "command": "/x/Agentik-Harness statusline"}),
            ("upper-case dict", {"type": "command", "command": "/x/AGENTIK-HARNESS statusline"}),
        ]
        for name, value in table:
            with self.subTest(name):
                out = self.compile_checked({"statusLine": value})
                self.assertEqual(out["statusLine"], value)

    def test_value_errors(self):
        docs = [
            ("doc a list", []), ("doc a string", "{}"), ("hooks a list", {"hooks": []}),
            ("hooks null", {"hooks": None}), ("event a dict", {"hooks": {"Stop": {"hooks": []}}}),
            ("foreign event a string", {"hooks": {"Custom": "x"}}),
        ]
        for name, doc in docs:
            with self.subTest(name):
                before = copy.deepcopy(doc)
                with self.assertRaises(ValueError):
                    compile_auggie_settings(doc, LAUNCHER)
                self.assertEqual(doc, before)
        launchers = [
            "agentik-harness", "bin/agentik-harness", "~/bin/agentik-harness",
            "/opt/my dir/agentik-harness", "/opt/$HOME/agentik-harness", "/opt/x;y/agentik-harness",
            "/opt/../bin/agentik-harness", "/opt/bin/agentik", "/opt/bin/agentik-harness2",
            "/opt/bin/agentik-harness/", "/opt/\u0430/agentik-harness", "/opt/bin/agentik-harness\n",
            "", None, 5,
        ]
        for launcher in launchers:
            with self.subTest(launcher=launcher):
                with self.assertRaises(ValueError):
                    compile_auggie_settings(None, launcher)
        for launcher in ("/a/agentik-harness", "/opt/x_1.2+3-4/agentik-harness", "/a/./agentik-harness"):
            with self.subTest(launcher=launcher):
                self.assertIn(launcher, json.dumps(compile_auggie_settings(None, launcher)))


class DeepDocumentTest(unittest.TestCase):
    """R12 (review 1's B1): the compiler reads any document the base `sync` writes, and a document
    its JSON copy cannot take raises ValueError, never RecursionError or TypeError."""

    def test_a_foreign_key_nested_900_deep_is_kept_equal(self):
        depth = 900
        text = '{"hooks": {}, "deep": ' + "[" * depth + "]" * depth + "}"
        doc = json.loads(text)
        out = compile_auggie_settings(doc, LAUNCHER)
        self.assertEqual(json.dumps(out["deep"]), json.dumps(doc["deep"]))
        self.assertEqual(json.dumps(doc), json.dumps(json.loads(text)))
        self.assertEqual(sorted(out["hooks"]), sorted(AUGGIE_EVENTS))
        self.assertEqual(list(out), ["hooks", "deep"])

    def test_values_json_cannot_hold_raise_value_error(self):
        too_deep = []
        for _ in range(100000):
            too_deep = [too_deep]
        circular = []
        circular.append(circular)
        table = [
            ("an object", {"x": object()}),
            ("a set", {"x": {1, 2}}),
            ("bytes", {"x": b"raw"}),
            ("a circular list", {"x": circular}),
            ("too deep for the copy", {"x": too_deep}),
            ("under a hook entry", {"hooks": {"Stop": [{"hooks": [{"command": object()}]}]}}),
        ]
        for name, doc in table:
            with self.subTest(name):
                with self.assertRaises(ValueError) as cm:
                    compile_auggie_settings(doc, LAUNCHER)
                self.assertNotIsInstance(cm.exception, RecursionError)

    def test_depth_bound_holds_across_python_releases(self):
        limit = drivers._MAX_DOC_DEPTH
        inner_ok = []
        for _ in range(limit - 2):
            inner_ok = [inner_ok]
        ok_doc = {"hooks": {}, "deep": inner_ok}
        out = compile_auggie_settings(ok_doc, LAUNCHER)
        self.assertEqual(json.dumps(out["deep"]), json.dumps(ok_doc["deep"]))

        over_doc = {"hooks": {}, "deep": [inner_ok]}
        with self.assertRaises(ValueError) as cm:
            compile_auggie_settings(over_doc, LAUNCHER)
        self.assertNotIsInstance(cm.exception, RecursionError)


class SourceTest(unittest.TestCase):
    """R1 and R8, read from the module's source."""

    STDLIB = {"collections", "hashlib", "json", "os", "re"}

    def setUp(self):
        self.text = SOURCE.read_text(encoding="utf-8")
        self.tree = ast.parse(self.text)

    def test_imports_are_standard_library(self):
        names = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                names.add(node.module.split(".")[0])
        self.assertTrue(names <= self.STDLIB, names - self.STDLIB)
        self.assertNotIn("agentik_runner", self.text)

    def test_nothing_runs_at_import(self):
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                continue
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute):
                    self.assertNotIn(sub.attr, ("environ", "getenv", "system", "popen"))
                if isinstance(sub, ast.Name):
                    self.assertNotIn(sub.id, ("open", "subprocess"))

    def test_no_main_text_no_em_dash_plain_mode(self):
        self.assertNotIn("__main__", self.text)
        self.assertNotIn(EM_DASH, self.text)
        self.assertNotIn(EM_DASH, Path(__file__).read_text(encoding="utf-8"))
        self.assertFalse(os.access(str(SOURCE), os.X_OK))

    def test_the_docstring_states_the_limits(self):
        doc = ast.get_docstring(self.tree) or ""
        for phrase in ("any process", "no authentication", "136", "person", "gatesconfirm"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, doc)


if __name__ == "__main__":
    unittest.main()
