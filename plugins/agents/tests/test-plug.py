#!/usr/bin/python3
"""tests/test-plug.py: the plug's reads (packet ak7-plug-agents, the plug contract §3 to §7).

Every run is in a temp HOME with the XDG_* folders under it and no AGENTROUTE_*, CLAUDE_LOCAL_*
or LOCALRIG_* variable but those a case names. Every run of the plugin's launcher is under a
sandbox that denies the network, so no probe leaves this machine and none reaches loopback
either; the doctor's own connections are also recorded in-process by a stub. Tests 19 to 23
alone (row ak7b-router-note) let loopback through, to ports this test binds and closes or its
own listener. Stdlib, 3.9.
"""
import importlib.util
import io
import json
import os
import re
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
from _timing import scaled  # noqa: E402
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LIB = os.path.join(REPO, "plugin", "lib")
A = os.path.join(REPO, "plugin", "bin", "agentik-agents")
SANDBOX = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
# row ak7b-router-note: loopback alone, so a closed port is refused, not denied
LOOPBACK = ["/usr/bin/sandbox-exec", "-p", '(version 1)(allow default)(deny network*)'
            '(allow network-outbound (remote ip "localhost:*"))']
PIN = "2b81b47"                  # the row's pin: the router's check as it gated before the row
DESCRIBE_KEYS = {"schema", "ok", "tool", "version", "summary", "repo", "plugin", "needs", "verbs",
                 "reads"}
SETTING_KEYS = {"key", "value", "default", "type", "choices", "summary", "source", "change", "live",
                "values"}
TYPES = {"string", "integer", "number", "boolean", "list", "path", "secret"}
VERBS = ["local", "status", "rig", "route", "doctor", "describe", "install-cli"]
WORD = "zebrafog-quill"          # a made-up credential: it must appear nowhere in an answer
R6 = {
    "route.listen": "The loopback address the router listens on.",
    "route.upstream": "Where the router sends a request for a Claude model, its headers untouched.",
    "route.local_url": "The backend a `local/default` request is sent to.",
    "route.local_model": "The model a `local/default` request runs on.",
    "route.local_default_effort": "The effort a local request gets when it names none.",
    "route.local_max_effort": "The highest effort a local request may ask for.",
    "route.local_max_tokens": "The most output tokens a local request may ask for.",
    "route.local_concurrency": "How many local requests run at once; the rest wait their turn.",
    "route.timeout_s": "The seconds the router waits on a backend before it gives up.",
    "route.log": "The file the router writes one line a request to: sizes and names, never content.",
    "backends.default.url": "Where this backend answers.",
    "backends.default.model": "The model this backend serves when a request names none.",
}


def read(name):
    with open(os.path.join(LIB, name), encoding="utf-8") as handle:
        return handle.read()


def sandbox_applies():
    try:
        return subprocess.run(SANDBOX + ["/usr/bin/true"], capture_output=True,
                              timeout=30).returncode == 0
    except OSError:
        return False


SANDBOXED = sandbox_applies()


def load_plug():
    spec = importlib.util.spec_from_file_location("agents_plug_under_test",
                                                  os.path.join(LIB, "agents_plug.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Plug(unittest.TestCase):

    def setUp(self):
        if not SANDBOXED:
            self.skipTest("sandbox-exec cannot deny the network here; the reads stay unrun")
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="agents-plug-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.home = os.path.join(self.t, "home")
        os.makedirs(self.home)
        self.cache = os.path.join(self.home, ".cache")
        self.config = os.path.join(self.home, ".config")
        self.backends = os.path.join(self.config, "agentik", "agents", "route", "backends.json")

    def env(self, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "TERM": "dumb",
               "XDG_CONFIG_HOME": self.config, "XDG_CACHE_HOME": self.cache,
               "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
               "XDG_DATA_HOME": os.path.join(self.home, ".local", "share")}
        env.update(extra)
        return env

    def run_a(self, *argv, **extra):
        start, before = time.monotonic(), self.child_cpu()
        run = subprocess.run(SANDBOX + [A, *argv], cwd=self.t, env=self.env(**extra),
                             capture_output=True, timeout=60)
        run.seconds, run.cpu = time.monotonic() - start, self.child_cpu() - before
        return run

    @staticmethod
    def child_cpu():
        used = resource.getrusage(resource.RUSAGE_CHILDREN)
        return used.ru_utime + used.ru_stime

    def answer(self, run, code=0):
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        self.assertNotIn(b"\x1b", run.stdout)
        self.assertTrue(run.stdout.endswith(b"\n") and run.stdout.count(b"\n") == 1,
                        run.stdout[-200:])
        return json.loads(run.stdout.decode("utf-8"))

    def snapshot(self):
        keep = os.path.join(self.cache, "agentik") + os.sep
        seen = {}
        for here, _, files in os.walk(self.home):
            for name in files:
                path = os.path.join(here, name)
                if path.startswith(keep):
                    continue
                with open(path, "rb") as handle:
                    seen[os.path.relpath(path, self.home)] = handle.read()
        return seen

    def unchanged(self, before):
        self.assertEqual(sorted(self.snapshot()), sorted(before))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(os.path.join(self.home, "Library")),
                         "a read made HOME/Library")

    def write_backends(self, text):
        os.makedirs(os.path.dirname(self.backends), exist_ok=True)
        with open(self.backends, "w", encoding="utf-8") as handle:
            handle.write(text)

    def config_read(self, *argv, **extra):
        return self.answer(self.run_a("describe", "config", "--json", *argv, **extra))

    @staticmethod
    def by_key(doc):
        return {s["key"]: s for s in doc["settings"]}

    # 1
    def test_1_describe(self):
        before = self.snapshot()
        cold = self.run_a("describe", "--json")      # this home's cache is empty: it compiles
        self.answer(cold)
        self.assertLess(cold.cpu, 1.0)
        run = self.run_a("describe", "--json")
        doc = self.answer(run)
        self.assertEqual(run.stdout, cold.stdout)
        self.assertLess(run.seconds, scaled(1.0))
        self.assertTrue(DESCRIBE_KEYS <= set(doc), sorted(DESCRIBE_KEYS - set(doc)))
        self.assertEqual(list(doc)[:2], ["schema", "ok"])
        self.assertEqual((doc["schema"], doc["ok"], doc["tool"]), ("agentik.describe/1", True, "agents"))
        with open(os.path.join(REPO, "plugin", ".claude-plugin", "plugin.json")) as handle:
            self.assertEqual(doc["version"], json.load(handle)["version"])
        self.assertLess(len(doc["summary"]), 80)
        self.assertEqual(doc["plugin"], "agents@agentik")
        self.assertEqual([n["name"] for n in doc["needs"]], ["claude", "python3"])
        self.assertEqual([n["optional"] for n in doc["needs"]], [True, False])
        self.assertEqual([v["name"] for v in doc["verbs"]], VERBS)
        self.assertFalse(any(v["top"] for v in doc["verbs"]))
        helped = subprocess.run([A, "--help"], env=self.env(), capture_output=True, text=True).stdout
        for verb in doc["verbs"]:
            line = re.search(r"(?m)^  %s\b.*$(\n {20,}.*$)*" % re.escape(verb["name"]), helped)
            self.assertIsNotNone(line, verb["name"])
            right = " ".join(line.group(0).split())
            self.assertTrue(right.endswith(verb["summary"]), (right, verb["summary"]))
        self.assertEqual([(r["kind"], r["name"], r["argv"]) for r in doc["reads"]],
                         [("config", "settings", ["describe", "config", "--json"]),
                          ("doctor", "doctor", ["doctor", "--json"]),
                          ("status", "sessions", ["status", "--json"])])
        for argv in (("describe",), ("describe", "nosuch", "--json")):
            run = self.run_a(*argv)
            self.assertEqual(run.returncode, 2, argv)
            self.assertEqual(run.stdout, b"")
        self.assertIn(b"describe --json", self.run_a("describe").stderr)
        self.unchanged(before)

    # 2
    def test_2_config(self):
        before = self.snapshot()
        doc = self.config_read()
        self.assertEqual((doc["schema"], doc["ok"], doc["tool"]), ("agentik.config/1", True, "agents"))
        names = [layer["name"] for layer in doc["layers"]]
        # al6: the API lane's file is a fourth layer, `user`; under this temp HOME the lane reads
        # no account, so it has no path and its six keys show their defaults
        self.assertEqual(names, ["default", "rig", "env", "user"])
        self.assertEqual([layer["present"] for layer in doc["layers"]], [True, False, False, False])
        self.assertEqual(doc["layers"][1]["path"], self.backends)
        self.assertEqual(doc["warnings"], [])
        keys = [s["key"] for s in doc["settings"]]
        self.assertEqual(len(keys), len(set(keys)))
        for s in doc["settings"]:
            self.assertEqual(set(s), SETTING_KEYS, s["key"])
            self.assertRegex(s["key"], r"^[a-z0-9_-]+(\.[a-z0-9_-]+)+$")
            if s["key"].startswith("api."):
                self.assertIn(s["key"][4:], ("enabled", "max_fanout_usd", "max_day_usd",
                                             "console_limit_usd", "proxy", "ca_file",
                                             "write_repos", "max_month_usd",
                                             "check_wall_sec", "check_memory_mb", "opus_model"))   # al21 R9
            self.assertIn(s["type"], TYPES, s["key"])
            self.assertEqual(s["source"], {"layer": "default", "path": None, "line": None}, s["key"])
            self.assertTrue(all(v["layer"] in names for v in s["values"]), s["key"])
            self.assertEqual(set(s["change"]), {"kind", "command", "path", "block", "note"})
            self.assertIs(s["live"], False)
            self.assertTrue(s["summary"].endswith(".") and len(s["summary"]) < 100, s["key"])
            self.assertEqual(s["summary"].count(". "), 0, s["key"])
            self.assertFalse(s["summary"].startswith("This setting"), s["key"])
            if s["default"] is not None:
                self.assertEqual(s["value"], s["default"], s["key"])
        by = self.by_key(doc)
        held = int(re.search(r'env_num\("LOCAL_MAX_TOKENS", "(\d+)"\)', read("agentroute")).group(1))
        self.assertEqual(by["route.local_max_tokens"]["value"], held)
        self.assertEqual(by["route.local_max_tokens"]["default"], held)
        self.assertIs(type(by["route.local_max_tokens"]["value"]), int)
        for key, summary in R6.items():
            self.assertEqual(by[key]["summary"], summary, key)
        self.assertEqual(by["route.local_auth"]["type"], "secret")
        self.assertIsNone(by["route.local_auth"]["value"])
        self.assertIs(by["route.local_strip_token_reminder"]["value"], True)
        self.assertEqual(by["route.local_models"]["value"], [])
        self.assertIs(type(by["route.timeout_s"]["value"]), float)
        self.assertNotIn("$HOME", by["rig.flash_gguf"]["default"])
        self.assertTrue(by["rig.flash_gguf"]["default"].startswith(self.home + "/"))
        self.assertEqual(by["backends.default.url"]["value"], by["route.local_url"]["value"])
        change = by["rig.llama_port"]["change"]
        self.assertEqual((change["kind"], change["command"]),
                         ("launch", "LOCALRIG_LLAMA_PORT=VALUE agentik agents rig up llama"))
        change = by["backends.default.url"]["change"]
        self.assertEqual(change["kind"], "command")
        self.assertTrue(change["command"].startswith("agentik agents rig "), change)
        self.unchanged(before)

    # 3
    def test_3_env(self):
        before = self.snapshot()
        doc = self.config_read(AGENTROUTE_LOCAL_MAX_TOKENS="4096", AGENTROUTE_LOCAL_AUTH=WORD)
        self.assertTrue(doc["layers"][2]["present"])
        s = self.by_key(doc)["route.local_max_tokens"]
        self.assertEqual(s["value"], 4096)
        self.assertEqual(s["source"], {"layer": "env", "path": None, "line": None})
        self.assertEqual([v["layer"] for v in s["values"]], ["default", "env"])
        self.assertEqual(s["change"]["kind"], "launch")
        self.assertTrue(s["change"]["command"].startswith("AGENTROUTE_LOCAL_MAX_TOKENS=VALUE "))
        self.assertIs(s["live"], False)
        by = self.by_key(doc)
        self.assertEqual(by["route.local_auth"]["value"], "(set)")
        self.assertEqual(by["backends.default.auth"]["value"], "(set)")
        run = self.run_a("describe", "config", "--json", AGENTROUTE_LOCAL_AUTH=WORD)
        self.assertNotIn(WORD.encode(), run.stdout + run.stderr)
        self.unchanged(before)

    # 4
    def test_4_backends(self):
        self.write_backends(json.dumps({"tortoise": {"url": "http://127.0.0.1:9911/",
                                                     "model": "slowpoke"}}))
        before = self.snapshot()
        doc = self.config_read()
        self.assertEqual(doc["layers"][1], {"name": "rig", "path": self.backends, "present": True,
                                            "travels": False})
        by = self.by_key(doc)
        self.assertEqual(by["backends.tortoise.url"]["value"], "http://127.0.0.1:9911")
        self.assertEqual(by["backends.tortoise.model"]["value"], "slowpoke")
        self.assertIs(by["backends.tortoise.fold_system"]["value"], False)
        self.assertIsNone(by["backends.tortoise.auth"]["value"])
        self.assertEqual(by["backends.tortoise.url"]["source"],
                         {"layer": "rig", "path": self.backends, "line": None})
        self.assertIn("backends.default.url", by)
        doc = self.config_read(AGENTROUTE_BACKENDS=json.dumps({"hare": {"url": "http://127.0.0.1:9922"}}))
        by = self.by_key(doc)
        self.assertNotIn("backends.tortoise.url", by)
        self.assertEqual(by["backends.hare.url"]["value"], "http://127.0.0.1:9922")
        self.assertEqual(by["backends.hare.url"]["source"], {"layer": "env", "path": None, "line": None})
        self.unchanged(before)

    # 5
    def test_5_every_variable_both_ways(self):
        before = self.snapshot()
        keys = set(self.by_key(self.config_read()))
        route = set(re.findall(r'\benv(?:_num)?\("([A-Z0-9_]+)"', read("agentroute"))) - {"BACKENDS"}
        local = set(re.findall(r'(?m)^[A-Za-z_]+="?\$\{(CLAUDE_LOCAL_[A-Z0-9_]+):-',
                               read("claude-local")))
        rig = set(re.findall(r"\$\{(LOCALRIG_[A-Z0-9_]+):-", read("localrig")))
        self.assertEqual(local, {"CLAUDE_LOCAL_SUBAGENT", "CLAUDE_LOCAL_EXPLORE"})
        for group, names, cut in (("route", route, ""), ("local", local, "CLAUDE_LOCAL_"),
                                  ("rig", rig, "LOCALRIG_")):
            want = {"%s.%s" % (group, n[len(cut):].lower()) for n in names}
            have = {k for k in keys if k.startswith(group + ".")}
            self.assertTrue(want, group)
            self.assertEqual(have, want, group)
        self.unchanged(before)

    # 6
    def test_6_keyed_and_unreadable(self):
        before = self.snapshot()
        doc = self.config_read("route.listen")
        self.assertEqual([s["key"] for s in doc["settings"]], ["route.listen"])
        self.assertEqual(len(doc["layers"]), 4)
        self.assertEqual(self.config_read("nosuch")["settings"], [])
        self.unchanged(before)
        self.write_backends("{not json")
        before = self.snapshot()
        doc = self.config_read()
        self.assertIs(doc["ok"], True)
        self.assertEqual(doc["warnings"], [{"key": None, "reason": "unreadable", "value": None,
                                            "path": self.backends, "line": None}])
        self.assertIs(doc["layers"][1]["present"], True)
        by = self.by_key(doc)
        self.assertEqual(by["backends.default.url"]["value"], by["route.local_url"]["value"])
        self.unchanged(before)

    # 7
    def test_7_route_check_json(self):
        argv = SANDBOX + [sys.executable, os.path.join(LIB, "agentroute"), "--check"]
        text = subprocess.run(argv, env=self.env(), capture_output=True, timeout=60)
        run = subprocess.run(argv + ["--json"], env=self.env(), capture_output=True, timeout=60)
        doc = self.answer(run, text.returncode)
        self.assertEqual(set(doc), {"ok", "rows"})
        self.assertIs(doc["ok"], text.returncode == 0)
        rows = {r["what"].strip(): r for r in doc["rows"]}
        self.assertEqual(rows["router"]["state"], "fail")
        self.assertTrue(all(set(r) == {"state", "what", "detail"} for r in doc["rows"]))

    # 8
    def test_8_doctor_json(self):
        self.run_a("doctor", "--json")       # the first compiles; the second is timed
        run = self.run_a("doctor", "--json")
        self.assertLess(run.seconds, scaled(3.0))
        doc = self.answer(run)
        self.assertEqual((doc["schema"], doc["ok"], doc["tool"], doc["failed"]),
                         ("agentik.doctor/1", True, "agents", 0))
        names = [c["name"] for c in doc["checks"]]
        self.assertEqual([c["status"] for c in doc["checks"] if c["name"] == "lane"], ["note"])
        self.assertNotIn("router", names)
        self.assertNotIn("upstream", names)
        self.assertEqual(doc["warned"], sum(c["status"] == "warn" for c in doc["checks"]))
        for c in doc["checks"]:
            self.assertEqual(set(c), {"name", "status", "detail", "remedy"})
            self.assertIn(c["status"], ("ok", "note", "warn", "fail", "unknown"))
        self.assertEqual({c["name"]: c["remedy"] for c in doc["checks"]}["agentik-agents"],
                         "/agents:install-cli")
        # packet ia1-new-machine R3: the four old names are not wanted; one whose link stands on
        # PATH is a note, a person's own file of that name is not named
        old = ("agentroute", "claude-agents", "claude-local", "localrig")
        self.assertFalse([n for n in names if n in old], names)
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        os.symlink("/usr/bin/true", os.path.join(bin_dir, "agentroute"))
        with open(os.path.join(bin_dir, "localrig"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n")
        os.chmod(os.path.join(bin_dir, "localrig"), 0o755)
        doc = self.answer(self.run_a("doctor", "--json", PATH=bin_dir + ":/usr/bin:/bin"))
        rows = [c for c in doc["checks"] if c["name"] in old]
        self.assertEqual(rows, [{"name": "agentroute", "status": "note", "remedy": None,
                                 "detail": "%s (an old name's link, until 2026-12-31)"
                                 % os.path.join(bin_dir, "agentroute")}])
        # the stub: the doctor read in-process, every connection and child recorded
        plug, off, children = load_plug(), [], []

        def connect(sock, address):
            if not str(address[0]).startswith("127.") and address[0] not in ("::1", "localhost"):
                off.append(address)
            raise ConnectionRefusedError(address)

        real_run = subprocess.run

        def run_child(argv, *a, **k):
            children.append(argv)
            return real_run(argv, *a, **k)

        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch.object(socket.socket, "connect", connect), \
                mock.patch.object(socket.socket, "connect_ex", lambda s, a: connect(s, a)), \
                mock.patch.object(subprocess, "run", run_child):
            self.assertEqual(plug.main(["0.0.0-test", "doctor", "--json"], out=out), 0)
        self.assertEqual(off, [])
        self.assertFalse([c for c in children if any("agentroute" in str(w) for w in c)], children)
        self.assertEqual(json.loads(out.getvalue())["failed"], 0)
        # with a backends file the lane is set up: the router's rows, its fail a fail, exit 1
        self.write_backends(json.dumps({"tortoise": {"url": "http://127.0.0.1:9911"}}))
        doc = self.answer(self.run_a("doctor", "--json"), 1)
        status = {c["name"]: c["status"] for c in doc["checks"]}
        self.assertEqual(status["router"], "fail")
        self.assertIn("upstream", status)
        self.assertNotIn("lane", status)
        self.assertEqual(doc["failed"], sum(c["status"] == "fail" for c in doc["checks"]))

    # 9
    def test_9_doctor_text(self):
        run = self.run_a("doctor")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        out = run.stdout.decode()
        self.assertIn("no local lane is set up here", out)
        self.assertNotIn("FAIL", out)
        self.assertNotIn("NOT ON PATH", out)
        self.write_backends(json.dumps({"tortoise": {"url": "http://127.0.0.1:9911"}}))
        run2 = self.run_a("doctor")
        self.assertEqual(run2.returncode, 1, run2.stderr)
        out2 = run2.stdout.decode()
        self.assertRegex(out2, r"(?m)^  [x✗] router\b")
        self.assertRegex(out2, r"(?m)^  ! backend tortoise\b")

    # 10
    def test_10_status(self):
        before = self.snapshot()
        empty = os.path.join(self.t, "sessions")
        os.makedirs(empty)
        # R1: the object stays as the pin prints it (indented), so it is read whole, not as a line
        run = self.run_a("status", "--json", CLAUDE_AGENTS_SESSIONS_DIR=empty)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(b"\x1b", run.stdout)
        doc = json.loads(run.stdout.decode("utf-8"))
        self.assertEqual(list(doc)[:2], ["schema", "ok"])
        self.assertEqual((doc["schema"], doc["ok"]), ("agentik.agents.sessions/1", True))
        self.assertEqual(list(doc)[2:], ["generated", "since_min", "agents"])
        # packet ia1-new-machine R4: no sessions folder is an empty table, exit 0, one line
        run = self.run_a("status", "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout.decode("utf-8"))["agents"], [])
        self.assertEqual(run.stderr, b"no rows: they come from the session plugin, and none of its "
                         b"sessions has run here\n")
        # a sessions folder that exists and cannot be read stays an error
        held = os.path.join(self.t, "not-a-folder")
        with open(held, "w", encoding="utf-8") as handle:
            handle.write("x\n")
        run = self.run_a("status", "--json", CLAUDE_AGENTS_SESSIONS_DIR=held)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(run.stdout, b"")
        self.assertEqual(len(run.stderr.decode().splitlines()), 1, run.stderr)
        self.assertIn(b"cannot read the sessions dir", run.stderr)
        self.unchanged(before)

    def strict(self, run, code=0):
        """answer(), and the object is strict JSON: no NaN or Infinity."""
        doc = self.answer(run, code)

        def refuse(word):
            raise AssertionError("not JSON: %s in %r" % (word, run.stdout[:200]))
        json.loads(run.stdout.decode("utf-8"), parse_constant=refuse)
        return doc

    def tree(self):
        """A copy of plugin/ under the temp dir, to break one file of it."""
        copy = os.path.join(self.t, "plugin")
        shutil.copytree(os.path.join(REPO, "plugin"), copy, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        return copy

    # review 1, R1-F1: no input a read takes ends in a traceback, an empty stdout or a word
    # that is not JSON; each answer is one object, ok true where the router goes on
    def test_11_no_traceback(self):
        deep = "[" * 1000
        cases = [({}, deep), ({"AGENTROUTE_BACKENDS": deep}, None),
                 ({"AGENTROUTE_BACKENDS": '{"x": {"model": NaN}}'}, None),
                 ({"AGENTROUTE_BACKENDS": '{"x": {"model": 1e400}}'}, None),
                 ({"AGENTROUTE_PING_AFTER_S": "nan"}, None),
                 ({"AGENTROUTE_TIMEOUT_S": "-inf"}, None),
                 ({"LOCALRIG_LLAMA_PORT": "²"}, None)]
        for extra, text in cases:
            with self.subTest(extra=sorted(extra), file=bool(text)):
                if os.path.exists(self.backends):
                    os.remove(self.backends)
                if text:
                    self.write_backends(text)
                doc = self.strict(self.run_a("describe", "config", "--json", **extra))
                self.assertIs(doc["ok"], True)
                if text or extra.get("AGENTROUTE_BACKENDS") == deep:
                    self.assertEqual([w["reason"] for w in doc["warnings"]], ["unreadable"])
                    self.assertIn("backends.default.url", self.by_key(doc))
                d_run = self.run_a("doctor", "--json", **extra)
                self.assertIn(d_run.returncode, (0, 1, 3), d_run.stdout + d_run.stderr)
                self.strict(d_run, d_run.returncode)
        if os.path.exists(self.backends):
            os.remove(self.backends)
        by =self.by_key(self.strict(self.run_a("describe", "config", "--json",
                                                AGENTROUTE_PING_AFTER_S="nan",
                                                LOCALRIG_LLAMA_PORT="²")))
        self.assertEqual(by["route.ping_after_s"]["value"], "nan")
        self.assertEqual(by["rig.llama_port"]["value"], "²")
        # a config folder the reads cannot look into: the router's file is no path here
        locked = os.path.join(self.config, "agentik")
        os.makedirs(os.path.join(locked, "agents"), exist_ok=True)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        doc = self.strict(self.run_a("describe", "config", "--json"))
        self.assertEqual(doc["layers"][1], {"name": "rig", "path": None, "present": False,
                                            "travels": False})
        self.assertIsNone(self.by_key(doc)["route.backends_file"]["value"])
        d_run = self.run_a("doctor", "--json")
        self.assertIn(d_run.returncode, (0, 1, 3), d_run.stdout + d_run.stderr)
        self.strict(d_run, d_run.returncode)
        os.chmod(locked, 0o700)
        # any other fault inside a read: the contract's §2 answer, exit 2, never a traceback
        plug = load_plug()
        for argv, schema in ((["describe", "--json"], "describe"),
                             (["describe", "config", "--json"], "config"),
                             (["doctor", "--json"], "doctor")):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(plug, "describe", side_effect=RecursionError("made-up")), \
                    mock.patch.object(plug, "config", side_effect=AttributeError("made-up")), \
                    mock.patch.object(plug, "doctor", side_effect=LookupError("made-up")):
                self.assertEqual(plug.main(["0.0.0-test"] + argv, out=out, err=err), 2)
            doc = json.loads(out.getvalue())
            self.assertEqual((doc["schema"], doc["ok"], doc["tool"], doc["error"]["code"]),
                             ("agentik.%s/1" % schema, False, "agents", "unreadable"))
            self.assertEqual(out.getvalue().count("\n"), 1)
        with mock.patch.object(plug, "lane_set_up", side_effect=OSError("made-up")):
            self.assertEqual(plug.main(["0.0.0-test", "lane"], out=io.StringIO()), 3)
        # review 1, N6: the plug gone, or dying before it answers: the dispatcher answers §2
        copy = self.tree()
        script = os.path.join(copy, "lib", "agents_plug.py")
        with open(script, encoding="utf-8") as handle:
            body = handle.read()
        for broken in (None, 'raise RuntimeError("made-up")\n' + body):
            if broken is None:
                os.remove(script)
            else:
                with open(script, "w", encoding="utf-8") as handle:
                    handle.write(broken)
            for argv, schema in ((["describe", "--json"], "describe"),
                                 (["describe", "config", "--json", "route.log"], "config"),
                                 (["doctor", "--json"], "doctor")):
                with self.subTest(broken=broken is not None, argv=argv):
                    run = subprocess.run(SANDBOX + [os.path.join(copy, "lib", "agentik-agents")]
                                         + argv, cwd=self.t, env=self.env(), capture_output=True,
                                         timeout=60)
                    doc = self.strict(run, 2)
                    self.assertEqual((doc["schema"], doc["ok"], doc["error"]["code"]),
                                     ("agentik.%s/1" % schema, False, "unreadable"))
        # a malformed argv stays the usage on stderr, exit 2, nothing on stdout
        run = self.run_a("describe", "--bogus")
        self.assertEqual((run.returncode, run.stdout), (2, b""))
        self.assertIn(b"usage:", run.stderr)

    # review 1, N5: a plug that dies is no answer, so the text doctor asks the router as at the
    # pin; only the plug's own "no" is the one line
    def test_12_doctor_text_dead_plug(self):
        copy = self.tree()
        script = os.path.join(copy, "lib", "agents_plug.py")
        with open(script, encoding="utf-8") as handle:
            body = handle.read()
        with open(script, "w", encoding="utf-8") as handle:
            handle.write('raise RuntimeError("made-up")\n' + body)
        run = subprocess.run(SANDBOX + [os.path.join(copy, "lib", "agentik-agents"), "doctor"],
                             cwd=self.t, env=self.env(AGENTROUTE_LISTEN="127.0.0.1:9"),
                             capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = run.stdout.decode()
        self.assertNotIn("no local lane is set up here", out)
        self.assertRegex(out, r"(?m)^      x router\b")
        plug = load_plug()
        for up, word, code in ((True, "yes", 0), (False, "no", 1)):
            out = io.StringIO()
            with mock.patch.object(plug, "lane_set_up", return_value=up):
                self.assertEqual(plug.main(["0.0.0-test", "lane"], out=out), code)
            self.assertEqual(out.getvalue(), word + "\n")

    # review 1, R1-F2: a key whose value moves with a variable, its own or one its value is
    # computed from, reads source env with an env row last; its default never moves
    def test_13_derived(self):
        before = self.snapshot()
        base = self.by_key(self.config_read())
        names = set(re.findall(r'\benv(?:_num)?\("([A-Z0-9_]+)"', read("agentroute"))) - {"BACKENDS"}
        names = {"AGENTROUTE_" + n for n in names}
        for script in ("claude-local", "localrig"):
            names |= set(re.findall(r"\$\{((?:CLAUDE_LOCAL|LOCALRIG|AGENTIK)_[A-Z0-9_]+)",
                                    read(script)))
        self.assertIn("AGENTIK_AGENTS_SECRETS", names)
        moved = set()
        for var in sorted(names):
            plain = [s for k, s in base.items() if s["change"]["command"]
                     and s["change"]["command"].startswith(var + "=")]
            was = plain[0]["value"] if plain else None
            value = ("off" if isinstance(was, bool) else "7" if isinstance(was, (int, float))
                     else "/srv/made-up/v")
            doc = self.config_read(**{var: value})
            for key, s in self.by_key(doc).items():
                if key not in base or s["value"] == base[key]["value"]:
                    continue
                with self.subTest(var=var, key=key):
                    moved.add(key)
                    self.assertEqual(s["source"], {"layer": "env", "path": None, "line": None})
                    self.assertEqual(s["values"][-1], {"layer": "env", "value": s["value"]})
                    self.assertEqual(s["default"], base[key]["default"])
                    self.assertIs(doc["layers"][2]["present"], True)
        self.assertTrue({"route.log", "rig.secrets_file", "backends.default.url"} <= moved, moved)
        s = self.by_key(self.config_read("route.log", AGENTROUTE_STATE_DIR="/srv/made-up/state"))
        s = s["route.log"]
        self.assertEqual(s["value"], "/srv/made-up/state/requests.jsonl")
        self.assertEqual([v["layer"] for v in s["values"]], ["default", "env"])
        s = self.by_key(self.config_read("rig.secrets_file", AGENTIK_AGENTS_SECRETS="/srv/sec"))
        s = s["rig.secrets_file"]
        self.assertEqual(s["value"], "/srv/sec/local-backends.sops.yaml")
        self.assertEqual(s["default"], os.path.join(self.config, "agentik", "agents", "secrets",
                                                    "local-backends.sops.yaml"))
        self.unchanged(before)

    # review 1, R1-F3: backends.default.*'s line names a backend, and the line runs as printed
    def test_14_default_line_runs(self):
        self.write_backends(json.dumps({"tortoise": {"url": "http://127.0.0.1:9911",
                                                     "model": "slowpoke"}}))
        by = self.by_key(self.config_read())
        lines = {by["backends.default.%s" % f]["change"]["command"]
                 for f in ("url", "model", "auth", "fold_system")}
        self.assertEqual(lines, {"agentik agents rig default BACKEND"})
        change = by["backends.default.url"]["change"]
        self.assertEqual(change["kind"], "command")
        self.assertIn("backend's name", change["note"])
        self.assertNotIn("VALUE", change["command"])
        words = change["command"].replace("BACKEND", "tortoise").split()
        self.assertEqual(words[:2], ["agentik", "agents"])
        run = self.run_a(*words[2:])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        by = self.by_key(self.config_read())
        self.assertEqual(by["backends.default.url"]["value"], "http://127.0.0.1:9911")
        self.assertEqual(by["backends.default.model"]["value"], "slowpoke")
        self.assertEqual(by["backends.default.url"]["source"]["layer"], "rig")

    # review 2, R2-F1: a non-finite number at any depth of a field is its text, and the read
    # stays one strict object, ok true
    def test_15_nested_non_finite(self):
        deep = "[" * 900 + "NaN" + "]" * 900
        self.write_backends('{"x":{"url":"http://127.0.0.1:9","model":[NaN, 1],"auth":"%s",'
                            '"fold_system":%s}}' % (WORD, deep))
        before = self.snapshot()
        run = self.run_a("describe", "config", "--json")
        doc = self.strict(run)
        self.assertIs(doc["ok"], True)
        self.assertEqual(doc["warnings"], [])
        by = self.by_key(doc)
        self.assertEqual(by["backends.x.model"]["value"], ["nan", 1])
        self.assertEqual(by["backends.x.url"]["value"], "http://127.0.0.1:9")
        self.assertNotIn(WORD.encode(), run.stdout + run.stderr)
        run = self.run_a("describe", "config", "--json", "backends.x.model",
                         AGENTROUTE_BACKENDS='{"x":{"model":{"a":Infinity,"b":[-Infinity]}}}')
        doc = self.strict(run)
        self.assertEqual(doc["settings"][0]["value"], {"a": "inf", "b": ["-inf"]})
        plug = load_plug()
        self.assertEqual(plug.plain((float("nan"), {"k": [float("inf")]})), ["nan", {"k": ["inf"]}])
        self.unchanged(before)

    # review 2, R2-F2: every key is a dotted path of [a-z0-9_-] segments; a backend whose name
    # is not is left out with one warning that names it
    def test_16_backend_name_alphabet(self):
        segment = re.compile(r"[a-z0-9_-]+\Z")
        names = {"Big Name": {}, "": {}, "a.b": {}, "ok-1_x": {}}
        for where in ("file", "env"):
            with self.subTest(where=where):
                extra = {}
                if where == "file":
                    self.write_backends(json.dumps(names))
                else:
                    extra = {"AGENTROUTE_BACKENDS": json.dumps(names)}
                doc = self.config_read(**extra)
                for s in doc["settings"]:
                    self.assertTrue(all(segment.match(p) for p in s["key"].split(".")), s["key"])
                by = self.by_key(doc)
                self.assertIn("backends.ok-1_x.url", by)
                warned = sorted(w["key"] for w in doc["warnings"])
                self.assertEqual(warned, ["backends.", "backends.Big Name", "backends.a.b"])
                for w in doc["warnings"]:
                    self.assertEqual(w["reason"], "unknown")
                    self.assertEqual(w["path"], self.backends if where == "file" else None)
                    self.assertIsNone(w["line"])

    # review 2, R2-F3: while AGENTROUTE_BACKENDS is set the rig's file is not read, so every
    # backends.* key's line is that variable's launch line, the rig's line nowhere
    def test_17_backends_from_env_launch_line(self):
        self.write_backends(json.dumps({"x": {"url": "http://127.0.0.1:7", "model": "mx"}}))
        line = "AGENTROUTE_BACKENDS=VALUE agentik agents local"
        for value in ('{"default":{"url":"http://127.0.0.1:3"},"hare":{}}', '{"hare":{}}', "["):
            with self.subTest(value=value):
                doc = self.config_read(AGENTROUTE_BACKENDS=value)
                keys = [s for s in doc["settings"] if s["key"].startswith("backends.")]
                self.assertIn("backends.default.url", [s["key"] for s in keys])
                self.assertNotIn("backends.x.url", [s["key"] for s in keys])
                for s in keys:
                    self.assertEqual(s["change"]["kind"], "launch", s["key"])
                    self.assertEqual(s["change"]["command"], line, s["key"])
                    self.assertIsNone(s["change"]["path"])
                    self.assertIsNone(s["change"]["block"])
        by = self.by_key(self.config_read())
        self.assertEqual(by["backends.default.url"]["change"]["command"],
                         "agentik agents rig default BACKEND")
        self.assertEqual(by["backends.x.url"]["change"]["command"], "agentik agents rig up x")

    # review 2, R2-F4: a field the file leaves out and the router fills takes the source and the
    # rows of what fills it, never the file's
    def test_18_filled_field_source(self):
        self.write_backends(json.dumps({"x": {"model": "mx"}, "y": {"url": "http://127.0.0.1:9"}}))
        rig = {"layer": "rig", "path": self.backends, "line": None}
        by = self.by_key(self.config_read(AGENTROUTE_LOCAL_URL="http://127.0.0.1:7",
                                          AGENTROUTE_LOCAL_MODEL="made-up-model"))
        for key, value in (("backends.x.url", "http://127.0.0.1:7"),
                           ("backends.y.model", "made-up-model")):
            with self.subTest(key=key):
                s = by[key]
                self.assertEqual(s["value"], value)
                self.assertEqual(s["source"], {"layer": "env", "path": None, "line": None})
                self.assertEqual(s["values"][-1], {"layer": "env", "value": value})
                self.assertNotIn("rig", [v["layer"] for v in s["values"]])
        self.assertEqual(by["backends.x.model"]["source"], rig)
        self.assertEqual(by["backends.y.url"]["source"], rig)
        by = self.by_key(self.config_read())
        for key in ("backends.x.url", "backends.x.auth", "backends.x.fold_system",
                    "backends.y.model"):
            with self.subTest(key=key, env=False):
                self.assertEqual(by[key]["source"]["layer"], "default")
                self.assertNotIn("rig", [v["layer"] for v in by[key]["values"]])
        self.assertEqual(by["backends.x.model"]["values"][-1]["layer"], "rig")

    # row ak7b-router-note: a lane set up whose router nothing answers on is a note in both
    # doctors; the router's own check gates as before. Each run below is under a sandbox that
    # lets loopback through and nothing else; every address it asks is a loopback port bound
    # and closed here, so nothing listens on it (or a listener of this test's own)
    def free_port(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def set_up_lane(self, listen=None):
        """The lane set up by a backends file in the made-up home; the router's address and the
        upstream are free loopback ports (the router reads its address from a variable only)."""
        self.write_backends(json.dumps({"default": {
            "url": "http://127.0.0.1:%d" % self.free_port(), "model": "made-up-model"}}))
        self.listen = listen or "127.0.0.1:%d" % self.free_port()
        return {"AGENTROUTE_LISTEN": self.listen,
                "AGENTROUTE_UPSTREAM": "http://127.0.0.1:%d" % self.free_port()}

    def run_loop(self, argv, **extra):
        return subprocess.run(LOOPBACK + argv, cwd=self.t, env=self.env(**extra),
                              capture_output=True, timeout=60)

    def answering(self, status):
        """A listener on a loopback port that answers every request with `status`."""
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(status)
                self.send_header("content-length", "0")
                self.end_headers()
            do_GET = do_HEAD

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return "127.0.0.1:%d" % srv.server_address[1]

    @staticmethod
    def lane_block(out):
        return out.split("  Local lane:\n", 1)[1].split("\n\n", 1)[0].splitlines()

    @staticmethod
    def fails_counted(block):
        counted = [ln for ln in block if re.match(r"^      \d+ ok  \d+ warn  \d+ FAIL", ln)]
        return int(re.search(r"(\d+) FAIL", counted[-1]).group(1))

    # acceptance 1
    def test_19_router_not_started_json(self):
        doc = self.answer(self.run_loop([A, "doctor", "--json"], **self.set_up_lane()), 1)
        rows = [c for c in doc["checks"] if c["name"] == "router"]
        self.assertEqual([c["status"] for c in rows], ["note"], rows)
        self.assertEqual(rows[0]["detail"], "the local lane is set up here and its router is not "
                         "started: nothing answers at http://%s; `agentik agents local` starts it"
                         % self.listen)
        self.assertIsNone(rows[0]["remedy"])
        self.assertEqual(doc["failed"], sum(c["status"] == "fail" for c in doc["checks"]))
        names = [c["name"] for c in doc["checks"]]
        self.assertIn("upstream", names)
        self.assertIn("backend default", names)
        for c in doc["checks"]:
            self.assertEqual(set(c), {"name", "status", "detail", "remedy"})

    # acceptance 2
    def test_20_router_not_started_text(self):
        run = self.run_loop([A, "doctor"], **self.set_up_lane())
        self.assertEqual(run.returncode, 1, run.stderr)
        out = run.stdout.decode()
        self.assertIn("the local lane is set up here and its router is not", out)
        self.assertRegex(out, r"(?m)^  [.\u00b7] router\b")
        self.assertRegex(out, r"(?m)^  [x\u2717] upstream\b")

    # acceptance 3
    def test_21_router_answers_500(self):
        extra = self.set_up_lane(self.answering(500))
        doc = self.answer(self.run_loop([A, "doctor", "--json"], **extra), 1)
        self.assertEqual([c["status"] for c in doc["checks"] if c["name"] == "router"], ["fail"])
        run = self.run_loop([A, "doctor"], **extra)
        self.assertEqual(run.returncode, 1, run.stderr)
        out = run.stdout.decode()
        self.assertRegex(out, r"(?m)^  [x\u2717] router +http://%s answered 500$" % re.escape(self.listen))
        doc = self.answer(self.run_loop([sys.executable, os.path.join(LIB, "agentroute"),
                                         "--check", "--json"], **extra), 1)
        self.assertTrue(all(set(r) == {"state", "what", "detail"} for r in doc["rows"]))

    # acceptance 4
    def test_22_route_check_gates_as_at_the_pin(self):
        extra = self.set_up_lane()
        route = [sys.executable, "-I", os.path.join(LIB, "agentroute"), "--check"]
        doc = self.answer(self.run_loop(route + ["--json"], **extra), 1)
        self.assertIs(doc["ok"], False)
        marked = [r for r in doc["rows"] if "not_started" in r]
        self.assertEqual([(r["what"], r["state"], r["not_started"]) for r in marked],
                         [("router", "fail", True)])
        now = self.run_loop(route, **extra)
        self.assertEqual(now.returncode, 1)
        self.assertRegex(now.stdout.decode(), r"(?m)^  [x\u2717] router +http://%s not answering"
                         % re.escape(self.listen))

    # acceptance 5
    def test_23_no_lane_note_unchanged(self):
        doc = self.answer(self.run_loop([A, "doctor", "--json"]))
        self.assertEqual([(c["name"], c["status"], c["detail"], c["remedy"]) for c in doc["checks"]
                          if c["status"] == "note" and c["name"] in ("lane", "router")],
                         [("lane", "note", "no local lane is set up here, so the router, the "
                           "upstream and the backends were not asked", None)])
        out = self.run_loop([A, "doctor"]).stdout.decode()
        self.assertIn("no local lane is set up here, so the router,", out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
