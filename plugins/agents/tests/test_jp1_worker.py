#!/usr/bin/python3
"""Row s2-agents-job-provider, packet P2a: the job runner's worker takes a provider (W1 to W10).

    /usr/bin/python3 tests/test_jp1_worker.py [Class]

No test starts the real CLI or a model, sends a byte off the machine or reads the live home: the
CLI is a stub written here, every home is a temp folder or a made-up path, every stub listener
takes a loopback port from the system, and every key is made up.
"""
import hashlib
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))


def mod(name):
    return importlib.import_module("apilane." + name)


# ------------------------------------------------------------------ W1: today's worker, in full
# Every value below is written out: none is read from the code under test. The two long texts of
# a type, its role and the review's schema, are held by their sha256.
DENIED = ("~/.ssh/**", "~/.gnupg/**", "~/.aws/**", "~/.config/gh/**", "~/.kube/**",
          "~/.docker/**", "~/.netrc", "~/.config/claude-code/**", "~/.claude/**",
          "~/.claude.json", "~/.config/sops/**", "~/.git-credentials", "~/.npmrc", "~/.pypirc",
          "~/.config/gcloud/**", "~/.password-store/**", "~/.local/share/keyrings/**",
          "//proc/**")
READER = ["--tools", "Read,Grep,Glob", "--allowedTools", "Read", "Grep", "Glob",
          "--disallowedTools"] + ["%s(%s)" % (t, p) for p in DENIED
                                  for t in ("Read", "Grep", "Glob")]
WRITER = ["--tools", "Read,Edit", "--allowedTools", "Read", "Edit",
          "--disallowedTools"] + ["%s(%s)" % (t, p) for p in DENIED for t in ("Read", "Edit")] \
    + ["Write", "Bash", "WebFetch", "WebSearch", "Agent", "Task"]
SCHEMA_SHA = "35dc62fa9c0f82023c431b17bf928a2b80c4d817787b45bba643d71d008be93b"
ROLE_SHA = {
    "review": "1ade439ffd3beae39bd5a5129e5c7eef3fe84c0740e30917549e79bbb24e1884",
    "explore": "46d90d0baa6500d53e1438074c2c052994f3f4b41144292c67f3deaecdfde1a4",
    "analyze": "1e52e9412ab58cff7a66edfcdf87f58bfb26c115bfd5137962e4fe0fac0a7d26",
    "design": "30a88f95a8f24c4fe9c785da0b888d472efd93bf9ac6ace85541c2559b4f001e",
    "writer": "2603ab7779581c81dfa0bba986453ceda9bc33ad9ce31bf35ebfe680cfce53df",
}
# (type, fable): its tools' flags, the model, the effort, its role's name in ROLE_SHA
TYPES = {
    ("review", False): (READER, "claude-opus-5-5", "medium", "review"),
    ("review", True): (READER, "claude-fable-5-2", "medium", "review"),
    ("explore", False): (READER, "claude-sonnet-5-5", "low", "explore"),
    ("analyze", False): (READER, "claude-opus-5-5", "high", "analyze"),
    ("analyze", True): (READER, "claude-fable-5-2", "xhigh", "analyze"),
    ("design", False): (READER, "claude-opus-5-5", "high", "design"),
    ("design", True): (READER, "claude-fable-5-2", "xhigh", "design"),
    ("implement", False): (WRITER, "claude-opus-5-5", "high", "writer"),
    ("implement", True): (WRITER, "claude-fable-5-2", "xhigh", "writer"),
    ("mend", False): (WRITER, "claude-sonnet-5-5", "high", "writer"),
}
CLAUDE, RUN, JOB = "/made-up/bin/claude", "/made-up/home/run", "/made-up/home/job"


def hashed(argv):
    """`argv` with the schema's and the role's text, which is long, as `sha256:<hex>`."""
    out = list(argv)
    for flag in ("--json-schema", "--append-system-prompt"):
        if flag in out:
            i = out.index(flag) + 1
            out[i] = "sha256:" + hashlib.sha256(out[i].encode("utf-8")).hexdigest()
    return out


def command(kind, fable, money=("--max-budget-usd", "0.3704"), model=None, effort=None,
            turns=()):
    """The whole command line of one worker, from the table above."""
    tools, its_model, its_effort, role = TYPES[(kind, fable)]
    return ([CLAUDE, "--bare"] + tools
            + ["--permission-mode", "dontAsk", "--permission-prompts", "none"] + list(money)
            + ["--exclude-dynamic-system-prompt-sections", "--output-format", "stream-json",
               "--verbose", "--no-session-persistence", "--restricted",
               "--model", model or its_model, "--effort", effort or its_effort] + list(turns)
            + (["--json-schema", "sha256:" + SCHEMA_SHA] if kind == "review" else [])
            + ["--append-system-prompt", "sha256:" + ROLE_SHA[role], "--print", "--add-dir", JOB])


BASE_ENV = {
    "PATH": "/made-up/bin:/usr/bin", "HOME": "/made-up/home", "LANG": "en_US.UTF-8",
    "TERM": "dumb", "TMPDIR": "/made-up/home/run/tmp",
    "CLAUDE_CODE_TMPDIR": "/made-up/home/run", "CLAUDE_CONFIG_DIR": "/made-up/home/run/config",
    "ANTHROPIC_API_KEY": "made-up-lane-key", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}
PROXY = {"HTTPS_PROXY": "http://proxy.example:3128", "https_proxy": "http://proxy.example:3128"}
CERTS = {"NODE_EXTRA_CA_CERTS": "/made-up/ca.pem"}


def twins(kind, *paths):
    """Each path's filter and its data-volume twin's."""
    return " ".join('(%s "%s") (%s "/System/Volumes/Data%s")' % (kind, p, kind, p) for p in paths)


H = "/made-up/home"
SECRETS_TODAY = [H + "/" + x for x in (
    ".config/sops", ".config/agentik/agents/secrets", ".ssh", ".gnupg", ".aws", ".config/gh",
    "Library/Keychains", ".claude")]
PROFILE = [
    "(version 1)", "(allow default)", '(deny file-write* (subpath "/"))',
    '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (subpath "/dev/fd"))',
    "(deny file-read* file-write* %s)" % twins("subpath", "/Users", "/private/tmp", "/Volumes", H),
    "(allow file-read* %s)" % twins("subpath", JOB, "/made-up/bin"),
    "(allow file-read-metadata %s)" % twins("literal", H, "/made-up"),
    "(allow file-read* file-write* %s)" % twins("subpath", RUN),
    "(deny file-read* file-write* %s)" % twins("subpath", *SECRETS_TODAY),
]
NETWORK = {"all": [], "none": ["(deny network*)"],
           "loopback": ["(deny network*)", '(allow network* (remote ip "localhost:*"))']}


class TodayTest(unittest.TestCase):
    """W1 (R2): with no provider the command line and the environment, byte for byte."""
    maxDiff = None

    def test_w1_the_command_line_of_every_type(self):
        types = mod("types")
        self.assertEqual({k for k, _ in TYPES}, set(types.TYPES))
        self.assertEqual({k for k, f in TYPES if f}, set(types.TYPES) - set(types.NO_FABLE))
        for kind, fable in TYPES:
            for shard in ([NS(type=kind, fable=True)] if fable else
                          [NS(type=kind), NS(type=kind, fable=False)]):
                got = mod("argv").build(shard, claude=CLAUDE, dirs=[JOB], run_dir=RUN,
                                        ceiling_usd=0.37037)
                self.assertEqual(hashed(got), command(kind, fable), (kind, fable))

    def test_w1_the_environment_with_and_without_a_proxy_and_a_certificate_file(self):
        for proxy in (None, "http://proxy.example:3128"):
            for ca in (None, "/made-up/ca.pem"):
                got = mod("env").build(key="made-up-lane-key", run_dir=RUN, home=H,
                                       path="/made-up/bin:/usr/bin", proxy=proxy, ca_file=ca)
                want = dict(BASE_ENV, **(PROXY if proxy else {}), **(CERTS if ca else {}))
                self.assertEqual(got, want, (proxy, ca))

    def test_w1_the_macos_profile_of_each_network_mode(self):
        for net, rules in NETWORK.items():
            got = mod("wall")._sandbox_exec_wrap([CLAUDE, "--bare"], read=[JOB], write=[RUN],
                                                 net=net, home=H)
            self.assertEqual(got[:2] + got[3:], ["/usr/bin/sandbox-exec", "-p", CLAUDE, "--bare"])
            self.assertEqual(got[2].split("\n"), PROFILE + rules, net)


# ------------------------------------------------------------------ a worker with an endpoint
CRED, HEADER = "made-up-credential-71c4e0", "made-up-header-value-93aa"
CALLER = {"MADE_UP_KEY": CRED, "MADE_UP_HEADER": HEADER, "MADE_UP_TEAM": "made-up-team"}
PLACEHOLDER = "agentik-no-credential"
URL = "http://127.0.0.1:45871/base"
SMALL = {"kind": "endpoint", "url": URL, "model": "made-up-model"}
FULL = dict(SMALL, credential_env="MADE_UP_KEY", max_concurrency=2, context_tokens=64000,
            headers_env={"x-made-up": "MADE_UP_HEADER", "x-team": "MADE_UP_TEAM"},
            max_output_tokens=8000, default_effort="low", max_effort="medium", fold_system=True,
            models_url="http://127.0.0.1:45871/v1/models", max_turns=12, max_total_tokens=90000,
            stream_idle_sec=600, compat_proxy=False, models={"review": "made-up-reviewer"})


def endpoint(entry=None, kind="explore", **more):
    """The value `run_shard(provider=)` takes, from a made-up entry of the table."""
    import agents_providers
    entry = dict(SMALL if entry is None else entry, **more)
    return mod("provider").make(agents_providers.Provider("made-up", entry, CALLER), kind)


class ValueTest(unittest.TestCase):
    """W2 (R1): from a provider of the table and a job type, the small value the worker takes."""

    def test_w2_the_value_and_the_type_s_own_model(self):
        got = endpoint(FULL, "review")
        self.assertEqual(
            (got.url, got.model, got.effort, got.max_turns, got.max_total_tokens,
             got.context_tokens, got.max_output_tokens, got.stream_idle_sec, got.credential,
             got.headers, got.port),
            (URL, "made-up-reviewer", "medium", 12, 90000, 64000, 8000, 600, CRED,
             {"x-made-up": HEADER, "x-team": "made-up-team"}, 45871))
        self.assertEqual(endpoint(FULL, "explore").model, "made-up-model")
        got = endpoint()
        self.assertEqual((got.max_turns, got.max_total_tokens, got.context_tokens,
                          got.max_output_tokens, got.stream_idle_sec, got.credential, got.headers),
                         (None, None, None, None, None, None, {}))

    def test_w2_anthropic_is_none_and_a_misdeclared_provider_raises_its_words(self):
        import agents_providers
        make, table = mod("provider").make, agents_providers.Provider
        self.assertIsNone(make(None, "explore"))
        self.assertIsNone(make(table("a", {"kind": "anthropic"}, {}), "explore"))
        for entry in (dict(SMALL, max_turns=0), {"kind": "anthropic", "url": URL}, {}):
            bad = table("made-up", entry, {})
            with self.assertRaises(ValueError) as said:
                make(bad, "explore")
            self.assertEqual(str(said.exception), bad.words())
        with self.assertRaises(ValueError):
            endpoint(kind="no-such-type")

    def test_w2_the_loopback_port_or_none(self):
        for url, port in (("http://localhost:45871", 45871), ("http://LOCALHOST", 80),
                          ("https://localhost", 443), ("http://[::1]:45871", 45871),
                          ("http://127.0.0.1", 80), ("http://models.example:45871", None),
                          ("http://192.0.2.7:45871", None),
                          ("http://127.0.0.1.example:45871", None),
                          ("http://localhost.example:45871", None)):
            self.assertEqual(endpoint(url=url).port, port, url)

    def test_w2_no_credential_and_no_header_value_in_its_text(self):
        got = endpoint(FULL, "review")
        for text in (repr(got), str(got), "%s" % (got,), "{}".format(got), repr([got])):
            self.assertNotIn(CRED, text)
            self.assertNotIn(HEADER, text)
            self.assertIn("made-up-reviewer", text)


# The stub the worker runs in these tests: its prompt is a JSON script on stdin. It writes what it
# was started with, then plays its steps: a line for stdout, a line for stderr, a pause, a process
# of its own in its group.
STUB = r'''#!@PYTHON@
import json, os, subprocess, sys, time
script = json.loads(sys.stdin.read())
with open(script["record"] + ".part", "w") as f:
    json.dump({"argv": sys.argv, "env": dict(os.environ)}, f)
os.rename(script["record"] + ".part", script["record"])
for step in script["steps"]:
    what, value = step
    if what == "out":
        sys.stdout.write((value if isinstance(value, str) else json.dumps(value)) + "\n")
        sys.stdout.flush()
    elif what == "err":
        sys.stderr.write(value + "\n")
        sys.stderr.flush()
    elif what == "sleep":
        time.sleep(value)
    elif what == "child":
        p = subprocess.Popen(["/bin/sleep", "60"], stdout=subprocess.DEVNULL)
        with open(value, "w") as f:
            json.dump([os.getpid(), p.pid], f)
sys.exit(script.get("exit", 0))
'''
# the interpreter itself: macOS's /usr/bin/python3 is a shim that adds variables of its own
PYTHON = os.path.realpath(sys.executable)
ANSWER = "The function at a.py:1 prints one letter and returns nothing to its caller."


def result(**more):
    """A result line as the CLI prints it, its cost the CLI's own sum for an unknown model."""
    return dict({"type": "result", "subtype": "success", "is_error": False, "result": ANSWER,
                 "total_cost_usd": 12, "session_id": "0a1b2c3d-0000-4000-8000-0123456789ab"},
                **more)


def message(mid, inp, out, read=0, made=0, text="made-up"):
    return {"type": "assistant", "message": {
        "id": mid, "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                  "cache_creation_input_tokens": made, "output_tokens": out}}}


class World(unittest.TestCase):
    """A temp home, a job folder, the stub as `claude` and a `sops` that leaves a mark."""
    maxDiff = None

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="jp1-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.job, self.bin = (os.path.join(self.root, d) for d in
                                         ("home", "job", "bin"))
        for d in (self.home, self.job, self.bin):
            os.makedirs(d)
        with open(os.path.join(self.job, "a.py"), "w") as f:
            f.write("print('a')\n")
        self.claude, self.mark = os.path.join(self.bin, "claude"), os.path.join(self.root, "mark")
        for name, text in (("claude", STUB.replace("@PYTHON@", PYTHON)),
                           ("sops", "#!/bin/sh\n: > '%s'\n" % self.mark)):
            with open(os.path.join(self.bin, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(self.bin, name), 0o755)
        self.roots = NS(home=self.home,
                        config=os.path.join(self.home, ".config/agentik/agents/config.yaml"),
                        state=os.path.join(self.home, ".local/state/agentik-agents/api"),
                        store=os.path.join(self.home, ".config/agentik/agents/secrets/k.yaml"))
        self.run_dir = os.path.join(self.roots.state, "runs", "f1-01")
        self.rec, self.wraps, self.notes = os.path.join(self.root, "rec.json"), [], []

    def stand_in(self, argv, **kw):
        self.wraps.append(kw)
        return list(argv)

    def shard(self, steps, kind="explore", exit=0, fable=False):
        return NS(label="made-up", type=kind, fable=fable, prompt=json.dumps(
            {"record": self.rec, "steps": steps, "exit": exit}))

    def go(self, steps, *, kind="explore", exit=0, provider=None, proxy=None, key=None,
           fable=False, timeout=30, **kw):
        def no_key():
            raise AssertionError("the key was asked for")
        return mod("run").run_shard(
            self.shard(steps, kind, exit, fable), grant_usd=0.5, fanout="f1", number=1,
            session="made-up-session", roots=self.roots, lane=NS(proxy=proxy, ca_file=None),
            claude=self.claude, dirs=[self.job], timeout_sec=timeout, wrap=self.stand_in,
            key=key or (no_key if provider is not None else lambda: "made-up-lane-key"),
            note=lambda **n: self.notes.append(n), provider=provider, **kw)

    def read(self, path):
        with open(path) as f:
            return json.load(f)

    def run_json(self):
        return self.read(os.path.join(self.run_dir, "run.json"))


SYSTEM_ADDS = ("__CF_USER_TEXT_ENCODING",)      # macOS sets it at every exec


class EnvironmentTest(World):
    """W3 (R3): the whole environment a worker with an endpoint starts with."""

    def want(self, **more):
        return dict({
            "PATH": self.bin + ":/usr/bin:/bin:/usr/sbin:/sbin", "HOME": self.home,
            "LANG": "en_US.UTF-8", "TERM": "dumb", "TMPDIR": self.run_dir + "/tmp",
            "CLAUDE_CODE_TMPDIR": self.run_dir, "CLAUDE_CONFIG_DIR": self.run_dir + "/config",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}, **more)

    def started(self, provider, proxy=None):
        got = self.go([["out", result()]], provider=provider, proxy=proxy)
        self.assertEqual((got.state, got.reason), ("ok", None))
        return {k: v for k, v in self.read(self.rec)["env"].items() if k not in SYSTEM_ADDS}

    def test_w3_every_key_declared(self):
        got = self.started(endpoint(FULL, url="https://models.example/base"))
        headers = got.pop("ANTHROPIC_CUSTOM_HEADERS")
        self.assertEqual(sorted(headers.split("\n")),
                         ["x-made-up: " + HEADER, "x-team: made-up-team"])
        self.assertEqual(got, self.want(
            ANTHROPIC_API_KEY=CRED, ANTHROPIC_BASE_URL="https://models.example/base",
            CLAUDE_CODE_MAX_CONTEXT_TOKENS="64000", CLAUDE_CODE_MAX_OUTPUT_TOKENS="8000",
            ANTHROPIC_DEFAULT_HAIKU_MODEL="made-up-model", CLAUDE_STREAM_IDLE_TIMEOUT_MS="600000"))

    def test_w3_url_and_model_alone(self):
        self.assertEqual(self.started(endpoint()), self.want(
            ANTHROPIC_API_KEY=PLACEHOLDER, ANTHROPIC_BASE_URL=URL,
            ANTHROPIC_DEFAULT_HAIKU_MODEL="made-up-model"))

    def test_w3_a_proxy_for_another_host_alone(self):
        proxy = "http://proxy.example:3128"
        for url in (URL, "http://localhost:45871", "http://[::1]:45871"):
            got = self.started(endpoint(url=url), proxy)
            self.assertEqual([k for k in got if "proxy" in k.lower()], [], url)
        got = self.started(endpoint(url="http://models.example"), proxy)
        self.assertEqual((got["HTTPS_PROXY"], got["https_proxy"]), (proxy, proxy))

    def test_w3_nothing_of_the_caller_s_arrives_for_either_kind(self):
        planted = {k: "made-up-planted" for k in (
            "SOPS_AGE_KEY_FILE", "GOOGLE_APPLICATION_CREDENTIALS", "GITHUB_TOKEN",
            "SSH_AUTH_SOCK", "CLAUDE_CODE_OAUTH_TOKEN")}
        with mock.patch.dict(os.environ, planted):
            plain = self.started(None)
            mine = self.started(endpoint())
        self.assertEqual(plain, self.want(ANTHROPIC_API_KEY="made-up-lane-key"))
        self.assertEqual(sorted(set(mine) - set(plain)),
                         ["ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_HAIKU_MODEL"])
        self.assertNotIn("made-up-planted", mine.values())

    def test_w3_the_key_file_is_never_opened(self):
        def asked():
            raise AssertionError("the key was asked for")
        with mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]}):
            for key in (asked, None):
                got = self.go([["out", result()]], provider=endpoint(), key=key)
                self.assertEqual((got.state, got.model), ("ok", "made-up-model"))
        self.assertFalse(os.path.exists(self.mark))


class CommandTest(unittest.TestCase):
    """W4 (R4, R5): the whole command line of a worker with an endpoint."""
    maxDiff = None

    def build(self, provider, kind, **kw):
        args = dict(claude=CLAUDE, dirs=[JOB], run_dir=RUN, provider=provider)
        return mod("argv").build_endpoint(NS(type=kind), **dict(args, **kw))

    def test_w4_a_reading_and_a_writing_type(self):
        for kind, entry, model, effort, turns in (
                ("review", FULL, "made-up-reviewer", "medium", ["--max-turns", "12"]),
                ("implement", FULL, "made-up-model", "medium", ["--max-turns", "12"]),
                ("explore", SMALL, "made-up-model", "low", []),
                ("implement", SMALL, "made-up-model", "high", [])):
            got = self.build(endpoint(entry, kind), kind)
            self.assertEqual(hashed(got), command(kind, False, money=(), model=model,
                                                  effort=effort, turns=turns), (kind, turns))
            self.assertNotIn("--max-budget-usd", got)

    def test_w4_the_effort_is_the_type_s_lowered_to_the_highest_declared(self):
        for kind, top, want in (("implement", "low", "low"), ("implement", "medium", "medium"),
                                ("implement", "max", "high"), ("review", "high", "medium"),
                                ("explore", "max", "low"), ("analyze", "high", "high")):
            got = self.build(endpoint(kind=kind, max_effort=top), kind)
            self.assertEqual(got[got.index("--effort") + 1], want, (kind, top))

    def test_w4_money_is_required_without_a_provider_and_refused_with_one(self):
        args = dict(claude=CLAUDE, dirs=[JOB], run_dir=RUN)
        with self.assertRaises(ValueError):
            mod("argv").build(NS(type="explore"), ceiling_usd=None, **args)
        for money in (0, 0.5):
            with self.assertRaises(ValueError):
                self.build(endpoint(), "explore", ceiling_usd=money)
        with self.assertRaises(ValueError):
            self.build(None, "explore")

    def test_w4_fable_or_another_type_s_value_raises(self):
        with self.assertRaisesRegex(ValueError, "fable"):
            mod("argv").build_endpoint(NS(type="review", fable=True), claude=CLAUDE, dirs=[JOB],
                                       run_dir=RUN, provider=endpoint(kind="review"))
        with self.assertRaises(ValueError):
            self.build(endpoint(kind="review"), "explore")


def gone(pid, sec=10):
    """True once no process has this id."""
    end = time.monotonic() + sec
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


class CostTest(World):
    """W5 (R6): a worker on an endpoint costs nothing, and its record carries the tokens."""

    def test_w5_the_cli_s_figure_reaches_nothing(self):
        steps = [["out", message("m1", 100, 5, read=30, made=7)], ["out", result()]]
        got = self.go(steps, provider=endpoint())
        self.assertEqual((got.state, got.reason, got.cost_usd, got.estimated),
                         ("ok", None, 0.0, False))
        rec = self.run_json()
        self.assertEqual((rec["cost_usd"], rec["model"], rec["tokens"]),
                         (0.0, "made-up-model",
                          {"input": 100, "cache_read": 30, "cache_creation": 7, "output": 5}))
        self.assertEqual([n for n in self.notes if "billed" in n], [])
        self.assertTrue(self.notes)

    def test_w5_a_child_with_no_result_costs_nothing_either(self):
        got = self.go([["out", message("m1", 100, 5)]], provider=endpoint(), exit=1)
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("failed", 0.0, False))
        self.assertEqual((self.run_json()["cost_usd"], self.run_json()["tokens"]["input"]),
                         (0.0, 100))
        got = self.go([["out", {"type": "result", "subtype": "success", "result": ANSWER}]],
                      provider=endpoint())
        self.assertEqual((got.state, got.reason, got.cost_usd), ("ok", None, 0.0))

    def test_w5_with_no_provider_both_are_as_today(self):
        got = self.go([["out", message("m1", 100, 5)], ["out", result()]])
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("ok", 12.0, False))
        self.assertIn({"billed": 12.0}, self.notes)
        self.assertEqual(self.run_json()["cost_usd"], 12.0)
        self.assertNotIn("tokens", self.run_json())
        got = self.go([["out", message("m1", 100, 5)]], exit=1)
        self.assertEqual((got.state, got.cost_usd, got.estimated), ("failed", 0.5, True))


class CeilingTest(World):
    """W6, W7 (R7): the run ends past the tokens or the turns its provider allows."""

    def test_w6_each_message_counts_once_at_its_last_usage(self):
        pids = os.path.join(self.root, "pids.json")
        # m1's lines count 60 in all, not 150; m2 brings the sum to 100, the ceiling; m3 passes it
        steps = [["child", pids], ["out", message("m1", 40, 5)], ["out", message("m1", 40, 5)],
                 ["out", message("m1", 40, 10, read=8, made=2)], ["out", message("m2", 30, 10)]]
        got = self.go(steps + [["out", result()]], provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason), ("ok", None))
        got = self.go(steps + [["out", message("m3", 1, 0)], ["sleep", 40], ["out", result()]],
                      provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason, got.result_path, got.cost_usd, got.estimated),
                         ("ceiling", "ceiling:tokens", None, 0.0, False))
        rec = self.run_json()
        self.assertEqual((rec["state"], rec["reason"], rec["tokens"]),
                         ("ceiling", "ceiling:tokens",
                          {"input": 71, "cache_read": 8, "cache_creation": 2, "output": 20}))
        for pid in self.read(pids):
            self.assertTrue(gone(pid), pid)

    def test_w6_a_result_behind_the_response_that_passed_is_no_ok(self):
        got = self.go([["out", message("m1", 101, 0)], ["out", result()]],
                      provider=endpoint(max_total_tokens=100))
        self.assertEqual((got.state, got.reason, got.result_path),
                         ("ceiling", "ceiling:tokens", None))

    def test_w6_no_ceiling_where_none_is_declared_and_a_bad_usage_counts_nothing(self):
        odd = message("m2", 1, 1)
        odd["message"]["usage"] = {"input_tokens": True, "output_tokens": "9",
                                   "cache_read_input_tokens": -4}
        steps = [["out", message("m1", 10 ** 9, 5)], ["out", odd], ["out", result()]]
        self.assertEqual(self.go(steps, provider=endpoint()).state, "ok")
        self.assertEqual(self.run_json()["tokens"],
                         {"input": 10 ** 9, "cache_read": 0, "cache_creation": 0, "output": 5})

    def test_w7_the_turns_ceiling_by_its_subtype(self):
        turns = result(subtype="error_max_turns", is_error=True, result=None)
        got = self.go([["out", turns]], provider=endpoint(max_turns=3), exit=1)
        self.assertEqual((got.state, got.reason, got.result_path),
                         ("ceiling", "ceiling:turns", None))
        money = dict(turns, subtype="error_max_budget_usd")
        verdict = mod("classify").verdict
        for env, want in ((dict(money, terminal_reason="budget_exhausted"), ("ceiling", None)),
                          (money, ("failed", "exit:1"))):
            self.assertEqual(verdict(env, 1, [self.job], False, raw="", key=None), want)


class LeakTest(World):
    """W10 (R10): a credential or a header's value a worker prints ends its turn as a leak."""

    def test_w10_the_credential_or_a_header_s_value(self):
        for secret in (CRED, HEADER):
            for steps in ([["out", "made-up text with " + secret], ["sleep", 40]],
                          [["err", "made-up text with " + secret], ["out", result()]],
                          [["out", result(result=ANSWER + secret)]]):
                got = self.go(steps, provider=endpoint(FULL))
                self.assertEqual((got.state, got.result_path), ("leak", None), steps)
                left = []
                for folder, _, names in os.walk(self.run_dir):
                    left += names
                    for name in names:
                        with open(os.path.join(folder, name)) as f:
                            self.assertNotIn(secret, f.read(), name)
                self.assertEqual(left, ["run.json"], steps)
                shutil.rmtree(self.run_dir)

    def test_w10_the_placeholder_is_no_secret(self):
        got = self.go([["err", PLACEHOLDER], ["out", result(result=ANSWER + PLACEHOLDER)]],
                      provider=endpoint())
        self.assertEqual((got.state, got.reason), ("ok", None))
        self.assertTrue(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))


if __name__ == "__main__":
    unittest.main()
