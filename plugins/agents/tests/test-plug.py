#!/usr/bin/python3
"""tests/test-plug.py: the plug's reads (packet ak7-plug-agents, the plug contract §3 to §7).

Every run is in a temp HOME with the XDG_* folders under it and no AGENTROUTE_*, CLAUDE_LOCAL_*
or LOCALRIG_* variable but those a case names. Every run of the plugin's launcher is under a
sandbox that denies the network, so no probe leaves this machine and none reaches loopback
either; the doctor's own connections are also recorded in-process by a stub. Tests 19 to 23
alone (row ak7b-router-note) let loopback through, to ports this test binds and closes or its
own listener. Every run of the launcher, and of the router, is started with AGENTIK_PYTHON a
shim of the test's own that hands the temp home in as the account's (R15), so no read sees a home
fault; test 25 alone runs without it. Stdlib, 3.9.
"""
import importlib.util
import io
import json
import os
import pwd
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
    "route.timeout_s": "The seconds the router waits on a backend before it gives up.",
    "route.log": "The file the router writes one line a request to: sizes and names, never content.",
}
# R22: the four harness limit variables govern nothing under the provider table (R7), so
# describe config lists them no more than it lists AGENTROUTE_BACKENDS
HARNESS_LIMITS = ("AGENTROUTE_LOCAL_MAX_TOKENS", "AGENTROUTE_LOCAL_CONCURRENCY",
                  "AGENTROUTE_LOCAL_DEFAULT_EFFORT", "AGENTROUTE_LOCAL_MAX_EFFORT")
HARNESS_LIMIT_KEYS = tuple("route." + n[len("AGENTROUTE_"):].lower() for n in HARNESS_LIMITS)
# R7: the keys of what is no longer read; describe config lists none of them
RETIRED_KEYS = ("route.local_url", "route.local_model", "route.local_auth", "route.backends_file",
                "backends.default.url", "backends.default.model", "backends.default.auth",
                "backends.default.fold_system")


def read(name):
    with open(os.path.join(LIB, name), encoding="utf-8") as handle:
        return handle.read()


def sandbox_applies():
    try:
        return subprocess.run(SANDBOX + ["/usr/bin/true"], capture_output=True,
                              timeout=scaled(30)).returncode == 0
    except OSError:
        return False


SANDBOXED = sandbox_applies()


def load_plug():
    spec = importlib.util.spec_from_file_location("agents_plug_under_test",
                                                  os.path.join(LIB, "agents_plug.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# R15: the user file is found by apilane.paths.account alone; a whole process is handed its roots
# by this wrapper (argv: the account's home, the interpreter its children run, the script, its
# args): the places paths.account names, under the given home, and sys.executable that
# interpreter, so the doctor's router check is handed the same roots. No variable or flag of the
# production code exists for it.
ROOTS_CORE = (
    "import os, runpy, sys",
    "home, python, script = sys.argv[1:4]",
    "sys.path.insert(0, os.path.dirname(script))",
    "from apilane import paths",
    "folder = os.path.join(home, '.config', 'agentik', 'agents')",
    "paths.account = lambda env=None: paths.Roots(home, os.path.join(folder, 'config.yaml'),"
    " os.path.join(home, '.local', 'state', 'agentik-agents', 'api'),"
    " os.path.join(folder, 'secrets', 'anthropic-api-key.sops.yaml'))",
    "sys.executable = python")
ROOTS_RUN = ("sys.argv = sys.argv[3:]", "runpy.run_path(script, run_name='__main__')")
ROOTS_WRAPPER = "\n".join(ROOTS_CORE + ROOTS_RUN)
# The interpreter a test's whole run is started with (AGENTIK_PYTHON, the launchers' own
# variable): /usr/bin/python3 with the wrapper before the script; `-c` and `-m` run unwrapped.
ROOTS_SHIM = """#!/bin/sh
flags=
while [ $# -gt 0 ]; do
	case $1 in
	-c|-m) exec /usr/bin/python3 $flags "$@" ;;
	-X|-W) flags="$flags $1 $2"; shift 2 ;;
	-*) flags="$flags $1"; shift ;;
	*) break ;;
	esac
done
exec /usr/bin/python3 $flags '%s' '%s' "$0" "$@"
"""
# For R9 the wrapper also records, at exit, the apilane modules imported and every attempt to
# start a child process, on stderr's last line.
R9_WRAPPER = "\n".join(ROOTS_CORE + (
    "import atexit, json, subprocess",
    "children = []",
    "def held(name):",
    "    def f(*a, **k):",
    "        children.append(name)",
    "        raise OSError('a child process: ' + name)",
    "    return f",
    "subprocess.Popen._execute_child = held('subprocess')",
    "for n in ('fork', 'system', 'posix_spawn', 'posix_spawnp', 'execv', 'execve', 'execvp', 'execvpe'):",
    "    if hasattr(os, n): setattr(os, n, held(n))",
    "atexit.register(lambda: sys.stderr.write('\\nR9 ' + json.dumps({'apilane': sorted(m for m in sys.modules"
    " if m == 'apilane' or m.startswith('apilane.')), 'children': children}) + '\\n'))")
    + ROOTS_RUN)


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
        # R15: the user file in the temp home's own place, which the wrapper hands in as the
        # account's; the wrapper and its shim sit outside the home, so a read's snapshot holds
        self.user = os.path.join(self.config, "agentik", "agents", "config.yaml")
        shim_dir = os.path.join(self.t, "roots")
        os.makedirs(shim_dir)
        wrapper = os.path.join(shim_dir, "roots.py")
        with open(wrapper, "w", encoding="utf-8") as handle:
            handle.write(ROOTS_WRAPPER + "\n")
        self.shim = os.path.join(shim_dir, "python3")
        with open(self.shim, "w", encoding="utf-8") as handle:
            handle.write(ROOTS_SHIM % (wrapper, self.home))
        os.chmod(self.shim, 0o755)

    def env(self, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "TERM": "dumb",
               "XDG_CONFIG_HOME": self.config, "XDG_CACHE_HOME": self.cache,
               "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
               "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
               "AGENTIK_PYTHON": self.shim}
        env.update(extra)
        return env

    def write_user(self, text):
        os.makedirs(os.path.dirname(self.user), exist_ok=True)
        with open(self.user, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_a(self, *argv, **extra):
        start, before = time.monotonic(), self.child_cpu()
        run = subprocess.run(SANDBOX + [A, *argv], cwd=self.t, env=self.env(**extra),
                             capture_output=True, timeout=scaled(60))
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

    # R9: describe config lists the provider table in one cold process that imports no module of
    # the job runner but its parser, its paths and the types table the parser reads its Opus
    # versions from, starts no child, and touches neither sops nor the network (the sandbox
    # denies it, as for every other read here)
    def test_24_r9_providers_cold(self):
        self.write_user("providers:\n"
                        "  alpha:\n    kind: endpoint\n    url: http://someone:pw-made-up@127.0.0.1:9/x\n"
                        "    model: made-up-one\n    credential_env: T_MADE_UP_KEY\n"
                        "    headers_env:\n      X-Made-Up: T_MADE_UP_HEADER\n    max_output_tokens: 64\n"
                        "    context_tokens: 4096\n"
                        "  beta:\n    kind: anthropic\n    models:\n      review: made-up-two\n"
                        "local_default: alpha\n")
        fake = os.path.join(self.t, "fakesops")
        os.makedirs(fake)
        marker = os.path.join(self.t, "sops-ran")
        with open(os.path.join(fake, "sops"), "w") as handle:
            handle.write("#!/bin/sh\ntouch '%s'\nexit 0\n" % marker)
        os.chmod(os.path.join(fake, "sops"), 0o755)
        env = self.env(PATH=fake + ":/usr/bin:/bin", T_MADE_UP_KEY=WORD, T_MADE_UP_HEADER=WORD + "-h")
        run = subprocess.run(SANDBOX + [sys.executable, "-c", R9_WRAPPER, self.home, sys.executable,
                                        os.path.join(LIB, "agents_plug.py"), "0.0.0-test",
                                        "describe", "config", "--json"],
                             cwd=self.t, env=env, capture_output=True, timeout=scaled(60))
        self.assertEqual(run.returncode, 0, run.stderr[-400:])
        doc = json.loads(run.stdout.decode("utf-8"))
        by = self.by_key(doc)
        self.assertEqual(by["providers.alpha.url"]["value"], "http://127.0.0.1:9/x")
        self.assertEqual(by["providers.alpha.credential_env"]["value"], "T_MADE_UP_KEY")
        self.assertEqual(by["providers.beta.kind"]["value"], "anthropic")
        self.assertEqual(by["route.local_default"]["value"], "alpha")
        for leak in (WORD.encode(), b"pw-made-up"):
            self.assertNotIn(leak, run.stdout + run.stderr)
        r9 = json.loads(run.stderr.decode("utf-8").rsplit("\nR9 ", 1)[1])
        self.assertEqual(r9["apilane"], ["apilane", "apilane.config", "apilane.paths",
                                        "apilane.types"])
        self.assertEqual(r9["children"], [])
        self.assertFalse(os.path.exists(marker), "sops ran")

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
        # R7: the rig's backends file is no layer; al6: the user file is the `user` layer, here
        # the temp home's, which the wrapper hands in as the account's (R15), and absent, so its
        # keys show their defaults
        self.assertEqual(names, ["default", "env", "user"])
        self.assertEqual([layer["present"] for layer in doc["layers"]], [True, False, False])
        self.assertEqual(doc["layers"][2]["path"], self.user)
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
        # R22: the harness's limit variables are no row; a route variable's default is still
        # the script's own, read from it
        held = float(re.search(r'env_num\("TIMEOUT_S", "(\d+)", float\)', read("route_config.py")).group(1))
        self.assertEqual(by["route.timeout_s"]["value"], held)
        self.assertEqual(by["route.timeout_s"]["default"], held)
        for key in HARNESS_LIMIT_KEYS:
            self.assertNotIn(key, by)
        for key, summary in R6.items():
            self.assertEqual(by[key]["summary"], summary, key)
        for key in RETIRED_KEYS:
            self.assertNotIn(key, by)
        self.assertIs(by["route.local_strip_token_reminder"]["value"], True)
        self.assertEqual(by["route.local_models"]["value"], [])
        self.assertIs(type(by["route.timeout_s"]["value"]), float)
        self.assertNotIn("$HOME", by["rig.flash_gguf"]["default"])
        self.assertTrue(by["rig.flash_gguf"]["default"].startswith(self.home + "/"))
        change = by["rig.llama_port"]["change"]
        self.assertEqual((change["kind"], change["command"]),
                         ("launch", "LOCALRIG_LLAMA_PORT=VALUE agentik agents rig up llama"))
        # R4: local_default is the user file's key, changed by hand there
        self.assertIsNone(by["route.local_default"]["value"])
        change = by["route.local_default"]["change"]
        self.assertEqual((change["kind"], change["command"], change["path"], change["block"]),
                         ("file", None, self.user, "providers"))
        self.unchanged(before)

    # 3
    def test_3_env(self):
        before = self.snapshot()
        # R22: the variable here is the router's timeout, since the harness's limit variables
        # are no row
        doc = self.config_read(AGENTROUTE_TIMEOUT_S="4096", AGENTROUTE_LOCAL_AUTH=WORD)
        self.assertEqual(doc["layers"][1]["name"], "env")       # R7: the rig layer is gone
        self.assertTrue(doc["layers"][1]["present"])
        s = self.by_key(doc)["route.timeout_s"]
        self.assertEqual(s["value"], 4096)
        self.assertEqual(s["source"], {"layer": "env", "path": None, "line": None})
        self.assertEqual([v["layer"] for v in s["values"]], ["default", "env"])
        self.assertEqual(s["change"]["kind"], "launch")
        self.assertTrue(s["change"]["command"].startswith("AGENTROUTE_TIMEOUT_S=VALUE "))
        self.assertIs(s["live"], False)
        by = self.by_key(doc)
        # R7: AGENTROUTE_LOCAL_AUTH is not read, so no key shows it, set or not
        self.assertNotIn("route.local_auth", by)
        self.assertNotIn("backends.default.auth", by)
        run = self.run_a("describe", "config", "--json", AGENTROUTE_LOCAL_AUTH=WORD)
        self.assertNotIn(WORD.encode(), run.stdout + run.stderr)
        self.unchanged(before)

    def test_upstream_config_never_echoes_refused_login_or_query(self):
        for url in ("http://user:" + WORD + "@localhost", "https://localhost/?q=" + WORD):
            with self.subTest(url=url):
                doc = self.config_read("route.upstream", AGENTROUTE_UPSTREAM=url)
                self.assertNotIn(WORD, json.dumps(doc))
                self.assertIsNone(self.by_key(doc)["route.upstream"]["value"])

    def test_upstream_config_shows_a_valid_address(self):
        url = "https://upstream.example:8443"
        doc = self.config_read("route.upstream", AGENTROUTE_UPSTREAM=url)
        self.assertEqual(self.by_key(doc)["route.upstream"]["value"], url)

    def test_closed_stdout_closes_substitute(self):
        plug = load_plug()
        sink = io.StringIO()
        with mock.patch.object(plug.sys, "stdout", None), \
                mock.patch.object(plug, "open", return_value=sink, create=True), \
                mock.patch.object(plug, "lane_set_up", return_value=True):
            self.assertEqual(plug.main(["0.0.0-test", "lane"], err=io.StringIO()), 0)
        self.assertTrue(sink.closed)

    # 5
    def test_5_every_variable_both_ways(self):
        before = self.snapshot()
        by = self.by_key(self.config_read())
        keys = set(by)
        self.assertEqual(by["route.local_default"]["change"]["kind"], "file")
        route = (set(re.findall(r'\benv(?:_num)?\("([A-Z0-9_]+)"', read("route_config.py"))) - {"BACKENDS"}
                 - {n[len("AGENTROUTE_"):] for n in HARNESS_LIMITS})        # R22
        variables = [line.split("\t")[0] for line in read("local-settings.tsv").splitlines()]
        self.assertEqual(len(variables), len(set(variables)))
        local = {v for v in variables if v.startswith("CLAUDE_LOCAL_")}
        rig = {v for v in variables if v.startswith("LOCALRIG_")}
        self.assertEqual(rig, {"LOCALRIG_" + k for k in (
            "OLLAMA_URL", "Q8_TAG", "Q8_BLOB", "LLAMA_PORT", "FLASH_GGUF", "FLASH_MMPROJ",
            "SECRETS_FILE", "UNSLOTH_PORT", "MLX_TAG", "LLAMA_CTX", "LLAMA_SLOTS",
            "LLAMA_CACHE_RAM", "LLAMA_THINK_BUDGET", "FLASH_CTX", "FLASH_SLOTS",
            "UNSLOTH_MODEL", "UNSLOTH_VARIANT")})
        self.assertEqual(local, {"CLAUDE_LOCAL_SUBAGENT", "CLAUDE_LOCAL_EXPLORE"})
        # review-b-agents-2 note 1: a launcher that reads a setting of these two families outside
        # the table would show in no report, so every read of one in plugin/lib and plugin/bin is
        # a row of the table; the debug switch CLAUDE_LOCAL_NO_PREFLIGHT is the one name beside it
        reads = set()
        for folder in (LIB, os.path.dirname(A)):
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if not os.path.isfile(path) or name == "local-settings.tsv":
                    continue
                with open(path, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
                reads |= set(re.findall(r"\$\{?((?:LOCALRIG|CLAUDE_LOCAL)_[A-Z0-9_]+)", text))
                reads |= set(re.findall(r"""environ(?:\.get\(|\[)\s*["']((?:LOCALRIG|CLAUDE_LOCAL)_[A-Z0-9_]+)""",
                                        text))
        self.assertIn("CLAUDE_LOCAL_NO_PREFLIGHT", reads)
        self.assertEqual(reads - set(variables) - {"CLAUDE_LOCAL_NO_PREFLIGHT"}, set())
        for group, names, cut in (("route", route, ""), ("local", local, "CLAUDE_LOCAL_"),
                                  ("rig", rig, "LOCALRIG_")):
            want = {"%s.%s" % (group, n[len(cut):].lower()) for n in names}
            # R4: route.local_default is the user file's key, no variable's
            have = {k for k in keys if k.startswith(group + ".")} - {"route.local_default"}
            self.assertTrue(want, group)
            self.assertEqual(have, want, group)
        self.unchanged(before)

    def test_shell_and_report_agree_on_every_setting(self):
        script = r"""
set -eu
source "$1/local-settings.sh"
local_settings CLAUDE_LOCAL_ "$1"
local_settings LOCALRIG_ "$1"
while IFS=$'\t' read -r name target base value; do
    printf '%s\0%s\0' "$name" "${!target}"
done < "$1/local-settings.tsv"
"""
        for extra in ({}, {"LOCALRIG_LLAMA_PORT": "1234", "CLAUDE_LOCAL_EXPLORE": "inherit",
                           "AGENTIK_AGENTS_SECRETS": "/tmp/a b", "LOCALRIG_Q8_BLOB": "$HOME/a*"}):
            rows = self.by_key(self.config_read(**extra))
            output = subprocess.check_output(["/bin/bash", "-c", script, "sh", LIB], env=self.env(**extra))
            pairs = output.decode().split("\0")[:-1]
            self.assertEqual(len(pairs), 2 * len(read("local-settings.tsv").splitlines()))
            for name, value in zip(pairs[::2], pairs[1::2]):
                key = name.replace("LOCALRIG_", "rig.").replace("CLAUDE_LOCAL_", "local.").lower()
                got = rows[key]["value"]
                self.assertEqual(value, "" if got is None else str(got), key)

    # 6
    def test_6_keyed_and_unreadable(self):
        before = self.snapshot()
        doc = self.config_read("route.listen")
        self.assertEqual([s["key"] for s in doc["settings"]], ["route.listen"])
        self.assertEqual(len(doc["layers"]), 3)               # R7: no rig layer
        self.assertEqual(self.config_read("nosuch")["settings"], [])
        self.unchanged(before)
        # R1: a user file whose form the reader refuses is a warning naming the file and the line,
        # and no provider
        self.write_user("local_default: alpha\nproviders: [alpha]\n")
        before = self.snapshot()
        doc = self.config_read()
        self.assertIs(doc["ok"], True)
        self.assertEqual(doc["warnings"], [{"key": None, "reason": "unreadable", "value": None,
                                            "path": self.user, "line": 2}])
        self.assertIs(doc["layers"][2]["present"], True)
        self.assertFalse([k for k in self.by_key(doc) if k.startswith("providers.")])
        self.unchanged(before)

    # 7
    def test_7_route_check_json(self):
        argv = SANDBOX + [sys.executable, os.path.join(LIB, "agentroute"), "--check"]
        text = subprocess.run(argv, env=self.env(), capture_output=True, timeout=scaled(60))
        run = subprocess.run(argv + ["--json"], env=self.env(), capture_output=True, timeout=scaled(60))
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
        # with a provider in the user file the lane is set up (R1, R7): the router's rows, its
        # fail a fail, exit 1
        self.write_user("providers:\n  tortoise:\n    kind: endpoint\n    url: http://127.0.0.1:9911\n"
                        "    model: slowpoke\n")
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
        self.write_user("providers:\n  tortoise:\n    kind: endpoint\n    url: http://127.0.0.1:9911\n"
                        "    model: slowpoke\n")
        run2 = self.run_a("doctor")
        self.assertEqual(run2.returncode, 1, run2.stderr)
        out2 = run2.stdout.decode()
        self.assertRegex(out2, r"(?m)^  [x✗] router\b")
        self.assertRegex(out2, r"(?m)^  ! provider tortoise\b")    # R7: the table's row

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
                if os.path.exists(self.user):
                    os.remove(self.user)
                if text:
                    self.write_user(text)        # R7: the user file, where backends.json was
                doc = self.strict(self.run_a("describe", "config", "--json", **extra))
                self.assertIs(doc["ok"], True)
                if text or extra.get("AGENTROUTE_BACKENDS") == deep:
                    self.assertEqual([w["reason"] for w in doc["warnings"]], ["unreadable"])
                    # the table's key is listed with no provider (R1, R4)
                    self.assertIn("route.local_default", self.by_key(doc))
                d_run = self.run_a("doctor", "--json", **extra)
                self.assertIn(d_run.returncode, (0, 1, 3), d_run.stdout + d_run.stderr)
                self.strict(d_run, d_run.returncode)
        if os.path.exists(self.user):
            os.remove(self.user)
        by =self.by_key(self.strict(self.run_a("describe", "config", "--json",
                                                AGENTROUTE_PING_AFTER_S="nan",
                                                LOCALRIG_LLAMA_PORT="²")))
        self.assertEqual(by["route.ping_after_s"]["value"], "nan")
        self.assertEqual(by["rig.llama_port"]["value"], "²")
        # a config folder the reads cannot look into: the user file is its path, not there to
        # read, and a warning that names it (R1; R7 retired the router's own file)
        locked = os.path.join(self.config, "agentik")
        os.makedirs(os.path.join(locked, "agents"), exist_ok=True)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o700)
        doc = self.strict(self.run_a("describe", "config", "--json"))
        self.assertEqual(doc["layers"][2], {"name": "user", "path": self.user, "present": False,
                                            "travels": False})
        self.assertEqual([(w["reason"], w["path"]) for w in doc["warnings"]],
                         [("unreadable", self.user)])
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
                                         timeout=scaled(60))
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
                             capture_output=True, timeout=scaled(60))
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
        names = set(re.findall(r'\benv(?:_num)?\("([A-Z0-9_]+)"', read("route_config.py"))) - {"BACKENDS"}
        names = {"AGENTROUTE_" + n for n in names}
        names.update(line.split("\t")[0] for line in read("local-settings.tsv").splitlines())
        for script in ("claude-local", "localrig", "local-settings.sh"):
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
                    self.assertEqual(doc["layers"][1]["name"], "env")   # R7: no rig layer
                    self.assertIs(doc["layers"][1]["present"], True)
        self.assertTrue({"route.log", "rig.secrets_file"} <= moved, moved)   # R7: no backends row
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

    # review 1, R1-F3's test of the backends.default.* rows and their `rig default` line is
    # retired by R7: describe config has no backends row. In its place, R7's own statement: a
    # backends file is not read, so it lists no row, sets up no lane and warns of nothing
    def test_14_backends_file_not_read(self):
        self.write_backends(json.dumps({"tortoise": {"url": "http://127.0.0.1:9911",
                                                     "model": "slowpoke"}}))
        before = self.snapshot()
        doc = self.config_read()
        self.assertEqual(doc["warnings"], [])
        self.assertEqual([k for k in self.by_key(doc) if k.startswith(("backends.", "providers."))],
                         [])
        self.assertNotIn(self.backends, [layer["path"] for layer in doc["layers"]])
        self.assertEqual(self.run_a("doctor", "--json").returncode, 0)
        self.unchanged(before)

    # review 1, B6 (brief 4, F6): the base's test_16, moved onto the provider table. A name
    # that is no key segment is left out with one `unknown` warning, in the user file and
    # under the harness's variable (where any JSON name is possible)
    def test_16_provider_name_alphabet(self):
        segment = re.compile(r"[a-z0-9_-]+\Z")
        entry = {"kind": "endpoint", "url": "http://127.0.0.1:7", "model": "made-up-one"}
        for where in ("file", "env"):
            with self.subTest(where=where):
                extra = {}
                if where == "file":
                    self.write_user("providers:\n  Big:\n    kind: endpoint\n    url: http://127.0.0.1:7\n"
                                    "    model: made-up-one\n  ok-1_x:\n    kind: endpoint\n"
                                    "    url: http://127.0.0.1:7\n    model: made-up-one\n")
                    want = ["providers.Big"]
                else:
                    extra = {"AGENTROUTE_BACKENDS": json.dumps({"Big Name": entry, "": entry, "a.b": entry,
                                                                 "ok-1_x": entry})}
                    want = ["providers.", "providers.Big Name", "providers.a.b"]
                doc = self.config_read(**extra)
                for s in doc["settings"]:
                    self.assertTrue(all(segment.match(p) for p in s["key"].split(".")), s["key"])
                by = self.by_key(doc)
                self.assertIn("providers.ok-1_x.url", by)
                self.assertEqual(sorted(w["key"] for w in doc["warnings"]), want)
                for w in doc["warnings"]:
                    self.assertEqual(w["reason"], "unknown")
                    self.assertEqual(w["path"], self.user if where == "file" else None)
                    self.assertIsNone(w["line"])

    # review 1, B6 (brief 4, F6): the base's test_17, moved onto the provider table. While
    # AGENTROUTE_BACKENDS is set the user file is not read, so every providers.* key and
    # local_default carry that variable's launch line, the file's nowhere
    def test_17_providers_from_env_launch_line(self):
        self.write_user("providers:\n  x:\n    kind: endpoint\n    url: http://127.0.0.1:7\n"
                        "    model: mx\nlocal_default: x\n")
        line = "AGENTROUTE_BACKENDS=VALUE agentik agents local"
        values = ('{"default":{"kind":"endpoint","url":"http://127.0.0.1:3","model":"m"},"hare":{}}',
                  '{"hare":{}}', "[")
        for value in values:
            with self.subTest(value=value):
                doc = self.config_read(AGENTROUTE_BACKENDS=value)
                keys = [s for s in doc["settings"]
                        if s["key"].startswith("providers.") or s["key"] == "route.local_default"]
                names = [s["key"] for s in keys]
                if value != "[":
                    self.assertIn("providers.hare.kind", names)
                if value == values[0]:
                    self.assertIn("providers.default.url", names)
                self.assertNotIn("providers.x.url", names)
                self.assertIn("route.local_default", names)
                for s in keys:
                    self.assertEqual(s["change"]["kind"], "launch", s["key"])
                    self.assertEqual(s["change"]["command"], line, s["key"])
                    self.assertIsNone(s["change"]["path"])
                    self.assertIsNone(s["change"]["block"])
        by = self.by_key(self.config_read())
        for key in ("providers.x.url", "route.local_default"):
            self.assertEqual((by[key]["change"]["kind"], by[key]["change"]["path"],
                              by[key]["change"]["block"]), ("file", self.user, "providers"), key)

    # review 1, B5 (brief 4, F5, R22): beside a user file the four harness limit variables
    # govern nothing, so no row names them, set or not
    def test_26_harness_limits_no_row(self):
        self.write_user("providers:\n  v:\n    kind: endpoint\n    url: http://127.0.0.1:7\n"
                        "    model: made-up-one\nlocal_default: v\n")
        four = dict(zip(HARNESS_LIMITS, ("5", "9", "low", "low")))
        for extra in ({}, four):
            with self.subTest(set=bool(extra)):
                doc = self.config_read(**extra)
                self.assertIn("providers.v.url", self.by_key(doc))
                for s in doc["settings"]:
                    self.assertNotIn(s["key"], HARNESS_LIMIT_KEYS)
                    said = json.dumps(s)
                    for name in HARNESS_LIMITS:
                        self.assertNotIn(name, said, s["key"])

    # review 1, B1 and B3 (brief 4, F1, F3): a url urlsplit refuses is listed and answers, and a
    # user file that is a FIFO is a fault of the file inside 3 s, never a wait
    def test_27_unsplittable_url_and_fifo(self):
        for bad in ("http://[::1", "http://exa\u2100mple.test"):
            with self.subTest(url=bad):
                self.write_user('providers:\n  bad:\n    kind: endpoint\n    url: "%s"\n'
                                "    model: made-up-one\n  v:\n    kind: endpoint\n"
                                "    url: http://127.0.0.1:7\n    model: made-up-one\nlocal_default: v\n" % bad)
                run = self.run_a("describe", "config", "--json")
                self.assertNotIn(b"Traceback", run.stdout + run.stderr)
                by = self.by_key(self.answer(run))
                self.assertEqual(by["providers.bad.url"]["value"], bad)
                self.assertEqual(by["providers.v.url"]["value"], "http://127.0.0.1:7")
        os.remove(self.user)
        os.mkfifo(self.user)
        start = time.monotonic()
        try:
            run = subprocess.run(SANDBOX + [A, "describe", "config", "--json"], cwd=self.t,
                                 env=self.env(), capture_output=True, timeout=3)
        except subprocess.TimeoutExpired:
            self.fail("describe config still blocked on a FIFO after 3 s")
        self.assertLess(time.monotonic() - start, 3)
        doc = self.answer(run)
        self.assertEqual([(w["reason"], w["path"]) for w in doc["warnings"]], [("unreadable", self.user)])
        self.assertEqual([k for k in self.by_key(doc) if k.startswith("providers.")], [])

    # C2 of the row's third build (R15): with no wrapper, HOME a temp folder is not the account's
    # home, so the read names the fault and the two homes, lists no provider and shows no value
    def test_25_home_fault_stated(self):
        self.write_user("providers:\n  alpha:\n    kind: endpoint\n    url: http://127.0.0.1:9\n"
                        "    model: made-up-one\n    credential_env: T_MADE_UP_KEY\n"
                        "local_default: alpha\n")
        bare = {"AGENTIK_PYTHON": "/usr/bin/python3", "T_MADE_UP_KEY": WORD}
        run = self.run_a("describe", "config", "--json", **bare)
        doc = self.strict(run)
        self.assertIs(doc["ok"], True)
        self.assertEqual(len(doc["warnings"]), 1, doc["warnings"])
        w = doc["warnings"][0]
        self.assertEqual((w["key"], w["reason"], w["path"], w["line"]),
                         (None, "home.differs", None, None))
        account = pwd.getpwuid(os.getuid()).pw_dir
        self.assertIn("HOME is %s and the account's home is %s" % (self.home, account), w["value"])
        by = self.by_key(doc)
        self.assertEqual([k for k in by if k.startswith("providers.")], [])
        self.assertIsNone(by["route.local_default"]["value"])
        self.assertNotIn(WORD.encode(), run.stdout + run.stderr)
        self.assertNotIn(b"Traceback", run.stderr)
        # the plain form (no --json) is the read's usage refusal, as at the base: exit 2, nothing
        # on stdout, no traceback
        run = self.run_a("describe", "config", **bare)
        self.assertEqual((run.returncode, run.stdout), (2, b""))
        self.assertNotIn(b"Traceback", run.stderr)
        # home.none, in process: the password database gives no absolute home
        plug = load_plug()
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), \
                mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_dir="")):
            self.assertEqual(plug.main(["0.0.0-test", "describe", "config", "--json"], out=out), 0)
        doc = json.loads(out.getvalue())
        self.assertEqual([(w["reason"], w["path"]) for w in doc["warnings"]], [("home.none", None)])
        self.assertIn("gives this account no absolute home", doc["warnings"][0]["value"])
        self.assertEqual([k for k in self.by_key(doc) if k.startswith("providers.")], [])

    # review 2, R2-F1: a non-finite number at any depth of a field is its text, and the read
    # stays one strict object, ok true
    def test_15_nested_non_finite(self):
        # R7: JSON reaches the table only through the harness's AGENTROUTE_BACKENDS, where
        # backends.json was; its rows are the table's, providers.<name>.<field>
        deep = "[" * 900 + "NaN" + "]" * 900
        held = ('{"x":{"url":"http://127.0.0.1:9","model":[NaN, 1],"auth":"%s",'
                '"fold_system":%s}}' % (WORD, deep))
        before = self.snapshot()
        run = self.run_a("describe", "config", "--json", AGENTROUTE_BACKENDS=held)
        doc = self.strict(run)
        self.assertIs(doc["ok"], True)
        self.assertEqual(doc["warnings"], [])
        by = self.by_key(doc)
        self.assertEqual(by["providers.x.model"]["value"], ["nan", 1])
        self.assertEqual(by["providers.x.url"]["value"], "http://127.0.0.1:9")
        self.assertEqual(by["providers.x.fold_system"]["value"],
                         json.loads(deep.replace("NaN", '"nan"')))
        self.assertNotIn(WORD.encode(), run.stdout + run.stderr)
        run = self.run_a("describe", "config", "--json", "providers.x.model",
                         AGENTROUTE_BACKENDS='{"x":{"model":{"a":Infinity,"b":[-Infinity]}}}')
        doc = self.strict(run)
        self.assertEqual(doc["settings"][0]["value"], {"a": "inf", "b": ["-inf"]})
        plug = load_plug()
        self.assertEqual(plug.plain((float("nan"), {"k": [float("inf")]})), ["nan", {"k": ["inf"]}])
        self.unchanged(before)

    def free_port(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def set_up_lane(self, listen=None):
        """The lane set up by the provider table in the made-up home's user file (R1, R7); the
        router's address, the provider and the upstream are free loopback ports (the router reads
        its address from a variable only)."""
        self.write_user("providers:\n  default:\n    kind: endpoint\n    url: http://127.0.0.1:%d\n"
                        "    model: made-up-model\nlocal_default: default\n" % self.free_port())
        self.listen = listen or "127.0.0.1:%d" % self.free_port()
        return {"AGENTROUTE_LISTEN": self.listen,
                "AGENTROUTE_UPSTREAM": "http://127.0.0.1:%d" % self.free_port()}

    def run_loop(self, argv, **extra):
        """The run under the loopback sandbox; a router started by its interpreter is started by
        the roots wrapper's shim, so it reads the temp home's user file (R15)."""
        if argv[0] == sys.executable:
            argv = [self.shim] + argv[1:]
        return subprocess.run(LOOPBACK + argv, cwd=self.t, env=self.env(**extra),
                              capture_output=True, timeout=scaled(60))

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
        self.assertIn("provider default", names)       # R7: the table's row, not backends.json's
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
